import assert from "node:assert/strict";
import test from "node:test";

import { nameOfTime, TIME_LIMITS, timeForTurn, timeInWords } from "../../web/js/time.js";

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

test("the time of a game in a few words and in a sentence", () => {
  assert.equal(nameOfTime(null, null), "Ajapiiranguta");
  assert.equal(nameOfTime(120, null), "Käiguaeg 2 min");
  assert.equal(nameOfTime(null, 600), "Malekell 10 min");
  assert.equal(timeInWords(null, null), "Ajapiirangut ei ole.");
  assert.equal(timeInWords(60, null), "Igaks käiguks on aega 1 minut.");
  assert.equal(timeInWords(300, null), "Igaks käiguks on aega 5 minutit.");
  assert.equal(timeInWords(null, 1500), "Malekell: igal mängijal on kogu mänguks aega 25 minutit.");
});
