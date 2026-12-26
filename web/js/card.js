/**
 * What the form game has besides the classic one: the card with the fourteen
 * cases and four forms of the verb, and the foreign letters that lie beside it for everybody.
 *
 * The card is also the control. The fields that the laid tiles
 * offer light up, and one of them is chosen; "Kinnita käik" claims that one.
 */

import { CARD_PARTS, getLetterPoints } from "./constants.js?v=20261226zc";

/** The four letters in the order of their places. */
const FOREIGN_LETTERS = ["f", "š", "z", "ž"];

/** What marks a dragged tile as one of the supply; a tile of the rack is dragged with its place. */
const DRAG_PREFIX = "supply:";

const TEXT = {
  card: "Ühine vormikaart",
  supply: "Võõrtähed laua kõrval",
  points: (n) => `${n} punkti`,
  takenBy: ({ name, mine, word }) => `${mine ? "sina märkisid" : `${name} märkis`} sõnaga ${word}`,
  tile: (letter, points) => `Võõrtäht ${letter.toUpperCase()}, ${points} punkti`,
  head: ["Vorm", "Küsimused", "Näide", "Punkte"],
};

/** Every form that has a field on the card, by its code. */
const FORMS = new Map(CARD_PARTS.flat().map((entry) => [entry.field, entry]));

/** @type {HTMLElement|null} */
let supplyEl = null;

/** @type {Map<string, HTMLButtonElement>} The field of each form. */
let fields = new Map();

/** @type {string|null} The letter of the supply that the next tap on the board will lay. */
let selected = null;

/** @type {(caseCode: string) => void} */
let onChoose = () => {};
/** @type {() => void} */
let onSelect = () => {};

export function fieldName(code) {
  return FORMS.get(code).name;
}

/** The genitive of the name. */
export function fieldOf(code) {
  return FORMS.get(code).of;
}

function _capital(text) {
  return text[0].toUpperCase() + text.slice(1);
}

/** The table of the help window, from the same numbers as the card. */
export function drawFormTable(table) {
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
  table.append(...CARD_PARTS.flat().map((entry) =>
    row("td", [entry.name, entry.ask, entry.example, String(entry.points)])));
}

/**
 * Draw the empty card and the places of the supply.
 * @param {HTMLElement} container
 * @param {object} callbacks
 * @param {(caseCode: string) => void} callbacks.onChoose - a tap on a field that is offered
 * @param {() => void} callbacks.onSelect - a tile of the supply is chosen
 */
export function initCard(container, callbacks) {
  ({ onChoose, onSelect } = callbacks);
  selected = null;
  fields = new Map();
  const card = document.createElement("div");
  card.className = "card";
  card.setAttribute("role", "group");
  card.setAttribute("aria-label", TEXT.card);
  for (const part of CARD_PARTS) {
    const row = document.createElement("div");
    row.className = "card__part";
    row.style.flexGrow = String(part.length);
    for (const entry of part) {
      const field = document.createElement("button");
      field.type = "button";
      field.className = "card__field";
      field.style.setProperty("--letters", String(Math.max(3, entry.label.length)));
      field.addEventListener("click", () => onChoose(entry.field));
      fields.set(entry.field, field);
      row.append(field);
    }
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
 * @param {Record<string, {name: string, mine: boolean, colour: string, word: string}>} state.taken -
 *   who has claimed which field; the colour is a class
 * @param {{field: string}[]} state.offers
 * @param {string|null} state.chosen - the field that will be claimed with the move
 * @param {boolean} state.canTake - whether the player may take a letter of the supply now
 */
export function updateCard({ supply, taken, offers, chosen, canTake }) {
  const offered = new Set(offers.map((offer) => offer.field));
  for (const [code, field] of fields) {
    const { label, name, ask, hint = ask, points } = FORMS.get(code);
    const claim = taken[code];
    const isOffered = offered.has(code);
    const isChosen = isOffered && code === chosen;
    field.className = `card__field ${claim ? `card__field--taken ${claim.colour}` : ""}`;
    field.classList.toggle("card__field--offered", isOffered);
    field.classList.toggle("card__field--chosen", isChosen);
    field.setAttribute("aria-pressed", String(isChosen));
    /* Not "disabled": the tooltip must work on every field */
    field.setAttribute("aria-disabled", String(!isOffered));
    field.tabIndex = isOffered ? 0 : -1;
    /* The tile of whoever took the field, with the ending where a tile has its points */
    field.replaceChildren(...(claim ? [_part("card__who", claim.name[0].toUpperCase()), _part("card__ending", label)] : [label]));
    field.title = `${_capital(name)} (${hint}): ${claim ? TEXT.takenBy(claim) : TEXT.points(points)}`;
    field.setAttribute("aria-label", field.title);
  }

  if (!canTake || !supply.includes(selected)) selected = null;
  supplyEl.classList.toggle("supply--closed", !canTake);
  supplyEl.replaceChildren(...FOREIGN_LETTERS.map((letter) =>
    (supply.includes(letter) ? _supplyTile(letter, canTake) : _emptyPlace())));
}

function _part(className, text) {
  const part = document.createElement("span");
  part.className = className;
  part.textContent = text;
  return part;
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
