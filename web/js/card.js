/**
 * What the form game has besides the classic one: a card with the fourteen cases,
 * a card with fourteen forms of the verb, and the foreign letters that lie beside
 * them for everybody.
 *
 * The cards are also the control. The fields that the laid tiles offer are ringed,
 * and one of them is chosen; "Kinnita käik" claims that one. In a wide window both
 * cards are always in sight. On a phone they open over the board (card.css), and a
 * bar over the rack shows only the forms that fit.
 */

import { CASE_PARTS, VERB_PARTS, getLetterPoints } from "./constants.js?v=20261227y";
import { tileFace } from "./tile.js?v=20261227y";

/** The four letters in the order of their places. */
const FOREIGN_LETTERS = ["f", "š", "z", "ž"];

/** What marks a dragged tile as one of the supply; a tile of the rack is dragged with its place. */
const DRAG_PREFIX = "supply:";

const TEXT = {
  cases: "Käänded",
  verb: "Pöörded",
  open: "Vormid",
  close: "Sulge",
  supply: "Võõrtähed laua kõrval",
  points: (n) => `${n} punkti`,
  takenBy: ({ name, mine, word }) => `${mine ? "sina märkisid" : `${name} märkis`} sõnaga ${word}`,
  tile: (letter, points) => `Võõrtäht ${letter.toUpperCase()}, ${points} punkti`,
  headOfCases: ["Kääne", "Küsimused", "Näide", "Punkte"],
  headOfVerb: ["Vorm", "Sõna TEGEMA", "Näide", "Punkte"],
};

/** Every form that has a field on the card, by its code. */
const FORMS = new Map([...CASE_PARTS, ...VERB_PARTS].flat().map((entry) => [entry.field, entry]));

/** @type {HTMLElement|null} */
let supplyEl = null;

/** @type {Map<string, HTMLButtonElement>} The field of each form. */
let fields = new Map();

/** @type {HTMLElement|null} Both cards; on a phone a sheet over the board. */
let cardsEl = null;

/** @type {HTMLElement|null} The bar over the rack of a phone. */
let barEl = null;

/** @type {string|null} The letter of the supply that the next tap on the board will lay. */
let selected = null;

/** @type {(code: string) => void} */
let onChoose = () => {};
/** @type {() => void} */
let onSelect = () => {};

const CARDS_ICON =
  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" aria-hidden="true">' +
  '<rect x="3.5" y="4" width="17" height="7" rx="1"/><rect x="3.5" y="13" width="17" height="7" rx="1"/>' +
  '<path d="M9.2 4v7M14.8 4v7M9.2 13v7M14.8 13v7"/></svg>';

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

/** A table of the help window, from the same numbers as the card. */
function _drawTable(table, head, parts) {
  const row = (tag, texts) => {
    const tr = document.createElement("tr");
    tr.append(...texts.map((text) => {
      const cell = document.createElement(tag);
      cell.textContent = text;
      return cell;
    }));
    return tr;
  };
  table.replaceChildren(row("th", head), ...parts.flat().map((entry) =>
    row("td", [entry.name, entry.ask, entry.example, String(entry.points)])));
}

export function drawFormTables(casesTable, verbTable) {
  _drawTable(casesTable, TEXT.headOfCases, CASE_PARTS);
  _drawTable(verbTable, TEXT.headOfVerb, VERB_PARTS);
}

/** A paper card with an empty field for each of its forms. */
function _drawCard(kind, name, parts) {
  const card = document.createElement("div");
  card.className = `card card--${kind}`;
  card.setAttribute("role", "group");
  card.setAttribute("aria-label", name);
  for (const part of parts) {
    const row = document.createElement("div");
    row.className = "card__part";
    row.style.flexGrow = String(part.length);
    for (const entry of part) {
      const field = document.createElement("button");
      field.type = "button";
      field.className = "card__field";
      field.addEventListener("click", () => onChoose(entry.field));
      fields.set(entry.field, field);
      row.append(field);
    }
    card.append(row);
  }
  return card;
}

function _button(className, label, onClick) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = className;
  button.append(label);
  button.addEventListener("click", onClick);
  return button;
}

/**
 * Draw the empty cards, the bar of a phone and the places of the supply.
 * @param {HTMLElement} container
 * @param {object} callbacks
 * @param {(code: string) => void} callbacks.onChoose - a tap on a form that is offered
 * @param {() => void} callbacks.onSelect - a tile of the supply is chosen
 * @param {() => void} callbacks.onOpen - the player of a phone wants to see the cards
 * @param {() => void} callbacks.onClose
 */
export function initCard(container, callbacks) {
  ({ onChoose, onSelect } = callbacks);
  selected = null;
  fields = new Map();

  cardsEl = document.createElement("div");
  cardsEl.className = "cards";
  cardsEl.id = "form-cards";
  const close = _button("cards__close", "✕", callbacks.onClose);
  close.setAttribute("aria-label", TEXT.close);
  const title = (name) => {
    const heading = document.createElement("h3");
    heading.className = "cards__title";
    heading.textContent = name;
    return heading;
  };
  cardsEl.append(
    close,
    title(TEXT.cases), _drawCard("cases", TEXT.cases, CASE_PARTS),
    title(TEXT.verb), _drawCard("verb", TEXT.verb, VERB_PARTS)
  );

  barEl = document.createElement("div");
  barEl.className = "forms-bar";
  const label = _part("forms-bar__label", TEXT.open);
  const open = _button("forms-bar__open", label, callbacks.onOpen);
  open.insertAdjacentHTML("afterbegin", CARDS_ICON);
  open.setAttribute("aria-label", TEXT.open);
  open.setAttribute("aria-controls", cardsEl.id);
  open.setAttribute("aria-expanded", "false");
  barEl.append(open, _part("forms-bar__fit", ""));

  supplyEl = document.createElement("div");
  supplyEl.className = "supply";
  supplyEl.setAttribute("role", "group");
  supplyEl.setAttribute("aria-label", TEXT.supply);
  supplyEl.title = TEXT.supply;
  container.replaceChildren(barEl, cardsEl, supplyEl);
}

/** Open or close the cards of a phone; in a wide window they are always there. */
export function showCards(open) {
  cardsEl?.classList.toggle("cards--open", open);
  barEl?.querySelector(".forms-bar__open").setAttribute("aria-expanded", String(open));
}

/** The forms that fit, as buttons in the bar of a phone. */
function _drawFitting(offers, chosen) {
  barEl.classList.toggle("forms-bar--fits", offers.length > 0);
  barEl.querySelector(".forms-bar__fit").replaceChildren(...offers.map(({ field }) => {
    const button = _button("forms-bar__form", FORMS.get(field).label, () => onChoose(field));
    button.setAttribute("aria-pressed", String(field === chosen));
    button.setAttribute("aria-label", fields.get(field).title);
    return button;
  }));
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

  _drawFitting(offers, chosen);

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
  tile.className = "tile rack-tile";
  tile.classList.toggle("rack-tile--selected", letter === selected);
  tile.dataset.letter = letter;
  tile.disabled = !canTake;
  tile.draggable = canTake;
  tile.setAttribute("aria-label", TEXT.tile(letter, points));
  tile.append(...tileFace(letter, points));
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

/** The player takes this letter back from the board, and it is the chosen one again. */
export function chooseReturningLetter(letter) {
  _select(letter);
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
