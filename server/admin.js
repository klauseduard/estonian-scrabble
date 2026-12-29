"use strict";

const TEXT = {
  playing: "Mängitakse",
  waiting: "Ootab mängijaid",
  over: "Mäng on läbi",
  left: (time) => `Kõik lahkusid ${time} tagasi`,
  sums: { playing: "mängitakse", waiting: "ootab mängijaid", over: "läbi", left: "maha jäetud" },
  away: "eemal",
  since: "Algas",
  opened: "Loodi",
  lastMove: "Viimane käik",
  moves: "Käike",
  ago: (time) => `${time} tagasi`,
  noMove: "ei ole veel",
  nobody: "Praegu ei ole ühtegi mängu.",
  updated: (time) => `Uuendatud kell ${time}`,
  failed: (time) => `Server ei vasta. Andmed on kella ${time} seisuga.`,
  words: "Sõnastik",
  wanted: "Tundmatud sõnad",
  games: "Mänge",
  approved: "Heaks kiidetud",
  last: "Viimati",
  settled: (words) => `Vahepeal lisatud: ${words}`,
  disputed: "Arvuti laotud sõnad, mille mängija vaidlustas",
  nothingWanted: "Praegu ei ole ühtegi tundmatut sõna.",
  notCollecting: "Server sõnu ei kogu. Muutuja SCRABBLE_WORD_LOG on määramata.",
  more: (shown, total) => `Siin on esimesed ${shown} sõna, kokku on neid ${total}.`,
  openDictionary: "Otsi Sõnaveebist",
  results: "Tabelisse lisatud tulemused",
  noResults: "Praegu ei ole ühtegi tulemust.",
  notKeeping: "Server tulemusi ei salvesta. Muutuja SCRABBLE_RESULTS on määramata.",
  kinds: { classic: "Tavaline", forms: "Vormimäng", domino: "Doomino" },
  resultHead: ["Nimi", "Skoor", "Mäng", "Mängijaid", ""],
  remove: "Kustuta",
  askRemove: (name, score) => `Kas kustutad mängija ${name} tulemuse (${score} punkti)? Taastada seda ei saa.`,
  notRemoved: "Kustutamine ei õnnestunud.",
};
const ORDER = ["playing", "waiting", "over", "left"];

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

/** 45 s, 12 min, 1 h 05 min */
function span(seconds) {
  if (seconds < 60) return `${seconds} s`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")} min`;
}

function fact(name, value) {
  const list = element("dl");
  list.append(element("dt", "", name), element("dd", "", value));
  return list;
}

function gameItem(game) {
  const item = element("li", game.state);
  const names = element("div", "names");
  names.append(...game.players.map((player) => {
    const name = element("span", player.computer ? "computer" : player.here ? "" : "away", player.name);
    /* When everybody has left, the line below says so */
    if (!player.here && game.state !== "left") name.append(element("small", "", TEXT.away));
    return name;
  }));
  const who = element("div");
  who.append(names, element("div", "state", game.state === "left" ? TEXT.left(span(game.left)) : TEXT[game.state]));
  item.append(
    who,
    fact(game.started ? TEXT.since : TEXT.opened, TEXT.ago(span(game.age))),
    fact(TEXT.lastMove, game.last_move === null ? TEXT.noMove : TEXT.ago(span(game.last_move))),
    fact(TEXT.moves, String(game.moves))
  );
  return item;
}

function show(games) {
  /* The games that go on come first, and among them the one with the newest move */
  games.sort((a, b) => ORDER.indexOf(a.state) - ORDER.indexOf(b.state) ||
    (a.left ?? a.last_move ?? a.age) - (b.left ?? b.last_move ?? b.age));
  document.getElementById("sums").replaceChildren(...ORDER.map((state) => {
    const sum = element("span");
    sum.append(element("strong", "", String(games.filter((game) => game.state === state).length)), TEXT.sums[state]);
    return sum;
  }));
  document.getElementById("games").replaceChildren(
    ...(games.length > 0 ? games.map(gameItem) : [element("p", "none", TEXT.nobody)])
  );
}

let lastSeen = "–";
async function refresh() {
  const updated = document.getElementById("updated");
  try {
    const response = await fetch("admin/games");
    if (!response.ok) throw new Error(String(response.status));
    show((await response.json()).games);
    lastSeen = new Date().toLocaleTimeString("et-EE");
    updated.textContent = TEXT.updated(lastSeen);
  } catch {
    updated.textContent = TEXT.failed(lastSeen);
  }
}

/** A row for each word: the word, a link to the dictionary, and the facts behind it. */
function wordTable(words, columns) {
  const table = element("table");
  const head = element("tr");
  head.append(...["", ...columns.map(([label]) => label)].map((label) => element("th", "", label)));
  table.append(head, ...words.map((word) => {
    const row = element("tr", word.approved ? "approved" : "");
    const link = element("a", "", word.word.toUpperCase());
    link.href = `https://sonaveeb.ee/search/unif/dlall/dsall/${encodeURIComponent(word.word)}`;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.title = TEXT.openDictionary;
    const cell = element("td");
    cell.append(link);
    row.append(cell, ...columns.map(([, value]) => element("td", "", value(word))));
    return row;
  }));
  return table;
}

/** 27. dets; the year only when it is another one */
function day(iso) {
  const date = new Date(`${iso}T12:00`);
  const isThisYear = date.getFullYear() === new Date().getFullYear();
  return date.toLocaleDateString("et-EE", { day: "numeric", month: "short", ...(isThisYear ? {} : { year: "numeric" }) });
}

function showWords({ collecting, total, wanted, settled, disputed }) {
  const count = (name) => (word) => (word[name] ? String(word[name]) : "–");
  const parts = [element("h2", "", TEXT.words)];
  if (!collecting) {
    parts.push(element("p", "none", TEXT.notCollecting));
  } else if (wanted.length === 0) {
    parts.push(element("p", "none", TEXT.nothingWanted));
  } else {
    parts.push(element("h3", "", TEXT.wanted), wordTable(wanted, [
      [TEXT.games, count("refused")], [TEXT.approved, count("approved")], [TEXT.last, (word) => day(word.last)],
    ]));
  }
  if (total > wanted.length) parts.push(element("p", "none", TEXT.more(wanted.length, total)));
  if (settled.length > 0) parts.push(element("p", "settled", TEXT.settled(settled.join(", ").toUpperCase())));
  if (disputed.length > 0) {
    parts.push(element("h3", "", TEXT.disputed), wordTable(disputed, [
      [TEXT.games, count("challenged")], [TEXT.last, (word) => day(word.last)],
    ]));
  }
  const section = document.getElementById("words");
  section.replaceChildren(...parts);
  section.hidden = false;
}

/** The words change slowly; when the server is silent, the line below the games says so. */
async function refreshWords() {
  try {
    const response = await fetch("admin/words");
    if (response.ok) showWords(await response.json());
  } catch { /* keep what is there */ }
}

/* ---- The best results: whoever has a name that should not stand there can be taken out ---- */

function showResults({ keeping, results }) {
  const table = element("table");
  const head = element("tr");
  head.append(...TEXT.resultHead.map((label) => element("th", "", label)));
  table.append(head, ...results.map(({ id, name, score, kind, players }) => {
    const row = element("tr");
    const button = element("button", "", TEXT.remove);
    button.addEventListener("click", async () => {
      if (!confirm(TEXT.askRemove(name, score))) return;
      const response = await fetch(`admin/results/${id}`, { method: "DELETE" }).catch(() => null);
      if (!response?.ok) alert(TEXT.notRemoved);
      refreshResults();
    });
    const last = element("td");
    last.append(button);
    row.append(...[name, score, TEXT.kinds[kind], players].map((value) => element("td", "", String(value))), last);
    return row;
  }));
  const section = document.getElementById("results");
  const nothing = element("p", "none", keeping ? TEXT.noResults : TEXT.notKeeping);
  section.replaceChildren(element("h2", "", TEXT.results), results.length > 0 ? table : nothing);
  section.hidden = false;
}

async function refreshResults() {
  try {
    const response = await fetch("admin/results");
    if (response.ok) showResults(await response.json());
  } catch { /* keep what is there */ }
}

document.querySelector("h1").append(...["EESTI", "SÕNAMÄNG"].map((word) => {
  const tiles = element("span");
  tiles.append(...[...word].map((letter) => element("b", "", letter)));
  return tiles;
}));
refresh();
setInterval(refresh, 10000);
refreshWords();
setInterval(refreshWords, 60000);
refreshResults();
setInterval(refreshResults, 60000);
