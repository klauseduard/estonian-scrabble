"""Players are told apart by their seats, and no two of them get the same name."""

import unittest
from unittest.mock import AsyncMock, patch

import server.app as app_module
from game.state import GameState
from tests.test_form_game import AnyWord
from tests.test_open_move import _OpenMoveScenario
from tests.test_server import _make_ws

EASY = "Arvuti (lihtne)"


class TestNamesDiffer(_OpenMoveScenario):
    def _names(self, room):
        return [player["name"] for player in room.players]

    def _after_a_game(self, *names):
        """The first player has pressed "Mängi uuesti"; the others still see the result."""
        room, ws = self._start(*names)
        room.game.game_over = True
        self._send(room, ws[names[0]], "play_again")
        return room, ws

    def test_a_computer_takes_a_name_that_is_free(self):
        room, ws = self._waiting(EASY)
        for _ in range(2):
            self._send(room, ws[EASY], "add_ai", difficulty="easy")
        self.assertEqual(self._names(room), [EASY, f"{EASY} 2", f"{EASY} 3"])

    def test_a_computer_leaves_the_name_to_whoever_may_still_come_back(self):
        room, ws = self._after_a_game("Alice", EASY, f"{EASY} 2")
        self._send(room, ws[f"{EASY} 2"], "play_again")
        self._leave(room, ws[f"{EASY} 2"])
        with patch("server.app._go_on_with_rematch", AsyncMock()):
            self._send(room, ws["Alice"], "add_ai", difficulty="easy")
        self.assertEqual(self._names(room), ["Alice", f"{EASY} 3"])

    def test_a_newcomer_cannot_take_the_name_of_a_player_who_sees_the_result(self):
        room, _ws = self._after_a_game("Alice", "Bob")
        for name in ("Bob", "bob", "ALICE"):
            with self.subTest(name=name):
                newcomer, joined = self._join(room, name)
                self.assertIsNone(joined)
                self.assertEqual(self._frames(newcomer, "error")[-1]["code"], "name_taken")

    def test_only_the_player_who_lost_the_connection_takes_that_place(self):
        room, ws = self._after_a_game("Alice", "Bob", "Carol")
        self._send(room, ws["Bob"], "play_again")
        token = self._frames(ws["Bob"], "room_joined")[-1]["seat_token"]
        self._leave(room, ws["Bob"])
        for name in ("Bob", "bob"):
            newcomer, joined = self._join(room, name)
            self.assertIsNone(joined)
            self.assertEqual(self._frames(newcomer, "error")[-1]["code"], "name_taken")
        self.assertEqual(room.missing_for_rematch, ["Carol", "Bob"])

        back = _make_ws()
        self._send_first(back, "join_room", room, "Bob", seat_token=token)
        self.assertEqual(self._names(room), ["Alice", "Bob"])
        self.assertEqual(room.missing_for_rematch, ["Carol"])

    def _send_first(self, ws, action, room, name, **data):
        data = {"action": action, "room_code": room.code, "player_name": name, **data}
        self._run(app_module._dispatch(ws, None, data))


class TestSeatsDecide(_OpenMoveScenario):
    """Two equal names cannot arise any more. If they did, nobody would answer for the other."""

    def _two_of_one_name(self):
        room, ws = self._start("Alice", "Bob", "Carol")
        for players in (room.players, [vars(player) for player in room.game.players]):
            players[2]["name"] = "Alice"
        return room, ws

    def test_only_the_author_is_asked_and_may_answer(self):
        room, ws = self._two_of_one_name()
        self._play(room, ws["Alice"])
        self._send(room, ws["Carol"], "challenge")
        self.assertEqual(self._errors(ws["Carol"]), [])
        self.assertTrue(self._last_state(ws["Alice"])["challenge"]["yours"])
        self.assertFalse(self._last_state(ws["Carol"])["challenge"]["yours"])
        self._send(room, ws["Carol"], "challenge_accept")
        self.assertEqual(self._errors(ws["Carol"]), [app_module._ERR_NOT_CHALLENGED])

    def test_each_sees_the_moves_since_the_own_last_one(self):
        room, ws = self._two_of_one_name()
        self._play(room, ws["Alice"])
        self.assertEqual(self._last_state(ws["Alice"])["recent_moves"], [])
        self.assertEqual(len(self._last_state(ws["Carol"])["recent_moves"]), 1)

    def test_moves_and_messages_tell_the_seat(self):
        room, ws = self._two_of_one_name()
        self._play(room, ws["Alice"])
        self._send(room, ws["Bob"], "pass_turn")
        self._send(room, ws["Carol"], "exchange_tiles", tile_indices=[0])
        self.assertEqual([move["seat"] for move in room.move_history], [0, 1, 2])
        self._send(room, ws["Carol"], "chat", text="Tere")
        self.assertEqual(self._frames(ws["Bob"], "chat")[-1]["seat"], 2)

    def test_the_result_counts_the_tiles_of_each_rack(self):
        game = GameState(num_players=3, wordlist=AnyWord())
        for player, rack in zip(game.players, ("a", "", "f")):
            player.name, player.rack = "Alice", list(rack)
        game.apply_end_game_adjustment()
        self.assertEqual([player.score for player in game.players], [-1, 9, -8])


if __name__ == "__main__":
    unittest.main()
