"""The last move while it can still be taken back: challenge, approval and the end of the game.

The tests send messages as the page does and look at what the players get.
"""

import asyncio
from unittest.mock import MagicMock, patch

import server.app as app_module
from tests.test_server import _RoomScenario

_REAL_COMPUTER_TURN = app_module._execute_ai_turn


class _OpenMoveScenario(_RoomScenario):
    def setUp(self):
        # The computer's turns are counted here and not played
        patcher = patch("server.app._execute_ai_turn", new=MagicMock(return_value=None))
        self.computer = patcher.start()
        self.addCleanup(patcher.stop)
        real = asyncio.ensure_future
        patcher = patch(
            "server.app.asyncio.ensure_future",
            side_effect=lambda task: real(task) if task is not None else None,
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _start(self, *names, **create_payload):
        room, ws = super()._start(*names, **create_payload)
        if room.game is not None:
            for player in room.game.players:
                player.rack = list("aeiostl")
            room.game.tile_bag = list("aeiostlkmnrdu")
        return room, ws

    def _send(self, room, ws, action, **data):
        self._run(app_module._dispatch(ws, room, {"action": action, **data}))

    def _errors(self, ws):
        return [frame["message"] for frame in self._frames(ws, "error")]

    def _results(self, ws):
        return [frame["result"] for frame in self._frames(ws, "challenge_resolved")]

    def _play(self, room, ws, letters="kass", known=True, row=7):
        """The current player lays a word across the middle and submits it."""
        game = room.game
        game.wordlist.words = {letters} if known else set()
        game.current_player.rack = list(letters) + game.current_player.rack[len(letters) :]
        for col in range(len(letters)):
            self._send(room, ws, "place_tile", row=row, col=7 + col, tile_idx=0)
        self._send(room, ws, "commit_turn" if known else "force_commit")


class TestRefusedActionLeavesNoTrace(_OpenMoveScenario):
    def test_the_last_move_can_still_be_challenged(self):
        for action, data in (
            ("place_tile", {"row": 7, "col": 7, "tile_idx": 0}),  # a taken square
            ("exchange_tiles", {"tile_indices": []}),
            ("commit_turn", {}),  # without tiles; the page has the button off
            ("force_commit", {}),
        ):
            with self.subTest(action=action):
                room, ws = self._start("Alice", "Bob", "Carol")
                self._play(room, ws["Alice"])
                rack = room.game.players[0].rack[:]
                self._send(room, ws["Bob"], action, **data)
                self.assertTrue(self._errors(ws["Bob"]))
                self.assertEqual(room.game.players[0].rack, rack)  # no new tiles yet
                self._send(room, ws["Bob"], "challenge")
                self._send(room, ws["Alice"], "challenge_accept")
                self.assertEqual(len(room.game.current_turn_tiles), 4)  # hers to change
                self.assertEqual(room.game.current_player_idx, 0)
                self.assertEqual(room.game.players[0].score, 0)

    def test_nothing_moves_while_a_word_waits_for_approval(self):
        for action, data in (
            ("commit_turn", {}),
            ("force_commit", {}),
            ("pass_turn", {}),
            ("exchange_tiles", {"tile_indices": [0]}),
            ("place_tile", {"row": 0, "col": 0, "tile_idx": 0}),
            ("hint", {}),
        ):
            with self.subTest(action=action):
                room, ws = self._start("Alice", "Bob", "Carol")
                self._play(room, ws["Alice"], known=False)
                self._send(room, ws["Bob"], action, **data)
                self.assertEqual(self._errors(ws["Bob"]), [app_module._ERR_AWAITING_FORCE_ACKS])
                self.assertEqual(self._last_state(ws["Bob"])["approval"]["player_name"], "Alice")
                self._send(room, ws["Carol"], "challenge")
                self._send(room, ws["Alice"], "challenge_accept")
                self.assertEqual(room.game.players[0].score, 0)
                self.assertEqual(room.game.current_player_idx, 0)


class TestApprovalAndChallenge(_OpenMoveScenario):
    def test_a_challenger_who_approves_gives_the_challenge_up(self):
        room, ws = self._start("Alice", "Bob", "Carol")
        self._play(room, ws["Alice"], known=False)
        self._send(room, ws["Bob"], "challenge")
        self._send(room, ws["Bob"], "force_ack")
        self.assertEqual(self._results(ws["Alice"]), ["withdrawn"])
        self._send(room, ws["Carol"], "force_ack")
        self.assertIsNone(self._last_state(ws["Alice"])["approval"])
        self._send(room, ws["Bob"], "pass_turn")
        self._send(room, ws["Alice"], "challenge_accept")  # too late
        self.assertEqual(self._errors(ws["Alice"]), [app_module._ERR_CHALLENGE_OVER])
        self.assertEqual([move["action"] for move in room.move_history], ["word", "pass"])
        self.assertGreater(room.game.players[0].score, 0)

    def test_an_approval_of_another_player_does_not_end_the_challenge(self):
        room, ws = self._start("Alice", "Bob", "Carol")
        self._play(room, ws["Alice"], known=False)
        self._send(room, ws["Bob"], "challenge")
        self._send(room, ws["Carol"], "force_ack")
        self.assertEqual(self._results(ws["Alice"]), [])
        self._send(room, ws["Alice"], "challenge_refuse")
        approval = self._last_state(ws["Bob"])["approval"]
        self.assertEqual((approval["yours"], approval["challenged"]), (True, False))
        self.assertFalse(self._last_state(ws["Carol"])["approval"]["yours"])
        self._send(room, ws["Bob"], "force_ack")
        self.assertIsNone(self._last_state(ws["Bob"])["approval"])

    def test_a_word_of_the_dictionary_needs_no_approval(self):
        room, ws = self._start("Alice", "Bob")
        room.game.wordlist.words = {"as"}
        room.game.players[0].rack = list("aseiotl")
        for col in (7, 8):
            self._send(room, ws["Alice"], "place_tile", row=7, col=col, tile_idx=0)
        self._send(room, ws["Alice"], "force_commit")
        self.assertEqual(room.move_history[-1]["action"], "word")
        self.assertFalse(room.move_history[-1]["forced"])
        self.assertIsNone(self._last_state(ws["Bob"])["approval"])


class TestLastWordOfTheGame(_OpenMoveScenario):
    def _last_word(self, *names, known):
        room, ws = self._start(*names)
        room.game.tile_bag.clear()
        room.game.current_player.rack = ["k", "a"]
        self._play(room, ws["Alice"], "ka", known=known)
        return room, ws

    def test_a_word_of_the_dictionary_ends_the_game_at_once(self):
        room, ws = self._last_word("Alice", "Bob", known=True)
        self.assertTrue(room.game.game_over)
        self.assertEqual(len(self._frames(ws["Bob"], "game_over")), 1)

    def test_the_last_tile_of_the_next_player_ends_nothing_before_it_is_submitted(self):
        room, ws = self._start("Alice", "Bob")
        self._play(room, ws["Alice"], "ka")
        room.game.tile_bag.clear()
        room.game.players[1].rack = ["s"]
        self._send(room, ws["Bob"], "place_tile", row=7, col=9, tile_idx=0)
        self.assertFalse(room.game.game_over)
        self.assertEqual(room.game.players[1].rack, [])

    def test_an_unknown_word_ends_it_only_when_all_have_approved(self):
        room, ws = self._last_word("Alice", "Bob", "Carol", known=False)
        self._send(room, ws["Bob"], "force_ack")
        self.assertFalse(room.game.game_over)
        self.assertEqual(self._frames(ws["Bob"], "game_over"), [])
        self._send(room, ws["Carol"], "force_ack")
        self.assertTrue(room.game.game_over)
        result = self._frames(ws["Bob"], "game_over")
        self.assertEqual(len(result), 1)
        self.assertGreater(result[0]["scores"][0]["tile_bonus"], 0)

    def test_an_unknown_word_can_be_taken_back(self):
        room, ws = self._last_word("Alice", "Bob", known=False)
        self._send(room, ws["Bob"], "challenge")
        self.assertEqual(self._errors(ws["Bob"]), [])
        self._send(room, ws["Alice"], "challenge_accept")
        self.assertFalse(room.game.game_over)
        self.assertEqual([player.score for player in room.game.players], [0, 0])
        self.assertEqual(room.game.current_player_idx, 0)


class TestTheGameWaitsForTheAnswer(_OpenMoveScenario):
    def test_the_computer_waits_and_then_plays(self):
        for answer in ("challenge_refuse", "leave_room"):
            with self.subTest(answer=answer):
                room, ws = self._start("Alice", "AI", "Carol")
                self._play(room, ws["Alice"])
                self._send(room, ws["Carol"], "challenge")
                self.computer.reset_mock()
                self._run(app_module._maybe_run_ai_turn(room))
                self.computer.assert_not_called()
                self._send(room, ws["Alice"], answer)
                self.computer.assert_called_once()

    def test_a_computer_that_already_thinks_does_not_answer_for_the_players(self):
        room, ws = self._start("Alice", "AI", "Carol")
        self._play(room, ws["Alice"])
        room.game.players[1].rack = list("kassiku")

        async def meanwhile(_seconds):
            await app_module._dispatch(ws["Carol"], room, {"action": "challenge"})

        never = patch("server.app._answer_timeout", MagicMock(return_value=None))
        with patch("server.app.asyncio.sleep", meanwhile), never:
            self._run(_REAL_COMPUTER_TURN(room))
        self.assertEqual([move["action"] for move in room.move_history], ["word"])
        self._send(room, ws["Alice"], "challenge_accept")
        self.assertEqual(self._results(ws["Carol"]), ["accepted"])

    def test_nobody_waits_for_the_answer_of_a_player_who_is_away(self):
        room, ws = self._start("Alice", "Bob", "Carol")
        self._play(room, ws["Alice"])
        self._leave(room, ws["Alice"])
        self._send(room, ws["Carol"], "challenge")
        self.assertEqual(self._errors(ws["Carol"]), [app_module._ERR_AUTHOR_AWAY])
        self._send(room, ws["Bob"], "pass_turn")
        self.assertEqual(self._errors(ws["Bob"]), [])

    def test_a_hint_does_not_answer_the_challenge_of_another(self):
        room, ws = self._start("Alice", "Bob", "Carol")
        self._play(room, ws["Alice"])

        async def choose(*_args):
            await app_module._dispatch(ws["Carol"], room, {"action": "challenge"})

        with patch("server.app._choose_move", side_effect=choose):
            self._send(room, ws["Bob"], "hint")
        self.assertIsNotNone(self._last_state(ws["Alice"])["challenge"])

    def test_the_next_player_waits_for_the_challenge_of_another(self):
        room, ws = self._start("Alice", "Bob", "Carol")
        self._play(room, ws["Alice"])
        self.assertFalse(self._last_state(ws["Bob"])["must_wait"])
        self._send(room, ws["Carol"], "challenge")
        self.assertTrue(self._last_state(ws["Bob"])["must_wait"])
        self._send(room, ws["Bob"], "pass_turn")
        self.assertEqual(self._errors(ws["Bob"]), [app_module._ERR_AWAITING_ANSWER])
        self._send(room, ws["Alice"], "challenge_refuse")
        self.assertFalse(self._last_state(ws["Bob"])["must_wait"])
        self._send(room, ws["Bob"], "pass_turn")
        self.assertEqual(room.move_history[-1]["action"], "pass")

    def test_a_challenger_who_plays_on_gives_the_challenge_up(self):
        for action, data in (
            ("place_tile", {"row": 8, "col": 7, "tile_idx": 0}),
            ("pass_turn", {}),
            ("exchange_tiles", {"tile_indices": [0]}),
        ):
            with self.subTest(action=action):
                room, ws = self._start("Alice", "Bob")
                self._play(room, ws["Alice"])
                self._send(room, ws["Bob"], "challenge")
                self.assertFalse(self._last_state(ws["Bob"])["must_wait"])
                self._send(room, ws["Bob"], action, **data)
                self.assertEqual(self._errors(ws["Bob"]), [])
                self.assertEqual(self._results(ws["Alice"]), ["withdrawn"])
                self._send(room, ws["Alice"], "challenge_accept")
                self.assertEqual(self._errors(ws["Alice"]), [app_module._ERR_CHALLENGE_OVER])

    def test_the_page_learns_from_the_state_who_is_asked(self):
        room, ws = self._start("Alice", "Bob", "Carol")
        self._play(room, ws["Alice"])
        self.assertIsNone(self._last_state(ws["Alice"])["challenge"])
        self._send(room, ws["Carol"], "challenge")
        told = {"challenger": "Carol", "challenged": "Alice"}
        self.assertEqual(self._last_state(ws["Alice"])["challenge"], {**told, "yours": True})
        self.assertEqual(self._last_state(ws["Bob"])["challenge"], {**told, "yours": False})


class TestTheWaitHasAnEnd(_OpenMoveScenario):
    def test_the_move_stands_when_its_player_does_not_answer(self):
        room, ws = self._start("Alice", "AI", "Carol")
        self._play(room, ws["Alice"])
        self.computer.reset_mock()
        with patch("server.app._ANSWER_SECONDS", 0):
            self._send(room, ws["Carol"], "challenge")
            self._run(asyncio.sleep(0.01))
        self.assertEqual(self._results(ws["Alice"]), ["lapsed"])
        self.assertIsNone(self._last_state(ws["Alice"])["challenge"])
        self.computer.assert_called_once()

    def test_the_time_to_answer_belongs_to_one_challenge(self):
        room, ws = self._start("Alice", "Bob", "Carol")
        self._play(room, ws["Alice"])
        with patch("server.app._ANSWER_SECONDS", 0.02):
            self._send(room, ws["Carol"], "challenge")
        self._send(room, ws["Alice"], "challenge_refuse")
        self._send(room, ws["Bob"], "challenge")
        self._run(asyncio.sleep(0.04))
        self.assertEqual(self._results(ws["Alice"]), ["refused"])

    def test_nobody_challenges_the_same_word_again(self):
        room, ws = self._start("Alice", "Bob", "Carol")
        self._play(room, ws["Alice"])
        for name in ("Carol", "Bob"):  # each of them once
            self.assertTrue(self._last_state(ws[name])["last_move"]["challengeable"])
            self._send(room, ws[name], "challenge")
            self._send(room, ws["Alice"], "challenge_refuse")
            self.assertFalse(self._last_state(ws[name])["last_move"]["challengeable"])
            self._send(room, ws[name], "challenge")
            self.assertEqual(self._errors(ws[name]), [app_module._ERR_NOT_CHALLENGEABLE])
            self.assertFalse(self._last_state(ws["Bob"])["must_wait"])

    def test_an_unknown_word_can_be_challenged_again_because_it_waits_anyway(self):
        room, ws = self._start("Alice", "Bob")
        self._play(room, ws["Alice"], known=False)
        for _ in range(2):
            self._send(room, ws["Bob"], "challenge")
            self._send(room, ws["Alice"], "challenge_refuse")
        self.assertEqual(self._errors(ws["Bob"]), [])


class TestSomebodyLeaves(_OpenMoveScenario):
    def test_no_approval_is_expected_of_a_player_who_has_left_the_game(self):
        for when in ("before", "after"):
            with self.subTest(when=when):
                room, ws = self._start("Alice", "Bob", "Carol")
                if when == "before":
                    self._send(room, ws["Carol"], "leave_room")
                self._play(room, ws["Alice"], known=False)
                if when == "after":
                    self._send(room, ws["Carol"], "leave_room")
                self.assertTrue(self._last_state(ws["Bob"])["approval"]["yours"])
                self._send(room, ws["Bob"], "force_ack")
                self.assertIsNone(self._last_state(ws["Alice"])["approval"])
                self.assertFalse(self._last_state(ws["Bob"])["must_wait"])

    def test_the_last_one_to_approve_leaves(self):
        room, ws = self._start("Alice", "Bob", "Carol")
        self._play(room, ws["Alice"], known=False)
        self._send(room, ws["Bob"], "force_ack")
        self._send(room, ws["Carol"], "leave_room")
        self.assertIsNone(self._last_state(ws["Alice"])["approval"])

    def test_a_lost_connection_is_waited_for(self):
        room, ws = self._start("Alice", "Bob")
        self._play(room, ws["Alice"], known=False)
        self._leave(room, ws["Bob"])
        self.assertTrue(room.game_waits)

    def test_a_player_who_returns_is_asked_again(self):
        room, ws = self._start("Alice", "Bob", "Carol")
        self._send(room, ws["Carol"], "leave_room")
        ws["Carol"], _ = self._join(room, "Carol")
        self._play(room, ws["Alice"], known=False)
        self.assertTrue(self._last_state(ws["Carol"])["approval"]["yours"])

    def test_no_word_waits_when_nobody_is_left_to_approve_it(self):
        room, ws = self._start("Alice", "Bob")
        self._send(room, ws["Bob"], "leave_room")
        self._play(room, ws["Alice"], known=False)
        self.assertEqual(self._errors(ws["Alice"]), [app_module._ERR_NOBODY_TO_APPROVE])
        self.assertIsNone(room.open_move)

    def test_an_unknown_word_goes_when_its_author_is_away(self):
        room, ws = self._start("Alice", "Bob", "Carol")
        self._play(room, ws["Alice"], known=False)
        self._leave(room, ws["Alice"])
        self._send(room, ws["Bob"], "challenge")
        self.assertEqual(self._results(ws["Carol"]), ["accepted"])
        self.assertEqual(room.game.players[0].score, 0)


class TestTimeDuringAChallenge(_OpenMoveScenario):
    def test_the_time_of_the_turn_stands_still_and_goes_on(self):
        room, ws = self._start("Alice", "Bob", "Carol")
        room.turn_time_limit = 60
        self._play(room, ws["Alice"])
        self.assertEqual(room.turn_time_remaining(), 60)
        room._turn_deadline -= 40  # Bob has thought for 40 seconds
        self._send(room, ws["Carol"], "challenge")
        self.assertIsNone(room.turn_time_remaining())
        self._send(room, ws["Alice"], "challenge_refuse")
        self.assertEqual(room.turn_time_remaining(), 20)
        self._send(room, ws["Bob"], "pass_turn")
        self.assertEqual(room.turn_time_remaining(), 60)

    def test_the_next_player_has_the_whole_time_after_an_approval(self):
        room, ws = self._start("Alice", "Bob")
        room.turn_time_limit = 60
        app_module._arm_turn_timer(room)
        room._turn_deadline -= 40  # Alice has thought for 40 seconds
        self._play(room, ws["Alice"], known=False)
        self._send(room, ws["Bob"], "force_ack")
        self.assertEqual(room.turn_time_remaining(), 60)

    def test_whoever_takes_the_move_back_has_the_whole_time(self):
        room, ws = self._start("Alice", "Bob")
        room.turn_time_limit = 60
        self._play(room, ws["Alice"])
        room._turn_deadline -= 40
        self._send(room, ws["Bob"], "challenge")
        self._send(room, ws["Alice"], "challenge_accept")
        self.assertEqual(room.turn_time_remaining(), 60)

    def test_a_turn_ends_only_once_when_the_time_is_up_meanwhile(self):
        """The time of a challenger who plays on could run out during the messages about that."""
        for action, data in (("pass_turn", {}), ("exchange_tiles", {"tile_indices": [0, 1]})):
            with self.subTest(action=action):
                room, ws = self._start("Alice", "Bob")
                room.turn_time_limit = 60
                self._play(room, ws["Alice"])
                for socket in ws.values():  # a connection that takes its time

                    async def slow(_frame):
                        await asyncio.sleep(0.002)

                    socket.send_json.side_effect = slow
                room._turn_deadline -= 59.8
                self._send(room, ws["Bob"], "challenge")
                racks = [player.rack[:] for player in room.game.players]
                self._send(room, ws["Bob"], action, **data)
                self.assertEqual(len(room.move_history), 2)
                self.assertEqual(room.game.current_player_idx, 0)
                self.assertFalse(room.game.game_over)
                self.assertEqual(room.game.players[0].rack[: len(racks[0])], racks[0])

    def test_the_chess_clock_stands_still(self):
        room, ws = self._start("Alice", "Bob")
        room.game_time_limit = 600
        room.init_game_clock(2)
        self._play(room, ws["Alice"])
        self.assertEqual(room.clock_snapshot()["running_for"], 1)
        self._send(room, ws["Bob"], "challenge")
        self.assertIsNone(room.clock_snapshot()["running_for"])
        self._send(room, ws["Alice"], "challenge_refuse")
        self.assertEqual(room.clock_snapshot()["running_for"], 1)
