import assert from "node:assert/strict";
import test from "node:test";

import { formatTime, pointsLost, secondsLeft, sector } from "../../web/js/clock.js";

const chess = { at: 1000, waits: 0, turn: null, game: { remaining: [300, 200], running_for: 1, limit: 300 } };

test("only the clock of the player on turn runs", () => {
  assert.equal(secondsLeft(chess, 0, 1, 11000), 300);
  assert.equal(secondsLeft(chess, 1, 1, 11000), 190);
});

test("it stands still until the last tile lies", () => {
  const waiting = { ...chess, waits: 2.2 };
  assert.equal(secondsLeft(waiting, 1, 1, 3000), 200);
  assert.equal(secondsLeft(waiting, 1, 1, 13200), 190);
});

test("a chess clock goes on below zero, and the time for a turn does not", () => {
  assert.equal(secondsLeft(chess, 1, 1, 211000), -10);
  const turn = { at: 0, waits: 0, turn: 60, game: null };
  assert.equal(secondsLeft(turn, 0, 0, 70000), 0);
  assert.equal(secondsLeft(turn, 1, 0, 1000), null);
});

test("without a limit there is no clock", () => {
  assert.equal(secondsLeft({ at: 0, waits: 0, turn: null, game: null }, 0, 0, 1000), null);
});

test("each started minute beyond the limit costs ten points, as the server counts them", () => {
  assert.deepEqual([10, 0, -1, -60, -61, -120, -121].map(pointsLost), [0, 0, 10, 10, 20, 20, 30]);
});

test("the time as text", () => {
  assert.equal(formatTime(245), "4:05");
  assert.equal(formatTime(0), "0:00");
  assert.equal(formatTime(-61), "−1:01");
});

test("the sector of the dial: nothing, a quarter, more than a half, all", () => {
  assert.equal(sector(0, 10), "");
  assert.equal(sector(0.25, 10), "M20 20V10A10 10 0 0 1 30 20Z");
  assert.match(sector(0.75, 10), /A10 10 0 1 1 10 20Z$/);
  assert.match(sector(1, 10), /^M20 10A.*A.*Z$/);
});
