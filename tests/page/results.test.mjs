import assert from "node:assert/strict";
import test from "node:test";

import { againstText, nameOfTable, tableToShow } from "../../web/js/results.js";

const tables = { forms: { 2: [{}], 4: [{}] }, classic: { 3: [{}] } };

test("the window opens with the table that was open, or with the first one", () => {
  assert.deepEqual(tableToShow(tables), { kind: "classic", players: "3" });
  assert.deepEqual(tableToShow(tables, "forms", 4), { kind: "forms", players: "4" });
  assert.deepEqual(tableToShow(tables, "forms", "3"), { kind: "forms", players: "2" });
  assert.deepEqual(tableToShow(tables, "domino", "2"), { kind: "classic", players: "3" });
  assert.equal(tableToShow({}), null);
});

test("against whom, for every mixture of people and computers", () => {
  const texts = {
    "100": "inimese vastu", "010": "lihtsa arvuti vastu", "001": "tugeva arvuti vastu",
    "200": "kahe inimese vastu", "110": "inimese ja lihtsa arvuti vastu", "101": "inimese ja tugeva arvuti vastu",
    "020": "kahe lihtsa arvuti vastu", "002": "kahe tugeva arvuti vastu", "011": "ühe lihtsa ja ühe tugeva arvuti vastu",
    "300": "kolme inimese vastu", "210": "kahe inimese ja lihtsa arvuti vastu", "201": "kahe inimese ja tugeva arvuti vastu",
    "120": "inimese ja kahe lihtsa arvuti vastu", "102": "inimese ja kahe tugeva arvuti vastu",
    "111": "inimese ning ühe lihtsa ja ühe tugeva arvuti vastu",
    "030": "kolme lihtsa arvuti vastu", "003": "kolme tugeva arvuti vastu",
    "021": "kahe lihtsa ja ühe tugeva arvuti vastu", "012": "ühe lihtsa ja kahe tugeva arvuti vastu",
  };
  for (const [key, text] of Object.entries(texts)) {
    const [people, easy, strong] = [...key].map(Number);
    assert.equal(againstText({ people, easy, strong }), text);
  }
});

test("each table has a name", () => {
  assert.equal(nameOfTable("forms", "3"), "Vormimäng, 3 mängijat");
  for (const kind of ["classic", "forms", "domino"]) {
    for (const players of ["2", "3", "4"]) assert.doesNotMatch(nameOfTable(kind, players), /undefined/);
  }
});
