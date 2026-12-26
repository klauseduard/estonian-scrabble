/**
 * The paper slip that tells of which words a played word can be a form.
 *
 * The game knows only the letters. "VÄIL" is *väil*, and also the adessive of
 * *väi*, so the slip lists every reading and chooses none.
 */

import { describeReadings } from "./forms.js?v=20261226za";

const TEXT = {
  slip: (word) => `Mis sõna on ${word}?`,
  openSlip: "Vaata, mis sõna see on ja mis vormis",
  openDictionary: "Otsi Sõnaveebist",
  openLemma: "Ava Sõnaveebis",
};

/** @type {Map<string, {lemma: string, code: string}[]>} What the server told about the played words. */
const played = new Map();

/** @type {HTMLElement} */
const slip = document.getElementById("word-slip");

/** @type {string|null} The word whose slip was shown last. */
let shown = null;

/** @type {string|null} The word whose slip was open when the finger came down: by the time of the click the tap has closed it. */
let shownAtPress = null;

addEventListener("pointerdown", () => { shownAtPress = isSlipOpen() ? shown : null; }, true);

export function isSlipOpen() {
  return Boolean(slip.showPopover) && slip.matches(":popover-open");
}

/** A link to a word in Sõnaveeb, which knows inflected forms too. */
function _outwardLink(word) {
  const link = document.createElement("a");
  link.href = `https://sonaveeb.ee/search/unif/dlall/dsall/${encodeURIComponent(word.toLowerCase())}`;
  link.target = "_blank";
  link.rel = "noopener noreferrer";  /* the address of this page may hold the code of the room */
  return link;
}

/** Keep the readings that come with the words of a move. */
export function learnForms(words) {
  for (const { word, forms } of words) if (forms?.length) played.set(word, forms);
}

/**
 * A quiet link on a played word. A tap opens the slip with its forms (app.js);
 * where that is not possible, the link leads to the word in Sõnaveeb.
 */
export function wordLink(className, word) {
  const link = _outwardLink(word);
  link.className = className;
  link.dataset.word = word.toUpperCase();
  link.title = played.has(link.dataset.word) ? TEXT.openSlip : TEXT.openDictionary;
  return link;
}

/**
 * Show the slip beside a word, or close it when it belongs to this word already.
 * @param {HTMLElement} anchor - the word that was tapped
 * @returns {boolean} false when nothing is known about it, or this browser is too old
 */
export function toggleSlip(anchor) {
  const { word } = anchor.dataset;
  if (!slip.showPopover || !played.has(word)) return false;
  const wasShown = shownAtPress === word || (isSlipOpen() && shown === word);
  shownAtPress = null;
  if (wasShown) {
    hideSlip();
    return true;
  }

  const title = document.createElement("p");
  title.className = "slip__word";
  title.textContent = word;
  const list = document.createElement("ul");
  list.append(...describeReadings(played.get(word)).map(({ lemma, forms }) => {
    const link = _outwardLink(lemma);
    link.textContent = lemma;
    link.title = TEXT.openLemma;
    const row = document.createElement("li");
    row.append(link, `: ${forms}`);
    return row;
  }));
  slip.replaceChildren(title, list);
  slip.setAttribute("aria-label", TEXT.slip(word));
  slip.showPopover({ source: anchor });
  shown = word;
  _putBeside(anchor.getBoundingClientRect());
  return true;
}

/** Under the word, or over it when there is no room, and never outside the window. */
function _putBeside(word) {
  const gap = 6;
  const { width, height } = slip.getBoundingClientRect();
  const under = word.bottom + gap;
  const top = under + height <= innerHeight - gap ? under : word.top - gap - height;
  slip.style.left = `${Math.max(gap, Math.min(word.left, innerWidth - width - gap))}px`;
  slip.style.top = `${Math.max(gap, top)}px`;
}

export function hideSlip() {
  if (isSlipOpen()) slip.hidePopover();
}
