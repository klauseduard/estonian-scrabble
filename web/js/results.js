/**
 * The tables of the best results: one for each kind of game and each number of
 * players. The window shows one of them, and offers only those that hold something.
 */

import { choose, chooseWithArrows } from "./choice.js?v=20261230a";

const KINDS = { classic: "Tavaline mäng", forms: "Vormimäng", domino: "Doomino" };
const HOW_MANY = ["", "ühe ", "kahe ", "kolme "];

/** Whom a result was against, from the numbers of people and of computers: "inimese ja kahe tugeva arvuti vastu". */
export function againstText({ people, easy, strong }) {
  /* One of each level needs its number, or it would sound like one computer that is both */
  const mixed = easy > 0 && strong > 0;
  const some = (count, word) => (count === 1 && !(mixed && word !== "inimese") ? word : HOW_MANY[count] + word);
  const computers = [[easy, "lihtsa"], [strong, "tugeva"]].filter(([count]) => count > 0).map(([count, word]) => some(count, word));
  const parts = [
    ...(people > 0 ? [some(people, "inimese")] : []),
    ...(computers.length > 0 ? [`${computers.join(" ja ")} arvuti`] : []),
  ];
  return `${parts.join(mixed ? " ning " : " ja ")} vastu`;
}

/** "Vormimäng, 3 mängijat" */
export function nameOfTable(kind, players) {
  return `${KINDS[kind]}, ${players} mängijat`;
}

/**
 * The table to show: the wanted one, or else the first with something in it.
 * @param {object} tables - {kind: {number of players: results}}, as the server sends them
 * @returns {{kind: string, players: string}|null}
 */
export function tableToShow(tables, kind, players) {
  const kinds = Object.keys(KINDS).filter((k) => tables[k]);
  if (kinds.length === 0) return null;
  const shown = kinds.includes(kind) ? kind : kinds[0];
  const numbers = Object.keys(tables[shown]).sort();
  return { kind: shown, players: numbers.includes(String(players)) ? String(players) : numbers[0] };
}

/**
 * @param {HTMLDialogElement} dialog
 * @param {HTMLElement} line - below the result of a game; it opens the window, and is there only when there are results
 * @param {HTMLElement} kindRow - the kinds of game, whose pictures the window repeats
 * @param {(dialog: HTMLDialogElement) => void} open
 * @returns {{load: (kind: string, players: number) => Promise<void>}} gets the tables, and chooses the one for such a game
 */
export function initResults(dialog, line, kindRow, open) {
  const kinds = dialog.querySelector(".kinds__row");
  const numbers = dialog.querySelector(".numbers");
  const table = dialog.querySelector("table");
  kinds.append(...[...kindRow.querySelectorAll("[role=radio]")].map((choice) => {
    const copy = choice.cloneNode(true);
    copy.classList.remove("hidden");
    return copy;
  }));
  let tables = {};
  let shown = null;

  function draw(kind, players) {
    shown = tableToShow(tables, kind, players);
    if (shown === null) return;
    _offer(kinds, "kind", Object.keys(tables), shown.kind);
    _offer(numbers, "players", Object.keys(tables[shown.kind]), shown.players);
    table.caption.textContent = nameOfTable(shown.kind, shown.players);
    table.tBodies[0].replaceChildren(...tables[shown.kind][shown.players].map(_row));
  }

  for (const row of [kinds, numbers]) {
    chooseWithArrows(row);
    row.querySelectorAll("[role=radio]").forEach((choice) => choice.addEventListener("click", () => {
      draw(choice.dataset.kind ?? shown.kind, choice.dataset.players ?? shown.players);
    }));
  }

  async function load(kind, players) {
    line.classList.add("hidden");
    try {
      const response = await fetch("results");
      if (!response.ok) return;
      ({ tables } = await response.json());
    } catch {
      return;  /* the result of the game is on the screen, and that is what counts */
    }
    draw(kind, players);
    if (shown === null) return;
    const best = tables[kind]?.[players]?.[0];
    line.querySelector(".results-line__best").textContent =
      best ? `${best.name}, ${best.score} ${best.score === 1 ? "punkt" : "punkti"}` : "";
    line.classList.remove("hidden");
  }

  line.addEventListener("click", () => open(dialog));
  return { load };
}

/** Leave only the choices that lead to a table; a single one needs no row. */
function _offer(row, key, there, chosen) {
  row.querySelectorAll("[role=radio]").forEach((choice) => {
    choice.classList.toggle("hidden", !there.includes(choice.dataset[key]));
  });
  row.classList.toggle("hidden", there.length < 2);
  choose(row, row.querySelector(`[data-${key}="${chosen}"]`));
}

function _row({ name, score, against }, i) {
  const row = document.createElement("tr");
  const cells = [["td", `${i + 1}.`], ["th", name], ["td", String(score)]].map(([tag, text]) => {
    const cell = document.createElement(tag);
    cell.textContent = text;
    return cell;
  });
  cells[1].scope = "row";
  const small = document.createElement("small");
  small.textContent = againstText(against);
  cells[1].append(small);
  row.append(...cells);
  return row;
}
