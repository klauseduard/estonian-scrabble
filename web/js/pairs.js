/**
 * The tiles of Doomino, as the server writes them (game/domino.py): "a" or "_"
 * for a single tile, "-st" for a pair that lies and "|st" for one that stands.
 */

/** @returns {""|"-"|"|"} "" for a single tile */
export function sortOf(tile) {
  return tile.length > 1 ? tile[0] : "";
}

/** The one letter or the two letters of a tile. */
export function lettersOf(tile) {
  return tile.length > 1 ? tile.slice(1) : tile;
}

export function stands(tile) {
  return sortOf(tile) === "|";
}

/** The squares of a pair on the board, from its first letter on. */
export function squaresOf({ text, row, col, down }) {
  return [...text].map((_, i) => (down ? { row: row + i, col } : { row, col: col + i }));
}
