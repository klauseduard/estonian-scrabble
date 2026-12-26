/**
 * Tile rack rendering, drag-and-drop, and tap-to-select interaction.
 */

import { getLetterPoints } from "./constants.js?v=20261226j";

/** @type {HTMLElement|null} */
let rackEl = null;

/**
 * A letter, or the place that a tile on the board left empty. The other tiles
 * then stay where the player's finger expects them.
 * @typedef {string|{gapOf: string}} Place
 */

/** @type {Place[]} */
let currentRack = [];

/** @type {number|null} Selected tile index for tap-to-place. */
let selectedTileIdx = null;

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
  rackEl.setAttribute("role", "list");
  rackEl.setAttribute("aria-label", "Sinu täheriiul");
  container.appendChild(rackEl);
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

  const fill = (wanted) => places.forEach((place, i) => {
    if (typeof place === "string" || left.length === 0) return;
    if (wanted && !left.includes(place.gapOf)) return;
    const letter = wanted ? place.gapOf : left[0];
    take(letter);
    places[i] = letter;
  });
  fill(true);
  if (gaps === 0) fill(false);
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
 */
export function updateRack(rack, gaps = 0) {
  localRackOrder = _reconcileRackOrder(rack, gaps);
  _drawRack();
}

function _drawRack() {
  if (!rackEl) return;
  currentRack = localRackOrder;

  /* Clear existing children safely */
  while (rackEl.firstChild) {
    rackEl.removeChild(rackEl.firstChild);
  }

  currentRack.forEach((letter, idx) => {
    if (typeof letter !== "string") {
      const gap = document.createElement("div");
      gap.className = "rack-gap";
      rackEl.appendChild(gap);
      return;
    }
    const tile = document.createElement("div");
    tile.className = "rack-tile";
    tile.dataset.idx = String(idx);
    tile.setAttribute("role", "listitem");
    tile.setAttribute("draggable", "true");
    tile.setAttribute("tabindex", "0");

    if (letter === "_") {
      tile.classList.add("rack-tile--blank");
    }

    if (exchangeMode && exchangeSelection.has(idx)) {
      tile.classList.add("rack-tile--exchange-selected");
    } else if (!exchangeMode && selectedTileIdx === idx) {
      tile.classList.add("rack-tile--selected");
    }

    const letterSpan = document.createElement("span");
    letterSpan.className = "rack-tile__letter";
    letterSpan.textContent = letter === "_" ? " " : letter.toUpperCase();
    tile.appendChild(letterSpan);

    const points = getLetterPoints(letter);
    const pointsSpan = document.createElement("span");
    pointsSpan.className = "rack-tile__points";
    pointsSpan.textContent = String(points);
    tile.appendChild(pointsSpan);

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
      e.dataTransfer.setData("text/plain", String(idx));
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
      if (reorderDragIdx === null || reorderDragIdx === idx) return;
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
      if (reorderDragIdx === null || reorderDragIdx === idx) return;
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
      const target = document.elementFromPoint(touch.clientX, touch.clientY);
      const targetTile = target?.closest?.(".rack-tile");
      /* Highlight drop target */
      rackEl.querySelectorAll(".rack-tile--drop-target").forEach(
        (el) => el.classList.remove("rack-tile--drop-target")
      );
      if (targetTile && targetTile.dataset.idx !== String(idx)) {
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
      const target = document.elementFromPoint(touch.clientX, touch.clientY);
      const targetTile = target?.closest?.(".rack-tile");
      if (targetTile) {
        const targetIdx = parseInt(targetTile.dataset.idx, 10);
        if (targetIdx !== idx) {
          _reorderTile(idx, targetIdx);
        }
      }
      rackEl.querySelectorAll(".rack-tile--drop-target").forEach(
        (el) => el.classList.remove("rack-tile--drop-target")
      );
      reorderDragIdx = null;
    });

    tile.setAttribute(
      "aria-label",
      letter === "_"
        ? "Tühi klots, 0 punkti"
        : `Täht ${letter.toUpperCase()}, ${points} ${points === 1 ? "punkt" : "punkti"}`
    );

    rackEl.appendChild(tile);
  });
}

/**
 * Move a tile from one rack position to another (insert before target).
 * @param {number} fromIdx
 * @param {number} toIdx
 */
function _reorderTile(fromIdx, toIdx) {
  /* FLIP animation: record positions before DOM rebuild */
  const oldPositions = [];
  if (rackEl) {
    [...rackEl.children].forEach((el, i) => {
      oldPositions[i] = el.getBoundingClientRect();
    });
  }

  const tile = localRackOrder.splice(fromIdx, 1)[0];
  localRackOrder.splice(toIdx, 0, tile);
  selectedTileIdx = null;
  _drawRack();

  /* FLIP animation: compute deltas and animate */
  if (rackEl && oldPositions.length > 0) {
    const newTiles = [...rackEl.children];
    /* Build mapping: new visual index -> old visual index */
    const mapping = [];
    for (let i = 0; i < newTiles.length; i++) {
      if (i === toIdx) {
        mapping[i] = fromIdx;
      } else if (fromIdx < toIdx && i >= fromIdx && i < toIdx) {
        mapping[i] = i + 1;
      } else if (fromIdx > toIdx && i > toIdx && i <= fromIdx) {
        mapping[i] = i - 1;
      } else {
        mapping[i] = i;
      }
    }

    newTiles.forEach((el, newI) => {
      const oldI = mapping[newI];
      if (oldI !== undefined && oldI < oldPositions.length && oldI !== newI) {
        const newRect = el.getBoundingClientRect();
        const dx = oldPositions[oldI].left - newRect.left;
        if (Math.abs(dx) > 1) {
          el.style.transform = `translateX(${dx}px)`;
          el.style.transition = "none";
          requestAnimationFrame(() => {
            el.style.transition = "transform 0.2s ease";
            el.style.transform = "";
            el.addEventListener("transitionend", () => {
              el.style.transition = "";
            }, { once: true });
          });
        }
      }
    });
  }
}

/**
 * Get the currently selected tile index.
 * @returns {number|null}
 */
export function getSelectedTileIdx() {
  return selectedTileIdx;
}

/** Get the letter at the selected tile index. */
export function getSelectedTileLetter() {
  if (selectedTileIdx === null || selectedTileIdx >= currentRack.length) return null;
  return currentRack[selectedTileIdx];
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
  if (exchangeMode || new Set(localRackOrder).size < 2) return;
  const before = localRackOrder.join();
  do {
    for (let i = localRackOrder.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [localRackOrder[i], localRackOrder[j]] = [localRackOrder[j], localRackOrder[i]];
    }
  } while (localRackOrder.join() === before);  /* a tap must have a visible effect */
  selectedTileIdx = null;
  _drawRack();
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
  rackEl.querySelectorAll(".rack-tile").forEach((tile) => {
    const idx = parseInt(tile.dataset.idx, 10);
    tile.classList.toggle("rack-tile--selected", !exchangeMode && selectedTileIdx === idx);
    tile.classList.toggle(
      "rack-tile--exchange-selected",
      exchangeMode && exchangeSelection.has(idx)
    );
  });
}
