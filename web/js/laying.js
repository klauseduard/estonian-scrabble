/**
 * The moves of the other players, laid on the board as at a real table: a knock,
 * and then tile by tile; a pair of letters falls in one piece.
 *
 * The page knows the whole state at once and only shows these tiles later, so
 * nothing in the game waits for them. finishLaying() ends the show at any time.
 */

import { playSignal, playTile } from "./sound.js?v=20261227i";

/* In milliseconds */
const AFTER_SIGNAL = 620;
const FALL = 190;
const NEXT_TILE = 290;
const AFTER_MOVE = 350;

/** @typedef {{row: number, col: number}} Square */

/** @type {{index: number, pieces: Square[][], signalled: boolean}[]} The first one is being laid. */
let queue = [];
/** @type {number|null} */
let timer = null;
/** @type {{onPiece: (squares: Square[], fall: number) => void, onMove: () => void}|null} */
let show = null;

/**
 * @param {object} callbacks
 * @param {(squares: Square[], fall: number) => void} callbacks.onPiece - a tile starts to fall
 * @param {() => void} callbacks.onMove - all tiles of a move lie on the board
 */
export function initLaying(callbacks) {
  show = callbacks;
}

/**
 * Let a move wait behind those that are on their way already.
 * @param {number} index - its place in the history of the game
 * @param {Square[][]} pieces - the squares of each tile, in the order in which they are laid
 */
export function layMove(index, pieces) {
  queue.push({ index, pieces, signalled: false });
}

/**
 * Start with the moves in the queue, unless that has happened already.
 * @param {number} delay - in milliseconds
 */
export function startLaying(delay) {
  if (document.hidden) {
    /* The signal calls the player back; the tiles wait until somebody sees them */
    if (queue.some((move) => !move.signalled)) playSignal(delay / 1000);
    for (const move of queue) move.signalled = true;
  } else if (timer === null) {
    _wait(delay);
  }
}

/** The squares whose tiles are not on the board yet. */
export function squaresOnTheWay() {
  return queue.flatMap((move) => move.pieces.flat());
}

/** The place in the history of the first move that is not complete yet, or Infinity. */
export function firstMoveOnTheWay() {
  return queue.length > 0 ? queue[0].index : Infinity;
}

/** From now on everything lies on the board. */
export function finishLaying() {
  clearTimeout(timer);
  timer = null;
  queue = [];
}

function _wait(time) {
  timer = setTimeout(_step, time);
}

function _step() {
  timer = null;
  const [move] = queue;
  if (!move || document.hidden) return;
  if (!move.signalled) {
    move.signalled = true;
    playSignal();
    _wait(AFTER_SIGNAL);
  } else if (move.pieces.length > 0) {
    show.onPiece(move.pieces.shift(), FALL);
    playTile(FALL / 1000);
    _wait(move.pieces.length > 0 ? NEXT_TILE + 80 * (Math.random() - 0.5) : AFTER_MOVE);
  } else {
    queue.shift();
    show.onMove();
    _step();
  }
}

document.addEventListener("visibilitychange", () => {
  if (!document.hidden && queue.length > 0 && timer === null) _wait(AFTER_MOVE);
});
