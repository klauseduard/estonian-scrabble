/**
 * What stands on a letter tile. css/tile.css paints it, for every place in the game.
 */

/**
 * @param {string} letter
 * @param {number} [points] - a tile without them shows only its letter
 * @returns {HTMLElement[]}
 */
export function tileFace(letter, points) {
  const parts = [["tile__letter", letter.toUpperCase()]];
  if (points !== undefined) parts.push(["tile__points", String(points)]);
  return parts.map(([className, textContent]) => Object.assign(document.createElement("span"), { className, textContent }));
}
