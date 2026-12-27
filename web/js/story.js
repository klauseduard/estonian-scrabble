/**
 * Moves and events as text, for the line above the rack, the cells of the
 * players, the list of moves and the message box. Nothing here needs the page,
 * so tests/page/ tries it without a browser.
 */

import { fieldName, fieldOf } from "./card.js?v=20261227o";
import { eitherOf } from "./forms.js?v=20261227o";

/** "A", "A ja B", "A, B ja C" */
export function listOf(words) {
  return words.length < 2 ? words.join() : `${words.slice(0, -1).join(", ")} ja ${words.at(-1)}`;
}

/** "alalütlev (väi)": the form, and its word when the letters can be a form of several. */
export function fieldText({ field, lemmas }) {
  return fieldName(field) + (lemmas.length ? ` (${eitherOf(lemmas)})` : "");
}

/**
 * All kinds of moves that server/app.py records. `short` follows the name of
 * the player, and `sentence` holds it. *kind* is the kind of the game: in
 * Doomino a tile can hold two letters, so the text speaks of tiles.
 */
const MOVES = {
  word: {
    short: (move) => `${_wordsOf(move)} ${move.total_score}`,
    sentence: (move) =>
      `${move.player_name} pani lauale ${_wordsOf(move)} — ${move.total_score}\u00a0punkti${_extraText(move)}`,
  },
  pass: {
    short: () => "jättis vahele",
    sentence: (move) => `${move.timeout ? "Aeg sai otsa — " : ""}${move.player_name} jättis käigu vahele`,
  },
  exchange: {
    short: (move, kind) => _exchanged(move.tile_count, kind),
    sentence: (move, kind) => `${move.player_name} ${_exchanged(move.tile_count, kind)}`,
  },
  challenge_accepted: {
    short: () => "võttis käigu tagasi",
    sentence: (move) => `${move.challenged} võttis käigu tagasi`,
  },
};

/** One sentence about a move. */
export function moveText(move, kind) {
  return MOVES[move.action].sentence(move, kind);
}

/** What a player did in a few words, for the places where the name stands before it. */
export function shortMoveText(move, kind) {
  return MOVES[move.action].short(move, kind);
}

/** What the message box says about events that are not moves, or that take one back. */
export const EVENTS = {
  disconnected: ({ player_name: name }) => `${name} katkestas ühenduse`,
  reconnected: ({ player_name: name }) => `${name} ühines uuesti`,
  /* The results of a challenge; the chat tells the others, when nobody answered it */
  accepted: ({ challenged }) => `${challenged} võttis käigu tagasi`,
  refused: ({ challenged }) => `${challenged} keeldus käiku tagasi võtmast`,
  withdrawn: ({ challenger }) => `${challenger} loobus vaidlustamisest`,
};

/**
 * The parts of a move in the list of moves.
 * @returns {{name: string, more: string, word?: string, others?: string[], score?: number}}
 */
export function storyOf(move, kind) {
  const hint = move.hint ? "(küsis vihjet)" : "";
  if (move.action !== "word") {
    const late = move.timeout ? "(aeg sai otsa)" : "";
    const more = [shortMoveText(move, kind), late, hint].filter(Boolean).join(" ");
    return { name: move.challenged ?? move.player_name, more };
  }
  /* The longest word is the one that the player meant; the others came of it */
  const words = move.words.map((entry) => entry.word);
  const main = words.reduce((best, word) => (word.length > best.length ? word : best));
  words.splice(words.indexOf(main), 1);
  const came = [
    ...(words.length ? [`+ ${words.join(", ").toUpperCase()}`] : []),
    ...(move.bonus ? [`+${move.bonus}`] : []),
  ];
  const marked = move.claim ? fieldText(move.claim) : "";
  const more = [
    ...came,
    marked && came.length ? `· ${marked}` : marked,
    ...(move.forced ? ["⚠"] : []),
    hint,
  ].filter(Boolean).join(" ");
  return { name: move.player_name, word: main, more, others: words, score: move.total_score };
}

/** The last move of each player that still counts, by seat; the server has the same rule for its own use. */
export function lastMoves(history) {
  const moves = [];
  for (const move of history) {
    if (move.action === "challenge_accepted") moves.pop();  /* the move before it was taken back */
    else moves.push(move);
  }
  return new Map(moves.map((move) => [move.seat, move]));
}

function _wordsOf(move) {
  return move.words.map((entry) => entry.word.toUpperCase()).join(", ");
}

function _exchanged(count, kind) {
  const [one, some] = kind === "domino" ? ["klotsi", "klotsi"] : ["tähe", "tähte"];
  return `vahetas ${count === 1 ? `ühe ${one}` : `${count} ${some}`}`;
}

/** ", neist 50 kõigi seitsme tähe eest ja 15 kaasaütleva käände eest": what a move brought besides its words. */
function _extraText({ bonus, claim }) {
  if (!claim) return bonus ? `, neist ${bonus} lisapunkti` : "";
  const { field, points, lemmas } = claim;
  return `, neist ${listOf([
    ...(bonus ? [`${bonus} kõigi seitsme tähe eest`] : []),
    `${points} ${fieldOf(field)} eest${lemmas.length ? ` (${eitherOf(lemmas)})` : ""}`,
  ])}`;
}
