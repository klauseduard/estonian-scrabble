---
paths:
  - "server/**"
  - "game/state.py"
---

# Rules for the server

All players share one thread. While code runs without a real wait, nobody else gets an answer.

- An `await` lets others run only if something in it really waits. A send to a closed connection returns at once.
- A loop needs an end that does not depend on an error somewhere below it.
- Put a long calculation into a thread, as `_choose_move` does.
- Other messages and timers run at each `await`. Change the state completely first, and send messages after that.

A handler for an action of the player works in this order:

1. `_game_on_turn` decides whether this player may act now.
2. Check the data of the message, because the page can send anything.
3. Check the rules of the game. Until here nothing may change, so that a refused action leaves no trace.
4. `_settle_last_move`, the action, `room.record_move`, without an `await` between them.
5. Send the messages, and call `_go_on` when the turn is over.

Tell players apart by their seats, never by their names. Send with `send` from `server/room.py`, which survives a closed connection but also hides it.

What a player reads is in Estonian. A mock for a connection must fail in the same way as the real class; `TestReceiveLoop` shows how.
