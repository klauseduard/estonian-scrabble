/**
 * Typing a word straight onto the board: what a key does, as a function of the
 * table. Nothing here needs the page, so tests/page/ tries it without a browser.
 */

/** @typedef {{row: number, col: number}} Square */

/**
 * @typedef {object} Table
 * @property {(string|null)[][]} board
 * @property {Square[]} own - the squares of the tiles of this turn
 * @property {string[]} rack - the single tiles; "_" is a blank
 * @property {string[]} supply - the letters beside the board that may be taken now
 */

/**
 * @typedef {object} Step
 * @property {Square} [lay] - put a tile on this square
 * @property {string} [tile] - which one: a letter, or "_" that stands for it
 * @property {boolean} [ofSupply] - the tile comes from beside the board
 * @property {Square} [takeBack] - take the tile from this square
 * @property {Square} [next] - where the player goes on
 * @property {"tile"|"square"} [missing] - what there is not
 */

/**
 * @param {string} key - a small letter, or "Backspace"
 * @param {Table} table
 * @param {Square} here - where the player is
 * @param {boolean} down - whether the word goes from top to bottom
 * @returns {Step}
 */
export function stepFor(key, table, here, down) {
  const { board, own, rack, supply } = table;
  const beside = ({ row, col }, steps) => (down ? { row: row + steps, col } : { row, col: col + steps });
  const letterAt = ({ row, col }) => board[row]?.[col];  /* undefined outside the board */
  const isInside = (square) => letterAt(square) !== undefined;
  const isOwn = ({ row, col }) => own.some((tile) => tile.row === row && tile.col === col);
  const inside = (square, otherwise) => (isInside(square) ? square : otherwise);

  if (key === "Backspace") {
    let last = isOwn(here) ? here : beside(here, -1);
    while (letterAt(last) && !isOwn(last)) last = beside(last, -1);
    return isInside(last) && isOwn(last) ? { takeBack: last, next: last } : { next: inside(beside(here, -1), here) };
  }

  /* Some type the whole word, and some leave out what lies there already */
  if (letterAt(here) === key) return { next: inside(beside(here, 1), here) };
  let free = here;
  while (letterAt(free)) free = beside(free, 1);
  const ofSupply = supply.includes(key) && !rack.includes(key);
  const tile = ofSupply || rack.includes(key) ? key : "_";
  if (!isInside(free)) return { missing: "square" };
  if (tile === "_" && !rack.includes("_")) return { missing: "tile" };
  return { lay: free, tile, ...(ofSupply && { ofSupply }), next: inside(beside(free, 1), free) };
}
