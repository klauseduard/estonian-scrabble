/**
 * Tile rack rendering, drag-and-drop, and tap-to-select interaction.
 */

import { getLetterPoints } from "./constants.js?v=20261228l";
import { keyGroup } from "./keys.js?v=20261228l";
import { lettersOf, sortOf, stands } from "./pairs.js?v=20261228l";
import { playRackTiles } from "./sound.js?v=20261228l";
import { tileFace } from "./tile.js?v=20261228l";

/** How long a tile slides to its new place on the rack, in milliseconds. */
const SLIDE = 200;

/** @type {HTMLElement|null} */
let rackEl = null;

/** The tiles, for the keyboard. */
let keys = null;

/**
 * A letter, or the place that a tile on the board left empty. The other tiles
 * then stay where the player's finger expects them.
 * @typedef {string|{gapOf: string}} Place
 */

/** @type {Place[]} */
let currentRack = [];

/** @type {number|null} Selected tile index for tap-to-place. */
let selectedTileIdx = null;

/** @type {string|null} The tile that is on its way back from the board, and will be chosen here. */
let returning = null;

/** @type {Set<number>} Tile indices selected for exchange. */
let exchangeSelection = new Set();

/** @type {boolean} */
let exchangeMode = false;

/** @type {((tileIdx: number) => void)|null} */
let onTileSelect = null;

/** @type {((count: number) => void)|null} */
let onExchangeChange = null;

/** @type {number|null} Index of tile being dragged within the rack for reordering. */
let reorderDragIdx = null;

/** @type {boolean} True while a drag is in progress — suppresses click events. */
let isDragging = false;

/** @type {Place[]} Locally ordered rack — survives server state updates. */
let localRackOrder = [];

/**
 * Where the first tile of each sort lies on the rack of Doomino, and how far it
 * is to the next one: the standing pairs on the left, beside them the lying
 * pairs above and the single tiles below.
 */
const PLACES = {
  "|": { row: "1 / span 2", col: 1, step: 1, span: 1 },
  "-": { row: "1", col: 3, step: 2, span: 2 },
  "": { row: "2", col: 3, step: 1, span: 1 },
};

/** @type {boolean} Whether this is the rack of Doomino. */
let hasPairs = false;

/** Lay the rack out for the tiles of Doomino, or in one row. */
export function setRackOfPairs(enabled) {
  hasPairs = enabled;
  rackEl.classList.toggle("rack--pairs", enabled);
}

/**
 * Initialize the rack inside the given container.
 * @param {HTMLElement} container
 * @param {object} callbacks
 * @param {(tileIdx: number) => void} callbacks.onTileSelect
 * @param {(count: number) => void} callbacks.onExchangeChange - how many tiles are chosen
 */
export function initRack(container, callbacks) {
  onTileSelect = callbacks.onTileSelect;
  onExchangeChange = callbacks.onExchangeChange;

  rackEl = document.createElement("div");
  rackEl.className = "rack";
  rackEl.setAttribute("role", "listbox");
  rackEl.setAttribute("aria-orientation", "horizontal");
  rackEl.setAttribute("aria-label", "Sinu täheriiul");
  /* The pairs of Doomino lie in two rows, and not in the order of the page */
  keys = keyGroup(rackEl, () => [...rackEl.querySelectorAll(".rack-tile")]
    .sort((a, b) => a.offsetTop - b.offsetTop || a.offsetLeft - b.offsetLeft), { carry: _carryTile });
  container.appendChild(rackEl);
}

/** Go to the tile where the player was last with the keyboard. */
export function focusRack() {
  keys.focus();
}

/**
 * Reconcile server rack with local order.
 *
 * The tiles that are still there keep the player's own order. A tile that went
 * to the board leaves a gap, and returns to it. New tiles fill the other gaps,
 * and then come at the end.
 *
 * @param {string[]} serverRack
 * @param {number} gaps - how many places may stay empty
 * @returns {Place[]} merged rack in local order
 */
function _reconcileRackOrder(serverRack, gaps) {
  const left = [...serverRack];
  const take = (letter) => {
    const at = left.indexOf(letter);
    if (at >= 0) left.splice(at, 1);
    return at >= 0;
  };
  const places = localRackOrder.map((place) =>
    (typeof place !== "string" || take(place) ? place : { gapOf: place }));

  const fill = (fits) => places.forEach((place, i) => {
    if (typeof place === "string") return;
    const letter = left.find((tile) => fits(place.gapOf, tile));
    if (letter === undefined) return;
    take(letter);
    places[i] = letter;
  });
  fill((gapOf, tile) => gapOf === tile);
  if (gaps === 0) fill((gapOf, tile) => sortOf(gapOf) === sortOf(tile));
  places.push(...left);

  let spare = gaps;
  const merged = places.filter((place) => typeof place === "string" || spare-- > 0);
  /* After a reload nobody knows which places the tiles on the board left */
  while (merged.length < serverRack.length + gaps) merged.push({ gapOf: "" });
  return merged;
}

/**
 * Update the rack from the server's state.
 * @param {string[]} rack - array of letters (or "_" for blank)
 * @param {number} gaps - how many tiles of this turn lie on the board
 * @param {boolean} played - whether the tiles that left the gaps are played for good
 * @returns {number[]} the places of the tiles that are new, so they come from the bag
 */
export function updateRack(rack, gaps, played) {
  const known = localRackOrder.map((place) => (typeof place === "string" || played ? place : place.gapOf));
  const before = localRackOrder;
  const chosen = before[selectedTileIdx];
  localRackOrder = _reconcileRackOrder(rack, gaps);
  /* A hint can lay the chosen tile; the next tap must not lay another one instead */
  if (localRackOrder[selectedTileIdx] !== chosen) selectedTileIdx = null;
  const back = localRackOrder.findIndex((place, i) => place === returning && typeof before[i] !== "string");
  if (back >= 0) selectedTileIdx = back;
  returning = null;
  _drawRack();
  return [...localRackOrder.keys()].filter((i) => {
    const place = localRackOrder[i];
    if (typeof place !== "string") return false;
    const at = known.indexOf(place);
    if (at >= 0) known.splice(at, 1);
    return at < 0;
  });
}

/**
 * Put the tiles that were drawn from the bag on the rack one after another.
 * @param {number[]} places - as updateRack returned them
 * @param {number} delay - until the first one, in milliseconds
 * @returns {number} when the last one lies there
 */
export function dropRackTiles(places, delay) {
  const times = places.map((_, i) => delay + i * 95);
  playRackTiles(times.map((time) => time + 90));
  if (!_wantsNoMotion()) {
    places.forEach((place, i) => rackEl.children[place].animate(
      [{ transform: "translateY(-45%)", opacity: 0 }, { transform: "none", opacity: 1 }],
      { duration: 110, delay: times[i], fill: "backwards", easing: "ease-in" }
    ));
  }
  return times.at(-1) + 90;
}

function _drawRack() {
  if (rackEl) keys.redraw(_drawPlaces);
}

function _drawPlaces() {
  currentRack = localRackOrder;

  /* Clear existing children safely */
  while (rackEl.firstChild) {
    rackEl.removeChild(rackEl.firstChild);
  }

  const laidOut = { "|": 0, "-": 0, "": 0 };
  const add = (el, sort) => {
    if (sort) el.classList.add(sort === "|" ? "rack-pair--stands" : "rack-pair--lies");
    if (hasPairs) {
      const { row, col, step, span } = PLACES[sort];
      el.style.gridRow = row;
      el.style.gridColumn = `${col + laidOut[sort]++ * step} / span ${span}`;
    }
    rackEl.appendChild(el);
  };

  currentRack.forEach((letter, idx) => {
    if (typeof letter !== "string") {
      const gap = document.createElement("div");
      gap.className = "rack-gap";
      if (hasPairs && letter.gapOf === "") {
        /* After a reload nobody knows its sort. It takes no place, but the places keep their numbers */
        gap.classList.add("hidden");
        rackEl.appendChild(gap);
      } else {
        add(gap, sortOf(letter.gapOf));
      }
      return;
    }
    const sort = sortOf(letter);
    const tile = document.createElement("div");
    tile.className = "tile rack-tile";
    tile.dataset.idx = String(idx);
    tile.setAttribute("role", "option");
    tile.setAttribute("draggable", "true");

    if (letter === "_") {
      tile.classList.add("tile--blank");
    }

    _showChoice(tile, idx);

    const points = [...lettersOf(letter)].map(getLetterPoints);
    if (sort) {
      tile.classList.add("tile--pair", "rack-pair");
      tile.append(...[...lettersOf(letter)].map((part, i) => {
        const half = document.createElement("span");
        half.className = "tile__half";
        half.append(...tileFace(part, points[i]));
        return half;
      }));
    } else {
      tile.append(...tileFace(letter === "_" ? " " : letter, points[0]));
    }

    tile.addEventListener("click", () => {
      if (isDragging) return;  /* Suppress click after drag */
      _handleTileClick(idx);
    });

    /* Drag-and-drop: reorder within rack or place on board */
    tile.addEventListener("dragstart", (e) => {
      if (exchangeMode) {
        e.preventDefault();
        return;
      }
      isDragging = true;
      reorderDragIdx = idx;
      selectedTileIdx = idx;
      e.dataTransfer.setData("text/plain", `${idx}/${sort ? _halfAt(tile, e, stands(letter)) : 0}`);
      e.dataTransfer.effectAllowed = "move";
      tile.classList.add("rack-tile--dragging");
      _refreshSelection();
    });

    tile.addEventListener("dragend", () => {
      tile.classList.remove("rack-tile--dragging");
      reorderDragIdx = null;
      /* Delay clearing isDragging so the click event is still suppressed */
      setTimeout(() => { isDragging = false; }, 0);
    });

    tile.addEventListener("dragover", (e) => {
      if (reorderDragIdx === null || !_canSwap(reorderDragIdx, idx)) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      tile.classList.add("rack-tile--drop-target");
    });

    tile.addEventListener("dragleave", () => {
      tile.classList.remove("rack-tile--drop-target");
    });

    tile.addEventListener("drop", (e) => {
      e.preventDefault();
      e.stopPropagation();
      tile.classList.remove("rack-tile--drop-target");
      if (reorderDragIdx === null || !_canSwap(reorderDragIdx, idx)) return;
      _reorderTile(reorderDragIdx, idx);
      reorderDragIdx = null;
    });

    /* Touch reorder: long-press to drag within rack */
    let touchTimer = null;
    let touchReordering = false;

    tile.addEventListener("touchstart", (e) => {
      if (exchangeMode) return;
      touchTimer = setTimeout(() => {
        touchReordering = true;
        reorderDragIdx = idx;
        tile.classList.add("rack-tile--dragging");
      }, 400);
    }, { passive: true });

    tile.addEventListener("touchmove", (e) => {
      if (touchTimer) {
        clearTimeout(touchTimer);
        touchTimer = null;
      }
      if (!touchReordering) return;
      e.preventDefault();
      const touch = e.touches[0];
      const targetTile = _rackTileAt(touch);
      /* Highlight drop target */
      rackEl.querySelectorAll(".rack-tile--drop-target").forEach(
        (el) => el.classList.remove("rack-tile--drop-target")
      );
      if (targetTile && _canSwap(idx, Number(targetTile.dataset.idx))) {
        targetTile.classList.add("rack-tile--drop-target");
      }
    });

    tile.addEventListener("touchend", (e) => {
      if (touchTimer) {
        clearTimeout(touchTimer);
        touchTimer = null;
      }
      if (!touchReordering) return;
      touchReordering = false;
      tile.classList.remove("rack-tile--dragging");
      const touch = e.changedTouches[0];
      const targetTile = _rackTileAt(touch);
      if (targetTile) {
        const targetIdx = parseInt(targetTile.dataset.idx, 10);
        if (_canSwap(idx, targetIdx)) {
          _reorderTile(idx, targetIdx);
        }
      }
      rackEl.querySelectorAll(".rack-tile--drop-target").forEach(
        (el) => el.classList.remove("rack-tile--drop-target")
      );
      reorderDragIdx = null;
    });

    tile.setAttribute("aria-label", _nameOf(letter, points));
    add(tile, sort);
  });
}

function _nameOf(tile, points) {
  if (tile === "_") return "Tühi klots, 0 punkti";
  const [first, second] = lettersOf(tile).toUpperCase();
  const worth = (n) => `${n} ${n === 1 ? "punkt" : "punkti"}`;
  if (second) return `${stands(tile) ? "Püstine" : "Rõhtne"} klots: ${first} ${worth(points[0])}, ${second} ${worth(points[1])}`;
  return `Täht ${first}, ${worth(points[0])}`;
}

/** Which letter of a pair is under the pointer: that one comes to the square where it is dropped. */
function _halfAt(tile, { clientX, clientY }, isUpright) {
  const { left, top, width, height } = tile.getBoundingClientRect();
  return Number(isUpright ? clientY > top + height / 2 : clientX > left + width / 2);
}

/** Whether a tile can be put in the place of another one: only within its sort. */
function _canSwap(from, to) {
  return from !== to && _sortAt(from) === _sortAt(to);
}

/** The tile of the rack under a finger; the foreign letters beside the board look alike. */
function _rackTileAt({ clientX, clientY }) {
  const tile = document.elementFromPoint(clientX, clientY)?.closest(".rack-tile");
  return rackEl.contains(tile) ? tile : null;
}

/**
 * Move a tile from one rack position to another (insert before target).
 * @param {number} fromIdx
 * @param {number} toIdx
 */
function _reorderTile(fromIdx, toIdx) {
  const order = [...localRackOrder.keys()];
  order.splice(toIdx, 0, ...order.splice(fromIdx, 1));
  _rearrange(order);
  playRackTiles([SLIDE]);
}

/** The keyboard takes a tile to the place of its neighbour, as dragging it there does. */
function _carryTile(tile, neighbour) {
  const [from, to] = [tile, neighbour].map((el) => Number(el.dataset.idx));
  if (exchangeMode || !_canSwap(from, to)) return false;
  _reorderTile(from, to);
  return true;
}

/**
 * Put the places of the rack in a new order, and let every tile slide there.
 * @param {number[]} order - for each new place, the old place of its tile
 */
function _rearrange(order) {
  const before = [...rackEl.children].map((el) => el.getBoundingClientRect());
  localRackOrder = order.map((old) => localRackOrder[old]);
  selectedTileIdx = null;
  _drawRack();
  if (_wantsNoMotion()) return;
  [...rackEl.children].forEach((el, i) => {
    const way = before[order[i]].left - el.getBoundingClientRect().left;
    if (Math.abs(way) < 1) return;
    el.animate([{ transform: `translateX(${way}px)` }, { transform: "none" }], { duration: SLIDE, easing: "ease" });
  });
}

function _wantsNoMotion() {
  return matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/**
 * Get the currently selected tile index.
 * @returns {number|null}
 */
export function getSelectedTileIdx() {
  return selectedTileIdx;
}

/** The player takes this tile back from the board: it is the chosen one when it lies on the rack again. */
export function chooseReturning(tile) {
  returning = tile;
}

/** Clear tile selection. */
export function clearSelection() {
  selectedTileIdx = null;
  _refreshSelection();
}

/**
 * Toggle exchange mode on/off.
 * @param {boolean} enabled
 */
export function setExchangeMode(enabled) {
  exchangeMode = enabled;
  exchangeSelection.clear();
  selectedTileIdx = null;
  if (rackEl) {
    rackEl.classList.toggle("rack--exchange-mode", enabled);
    rackEl.setAttribute("aria-multiselectable", String(enabled));
  }
  _drawRack();
}

/** @returns {number[]} The tiles chosen for an exchange, as places in this rack. */
export function getExchangeSelection() {
  return [...exchangeSelection];
}

/**
 * Put the tiles in a new random order. The order exists only in this client,
 * so it can change during the opponent's turn as well.
 */
export function shuffleRack() {
  /* The single tiles; a pair stays where the player's finger expects it */
  const singles = [...localRackOrder.keys()].filter((i) => _sortAt(i) === "");
  if (exchangeMode || new Set(singles.map((i) => localRackOrder[i])).size < 2) return;
  const order = [...localRackOrder.keys()];
  do {
    for (let i = singles.length - 1; i > 0; i--) {
      const [a, b] = [singles[i], singles[Math.floor(Math.random() * (i + 1))]];
      [order[a], order[b]] = [order[b], order[a]];
    }
  } while (order.every((old, i) => localRackOrder[old] === localRackOrder[i]));  /* a tap must have a visible effect */
  _rearrange(order);
  playRackTiles(singles.map((_, i) => 40 + i * 45));
}

/** The sort of the tile at this place, or of the one that left the gap there. */
function _sortAt(idx) {
  const place = localRackOrder[idx];
  return sortOf(typeof place === "string" ? place : place.gapOf);
}

/** Reset local rack ordering (call when starting a new game). */
export function resetRackOrder() {
  localRackOrder = [];
}

/**
 * Translate a local (visual) rack index to the server rack index.
 *
 * After local reordering, the visual position of a tile differs from its
 * position in the server's rack array.  This finds the matching tile in
 * the server rack so the correct index is sent to the server.
 *
 * @param {number} localIdx - index in the locally ordered rack
 * @param {string[]} serverRack - the rack as received from the server
 * @returns {number} index into serverRack, or localIdx as fallback
 */
export function localToServerIdx(localIdx, serverRack) {
  if (!serverRack || localIdx < 0 || localIdx >= currentRack.length) {
    return localIdx;
  }
  const letter = currentRack[localIdx];

  /* Count how many times this letter appears before localIdx in the local rack
     so we can pick the correct duplicate in the server rack. */
  let occurrence = 0;
  for (let i = 0; i < localIdx; i++) {
    if (currentRack[i] === letter) occurrence++;
  }

  /* Find the nth occurrence in the server rack */
  let count = 0;
  for (let i = 0; i < serverRack.length; i++) {
    if (serverRack[i] === letter) {
      if (count === occurrence) return i;
      count++;
    }
  }

  /* Fallback — should not happen if racks are in sync */
  return localIdx;
}

/** @returns {boolean} */
export function isExchangeMode() {
  return exchangeMode;
}

/**
 * Handle a tile click -- either select for placement or toggle exchange selection.
 * @param {number} idx
 */
function _handleTileClick(idx) {
  if (exchangeMode) {
    if (exchangeSelection.has(idx)) {
      exchangeSelection.delete(idx);
    } else {
      exchangeSelection.add(idx);
    }
    _refreshSelection();
    if (onExchangeChange) onExchangeChange(exchangeSelection.size);
    return;
  }

  if (selectedTileIdx === idx) {
    selectedTileIdx = null;
  } else {
    selectedTileIdx = idx;
  }
  _refreshSelection();

  if (onTileSelect && selectedTileIdx !== null) {
    onTileSelect(selectedTileIdx);
  }
}

/** Refresh the visual selection state without rebuilding DOM. */
function _refreshSelection() {
  if (!rackEl) return;
  rackEl.querySelectorAll(".rack-tile").forEach((tile) => _showChoice(tile, parseInt(tile.dataset.idx, 10)));
}

/** Show on a tile whether it is chosen, for the board or for an exchange. */
function _showChoice(tile, idx) {
  const isChosen = exchangeMode ? exchangeSelection.has(idx) : selectedTileIdx === idx;
  tile.classList.toggle("rack-tile--selected", isChosen && !exchangeMode);
  tile.classList.toggle("rack-tile--exchange-selected", isChosen && exchangeMode);
  tile.setAttribute("aria-selected", String(isChosen));
}
