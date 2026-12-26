/**
 * Game constants — premium square positions and letter data.
 * Ported from game/constants.py.
 */

/** @type {Record<string, {count: number, points: number}>} */
export const LETTER_DISTRIBUTION = {
  a: { count: 10, points: 1 },
  e: { count: 9, points: 1 },
  i: { count: 9, points: 1 },
  o: { count: 5, points: 1 },
  u: { count: 5, points: 1 },
  s: { count: 8, points: 1 },
  t: { count: 7, points: 1 },
  k: { count: 5, points: 1 },
  l: { count: 5, points: 1 },
  d: { count: 4, points: 2 },
  m: { count: 4, points: 2 },
  n: { count: 4, points: 2 },
  r: { count: 2, points: 2 },
  g: { count: 2, points: 3 },
  v: { count: 2, points: 3 },
  b: { count: 1, points: 4 },
  h: { count: 2, points: 4 },
  j: { count: 2, points: 4 },
  p: { count: 2, points: 4 },
  "\u00f5": { count: 2, points: 4 },
  "\u00e4": { count: 2, points: 5 },
  "\u00fc": { count: 2, points: 5 },
  "\u00f6": { count: 2, points: 6 },
  f: { count: 1, points: 8 },
  "\u0161": { count: 1, points: 10 },
  z: { count: 1, points: 10 },
  "\u017e": { count: 1, points: 10 },
  _: { count: 2, points: 0 },
};

/**
 * Get point value for a letter.
 * @param {string} letter
 * @returns {number}
 */
export function getLetterPoints(letter) {
  if (!letter || letter === "_") return 0;
  const entry = LETTER_DISTRIBUTION[letter.toLowerCase()];
  return entry ? entry.points : 0;
}

/** All Estonian letters for the blank tile picker. */
export const ESTONIAN_LETTERS = [
  "A", "B", "D", "E", "F", "G", "H", "I", "J", "K", "L", "M",
  "N", "O", "P", "R", "S", "\u0160", "Z", "\u017d", "T", "U", "V",
  "\u00d5", "\u00c4", "\u00d6", "\u00dc",
];

/**
 * The fields of the two cards of the form game, in the parts in which they stand
 * there. The points are those of game/form_card.py, and a test compares the two.
 * "of" stands in a sentence such as "15 kaasaütleva käände eest". "ask" has the
 * questions of a case, or the same form of *tegema*; for the table in the help
 * window. The tooltip of a form of the verb shows examples instead ("hint").
 */
export const CASE_PARTS = [
  [
    { field: "n", points: 5, label: "nim", name: "nimetav", of: "nimetava käände",
      ask: "kes? mis?", example: "KASS" },
    { field: "g", points: 5, label: "om", name: "omastav", of: "omastava käände",
      ask: "kelle? mille?", example: "LEIVA" },
    { field: "p", points: 5, label: "os", name: "osastav", of: "osastava käände",
      ask: "keda? mida?", example: "VETT" },
  ],
  [
    { field: "ill", points: 10, label: "-sse", name: "sisseütlev", of: "sisseütleva käände",
      ask: "kellesse? millesse? kuhu?", example: "KOTISSE, JÕKKE" },
    { field: "in", points: 10, label: "-s", name: "seesütlev", of: "seesütleva käände",
      ask: "kelles? milles? kus?", example: "METSAS" },
    { field: "el", points: 15, label: "-st", name: "seestütlev", of: "seestütleva käände",
      ask: "kellest? millest? kust?", example: "LINNAST" },
  ],
  [
    { field: "all", points: 15, label: "-le", name: "alaleütlev", of: "alaleütleva käände",
      ask: "kellele? millele? kuhu?", example: "LASTELE" },
    { field: "ad", points: 10, label: "-l", name: "alalütlev", of: "alalütleva käände",
      ask: "kellel? millel? kus?", example: "SUVEL" },
    { field: "abl", points: 15, label: "-lt", name: "alaltütlev", of: "alaltütleva käände",
      ask: "kellelt? millelt? kust?", example: "TURULT" },
  ],
  [
    { field: "tr", points: 15, label: "-ks", name: "saav", of: "saava käände",
      ask: "kelleks? milleks?", example: "KEVADEKS" },
    { field: "ter", points: 15, label: "-ni", name: "rajav", of: "rajava käände",
      ask: "kelleni? milleni?", example: "PÕLVENI" },
    { field: "es", points: 15, label: "-na", name: "olev", of: "oleva käände",
      ask: "kellena? millena?", example: "LAPSENA" },
    { field: "ab", points: 15, label: "-ta", name: "ilmaütlev", of: "ilmaütleva käände",
      ask: "kelleta? milleta?", example: "MÜTSITA" },
    { field: "kom", points: 15, label: "-ga", name: "kaasaütlev", of: "kaasaütleva käände",
      ask: "kellega? millega?", example: "RATTAGA" },
  ],
];

export const VERB_PARTS = [
  [
    { field: "1sg", points: 10, label: "-n", name: "oleviku mina-vorm", of: "oleviku mina-vormi",
      ask: "ma teen", hint: "nt LOEN, TEAN", example: "NÄEN" },
    { field: "2sg", points: 10, label: "-d", name: "oleviku sina-vorm", of: "oleviku sina-vormi",
      ask: "sa teed", hint: "nt LOED, TEAD", example: "KUULAD" },
    { field: "3sg", points: 10, label: "-b", name: "oleviku tema-vorm", of: "oleviku tema-vormi",
      ask: "ta teeb", hint: "nt LOEB, TEAB", example: "KÜPSETAB" },
  ],
  [
    { field: "1pl", points: 15, label: "-me", name: "oleviku meie-vorm", of: "oleviku meie-vormi",
      ask: "me teeme", hint: "nt LOEME, TEAME", example: "SÕIDAME" },
    { field: "2pl", points: 15, label: "-te", name: "oleviku teie-vorm", of: "oleviku teie-vormi",
      ask: "te teete", hint: "nt LOETE, TEATE", example: "KIRJUTATE" },
    { field: "3pl", points: 15, label: "-vad", name: "oleviku nemad-vorm", of: "oleviku nemad-vormi",
      ask: "nad teevad", hint: "nt LOEVAD, TEAVAD", example: "NAERAVAD" },
  ],
  [
    { field: "past", points: 10, label: "-sin", name: "lihtminevik", of: "lihtmineviku",
      ask: "tegin, tegi, tehti", hint: "nt LUGESIN, TULI, LOETI", example: "MÄNGISIN" },
    { field: "impersonal", points: 15, label: "-takse", name: "umbisikuline vorm", of: "umbisikulise vormi",
      ask: "tehakse, tehti, tehtagu", hint: "nt LOETAKSE, LOETI, LOETAGU", example: "OODATAKSE" },
    { field: "imperative", points: 5, label: "-ge", name: "käskiv kõneviis", of: "käskiva kõneviisi",
      ask: "tee, tehke, tehku", hint: "nt LOE, LUGEGE, LUGEGU", example: "TULGE" },
    { field: "conditional", points: 15, label: "-ksin", name: "tingiv kõneviis", of: "tingiva kõneviisi",
      ask: "teeks, teeksin, tehtaks", hint: "nt LOEKS, LOEKSIN, LOETAKS", example: "TAHAKSIN" },
  ],
  [
    { field: "supine", points: 15, label: "-ma", name: "ma-tegevusnimi", of: "ma-tegevusnime",
      ask: "tegema, tegemas, tegemata", hint: "nt LUGEMA, LUGEMAS, LUGEMATA", example: "UJUMAS" },
    { field: "da", points: 15, label: "-da", name: "da-tegevusnimi", of: "da-tegevusnime",
      ask: "teha", hint: "nt LUGEDA, TULLA", example: "MAGADA" },
    { field: "des", points: 15, label: "-des", name: "des-vorm", of: "des-vormi",
      ask: "tehes", hint: "nt LUGEDES, TULLES", example: "LAULDES" },
    { field: "participle", points: 10, label: "-nud", name: "kesksõna", of: "kesksõna",
      ask: "tegev, tehtav, teinud, tehtud", hint: "nt LUGEV, LOETAV, LUGENUD, LOETUD", example: "JOOKSNUD" },
  ],
];

/** Triple Word Score positions — Set of "row,col" strings. */
export const TRIPLE_WORD_SCORE = new Set([
  "0,0", "0,7", "0,14",
  "7,0", "7,14",
  "14,0", "14,7", "14,14",
]);

/** Double Word Score positions. */
export const DOUBLE_WORD_SCORE = new Set([
  "1,1", "1,13",
  "2,2", "2,12",
  "3,3", "3,11",
  "4,4", "4,10",
  "10,4", "10,10",
  "11,3", "11,11",
  "12,2", "12,12",
  "13,1", "13,13",
  "7,7",
]);

/** Triple Letter Score positions. */
export const TRIPLE_LETTER_SCORE = new Set([
  "1,5", "1,9",
  "5,1", "5,5", "5,9", "5,13",
  "9,1", "9,5", "9,9", "9,13",
  "13,5", "13,9",
]);

/** Double Letter Score positions. */
export const DOUBLE_LETTER_SCORE = new Set([
  "0,3", "0,11",
  "2,6", "2,8",
  "3,0", "3,7", "3,14",
  "6,2", "6,6", "6,8", "6,12",
  "7,3", "7,11",
  "8,2", "8,6", "8,8", "8,12",
  "11,0", "11,7", "11,14",
  "12,6", "12,8",
  "14,3", "14,11",
]);

/**
 * Estonian display labels for premium squares.
 * Matches the desktop (Pygame) UI: S = sõna, T = täht.
 */
export const PREMIUM_LABELS = {
  TW: "3×S",
  DW: "2×S",
  TL: "3×T",
  DL: "2×T",
};

/** Estonian premium square descriptions for screen readers. */
export const PREMIUM_DESCRIPTIONS = {
  TW: "kolmekordne sõna",
  DW: "kahekordne sõna",
  TL: "kolmekordne täht",
  DL: "kahekordne täht",
};

/**
 * Get the premium type for a board position.
 * @param {number} row
 * @param {number} col
 * @returns {"TW"|"DW"|"TL"|"DL"|null}
 */
export function getPremiumType(row, col) {
  const key = `${row},${col}`;
  if (TRIPLE_WORD_SCORE.has(key)) return "TW";
  if (DOUBLE_WORD_SCORE.has(key)) return "DW";
  if (TRIPLE_LETTER_SCORE.has(key)) return "TL";
  if (DOUBLE_LETTER_SCORE.has(key)) return "DL";
  return null;
}
