import assert from "node:assert/strict";
import test from "node:test";

import { nextPlace } from "../../web/js/keys.js";

/* The board: 225 squares in rows of 15 */
const onBoard = (key, row, col) => {
  const place = nextPlace(key, row * 15 + col, 225, 15);
  return [Math.floor(place / 15), place % 15];
};

test("the arrow keys go one square over the board", () => {
  assert.deepEqual(onBoard("ArrowRight", 7, 7), [7, 8]);
  assert.deepEqual(onBoard("ArrowLeft", 7, 7), [7, 6]);
  assert.deepEqual(onBoard("ArrowDown", 7, 7), [8, 7]);
  assert.deepEqual(onBoard("ArrowUp", 7, 7), [6, 7]);
});

test("they stop at the edge and do not go on in the next row", () => {
  assert.deepEqual(onBoard("ArrowRight", 3, 14), [3, 14]);
  assert.deepEqual(onBoard("ArrowLeft", 3, 0), [3, 0]);
  assert.deepEqual(onBoard("ArrowUp", 0, 5), [0, 5]);
  assert.deepEqual(onBoard("ArrowDown", 14, 5), [14, 5]);
});

test("on the rack, which is one row, only left and right have an effect", () => {
  assert.equal(nextPlace("ArrowRight", 2, 7, 7), 3);
  assert.equal(nextPlace("ArrowRight", 6, 7, 7), 6);
  assert.equal(nextPlace("ArrowUp", 2, 7, 7), 2);
  assert.equal(nextPlace("ArrowDown", 2, 7, 7), 2);
});

test("another key means nothing here", () => {
  assert.equal(nextPlace("a", 2, 7, 7), null);
  assert.equal(nextPlace("Tab", 2, 7, 7), null);
});
