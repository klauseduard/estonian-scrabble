/**
 * The order of the tiles on the rack. The player puts them in an own order, which
 * only this page knows, while the server sends the letters in the order of its own.
 * Nothing here needs the page, so tests/page/ tries it without a browser.
 */

import { sortOf } from "./pairs.js?v=20261229n";

/**
 * A letter, or the place that a tile on the board left empty. The other tiles
 * then stay where the player's finger expects them.
 * @typedef {string|{gapOf: string}} Place
 */

/**
 * The tiles that are still there keep the player's own order. A tile that went
 * to the board leaves a gap, and returns to it. New tiles fill the other gaps,
 * and then come at the end.
 *
 * @param {Place[]} order - as the player sees the rack now
 * @param {string[]} rack - the letters that the server says are there
 * @param {number} gaps - how many places may stay empty
 * @param {Set<number>} leaving - the places of the tiles that the player has laid or
 *   given away: of two equal letters, the other one is still there
 * @returns {Place[]}
 */
export function mergeRack(order, rack, gaps, leaving) {
  const left = [...rack];
  const take = (letter) => {
    const at = left.indexOf(letter);
    if (at >= 0) left.splice(at, 1);
    return at >= 0;
  };
  const isTile = (place) => typeof place === "string";
  const stays = order.map((place, i) => isTile(place) && !leaving.has(i) && take(place));
  const places = order.map((place, i) => (!isTile(place) || stays[i] || take(place) ? place : { gapOf: place }));

  const fill = (fits) => places.forEach((place, i) => {
    if (isTile(place)) return;
    const letter = left.find((tile) => fits(place.gapOf, tile));
    if (letter === undefined) return;
    take(letter);
    places[i] = letter;
  });
  fill((gapOf, tile) => gapOf === tile);
  if (gaps === 0) fill((gapOf, tile) => sortOf(gapOf) === sortOf(tile));
  places.push(...left);

  let spare = gaps;
  const merged = places.filter((place) => isTile(place) || spare-- > 0);
  /* After a reload nobody knows which places the tiles on the board left */
  while (merged.length < rack.length + gaps) merged.push({ gapOf: "" });
  return merged;
}
