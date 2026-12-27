# Known shortcomings

What the game does not do, or does less well than it could. Some of it is a decision, and the reason stands beside it. Read this before you repair one of these points.

## Decisions

- **The computer uses at most one blank tile in a move.** Each blank on the rack makes its search about ten times longer: 0.1 seconds without one, 1 to 2 seconds with one, and 4 to 5 seconds with two. All searches of the server take turns, so everybody would wait for the long one. The computer therefore sometimes misses its best move when it holds both blanks. It searches with both only if it would have to pass otherwise. (2026-12-27)
- **A word that waits for approval waits for a lost connection too.** Most players come back. Whoever leaves with the button is no longer waited for. (2026-12-27)
- **Games live only in memory.** A restart of the server ends them. A game that everybody has left can be continued for six hours. When the server has 500 rooms, or one address has 60, an empty one goes earlier.
- **There are no accounts.** A name must differ from the others in the room, but nobody proves who they are, and a letter of another alphabet can look the same.

## Gaps

- **The last word of the computer cannot be challenged** if it ends the game. The game is over at that moment.
- **Some words have no explanation.** About 35 words that do not inflect, such as *fa*, *re* and *sol*, are allowed, but a tap on them shows nothing.
- **Vormimäng lacks a case for a few words.** For about 2.6% of the words that inflect, the list of forms has no form for one of the cases.
- **The board needs a mouse or a finger.** The keyboard reaches the tiles on the rack, but not the squares.
- **Nobody has tried the game on a real phone or in Safari in a planned way.**
