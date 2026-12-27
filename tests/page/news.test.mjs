import assert from "node:assert/strict";
import test from "node:test";

import { newsOf } from "../../web/js/news.js";

const ME = 0, OTHER = 1;
const at = (row, col) => ({ row, col });

/** A state of the game after *moves*; the tiles of all words and of this turn lie on the board. */
function state(moves = [], { turn = ME, own = [], over = false } = {}) {
  const board = Array.from({ length: 15 }, () => Array(15).fill(null));
  for (const { row, col } of [...moves.flatMap((move) => move.tiles ?? []), ...own]) board[row][col] = "a";
  return { move_history: moves, current_player_index: turn, current_turn_tiles: own, game_over: over, board };
}
const word = (seat, ...tiles) => ({ action: "word", seat, tiles });

test("nothing is new in the first state, whatever it holds", () => {
  const news = newsOf(null, state([word(OTHER, at(7, 7)), { action: "exchange", seat: OTHER }]), ME);
  assert.deepEqual(news, {
    turnStarts: false, exchanged: false, played: false, lay: [], stopLaying: false, added: [], takenBack: [],
  });
});

test("a word of somebody else is laid, with its place in the history", () => {
  const first = word(ME, at(7, 7)), second = word(OTHER, at(7, 8), at(7, 9));
  const news = newsOf(state([first], { turn: OTHER }), state([first, second]), ME);
  assert.deepEqual(news.lay, [{ index: 1, tiles: second.tiles }]);
  assert.ok(news.turnStarts);
  assert.ok(!news.stopLaying && !news.played);
});

test("the same state again brings no news", () => {
  const now = state([word(OTHER, at(7, 7))]);
  const { lay, turnStarts, exchanged } = newsOf(now, now, ME);
  assert.deepEqual({ lay, turnStarts, exchanged }, { lay: [], turnStarts: false, exchanged: false });
});

test("nothing is laid any more when a move was taken back, the game ended or this player acts", () => {
  const before = state([], { turn: OTHER });
  const theirs = word(OTHER, at(7, 7));
  for (const now of [
    state([theirs, { action: "challenge_accepted" }], { turn: OTHER }),
    state([theirs], { over: true }),
    state([theirs], { own: [at(8, 7)] }),
  ]) {
    const news = newsOf(before, now, ME);
    assert.deepEqual(news.lay, []);
    assert.ok(news.stopLaying);
  }
});

test("the end of the game is nobody's turn", () => {
  assert.ok(!newsOf(state([], { turn: OTHER }), state([], { turn: ME, over: true }), ME).turnStarts);
});

test("tiles of this turn", () => {
  const [a, b] = [at(7, 7), at(7, 8)];
  assert.deepEqual(newsOf(state([], { own: [a] }), state([], { own: [a, b] }), ME).added, [b]);
  assert.deepEqual(newsOf(state([], { own: [a, b] }), state([], { own: [b] }), ME).takenBack, [a]);
  const played = newsOf(state([], { own: [a, b] }), state([word(ME, a, b)], { turn: OTHER }), ME);
  assert.deepEqual(played.takenBack, [], "they stay on the board");
  assert.ok(played.played);
});
