/**
 * Board rendering and interaction for the 15x15 Scrabble grid.
 */

import {
  getPremiumType,
  getLetterPoints,
  ESTONIAN_LETTERS,
  PREMIUM_LABELS,
  PREMIUM_DESCRIPTIONS,
} from "./constants.js?v=20261229t";
import { keyGroup, letterOf } from "./keys.js?v=20261229t";
import { tileFace } from "./tile.js?v=20261229t";

/**
 * @typedef {object} BoardState
 * @property {(string|null)[][]} board - 15x15 array of letters
 * @property {{row: number, col: number}[]} currentTurnTiles - tiles placed this turn
 * @property {{row: number, col: number}[]} blanks - blank tiles, which score 0
 * @property {{row: number, col: number}[]} onTheWay - squares whose tiles are still to be laid
 * @property {Map<string, {down: boolean, isFirst: boolean}>} pairs - the squares, "row,col",
 *   of the tiles that hold two letters
 * @property {boolean} isMyTurn
 * @property {"open"|"valid"|"refused"} placement - what is known about this turn's tiles
 */

/** @type {HTMLElement|null} */
let boardEl = null;

/** The squares, for the keyboard. */
let keys = null;

/** @type {((row: number, col: number) => void)|null} */
let onCellClick = null;

/** @type {((row: number, col: number) => void)|null} */
let onCellRightClick = null;

/** @type {((row: number, col: number, dragged: string) => void)|null} */
let _onTileDrop = null;

/** @type {((row: number, col: number, key: string) => boolean)|null} */
let _onKey = null;

/** What a tile that is dragged over the board says about itself begins with this. */
const DRAG_PREFIX = "board:";

/** An empty square with its premium label, and the star in the middle of the board. */
function _buildCell(row, col) {
  const cell = document.createElement("div");
  cell.className = "cell";
  cell.dataset.row = String(row);
  cell.dataset.col = String(col);

  const premium = getPremiumType(row, col);
  if (premium) {
    cell.classList.add(`cell--${premium.toLowerCase()}`);
    const label = document.createElement("span");
    label.className = "cell__label";
    label.textContent = PREMIUM_LABELS[premium];
    cell.appendChild(label);
  }
  if (row === 7 && col === 7) {
    cell.classList.add("cell--center");
    const star = document.createElement("span");
    star.className = "cell__star";
    star.textContent = "\u2605";
    cell.appendChild(star);
  }
  return cell;
}

/** A tile with its value. A blank shows none, as on a real tile: it scores nothing. */
function _buildTile(letter, isBlank = false) {
  const tile = document.createElement("div");
  tile.className = "tile board-tile";
  tile.classList.toggle("tile--blank", isBlank);
  tile.append(...tileFace(letter, isBlank ? undefined : getLetterPoints(letter)));
  return tile;
}

/** Let the mouse drag a tile of this turn. A finger holds a square down to take the tile back. */
function _letDrag(tile, row, col) {
  if (!matchMedia("(pointer: fine)").matches) return;
  tile.draggable = true;
  tile.addEventListener("dragstart", (e) => {
    e.dataTransfer.setData("text/plain", `${DRAG_PREFIX}${row},${col}`);
    e.dataTransfer.effectAllowed = "move";
    /* What the pointer carries is a flat copy: a browser can make a poor picture of a tile in the 3D view */
    const copy = tile.cloneNode(true);
    copy.classList.add("board-tile--carried");
    copy.style.setProperty("--tile-size", `${tile.offsetWidth}px`);
    document.body.append(copy);
    e.dataTransfer.setDragImage(copy, tile.offsetWidth / 2, tile.offsetHeight / 2);
    setTimeout(() => copy.remove());
    tile.classList.add("board-tile--dragging");
  });
  tile.addEventListener("dragend", () => tile.classList.remove("board-tile--dragging"));
}

/** @returns {{row: number, col: number}|null} The square, when what was dropped is a tile of the board. */
export function draggedSquare(data) {
  if (!data.startsWith(DRAG_PREFIX)) return null;
  const [row, col] = data.slice(DRAG_PREFIX.length).split(",").map(Number);
  return { row, col };
}

/**
 * Initialize the board grid inside the given container.
 * @param {HTMLElement} container
 * @param {object} callbacks
 * @param {(row: number, col: number) => void} callbacks.onCellClick
 * @param {(row: number, col: number) => void} callbacks.onCellRightClick
 * @param {(row: number, col: number, dragged: string) => void} [callbacks.onTileDrop] -
 *   with what the dragged tile says about itself (rack.js, card.js, draggedSquare)
 * @param {(row: number, col: number, key: string) => boolean} [callbacks.onKey] - a small
 *   letter, "Backspace", "Enter" or " " on a square; true when the key has had its effect
 */
export function initBoard(container, callbacks) {
  onCellClick = callbacks.onCellClick;
  onCellRightClick = callbacks.onCellRightClick;
  _onTileDrop = callbacks.onTileDrop || null;
  _onKey = callbacks.onKey || null;

  boardEl = document.createElement("div");
  boardEl.className = "board";
  boardEl.setAttribute("role", "grid");
  boardEl.setAttribute("aria-label", "Mängulaud, 15 × 15 ruutu");

  for (let row = 0; row < 15; row++) {
    /* Only for a screen reader: it has no box of its own, so the squares stay in the grid of the board */
    const line = document.createElement("div");
    line.className = "board__row";
    line.setAttribute("role", "row");
    boardEl.appendChild(line);
    for (let col = 0; col < 15; col++) {
      const cell = _buildCell(row, col);
      cell.setAttribute("role", "gridcell");
      cell.tabIndex = -1;

      cell.addEventListener("click", () => _handleCellClick(row, col));
      cell.addEventListener("contextmenu", (e) => {
        e.preventDefault();
        _handleCellRightClick(row, col);
      });

      /* Drop target for drag-and-drop */
      cell.addEventListener("dragover", (e) => {
        e.preventDefault();
        cell.classList.add("cell--drop-target");
      });
      cell.addEventListener("dragleave", () => {
        cell.classList.remove("cell--drop-target");
      });
      cell.addEventListener("drop", (e) => {
        e.preventDefault();
        cell.classList.remove("cell--drop-target");
        const dragged = e.dataTransfer.getData("text/plain");
        if (dragged !== "" && _onTileDrop) {
          _onTileDrop(row, col, dragged);
        } else {
          _handleCellClick(row, col);
        }
      });

      line.appendChild(cell);
    }
  }

  const cells = [...boardEl.querySelectorAll(".cell")];
  keys = keyGroup(boardEl, () => cells, { columns: 15, press: _press });
  keys.startAt(7 * 15 + 7);
  container.appendChild(boardEl);
}

function _press(cell, e) {
  const others = { Backspace: "Backspace", Delete: "Backspace", Enter: "Enter", " ": " " };
  const key = letterOf(e) ?? (e.ctrlKey || e.altKey || e.metaKey ? undefined : others[e.key]);
  if (!key || !_onKey) return false;
  return (e.repeat && key !== "Backspace") || _onKey(Number(cell.dataset.row), Number(cell.dataset.col), key);
}

/**
 * Go to a square with the keyboard.
 * @param {{row: number, col: number}} [square] - without it, to the one where the player
 *   was last, at first the one in the middle
 */
export function focusBoard(square) {
  if (square) boardEl.querySelector(`.cell[data-row="${square.row}"][data-col="${square.col}"]`).focus();
  else keys.focus();
}

/** @returns {{row: number, col: number}|null} The square that has the focus. */
export function focusedSquare() {
  const cell = document.activeElement?.closest(".cell");
  return cell ? { row: Number(cell.dataset.row), col: Number(cell.dataset.col) } : null;
}

/** Show in which direction a typed word goes. */
export function showDirection(down) {
  boardEl.classList.toggle("board--down", down);
}

/** Whether the player is on the board with the keyboard. */
export function isBoardInUse() {
  return keys.isInUse();
}

/**
 * Update the board display from game state.
 * @param {BoardState} state
 */
export function updateBoard(state) {
  if (!boardEl) return;

  const turnTileSet = new Set(
    state.currentTurnTiles.map((t) => `${t.row},${t.col}`)
  );

  const lastMoveTileSet = new Set(
    state.lastMoveTiles.map((t) => `${t.row},${t.col}`)
  );

  const blankSet = new Set(state.blanks.map((t) => `${t.row},${t.col}`));
  const onTheWay = new Set(state.onTheWay.map((t) => `${t.row},${t.col}`));

  const cells = boardEl.querySelectorAll(".cell");
  cells.forEach((cell) => {
    const row = parseInt(cell.dataset.row, 10);
    const col = parseInt(cell.dataset.col, 10);
    const key = `${row},${col}`;
    const letter = onTheWay.has(key) ? null : state.board[row][col];

    const isBlank = blankSet.has(key);
    const isNew = turnTileSet.has(key);
    const isRecent = lastMoveTileSet.has(key);

    /* Leave a square alone when it looks the same: a new element would cut
       short the fall of a tile */
    const ofPair = state.pairs.get(key);
    const look = letter ? [letter, isBlank, isNew && state.placement, isRecent, JSON.stringify(ofPair)].join() : "";
    if (cell.dataset.look === look) return;
    cell.dataset.look = look;

    /* Remove any existing tile from the cell */
    const existingTile = cell.querySelector(".board-tile");
    if (existingTile) existingTile.remove();

    /* Show/hide premium label and star */
    const label = cell.querySelector(".cell__label");
    const star = cell.querySelector(".cell__star");

    if (letter) {
      if (label) label.style.display = "none";
      if (star) star.style.display = "none";

      const tile = _buildTile(letter, isBlank);
      if (isNew) {
        tile.classList.add("board-tile--current-turn", `board-tile--${state.placement}`);
        _letDrag(tile, row, col);
      }
      if (isRecent) {
        tile.classList.add("board-tile--last-move");
      }
      if (ofPair) {
        tile.classList.add("tile--pair", "board-tile--of-pair", ofPair.down ? "board-tile--down" : "board-tile--across");
        tile.classList.add(ofPair.isFirst ? "board-tile--first" : "board-tile--last");
        if (ofPair.isFirst) {
          /* It covers the line between this square and the next one */
          const joint = document.createElement("span");
          joint.className = "board-tile__joint";
          tile.append(joint);
        }
      }
      cell.appendChild(tile);

      const points = isBlank ? 0 : getLetterPoints(letter);
      const pointWord = points === 1 ? "punkt" : "punkti";
      cell.setAttribute(
        "aria-label",
        `Rida ${row + 1}, veerg ${col + 1}, täht ${letter.toUpperCase()}, ${points} ${pointWord}`
      );
    } else {
      if (label) label.style.display = "";
      if (star) star.style.display = "";

      const premium = getPremiumType(row, col);
      const premiumLabel = premium ? `, ${PREMIUM_DESCRIPTIONS[premium]}` : "";
      cell.setAttribute(
        "aria-label",
        `Rida ${row + 1}, veerg ${col + 1}${premiumLabel}, tühi`
      );
    }
  });
}

/**
 * Let a tile slide over the board to its place.
 * @param {{row: number, col: number}[]} squares - two for a pair of letters
 * @param {{row: number, col: number}} origin - where the first of them lay before
 */
export function slideTile(squares, origin) {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const cellAt = ({ row, col }) => boardEl.querySelector(`.cell[data-row="${row}"][data-col="${col}"]`);
  const [start, end] = [cellAt(origin), cellAt(squares[0])];
  const way = `${start.offsetLeft - end.offsetLeft}px ${start.offsetTop - end.offsetTop}px`;
  for (const square of squares) {
    /* "translate" and not "transform": the 3D view needs that one to lift the tile */
    cellAt(square).querySelector(".board-tile")?.animate(
      [{ translate: `${way} 2px`, zIndex: 2 }, { translate: "0px 0px 2px", zIndex: 2 }],
      { duration: 180, easing: "ease-out" }
    );
  }
}

/**
 * Let a tile fall into its place.
 * @param {{row: number, col: number}[]} squares - two for a pair of letters
 * @param {number} duration - in milliseconds
 * @param {number} [delay]
 */
export function dropTile(squares, duration, delay = 0) {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  /* The parts of a long tile would turn and grow each around its own middle, and come apart */
  const turn = squares.length === 1 ? { flat: "scale(1.45) rotate(-5deg)", space: "rotate(-5deg)" } : { flat: "", space: "" };
  for (const { row, col } of squares) {
    const tile = boardEl.querySelector(`.cell[data-row="${row}"][data-col="${col}"] .board-tile`);
    if (!tile) continue;
    /* In the 3D view it comes down from above the table; on the flat board it is nearer, so larger */
    const above = getComputedStyle(tile).transformStyle === "preserve-3d"
      ? `translateZ(calc(var(--cell-size) * 1.5)) ${turn.space}`
      : `translateY(-35%) ${turn.flat}`;
    tile.animate(
      [{ transform: above, opacity: 0 }, { opacity: 1, offset: 0.45 }, {}],
      { duration, delay, fill: "backwards", easing: "cubic-bezier(0.55, 0, 0.9, 0.6)" }
    );
  }
}

/**
 * Show the blank tile letter picker modal.
 * @param {(letter: string) => void} callback - called with the chosen letter
 */
export function showBlankPicker(callback) {
  const dialog = document.createElement("dialog");
  dialog.className = "blank-dialog";
  dialog.id = "blank-dialog";
  dialog.setAttribute("aria-labelledby", "blank-dialog-title");

  const modal = document.createElement("div");
  modal.className = "modal blank-picker";

  const title = document.createElement("h2");
  title.id = "blank-dialog-title";
  title.textContent = "Vali tühjale klotsile täht";
  modal.appendChild(title);

  const grid = document.createElement("div");
  grid.className = "blank-picker__grid";

  const choose = (letter) => {
    _closeBlankPicker();
    callback(letter.toLowerCase());
  };
  for (const letter of ESTONIAN_LETTERS) {
    const btn = document.createElement("button");
    btn.className = "tile blank-picker__letter";
    btn.textContent = letter;
    btn.setAttribute("aria-label", `Vali täht ${letter}`);
    btn.addEventListener("click", () => choose(letter));
    grid.appendChild(btn);
  }

  modal.appendChild(grid);
  dialog.appendChild(modal);

  dialog.addEventListener("click", (e) => {
    if (e.target === dialog) _closeBlankPicker();  /* beside the window */
  });
  /* With the keyboard the way to the last letter is long, so typing it is enough */
  dialog.addEventListener("keydown", (e) => {
    const letter = letterOf(e);
    if (letter === null) return;
    e.preventDefault();
    choose(letter);
  });
  dialog.addEventListener("close", () => dialog.remove());

  document.body.appendChild(dialog);
  dialog.showModal();
}

/** Close the picker without a choice, if it is open. */
function _closeBlankPicker() {
  document.getElementById("blank-dialog")?.close();
}

function _handleCellClick(row, col) {
  if (onCellClick) onCellClick(row, col);
}

function _handleCellRightClick(row, col) {
  if (onCellRightClick) onCellRightClick(row, col);
}
