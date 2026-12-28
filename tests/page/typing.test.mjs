import assert from "node:assert/strict";
import test from "node:test";

import { stepFor } from "../../web/js/typing.js";

const at = (row, col) => ({ row, col });

/** A table with these letters on the board: "own" ones are of this turn. */
function table({ old = {}, own = {}, rack = [], supply = [] } = {}) {
  const board = Array.from({ length: 15 }, () => Array(15).fill(null));
  const put = (tiles) => Object.entries(tiles).map(([place, letter]) => {
    const [row, col] = place.split(",").map(Number);
    board[row][col] = letter;
    return at(row, col);
  });
  put(old);
  return { board, own: put(own), rack, supply };
}

test("a letter is laid on the square, and the next one comes beside or below it", () => {
  const t = table({ rack: ["k", "a"] });
  assert.deepEqual(stepFor("k", t, at(7, 7), false), { lay: at(7, 7), tile: "k", next: at(7, 8) });
  assert.deepEqual(stepFor("k", t, at(7, 7), true), { lay: at(7, 7), tile: "k", next: at(8, 7) });
});

test("without the letter a blank stands for it, and without a blank nothing happens", () => {
  assert.deepEqual(stepFor("k", table({ rack: ["a", "_"] }), at(0, 0), false), { lay: at(0, 0), tile: "_", next: at(0, 1) });
  assert.deepEqual(stepFor("k", table({ rack: ["a"] }), at(0, 0), false), { missing: "tile" });
});

test("a foreign letter comes from beside the board before a blank is used", () => {
  const t = table({ rack: ["_"], supply: ["š"] });
  assert.deepEqual(stepFor("š", t, at(0, 0), false), { lay: at(0, 0), tile: "š", ofSupply: true, next: at(0, 1) });
});

test("the player types the whole word: a letter that lies there already is only passed", () => {
  const t = table({ old: { "7,8": "o" }, rack: ["k", "e", "r", "o"] });
  assert.deepEqual(stepFor("o", t, at(7, 8), false), { next: at(7, 9) });
});

test("or leaves it out: another letter goes to the next free square", () => {
  const t = table({ old: { "7,8": "o", "7,9": "e" }, rack: ["r"] });
  assert.deepEqual(stepFor("r", t, at(7, 8), false), { lay: at(7, 10), tile: "r", next: at(7, 11) });
});

test("at the edge of the board the player stays, and nothing falls over it", () => {
  assert.deepEqual(stepFor("a", table({ rack: ["a"] }), at(7, 14), false), { lay: at(7, 14), tile: "a", next: at(7, 14) });
  assert.deepEqual(stepFor("a", table({ own: { "7,14": "b" }, rack: ["a"] }), at(7, 14), false), { missing: "square" });
});

test("Backspace takes the last own tile back, also from behind an old one", () => {
  const t = table({ own: { "7,7": "k" }, old: { "7,8": "o" } });
  assert.deepEqual(stepFor("Backspace", t, at(7, 9), false), { takeBack: at(7, 7), next: at(7, 7) });
  assert.deepEqual(stepFor("Backspace", t, at(7, 7), false), { takeBack: at(7, 7), next: at(7, 7) });
});

test("Backspace never touches the tiles of others, and otherwise goes one square back", () => {
  assert.deepEqual(stepFor("Backspace", table({ old: { "7,6": "a" } }), at(7, 7), false), { next: at(7, 6) });
  assert.deepEqual(stepFor("Backspace", table(), at(7, 0), false), { next: at(7, 0) });
});
