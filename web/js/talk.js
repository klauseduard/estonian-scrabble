/**
 * What stands in the message window: messages, and the moves between them.
 *
 * Every item carries all that any of the three looks needs (talk.css): the
 * speaker's letter tile, the name, the text. Which look applies is only an
 * attribute of the table, so changing it does not touch the items.
 */

import { getLetterPoints } from "./constants.js?v=20261227v";
import { wordLink } from "./slip.js?v=20261227v";

/** @type {Map<string, number>} The colour of each player, 1 to 4, by the order of appearance. */
const colours = new Map();

/** The class that gives a player's colour. It stays the same through a rematch. */
export function colourClass(name) {
  if (!colours.has(name)) colours.set(name, (colours.size % 4) + 1);
  return `who-${colours.get(name)}`;
}

function _element(tag, className, text) {
  const element = document.createElement(tag);
  element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function _tile(letter) {
  const tile = _element("span", "tile mini-tile", letter.toUpperCase());
  tile.setAttribute("aria-hidden", "true");
  return tile;
}

/**
 * The text in pieces, with a link in place of each of the words.
 * @param {string} text - holds the words in capitals
 * @param {string[]} words
 * @returns {(string|HTMLElement)[]}
 */
export function linkWords(text, words) {
  if (words.length === 0) return [text];
  const capitals = words.map((word) => word.toUpperCase());
  const pattern = new RegExp(`(?<!\\p{L})(${[...new Set(capitals)].join("|")})(?!\\p{L})`, "u");
  return text.split(pattern).filter(Boolean).map((piece) => {
    if (!capitals.includes(piece)) return piece;
    const link = wordLink("word-link", piece);
    link.textContent = piece;
    return link;
  });
}

/** The first letter of a player's name as a tile, for the look "Klotsid". */
function _nameTile(name) {
  const tile = _tile(name[0]);
  const points = getLetterPoints(name[0].toLowerCase());
  if (points) tile.append(_element("sub", "", String(points)));
  return tile;
}

/** Add a message of a player, or of the game when *name* is null. */
export function addMessage(list, name, text) {
  if (name === null) {
    list.append(_element("li", "by-game", text));
    return list.lastElementChild;
  }
  const item = _element("li", `msg ${colourClass(name)}`);
  /* Several messages in a row belong together: the name stands at the first */
  if (list.lastElementChild?.dataset.name === name) item.classList.add("msg--more");
  item.dataset.name = name;
  item.append(_nameTile(name), _element("b", "msg__name", name), _element("span", "msg__text", text));
  list.append(item);
  return item;
}

/**
 * When each symbol of a message is typed, in milliseconds: uneven, with a short
 * pause between words, at about ten symbols a second, as a fast typist does it.
 * Only the longest messages come a little faster, at about thirteen.
 * @param {string} text
 * @returns {number[]}
 */
export function typingTimes(text) {
  const symbols = [...text];
  const long = Math.min(1, Math.max(0, (symbols.length - 20) / 80));
  const pace = 95 - 25 * long;
  let at = 0;
  return symbols.map((symbol) => {
    const time = at;
    at += pace * (0.6 + 0.8 * Math.random()) * (symbol === " " ? 1.5 : 1);
    return time;
  });
}

/**
 * Let the text of a message appear symbol by symbol. The whole text keeps its
 * place from the start, so that no line jumps.
 * @param {HTMLElement} item - as addMessage returned it
 * @param {number[]} times - when each symbol appears
 * @returns {() => void} shows the whole text at once
 */
export function typeMessage(item, times) {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return () => {};
  const box = item.querySelector(".msg__text");
  const text = box.textContent;
  const symbols = [...text];
  const written = document.createTextNode("");
  const rest = _element("span", "msg__rest");
  box.replaceChildren(written, rest);
  const start = performance.now();
  let count = 0;
  const step = (now) => {
    while (count < symbols.length && times[count] <= now - start) count++;
    if (count === symbols.length) {
      box.textContent = text;
      return;
    }
    written.data = symbols.slice(0, count).join("");
    rest.textContent = symbols.slice(count).join("");
    requestAnimationFrame(step);
  };
  step(start);
  return () => {
    count = symbols.length;
    box.textContent = text;
  };
}

/**
 * Add a move to the story: its words in small tiles, what else there is to say, the score.
 * @param {{name: string, words?: string[], more?: string, score?: number}} move - the longest word first
 */
export function addStoryMove(list, { name, label = name, seat, words = [], more, score }) {
  const item = _element("li", `story-move ${colourClass(name)}`);
  item.style.setProperty("--seat", String(seat + 1));  /* its column on the score sheet */
  const speaker = _element("b", "", label);
  speaker.title = name;
  item.append(_nameTile(name), speaker);
  if (words.length > 0) {
    const all = _element("span", "story-move__words");
    all.style.setProperty("--letters", String(words[0].length));  /* a long word gets smaller tiles (talk.css) */
    all.append(...words.map((word) => {
      const tiles = wordLink("story-move__word", word);
      tiles.setAttribute("aria-label", word.toUpperCase());
      tiles.append(...[...word].map(_tile));
      return tiles;
    }));
    item.append(all);
    list.querySelector(".story-move--last")?.classList.remove("story-move--last");
    item.classList.add("story-move--last");
  }
  if (more) item.append(_element("span", "story-move__more", more));
  if (score !== undefined) item.append(_element("em", "", String(score)));
  list.append(item);
}

/** Whether the end of the list is in sight, so that it may move on with a new item. */
export function atEnd(list) {
  return list.scrollHeight - list.scrollTop - list.clientHeight < 40;
}
