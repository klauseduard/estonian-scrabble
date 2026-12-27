import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import test from "node:test";

import { EVENTS, fieldText, lastMoves, listOf, moveText, shortMoveText, storyOf } from "../../web/js/story.js";

const KASS = { word: "kass", score: 5 };
const word = (more = {}) =>
  ({ action: "word", player_name: "Mari", seat: 0, words: [KASS], total_score: 5, ...more });
const other = (action, more = {}) => ({ action, player_name: "Mari", seat: 0, ...more });
const adessive = (lemmas) => ({ field: "ad", points: 15, lemmas });

test("each kind of move that the server records has its texts", () => {
  const server = new URL("../../server/", import.meta.url);
  const source = readdirSync(server).filter((name) => name.endsWith(".py"))
    .map((name) => readFileSync(new URL(name, server), "utf8")).join("\n");
  const actions = new Set([...source.matchAll(/"action": "(\w+)"/g)].map(([, action]) => action));
  assert.ok(actions.size >= 4);
  for (const action of actions) {
    const move = word({ action, tile_count: 2, challenged: "Mari" });
    assert.match(moveText(move, "classic"), /Mari/, action);
    assert.ok(shortMoveText(move, "classic"), action);
    assert.ok(storyOf(move, "classic").name, action);
  }
});

test("a word", () => {
  assert.equal(moveText(word(), "classic"), "Mari pani lauale KASS — 5\u00a0punkti");
  assert.equal(shortMoveText(word(), "classic"), "KASS 5");
  assert.equal(moveText(word({ bonus: 50 }), "classic"), "Mari pani lauale KASS — 5\u00a0punkti, neist 50 lisapunkti");
  assert.equal(
    moveText(word({ bonus: 50, claim: adessive(["väi"]) }), "forms"),
    "Mari pani lauale KASS — 5\u00a0punkti, neist 50 kõigi seitsme tähe eest ja 15 alalütleva käände eest (väi)",
  );
});

test("other moves", () => {
  assert.equal(moveText(other("pass"), "classic"), "Mari jättis käigu vahele");
  assert.equal(moveText(other("pass", { timeout: true }), "classic"), "Aeg sai otsa — Mari jättis käigu vahele");
  const exchange = (n) => other("exchange", { tile_count: n });
  assert.equal(shortMoveText(exchange(1), "classic"), "vahetas ühe tähe");
  assert.equal(shortMoveText(exchange(3), "classic"), "vahetas 3 tähte");
  assert.equal(shortMoveText(exchange(3), "domino"), "vahetas 3 klotsi");
});

test("the list of moves names the longest word first", () => {
  const move = word({ words: [{ word: "ta" }, KASS, { word: "as" }], bonus: 50, forced: true, hint: true });
  assert.deepEqual(storyOf(move, "classic"), {
    name: "Mari", word: "kass", more: "+ TA, AS +50 ⚠ (küsis vihjet)", others: ["ta", "as"], score: 5,
  });
  assert.equal(storyOf(word({ claim: adessive([]) }), "forms").more, fieldText(adessive([])));
  assert.equal(storyOf(other("pass", { timeout: true, hint: true }), "classic").more, "jättis vahele (aeg sai otsa) (küsis vihjet)");
  assert.deepEqual(
    storyOf({ action: "challenge_accepted", challenger: "Jüri", challenged: "Mari" }, "classic"),
    { name: "Mari", more: "võttis käigu tagasi" },
  );
});

test("a move that was taken back does not count as the last one", () => {
  const first = word(), second = other("pass", { seat: 1 }), third = word({ total_score: 9 });
  const back = { action: "challenge_accepted", challenger: "Jüri", challenged: "Mari" };
  assert.deepEqual([...lastMoves([first, second, third, back])], [[0, first], [1, second]]);
  assert.equal(lastMoves([]).size, 0);
});

test("names in a list", () => {
  assert.deepEqual([[], ["A"], ["A", "B"], ["A", "B", "C"]].map(listOf), ["", "A", "A ja B", "A, B ja C"]);
});

test("an event names the person that it is about", () => {
  assert.equal(EVENTS.withdrawn({ challenger: "Jüri", challenged: "Mari" }), "Jüri loobus vaidlustamisest");
  assert.equal(EVENTS.refused({ challenger: "Jüri", challenged: "Mari" }), "Mari keeldus käiku tagasi võtmast");
});
