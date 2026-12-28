import assert from "node:assert/strict";
import test from "node:test";

import { mergeRack } from "../../web/js/order.js";

const gap = (letter) => ({ gapOf: letter });
const none = new Set();

test("of two equal letters the one that the player took leaves the gap", () => {
  const order = ["e", "a", "e", "t"];
  assert.deepEqual(mergeRack(order, ["a", "e", "t"], 1, new Set([0])), [gap("e"), "a", "e", "t"]);
  assert.deepEqual(mergeRack(order, ["a", "e", "t"], 1, new Set([2])), ["e", "a", gap("e"), "t"]);
});

test("a tile that the server did not take stays where it is", () => {
  assert.deepEqual(mergeRack(["e", "a", "e"], ["e", "a", "e"], 0, new Set([0])), ["e", "a", "e"]);
});

test("a tile that comes back from the board returns to its gap", () => {
  assert.deepEqual(mergeRack([gap("e"), "a", "e"], ["a", "e", "e"], 0, none), ["e", "a", "e"]);
});

test("after an exchange the new tile takes the place of the one that was given away", () => {
  assert.deepEqual(mergeRack(["e", "a", "e"], ["a", "e", "k"], 0, new Set([0])), ["k", "a", "e"]);
});

test("the order of the player stays, whatever the order of the server is", () => {
  assert.deepEqual(mergeRack(["t", "e", "a"], ["a", "e", "t"], 0, none), ["t", "e", "a"]);
});

test("the first tiles, and the places of tiles on the board after a reload", () => {
  assert.deepEqual(mergeRack([], ["a", "b"], 1, none), ["a", "b", gap("")]);
});

test("a new pair of letters comes only to the place of a pair of its own sort", () => {
  assert.deepEqual(mergeRack([gap("-ka"), gap("t"), "o"], ["o", "s", "-ta"], 0, none), ["-ta", "s", "o"]);
});
