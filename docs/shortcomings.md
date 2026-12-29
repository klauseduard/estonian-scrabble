# Known shortcomings

What the game does not do, or does less well than it could. Some of it is a decision, and the reason stands beside it. Read this before you repair one of these points.

## Decisions

- **The computer uses at most one blank tile in a move.** Each blank on the rack makes its search about ten times longer: 0.1 seconds without one, 1 to 2 seconds with one, and 4 to 5 seconds with two. All searches of the server take turns, so everybody would wait for the long one. The computer therefore sometimes misses its best move when it holds both blanks. It searches with both only if it would have to pass otherwise. (2026-12-27)
- **A word that waits for approval waits for a lost connection too.** Most players come back. Whoever leaves with the button is no longer waited for. (2026-12-27)
- **A crash ends the games.** The server writes them to a file only when it stops as planned, and the next start deletes the file. So the names of the players are on the disk for a few seconds, and not for the whole game. A challenge that is open at that moment is dropped, and the word stays. (2026-12-27)
- **Empty games do not stay for good.** A game that everybody has left can be continued for six hours. When the server has 500 rooms, or one address has 60, an empty one goes earlier.
- **Nobody copies the files of the server.** If its disk is lost, the best results and the list of unknown words are lost too. Neither is worth a backup, and the code and the word lists are safe elsewhere. (2026-12-29)
- **The tables of the best results prove nothing.** One person can play both sides in two windows, use a program beside the game, or write the name of somebody else. The rules keep out only what the server can see: computers, and players who asked for a hint. Whoever runs the server can delete a result on the page `/admin`. (2026-12-29)
- **There are no accounts.** A name must differ from the others in the room, but nobody proves who they are, and a letter of another alphabet can look the same.

## Gaps

- **The last word of the computer cannot be challenged** if it ends the game. The game is over at that moment.
- **Some words have no explanation.** About 35 words that do not inflect, such as *fa*, *re* and *sol*, are allowed, but a tap on them shows nothing.
- **Vormimäng lacks a case for a few words.** For about 2.6% of the words that inflect, the list of forms has no form for one of the cases.
- **Nobody has tried the game on a real phone or in Safari in a planned way.**
