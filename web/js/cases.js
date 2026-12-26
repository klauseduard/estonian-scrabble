/**
 * What the case game has besides the classic one: the card with the fourteen
 * cases, and the foreign letters that lie beside it for everybody.
 *
 * The card is also the control. The fields of the cases that the laid tiles
 * offer light up, and one of them is chosen; "Kinnita käik" claims that one.
 */

import { CASE_GROUPS, getLetterPoints } from "./constants.js?v=20261226za";

/** The four letters in the order of their places. */
const FOREIGN_LETTERS = ["f", "š", "z", "ž"];

/** What marks a dragged tile as one of the supply; a tile of the rack is dragged with its place. */
const DRAG_PREFIX = "supply:";

const TEXT = {
  card: "Sinu käändekaart",
  supply: "Võõrtähed laua kõrval",
  points: (n) => `${n} punkti`,
  markedBy: (word) => `, märgitud sõnaga ${word.toUpperCase()}`,
  tile: (letter, points) => `Võõrtäht ${letter.toUpperCase()}, ${points} punkti`,
  head: ["Kääne", "Küsimused", "Näide", "Punkte"],
  group: (group) =>
    ` – ${group.cases.length > group.needed ? "ükskõik millised" : "kõik"} kolm märgitud: ` +
    `veel ${group.points} punkti`,
};

/** Every case with its field on the card, by its code. */
const CASES = new Map(CASE_GROUPS.flatMap((group) => group.cases.map((entry) => [entry.case, entry])));
const GROUPS = new Map(CASE_GROUPS.map((group) => [group.key, group]));

/** @type {HTMLElement|null} */
let supplyEl = null;

/** @type {Map<string, HTMLButtonElement>} The field of each case. */
let fields = new Map();

/** @type {Map<string, HTMLElement>} The fields of each group, by its key. */
let groups = new Map();

/** @type {string|null} The letter of the supply that the next tap on the board will lay. */
let selected = null;

/** @type {(caseCode: string) => void} */
let onChoose = () => {};
/** @type {() => void} */
let onSelect = () => {};

export function caseName(code) {
  return CASES.get(code).name;
}

/** The genitive of the name. */
export function caseOf(code) {
  return CASES.get(code).of;
}

export function groupName(key) {
  return GROUPS.get(key).name;
}

function _capital(text) {
  return text[0].toUpperCase() + text.slice(1);
}

/** The table of the help window, from the same numbers as the card. */
export function drawCaseTable(table) {
  const row = (tag, texts) => {
    const tr = document.createElement("tr");
    tr.append(...texts.map((text) => {
      const cell = document.createElement(tag);
      cell.textContent = text;
      return cell;
    }));
    return tr;
  };
  table.replaceChildren(row("th", TEXT.head));
  for (const group of CASE_GROUPS) {
    const title = row("th", [""]);
    title.className = "help__cases-group";
    title.firstChild.colSpan = TEXT.head.length;
    const name = document.createElement("b");
    name.textContent = _capital(group.name);
    title.firstChild.append(name, TEXT.group(group));
    const cases = group.cases.map((entry) =>
      row("td", [entry.name, entry.ask, entry.example, String(entry.points)]));
    table.append(title, ...cases);
  }
}

/**
 * Draw the empty card and the places of the supply.
 * @param {HTMLElement} container
 * @param {object} callbacks
 * @param {(caseCode: string) => void} callbacks.onChoose - a tap on a field that is offered
 * @param {() => void} callbacks.onSelect - a tile of the supply is chosen
 */
export function initCases(container, callbacks) {
  ({ onChoose, onSelect } = callbacks);
  selected = null;
  fields = new Map();
  groups = new Map();

  const card = document.createElement("div");
  card.className = "card";
  card.setAttribute("role", "group");
  card.setAttribute("aria-label", TEXT.card);
  for (const group of CASE_GROUPS) {
    const row = document.createElement("div");
    row.className = "card__group";
    row.style.flexGrow = String(group.cases.length);
    for (const entry of group.cases) {
      const field = document.createElement("button");
      field.type = "button";
      field.className = "card__case";
      field.textContent = entry.label;
      field.addEventListener("click", () => onChoose(entry.case));
      fields.set(entry.case, field);
      row.append(field);
    }
    groups.set(group.key, row);
    card.append(row);
  }

  supplyEl = document.createElement("div");
  supplyEl.className = "supply";
  supplyEl.setAttribute("role", "group");
  supplyEl.setAttribute("aria-label", TEXT.supply);
  supplyEl.title = TEXT.supply;
  container.replaceChildren(card, supplyEl);
}

/**
 * @param {object} state
 * @param {string[]} state.supply - the letters that are left
 * @param {Record<string, string>} state.card - the claimed cases with their words
 * @param {{case: string, points: number, group_points: number}[]} state.offers
 * @param {string|null} state.chosen - the case that will be claimed with the move
 * @param {boolean} state.canTake - whether the player may take a letter of the supply now
 */
export function updateCases({ supply, card, offers, chosen, canTake }) {
  const offered = new Map(offers.map((offer) => [offer.case, offer]));
  for (const [code, field] of fields) {
    const { name, ask, points } = CASES.get(code);
    const word = card[code];
    const isOffered = offered.has(code);
    field.classList.toggle("card__case--marked", Boolean(word));
    field.classList.toggle("card__case--offered", isOffered);
    field.classList.toggle("card__case--chosen", isOffered && code === chosen);
    field.setAttribute("aria-pressed", String(Boolean(word) || (isOffered && code === chosen)));
    /* Not "disabled": the tooltip must work on every field */
    field.setAttribute("aria-disabled", String(!isOffered));
    field.tabIndex = isOffered ? 0 : -1;
    field.title =
      `${_capital(name)} (${ask}): ${TEXT.points(points)}${word ? TEXT.markedBy(word) : ""}`;
    field.setAttribute("aria-label", field.title);
  }

  for (const { key, cases, needed } of CASE_GROUPS) {
    const claimed = cases.filter((entry) => card[entry.case]).length;
    groups.get(key).classList.toggle("card__group--whole", claimed >= needed);
  }

  if (!canTake || !supply.includes(selected)) selected = null;
  supplyEl.classList.toggle("supply--closed", !canTake);
  supplyEl.replaceChildren(...FOREIGN_LETTERS.map((letter) =>
    (supply.includes(letter) ? _supplyTile(letter, canTake) : _emptyPlace())));
}

function _emptyPlace() {
  const place = document.createElement("div");
  place.className = "rack-gap";
  return place;
}

function _supplyTile(letter, canTake) {
  const points = getLetterPoints(letter);
  const tile = document.createElement("button");
  tile.type = "button";
  tile.className = "rack-tile";
  tile.classList.toggle("rack-tile--selected", letter === selected);
  tile.dataset.letter = letter;
  tile.disabled = !canTake;
  tile.draggable = canTake;
  tile.setAttribute("aria-label", TEXT.tile(letter, points));
  for (const [part, text] of [["letter", letter.toUpperCase()], ["points", String(points)]]) {
    const span = document.createElement("span");
    span.className = `rack-tile__${part}`;
    span.textContent = text;
    tile.append(span);
  }
  tile.addEventListener("click", () => {
    _select(selected === letter ? null : letter);
    if (selected) onSelect();
  });
  tile.addEventListener("dragstart", (e) => {
    e.dataTransfer.setData("text/plain", DRAG_PREFIX + letter);
    e.dataTransfer.effectAllowed = "move";
  });
  return tile;
}

function _select(letter) {
  selected = letter;
  supplyEl?.querySelectorAll(".rack-tile").forEach((tile) => {
    tile.classList.toggle("rack-tile--selected", tile.dataset.letter === letter);
  });
}

/** @returns {string|null} The chosen letter of the supply. */
export function getSelectedSupplyLetter() {
  return selected;
}

export function clearSupplySelection() {
  _select(null);
}

/** @returns {string|null} The letter, when what was dropped is a tile of the supply. */
export function draggedSupplyLetter(data) {
  return data.startsWith(DRAG_PREFIX) ? data.slice(DRAG_PREFIX.length) : null;
}

/** Whether a tile on the board can only come from the supply: no rack holds these letters. */
export function isFromSupply(letter, isBlank) {
  return !isBlank && FOREIGN_LETTERS.includes(letter);
}
