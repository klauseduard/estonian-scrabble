/**
 * The names of the forms of a word, by Vabamorf's codes (game/forms.py), and how
 * several of them stand in one line. The names of the cases are those of the card
 * (constants.js). A test sees to it that no code of the game lacks a name.
 */

import { CASE_GROUPS } from "./constants.js?v=20261226za";

const FORM_NAMES = {
  adt: "lühike sisseütlev",
  n: "olevik (ma)",
  d: "olevik (sa)",
  b: "olevik (ta)",
  me: "olevik (me)",
  te: "olevik (te)",
  vad: "olevik (nad)",
  takse: "olevik (umbisikuline)",
  ta: "oleviku eitav vorm (umbisikuline)",
  sin: "lihtminevik (ma)",
  sid: "lihtminevik (sa, nad)",
  s: "lihtminevik (ta)",
  sime: "lihtminevik (me)",
  site: "lihtminevik (te)",
  ti: "lihtminevik (umbisikuline)",
  o: "käskiv kõneviis (sa)",
  gu: "käskiv kõneviis (ta, nad)",
  gem: "käskiv kõneviis (me)",
  ge: "käskiv kõneviis (te)",
  tagu: "käskiv kõneviis (umbisikuline)",
  ks: "tingiv kõneviis",
  ksin: "tingiv kõneviis (ma)",
  ksid: "tingiv kõneviis (sa, nad)",
  ksime: "tingiv kõneviis (me)",
  ksite: "tingiv kõneviis (te)",
  taks: "tingiv kõneviis (umbisikuline)",
  nuks: "tingiva kõneviisi minevik",
  nuksin: "tingiva kõneviisi minevik (ma)",
  nuksid: "tingiva kõneviisi minevik (sa, nad)",
  nuksime: "tingiva kõneviisi minevik (me)",
  nuksite: "tingiva kõneviisi minevik (te)",
  tuks: "tingiva kõneviisi minevik (umbisikuline)",
  vat: "kaudne kõneviis",
  tavat: "kaudne kõneviis (umbisikuline)",
  nuvat: "kaudse kõneviisi minevik",
  tuvat: "kaudse kõneviisi minevik (umbisikuline)",
  ma: "ma-tegevusnimi",
  mas: "mas-vorm",
  mast: "mast-vorm",
  mata: "mata-vorm",
  maks: "maks-vorm",
  tama: "tama-vorm",
  da: "da-tegevusnimi",
  des: "des-vorm",
  v: "v-kesksõna",
  tav: "tav-kesksõna",
  nud: "nud-kesksõna",
  tud: "tud-kesksõna",
  neg: "eitussõna",
  "neg o": "oleviku eitav vorm",
  "neg ge": "käskiva kõneviisi eitav vorm (te)",
  "neg gem": "käskiva kõneviisi eitav vorm (me)",
  "neg me": "käskiva kõneviisi eitav vorm (me)",
  "neg gu": "käskiva kõneviisi eitav vorm (ta, nad)",
  "neg ks": "tingiva kõneviisi eitav vorm",
  "neg nud": "lihtmineviku eitav vorm",
  "neg nuks": "tingiva kõneviisi mineviku eitav vorm",
  "neg vat": "kaudse kõneviisi eitav vorm",
  "neg tud": "lihtmineviku eitav vorm (umbisikuline)",
  /* Words that do not inflect, by their part of speech */
  D: "määrsõna",
  I: "hüüdsõna",
  J: "sidesõna",
  K: "kaassõna",
  A: "käändumatu omadussõna",
  G: "täiendsõna",
};

const CASE_NAMES = Object.fromEntries(CASE_GROUPS.flatMap((group) => group.cases).map((entry) => [entry.case, entry.name]));

/** "A", "A või B", "A, B või C": the game does not know which one the player meant. */
export function eitherOf(texts) {
  return texts.length < 2 ? texts.join() : `${texts.slice(0, -1).join(", ")} või ${texts.at(-1)}`;
}

/** Verb forms that differ only in the person: "olevik (ta)" and "olevik (nad)" are "olevik (ta, nad)". */
function _mergePersons(names) {
  const persons = new Map();
  for (const name of names) {
    const [, form, who] = name.match(/^(.*?)(?: \((.*)\))?$/);
    persons.set(form, [...(persons.get(form) || []), ...(who ? [who] : [])]);
  }
  return [...persons].map(([form, who]) => (who.length ? `${form} (${who.join(", ")})` : form));
}

/**
 * The forms of one word in a few words: "ainsuse osastav või mitmuse nimetav".
 * @param {string[]} codes - in the order of game/forms.py
 * @returns {string}
 */
export function describeForms(codes) {
  const casesIn = (number) =>
    codes.filter((code) => code.startsWith(`${number} `)).map((code) => CASE_NAMES[code.slice(3)]);
  const [one, many] = [casesIn("sg"), casesIn("pl")];
  if (codes.length === 2 && one.length === 1 && one[0] === many[0]) return `ainsuse või mitmuse ${one[0]}`;
  const short = codes.includes("adt") ? [FORM_NAMES.adt] : [];
  const others = codes.filter((code) => code !== "adt" && !/^(sg|pl) /.test(code)).map((code) => FORM_NAMES[code]);
  return eitherOf([
    ...one.map((name, i) => (i === 0 ? `ainsuse ${name}` : name)),
    ...short,
    ...many.map((name, i) => (i === 0 ? `mitmuse ${name}` : name)),
    ..._mergePersons(others),
  ]);
}

/**
 * The lines of the slip: each word with its forms. A word that is also an
 * adverb has two lines, because "nimetav või määrsõna" would make a case of it.
 * @param {{lemma: string, code: string}[]} readings
 * @returns {{lemma: string, forms: string}[]}
 */
export function describeReadings(readings) {
  const lines = new Map();
  for (const { lemma, code } of readings) {
    const key = `${lemma} ${/^[A-Z]$/.test(code)}`;
    lines.set(key, { lemma, codes: [...(lines.get(key)?.codes || []), code] });
  }
  return [...lines.values()].map(({ lemma, codes }) => ({ lemma, forms: describeForms(codes) }));
}
