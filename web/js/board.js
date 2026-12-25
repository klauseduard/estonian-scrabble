/**
 * Board rendering and interaction for the 15x15 Scrabble grid.
 */

import {
  getPremiumType,
  getLetterPoints,
  ESTONIAN_LETTERS,
  PREMIUM_LABELS,
  PREMIUM_DESCRIPTIONS,
} from "./constants.js?v=20261225b";

/**
 * @typedef {object} BoardState
 * @property {(string|null)[][]} board - 15x15 array of letters
 * @property {{row: number, col: number}[]} currentTurnTiles - tiles placed this turn
 * @property {{row: number, col: number}[]} blanks - blank tiles, which score 0
 * @property {boolean} isMyTurn
 * @property {"open"|"valid"|"refused"} placement - what is known about this turn's tiles
 */

/** @type {HTMLElement|null} */
let boardEl = null;

/** @type {((row: number, col: number) => void)|null} */
let onCellClick = null;

/** @type {((row: number, col: number) => void)|null} */
let onCellRightClick = null;

/** @type {((row: number, col: number, tileIdx: number) => void)|null} */
let _onTileDrop = null;

/** @type {((letter: string) => void)|null} */
let pendingBlankCallback = null;

/**
 * Initialize the board grid inside the given container.
 * @param {HTMLElement} container
 * @param {object} callbacks
 * @param {(row: number, col: number) => void} callbacks.onCellClick
 * @param {(row: number, col: number) => void} callbacks.onCellRightClick
 * @param {(row: number, col: number, tileIdx: number) => void} [callbacks.onTileDrop]
 */
export function initBoard(container, callbacks) {
  onCellClick = callbacks.onCellClick;
  onCellRightClick = callbacks.onCellRightClick;
  _onTileDrop = callbacks.onTileDrop || null;

  boardEl = document.createElement("div");
  boardEl.className = "board";
  boardEl.setAttribute("role", "grid");
  boardEl.setAttribute("aria-label", "Scrabble'i laud, 15 × 15");

  for (let row = 0; row < 15; row++) {
    for (let col = 0; col < 15; col++) {
      const cell = document.createElement("div");
      cell.className = "cell";
      cell.dataset.row = String(row);
      cell.dataset.col = String(col);
      cell.setAttribute("role", "gridcell");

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
        if (!premium || cell.querySelector(".cell__label")) {
          /* Center star — add star overlay */
          const star = document.createElement("span");
          star.className = "cell__star";
          star.textContent = "\u2605";
          cell.appendChild(star);
        }
      }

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
        const draggedIdx = e.dataTransfer.getData("text/plain");
        if (draggedIdx !== "" && _onTileDrop) {
          _onTileDrop(row, col, parseInt(draggedIdx, 10));
        } else {
          _handleCellClick(row, col);
        }
      });

      boardEl.appendChild(cell);
    }
  }

  container.appendChild(boardEl);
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
    (state.lastMoveTiles || []).map((t) => `${t.row},${t.col}`)
  );

  const blankSet = new Set(state.blanks.map((t) => `${t.row},${t.col}`));

  const cells = boardEl.querySelectorAll(".cell");
  cells.forEach((cell) => {
    const row = parseInt(cell.dataset.row, 10);
    const col = parseInt(cell.dataset.col, 10);
    const letter = state.board[row][col];
    const key = `${row},${col}`;

    /* Remove any existing tile from the cell */
    const existingTile = cell.querySelector(".board-tile");
    if (existingTile) existingTile.remove();

    /* Show/hide premium label and star */
    const label = cell.querySelector(".cell__label");
    const star = cell.querySelector(".cell__star");

    if (letter) {
      if (label) label.style.display = "none";
      if (star) star.style.display = "none";

      const tile = document.createElement("div");
      tile.className = "board-tile";
      if (turnTileSet.has(key)) {
        tile.classList.add("board-tile--current-turn", `board-tile--${state.placement}`);
      }
      if (lastMoveTileSet.has(key)) {
        tile.classList.add("board-tile--last-move");
      }
      const isBlank = blankSet.has(key);
      if (isBlank) {
        tile.classList.add("board-tile--blank");
      }

      const letterSpan = document.createElement("span");
      letterSpan.className = "board-tile__letter";
      letterSpan.textContent = letter.toUpperCase();
      tile.appendChild(letterSpan);

      /* A blank shows no value, as on a real tile: the letter scores nothing */
      const points = isBlank ? 0 : getLetterPoints(letter);
      if (!isBlank) {
        const pointsSpan = document.createElement("span");
        pointsSpan.className = "board-tile__points";
        pointsSpan.textContent = String(points);
        tile.appendChild(pointsSpan);
      }

      cell.appendChild(tile);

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
 * Show the blank tile letter picker modal.
 * @param {(letter: string) => void} callback - called with the chosen letter
 */
export function showBlankPicker(callback) {
  pendingBlankCallback = callback;

  const overlay = document.createElement("div");
  overlay.className = "modal-overlay";
  overlay.id = "blank-picker-overlay";

  const modal = document.createElement("div");
  modal.className = "modal blank-picker";

  const title = document.createElement("h2");
  title.textContent = "Vali tühjale klotsile täht";
  modal.appendChild(title);

  const grid = document.createElement("div");
  grid.className = "blank-picker__grid";

  for (const letter of ESTONIAN_LETTERS) {
    const btn = document.createElement("button");
    btn.className = "blank-picker__letter";
    btn.textContent = letter;
    btn.setAttribute("aria-label", `Vali täht ${letter}`);
    btn.addEventListener("click", () => {
      _closeBlankPicker();
      if (pendingBlankCallback) {
        pendingBlankCallback(letter.toLowerCase());
        pendingBlankCallback = null;
      }
    });
    grid.appendChild(btn);
  }

  modal.appendChild(grid);
  overlay.appendChild(modal);

  overlay.addEventListener("click", (e) => {
    if (e.target === overlay) {
      _closeBlankPicker();
      pendingBlankCallback = null;
    }
  });

  document.body.appendChild(overlay);
}

function _closeBlankPicker() {
  const overlay = document.getElementById("blank-picker-overlay");
  if (overlay) overlay.remove();
}

function _handleCellClick(row, col) {
  if (onCellClick) onCellClick(row, col);
}

function _handleCellRightClick(row, col) {
  if (onCellRightClick) onCellRightClick(row, col);
}
