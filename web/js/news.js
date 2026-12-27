/**
 * What is new in a state of the game. The server sends the whole state after
 * each event, and the page compares it with the one before, to lay new tiles
 * one by one, to play sounds and to tell this player about the turn. Nothing
 * here needs the page, so tests/page/ tries it without a browser.
 */

/**
 * @typedef {object} News
 * @property {boolean} turnStarts - the turn has just come to this player
 * @property {boolean} exchanged - somebody exchanged tiles
 * @property {boolean} played - this player has played a word
 * @property {{index: number, tiles: object[]}[]} lay - words of the others for the
 *   page to lay on the board, with their place in the history
 * @property {boolean} stopLaying - tiles that are still on their way have to lie down at once
 * @property {object[]} added - tiles that this player has laid in this turn
 * @property {object[]} takenBack - tiles of this player that left the board
 */

/**
 * @param {object|null} before - the state that the page shows, or null when it shows none yet
 * @param {object} now
 * @param {number} me - the seat of this player
 * @returns {News} nothing at all for the first state: what it holds is not new
 */
export function newsOf(before, now, me) {
  const last = before ?? now;
  const fresh = now.move_history.slice(last.move_history.length);
  const isMine = (move) => move.seat === me;

  /* What the player does must not wait, and a move that was taken back is gone */
  const stopLaying = now.game_over || now.current_turn_tiles.length > 0 ||
    fresh.some((move) => isMine(move) || move.action === "challenge_accepted");
  const words = fresh.filter((move) => move.action === "word");

  return {
    turnStarts: last.current_player_index !== now.current_player_index &&
      now.current_player_index === me && !now.game_over,
    exchanged: fresh.some((move) => move.action === "exchange"),
    played: words.some(isMine),
    lay: stopLaying ? [] : words.map((move) => ({ index: now.move_history.indexOf(move), tiles: move.tiles })),
    stopLaying,
    added: _without(now.current_turn_tiles, last.current_turn_tiles),
    /* After a move the tiles stay on the board and only change their owner */
    takenBack: _without(last.current_turn_tiles, now.current_turn_tiles)
      .filter(({ row, col }) => !now.board[row][col]),
  };
}

/** The tiles on squares where *others* has none. */
function _without(tiles, others) {
  return tiles.filter((tile) => !others.some((other) => other.row === tile.row && other.col === tile.col));
}
