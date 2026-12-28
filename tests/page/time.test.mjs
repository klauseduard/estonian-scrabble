import assert from "node:assert/strict";
import test from "node:test";

import { TIME_LIMITS, timeForTurn } from "../../web/js/time.js";

test("with ten minutes each, a turn has about half a minute in a game of two", () => {
  assert.deepEqual([2, 3, 4].map((players) => timeForTurn(600, players)), [35, 60, 75]);
});

test("the shortest and the longest chess clock", () => {
  assert.deepEqual([2, 3, 4].map((players) => timeForTurn(300, players)), [20, 30, 40]);
  assert.equal(timeForTurn(1500, 2), 90);
});

test("each mode begins with a choice that it offers", () => {
  for (const { values, usual } of Object.values(TIME_LIMITS)) assert.ok(values.includes(usual));
});
