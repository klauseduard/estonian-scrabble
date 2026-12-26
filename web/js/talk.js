/**
 * What stands in the message window: messages, and the moves between them.
 *
 * Every item carries all that any of the three looks needs (talk.css): the
 * speaker's letter tile, the name, the text. Which look applies is only an
 * attribute of the table, so changing it does not touch the items.
 */

import { getLetterPoints } from "./constants.js?v=20261226u";

/** @type {Map<string, number>} The colour of each player, 1 to 4, by the order of appearance. */
const colours = new Map();

/** The class that gives a player's colour. It stays the same through a rematch. */
function _colourClass(name) {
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
  const tile = _element("span", "mini-tile", letter.toUpperCase());
  tile.setAttribute("aria-hidden", "true");
  return tile;
}

/** A quiet link that looks a played word up in Sõnaveeb, which knows inflected forms too. */
function _wordLink(className, word) {
  const link = _element("a", className);
  link.href = `https://sonaveeb.ee/search/unif/dlall/dsall/${encodeURIComponent(word.toLowerCase())}`;
  link.target = "_blank";
  link.rel = "noopener noreferrer";  /* the address of this page may hold the code of the room */
  link.title = "Otsi Sõnaveebist";
  return link;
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
    const link = _wordLink("word-link", piece);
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
  const item = _element("li", `msg ${_colourClass(name)}`);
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
 * Add a move to the story: the word in small tiles, what else came of it, the score.
 * @param {{name: string, word?: string, more?: string, others?: string[], score?: number}} move
 *   *others* are the words that stand in *more*
 */
export function addStoryMove(list, { name, word, more, others = [], score }) {
  const item = _element("li", `story-move ${_colourClass(name)}`);
  item.append(_nameTile(name), _element("b", "", name));
  if (word) {
    const tiles = _wordLink("story-move__word", word);
    tiles.setAttribute("aria-label", word.toUpperCase());
    /* A long word in smaller tiles, so that it stays in one line */
    const size = word.length > 10 ? 13 : word.length > 8 ? 15 : word.length > 6 ? 17 : 21;
    tiles.style.setProperty("--size", `${size}px`);
    tiles.append(...[...word].map(_tile));
    item.append(tiles);
    list.querySelector(".story-move--last")?.classList.remove("story-move--last");
    item.classList.add("story-move--last");
    item.classList.toggle("story-move--long", word.length > 10);
  }
  if (more) {
    const rest = _element("span", "story-move__more");
    rest.append(...linkWords(more, others));
    item.append(rest);
  }
  if (score !== undefined) item.append(_element("em", "", String(score)));
  list.append(item);
}

/** Whether the end of the list is in sight, so that it may move on with a new item. */
export function atEnd(list) {
  return list.scrollHeight - list.scrollTop - list.clientHeight < 40;
}
