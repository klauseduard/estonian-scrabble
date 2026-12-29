/**
 * Entry point for Estonian Scrabble web frontend.
 * Handles view routing (lobby <-> game) and orchestrates all modules.
 */

import ScrabbleWebSocket from "./websocket.js?v=20261230a";
import {
  draggedSquare,
  dropTile,
  focusBoard,
  focusedSquare,
  initBoard,
  isBoardInUse,
  showBlankPicker,
  showDirection,
  slideTile,
  updateBoard,
} from "./board.js?v=20261230a";
import {
  chooseReturningLetter,
  clearSupplySelection,
  draggedSupplyLetter,
  drawFormTables,
  getSelectedSupplyLetter,
  initCard,
  isFromSupply,
  showCards,
  updateCard,
} from "./card.js?v=20261230a";
import { choose, chooseWithArrows } from "./choice.js?v=20261230a";
import { initTimeWindow, nameOfTime, timeInWords } from "./time.js?v=20261230a";
import { dial, formatTime, pointsLost, sandglass, secondsLeft } from "./clock.js?v=20261230a";
import { stepFor } from "./typing.js?v=20261230a";
import { newsOf } from "./news.js?v=20261230a";
import { finishLaying, firstMoveOnTheWay, initLaying, layMove, squaresOnTheWay, startLaying } from "./laying.js?v=20261230a";
import { BAG_TIME, playArrival, playBag, playSignal, playTile, playTyping, setSound } from "./sound.js?v=20261230a";
import { sortOf, squaresOf, stands } from "./pairs.js?v=20261230a";
import {
  initRack,
  setRackOfPairs,
  updateRack,
  dropRackTiles,
  getSelectedTileIdx,
  chooseReturning,
  clearSelection,
  focusRack,
  giveAway,
  placeOf,
  setExchangeMode,
  isExchangeMode,
  getExchangeSelection,
  resetRackOrder,
  shuffleRack,
  localToServerIdx,
} from "./rack.js?v=20261230a";
import { initResults } from "./results.js?v=20261230a";
import { hideSlip, isSlipOpen, learnForms, toggleSlip } from "./slip.js?v=20261230a";
import { EVENTS, fieldText, listOf, moveText, shortMoveText, storyOf } from "./story.js?v=20261230a";
import { addMessage, addStoryMove, atEnd, colourClass, linkWords, typeMessage, typingTimes } from "./talk.js?v=20261230a";
import { tileFace } from "./tile.js?v=20261230a";

/* ------------------------------------------------------------------ */
/*  State                                                              */
/* ------------------------------------------------------------------ */

/** @type {ScrabbleWebSocket} */
let ws;

/**
 * The room of this player. A new object for each room and for each return to
 * the waiting room, so that nothing of the last one can stay.
 * @typedef {object} Room
 * @property {string} code
 * @property {number} me - the seat of this player
 * @property {boolean} isHost - whether this player may start the game
 * @property {boolean} isPublic - whether strangers see the waiting game on the first page
 * @property {string[]} players - the names in the waiting room
 * @property {Set<string>} computers - those of them that are computers
 * @property {string[]} missing - who still looks at the last result while others want a rematch
 * @property {string} notice - who has just left the waiting room
 * @property {boolean} gameStarts - a game has started, and its first state comes next
 */

/** @type {Room|null} */
let room = null;

/** What the server tells about a room, with the start values of the rest. */
function _newRoom(msg) {
  return {
    code: msg.room_code,
    me: msg.player_index,
    isHost: msg.is_host ?? false,
    isPublic: msg.public ?? false,
    players: msg.players,
    computers: new Set(msg.ai_players),
    missing: [],
    notice: "",
    gameStarts: false,
  };
}

/**
 * The game on the table. A new object for each game, for the same reason.
 * @typedef {object} Game
 * @property {object} state - the latest state from the server
 * @property {object|null} shown - the state that the page shows; the difference is the news
 * @property {boolean} isNew - whether the player sees the start of the game, and not a return to it
 * @property {{reason: string, words: string[]}|null} refusal - why the server refused
 *   this turn's move, until the next state arrives
 * @property {string|null} claim - the field that this player will claim with the move on the board
 * @property {boolean} noHint - whether the search found no word for this turn
 * @property {{to: object, from?: object}|null} carried - the square where the pointer has just dropped
 *   a tile, and the one that it came from if it lay on the board; until the next state arrives
 * @property {number} told - how many moves the list of moves holds already
 */

/** @type {Game|null} */
let game = null;

/** The first state of a game: nothing on the page knows this game yet. */
function _newGame(state) {
  chatMessages.querySelectorAll(".story-move").forEach((item) => item.remove());  /* those of the last game */
  return { state, shown: null, isNew: room.gameStarts, refusal: null, claim: null, noHint: false, carried: null, told: 0, winners: null, timeLeft: null };
}

/**
 * What this player asked the server and has no answer to yet. _startRequest
 * and handleServerMessage alone change it, and _drawRequest closes and opens
 * the buttons: a game from the first page, a hint, a word about a move of
 * somebody (a challenge, an approval, the answer to a challenge), another game.
 * @type {{about: "lobby"|"hint"|"verdict"|"rematch", computer: string|null}|null}
 *   *computer* is the strength of the only opponent, for a game without a waiting room
 */
let request = null;

/**
 * Messages that answer no request: they tell about the others, or a game state
 * follows them. Every other message ends the request, so a new type that is
 * missing here opens a button too early, and never leaves it closed.
 */
const NO_ANSWER = new Set([
  "chat", "visibility", "player_joined", "player_left", "player_disconnected", "player_reconnected",
  "rematch", "challenge", "challenge_resolved", "game_started", "reconnected", "result_offer", "result_added",
]);

const DEFAULT_TITLE = "Eesti sõnamäng";

/** Texts that code inserts in more than one place or chooses between. */
const TEXT = {
  hints: (allowed) => (allowed ? "vihjetega" : "vihjeteta"),
  hintsInRoom: (allowed) => (allowed ? "Vihjed on lubatud." : "Vihjeid küsida ei saa."),
  newGame: { computer: "Mängi arvuti vastu", others: "Kutsu teised mängima" },
  settingsLabel: { computer: "Aeg", others: "Aeg ja vihjed" },
  publicNow: (n) => {
    if (n === 0) return "Sisesta kood. Avalikke mänge praegu ei ole.";
    return n === 1 ? "Mängijaid ootab üks avalik mäng." : `Mängijaid ootab ${n} avalikku mängu.`;
  },
  joinTitle: (invited) => (invited ? "Sind kutsutakse mängima" : "Liitu mänguga"),
  codeLabel: (invited) => (invited ? "Mängu kood" : "Sisesta kood"),
  seatsTaken: (players) => `mängijaid ${players}/4`,
  host: "mängujuht",
  you: "sina",
  freeSeat: "Vaba koht",
  tooFew: (isPublic) => "Alustada saab, kui mängijaid on vähemalt kaks. " + (isPublic
    ? "Ehk liitub keegi avalehelt, aga kindlam on saata teistele link või lisada arvutivastane."
    : "Saada teistele link või lisa arvutivastane."),
  whoStarts: (name) => `Oota, kuni ${name} mängu alustab.`,
  left: (name) => `${name} lahkus.`,
  youStartNow: (name) => `${name} lahkus. Nüüd alustad mängu sina.`,
  reconnecting: "Ühendus on katkenud. Oota veidi, püüame seda taastada.",
  rematchGone: "Selles toas enam uuesti mängida ei saa. Vajuta „Lahku“ ja alusta avalehelt uut mängu.",
  roomGone: "Pooleli jäänud mängu ei saa enam jätkata: mängutuba on kustutatud.",
  rejoinGaveUp: "Ühendust ei õnnestunud taastada. Kui ühendus jälle töötab, saad siit edasi mängida.",
  openGame: (others) =>
    `Sul on mäng pooleli. ${others.length === 1 ? "Vastane" : "Vastased"}: ${listOf(others)}.`,
  openWaitingRoom: "Sinu mäng ei ole veel alanud.",
  goOn: "Mängi edasi",
  backToWaitingRoom: "Tagasi ootesaali",
  seatMoved: "Mäng on nüüd lahti teises aknas või seadmes.",
  passEndsGame:
    "Kui sinagi käigu vahele jätad, saab mäng läbi ja punktid loetakse kokku. " +
    "Kas lõpetad mängu?",
  passEndsGameYes: "Lõpeta mäng",
  passEndsGameNo: "Mängi edasi",
  leaveGame: (code) =>
    `Kas lahkud mängust? Koodiga ${code} ja sama nimega saad tagasi tulla, kuni tuba on alles.`,
  leaveGameYes: "Lahku",
  leaveGameNo: "Mängi edasi",
  serverUnreachable: "Serveriga ei saanud ühendust. Proovi veidi hiljem uuesti.",
  refused: {
    line: "Pane uued tähed ühte ritta või veergu.",
    gap: "Tähtede vahele ei tohi jääda tühja ruutu.",
    centre: "Esimene sõna peab katma tärniga ruudu laua keskel.",
    apart: "Uus sõna peab puudutama mõnda laual olevat sõna.",
    single: "Sõnas peab olema vähemalt kaks tähte.",
    words: (words) =>
      `Sõnastikus ei ole ${words.length === 1 ? "sõna" : "sõnu"} ${listOf(words)}.`,
  },
  soloName: "Mängija",
  resultPlace: (place, players, kind) => {
    const people = { 2: "Kahe", 3: "Kolme", 4: "Nelja" }[players];
    const game = { classic: "tavalise mängu", forms: "vormimängu", domino: "Doomino" }[kind];
    const which = ["parim tulemus!", "paremuselt teine tulemus.", "paremuselt kolmas tulemus.",
      "paremuselt neljas tulemus.", "paremuselt viies tulemus."][place - 1];
    return `${people} mängijaga ${game} tabelis oleks see ${which}`;
  },
  resultAdded: (place) =>
    `Sinu tulemus on nüüd tabelis ${["esimesel", "teisel", "kolmandal", "neljandal", "viiendal"][place - 1]} kohal.`,
  invite: "Saada teistele link",
  copyLink: "Kopeeri mängu link",
  linkCopied: "Kopeeritud!",
  inviteMessage: "Tule minuga Eesti sõnamängu mängima!",
  shuffle: "Sega tähed",
  recall: "Võta tagasi",
  rematch: (names) =>
    names.length === 1
      ? `${names[0]} tahab uuesti mängida ja ootab sind.`
      : `${listOf(names)} tahavad uuesti mängida ja ootavad sind.`,
  rematchWaiting: (names) => `${listOf(names)} on veel puudu. Mäng algab ise, kui kõik on kohal.`,
  yourTurn: "Sinu käik",
  waiting: (name) => `Ootab: ${name}`,
  bag: (n) => `Tähti kotis: ${n}`,
  room: (code) => `Tuba: ${code}`,
  talk: "Vestlus ja käigud",
  unread: (n) => (n === 1 ? "1 lugemata sõnum" : `${n} lugemata sõnumit`),
  chooseTiles: () => `Vali ${_isDomino() ? "klotsid" : "tähed"}, mille tahad vahetada.`,
  exchangeSome: (n) => (_isDomino() ? `Vaheta ${n} klots${n === 1 ? "" : "i"}` : `Vaheta ${n} täh${n === 1 ? "t" : "te"}`),
  kinds: { forms: "vormimäng", domino: "doomino" },
  timeIsOver: "Su aeg sai otsa. Võid edasi mängida, aga iga alanud 6 sekundi eest läheb maha 1 punkt.",
  gameOver: (winners) => `Mäng on läbi. ${winners.length === 1 ? "Võitis" : "Võitsid"} ${listOf(winners)}.`,
  hintPending: "Mäng otsib sõna...",
  noTile: (letter) => (_isDomino() ? `Sul ei ole klotsi, millel oleks ainult ${letter}.` : `Sul ei ole tähte ${letter}.`),
  oneForeign: "Ühe käiguga saad laua kõrvalt võtta ainult ühe võõrtähe",
  keyboardHelp: "Küsimärgiklahv (?) avab klaviatuuriga mängimise juhised.",
  noHint: () => `Sobivat sõna ei leidunud. Vaheta ${_isDomino() ? "klotse" : "tähti"} või jäta käik vahele.`,
  noHintNoExchange: () =>
    `Sobivat sõna ei leidunud ja ${_isDomino() ? "klotse" : "tähti"} enam vahetada ei saa. Jäta käik vahele.`,
  askPass: "Kas jätad käigu vahele?",
  askPassYes: "Jäta vahele",
  askPassNo: "Tühista",
  notInDictionary: (name, words) => `${name}: ${listOf(words)} ei ole sõnastikus!`,
  needsApproval: (words) =>
    `Sõna ${words.join(", ")} ei ole sõnastikus — vajab teiste mängijate heakskiitu.`,
  challenged: ({ challenger, challenged }) =>
    `${challenger} vaidlustab mängija ${challenged} käigu`,
  nameMissing: "Palun sisesta oma nimi.",
  codeMissing: "Palun sisesta 4-täheline toa kood.",
};

/** In Doomino a tile can hold two letters, so some texts speak of tiles and not of letters. */
function _isDomino() {
  return game?.state.kind === "domino";
}

/** Where this tab sits: {code, name}. Survives a reload, not a closed tab. */
const SEAT_KEY = "scrabble-seat";
const LAST_SEAT_KEY = "scrabble-last-seat";
const REJOIN_EVERY_MS = 2000;
/** The server needs up to 40 s to notice that a dropped connection is dead. */
const REJOIN_GIVE_UP_MS = 75000;

/** @type {{seat: {code: string, name: string}, deadline: number, timer: number|null}|null} */
let rejoin = null;

/* ------------------------------------------------------------------ */
/*  DOM references                                                     */
/* ------------------------------------------------------------------ */

const lobbyView = document.getElementById("lobby-view");
const waitingView = document.getElementById("waiting-view");
const gameView = document.getElementById("game-view");
const gameOverOverlay = document.getElementById("game-over-overlay");

/* Lobby elements */
const nameInput = document.getElementById("player-name");
const createBtn = document.getElementById("create-btn");
const roomCodeInput = document.getElementById("room-code-input");
const joinBtn = document.getElementById("join-btn");
const lobbyError = document.getElementById("lobby-error");

/* Waiting room elements */
const waitingRoomCode = document.getElementById("waiting-room-code");
const waitingPlayerList = document.getElementById("waiting-player-list");
const startGameBtn = document.getElementById("start-game-btn");
const addAiBtn = document.getElementById("add-ai-btn");
const addAiStrongBtn = document.getElementById("add-ai-strong-btn");
const waitingComputers = document.getElementById("waiting-computers");
const inviteBtn = document.getElementById("invite-btn");
const waitingStatus = document.getElementById("waiting-status");
const waitingKind = document.getElementById("waiting-kind");

/** Show the note about this kind of game, if there is one. */
function _showNote(container, kind) {
  container.querySelectorAll(".kind-note").forEach((note) => {
    note.classList.toggle("hidden", note.dataset.kind !== kind);
  });
}

/* Game elements */
const boardContainer = document.getElementById("board-container");
const rackContainer = document.getElementById("rack-container");
const cardArea = document.getElementById("card-area");
const submitBtn = document.getElementById("submit-btn");
const arrangeBtn = document.getElementById("arrange-btn");
const passBtn = document.getElementById("pass-btn");
const hintBtn = document.getElementById("hint-btn");
const exchangeBtn = document.getElementById("exchange-btn");
const forceSubmitBtn = document.getElementById("force-submit-btn");
const challengeBtn = document.getElementById("challenge-btn");
const challengePrompt = document.getElementById("challenge-prompt");
const challengeText = document.getElementById("challenge-text");
const challengeAcceptBtn = document.getElementById("challenge-accept-btn");
const challengeRefuseBtn = document.getElementById("challenge-refuse-btn");
const scorePanel = document.getElementById("score-panel");
const scoreMeta = document.getElementById("score-meta");
const bag = document.getElementById("bag");
const line = document.getElementById("line");
const lineText = document.getElementById("line-text");
const forcedWordOk = document.getElementById("forced-word-ok");
const seeResultBtn = document.getElementById("see-result-btn");
const controls = document.getElementById("controls");
const exchangeCancelBtn = document.getElementById("exchange-cancel-btn");
const exchangeOkBtn = document.getElementById("exchange-ok-btn");
const menuBtn = document.getElementById("menu-btn");
const menu = document.getElementById("more");
const errorToast = document.getElementById("error-toast");
const heard = document.getElementById("heard");

/* Game over elements */
const gameOverScores = document.getElementById("game-over-scores");
const infoBtn = document.getElementById("info-btn");
const infoModal = document.getElementById("info-modal");
const infoClose = document.getElementById("info-close");
const playAgainBtn = document.getElementById("play-again-btn");
const leaveBtn = document.getElementById("leave-btn");
const leaveWaitingBtn = document.getElementById("leave-waiting-btn");
const rematchLine = document.getElementById("rematch-line");
const askDialog = document.getElementById("ask-dialog");
const connectionBanner = document.getElementById("connection-banner");

/* Messages and moves */
const talk = document.getElementById("talk");
const talkBtn = document.getElementById("talk-btn");
const chatMessages = document.getElementById("chat-messages");
const chatInput = document.getElementById("chat-input");
const chatSendBtn = document.getElementById("chat-send");

/** @type {number} Messages from other people that this player has not seen. */
let unread = 0;

/**
 * The clocks as the server sent them, and when; between two states they run here
 * (clock.js). turn: seconds left for this turn; game: a chess clock for each player.
 * @type {{at: number, turn: number|null, game: object|null}}
 */
let clocks = { at: 0, waits: 0, turn: null, game: null };
let clockInterval = null;

/* ------------------------------------------------------------------ */
/*  View routing                                                       */
/* ------------------------------------------------------------------ */

/** Show only the specified view. */
function showView(view) {
  lobbyView.classList.add("hidden");
  waitingView.classList.add("hidden");
  gameView.classList.add("hidden");
  _showResult(false);
  /* An open window would keep the whole page closed, even when nobody sees it */
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
  view.classList.remove("hidden");
  scrollTo(0, 0);  /* the first page may have been scrolled down to its button */
}

/* ------------------------------------------------------------------ */
/*  WebSocket setup                                                    */
/* ------------------------------------------------------------------ */

/** Open a new connection. Returns whether it succeeded. */
async function connectWebSocket() {
  const socket = new ScrabbleWebSocket();
  /* A connection that this one replaced may still report its own end */
  socket.onMessage((msg) => {
    if (socket === ws) handleServerMessage(msg);
  });
  ws = socket;
  try {
    await socket.connect();
    return true;
  } catch {
    return false;
  }
}

/** Close the buttons of a request; the caller sends it, and the answer opens them again. */
function _startRequest(about, computer = null) {
  _keepFocus(() => {
    request = { about, computer };
    _drawRequest(about);
  });
}

function _dropRequest() {
  if (!request) return;
  const { about } = request;
  request = null;
  _drawRequest(about);
}

/** Draw the buttons that a request of this kind closes, after its start and after its end. */
function _drawRequest(about) {
  const waits = request !== null;
  if (about === "lobby") {
    /* While a game is being set up the first page takes no other tap */
    lobbyView.classList.toggle("lobby--busy", waits);
    lobbyView.querySelectorAll("button").forEach((button) => { button.disabled = waits; });
  } else if (about === "rematch") {
    playAgainBtn.disabled = waits;
  } else if (game) {
    _renderChallenge();
    _renderActions();
  }
}

/** Connect from the lobby, where a failure needs a message and a fresh start. */
async function _connectFromLobby(computer = null) {
  awayPlayers.replaceChildren();
  _startRequest("lobby", computer);
  if (ws && ws.isOpen) return true;
  if (await connectWebSocket()) return true;
  _dropRequest();
  ws = null;
  _lobbyError(TEXT.serverUnreachable);
  return false;
}

/* ------------------------------------------------------------------ */
/*  Returning to a game after a reload or a lost connection            */
/* ------------------------------------------------------------------ */

/* The seat of this tab is in sessionStorage, because two tabs are two players:
   a reload returns to it by itself. The last seat of the whole browser is in
   localStorage, and the first page only offers it. Access can throw when the
   browser blocks site data; the game then works without either. */

/** @typedef {{code: string, name: string, token: string}} Seat */

/** Keep what opens the seat again: the server gives a token to whoever takes one. */
function _rememberSeat(msg) {
  room.seat = { code: room.code, name: room.players[room.me], token: msg.seat_token };
  const seat = JSON.stringify(room.seat);
  try {
    sessionStorage.setItem(SEAT_KEY, seat);
    localStorage.setItem(LAST_SEAT_KEY, seat);
  } catch { /* no storage: a reload loses the seat */ }
}

/**
 * Forget the seat of this tab.
 * @param {boolean} [canReturn] - whether the first page may still offer it
 */
function _forgetSeat(canReturn = false) {
  const seat = _savedSeat();
  try {
    sessionStorage.removeItem(SEAT_KEY);
    if (!canReturn && seat && _savedSeat(localStorage, LAST_SEAT_KEY)?.token === seat.token) {
      localStorage.removeItem(LAST_SEAT_KEY);
    }
  } catch { /* nothing was stored either */ }
}

/** @returns {Seat|null} */
function _savedSeat(storage = sessionStorage, key = SEAT_KEY) {
  try {
    return JSON.parse(storage.getItem(key));
  } catch {
    return null;
  }
}

/* ---- The way back from the first page ---- */

const openGame = document.getElementById("open-game");
const openGameBtn = document.getElementById("open-game-btn");
const awayPlayers = document.getElementById("away-players");

/** Offer the last game of this browser, when the server still keeps the seat. */
async function _offerLastGame() {
  const seat = _savedSeat(localStorage, LAST_SEAT_KEY);
  let status = { open: false };
  if (seat?.token) status = await _askForSeat(seat);
  if (status.open) {
    document.getElementById("open-game-text").textContent =
      status.started ? TEXT.openGame(status.others) : TEXT.openWaitingRoom;
    openGameBtn.textContent = status.started ? TEXT.goOn : TEXT.backToWaitingRoom;
  }
  openGame.classList.toggle("hidden", !status.open);
}

/** @returns {Promise<{open: boolean, started: boolean, others: string[]}>} */
async function _askForSeat(seat) {
  try {
    const response = await fetch("seat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ room_code: seat.code, seat_token: seat.token }),
    });
    return await response.json();
  } catch {
    return { open: false, started: false, others: [] };  /* the server does not answer; the next question may succeed */
  }
}

openGameBtn.addEventListener("click", () => {
  const seat = _savedSeat(localStorage, LAST_SEAT_KEY);
  if (seat) _enterRoom(seat.code, seat.name, seat.token);
});

/** A letter on a tile, or a tile without one. */
function _letterTile(letter) {
  const tile = document.createElement("i");
  tile.className = "tile piece";
  if (letter) tile.append(...tileFace(letter));
  return tile;
}

/** Fill in the code of a room. Its letters lie down on four places, and with the last one the button lights up. */
function _setRoomCode(code) {
  roomCodeInput.value = code;
  const places = [...document.querySelectorAll(".code .piece")];
  places.forEach((place, i) => {
    const tile = _letterTile(code[i]);
    tile.classList.toggle("piece--next", i === Math.min(code.length, places.length - 1));
    place.replaceWith(tile);
  });
  joinBtn.classList.toggle("key--main", code.length === places.length);
}

/** The people whose seats in this running game are free; one of them may be this player. */
function _offerAwayPlayers(code, names) {
  if (!joinDialog.open) _openDoor("join");
  awayPlayers.replaceChildren(...names.map((name) => {
    const button = document.createElement("button");
    button.className = "key";
    button.textContent = name;
    button.addEventListener("click", () => _enterRoom(code, name));
    return button;
  }));
}

async function _enterRoom(code, name, token = null) {
  _clearLobbyErrors();
  if (await _connectFromLobby()) ws.joinRoom(code, name, token);
}

/** The player goes on with this game in another window, which has the seat now. */
function _onSeatMoved() {
  _backToLobby(true);
  _lobbyError(TEXT.seatMoved);
}

/**
 * @param {Seat} seat
 * @param {object} [options]
 * @param {number} [options.delay] - After a lost connection, wait a moment: when
 *   the player reloads, the browser closes the connection while the old page still
 *   runs, and that page must not take the seat from the new one.
 * @param {boolean} [options.quiet] - The game is over and the result stays on the
 *   screen, whether this succeeds or not. The seat is only good for another game.
 * @param {boolean} [options.playAgain] - the player has asked for that game
 */
function _startRejoin(seat, { delay = 0, quiet = false, playAgain = false } = {}) {
  rejoin = { seat, quiet, playAgain, deadline: Date.now() + REJOIN_GIVE_UP_MS, timer: null };
  connectionBanner.textContent = TEXT.reconnecting;
  connectionBanner.classList.toggle("hidden", quiet);
  rejoin.timer = setTimeout(_tryRejoin, delay);
}

/** Do not wait for the next try, and begin the time to give up again. */
function _tryRejoinNow() {
  rejoin.deadline = Date.now() + REJOIN_GIVE_UP_MS;
  if (rejoin.timer === null) return;  /* a try is on its way */
  clearTimeout(rejoin.timer);
  _tryRejoin();
}

async function _tryRejoin() {
  if (!rejoin) return;
  rejoin.timer = null;
  const attempt = rejoin;
  const isConnected = (ws && ws.isOpen) || await connectWebSocket();
  if (rejoin !== attempt) return;  /* the player has left meanwhile */
  const { code, name, token } = attempt.seat;
  if (isConnected) ws.joinRoom(code, name, token, attempt.quiet && !attempt.playAgain);
  /* A failed connection reports "connection_lost", which schedules the next try */
}

/** The last try failed: wait for the next one, or give up. */
function _scheduleRejoin() {
  if (rejoin.timer !== null) return;
  if (Date.now() > rejoin.deadline) {
    _endRejoin(TEXT.rejoinGaveUp, true);
    return;
  }
  rejoin.timer = setTimeout(_tryRejoin, REJOIN_EVERY_MS);
}

/**
 * Stop trying. With a message the player goes back to the lobby, where the
 * room code and the name are filled in for a try by hand. A result stays on the
 * screen, and the message only answers whoever asked for another game.
 * @param {string|null} [message]
 * @param {boolean} [canReturn] - whether the game may still go on
 */
function _endRejoin(message = null, canReturn = false) {
  const { seat, timer, quiet, playAgain } = rejoin;
  if (timer !== null) clearTimeout(timer);
  rejoin = null;
  connectionBanner.classList.add("hidden");
  if (message === null) return;
  if (quiet) {
    ws?.close();  /* it belongs to no room */
    if (playAgain) showError(message);
    return;
  }
  _backToLobby(canReturn);
  nameInput.value = seat.name;
  _setRoomCode(seat.code);
  _lobbyError(message);
}

/* A phone suspends the page while the player is in another app, so the time
   to give up starts again when the player returns. */
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && rejoin) _tryRejoinNow();
});

/**
 * Leave the room and show the lobby.
 * @param {boolean} [canReturn] - whether the lobby may offer this game again
 */
function _backToLobby(canReturn = false) {
  /* Nothing of the room may act on the first page or bring the player back */
  if (rejoin) _endRejoin();
  _forgetSeat(canReturn);
  if (ws) ws.leave();
  showView(lobbyView);
  _resetClientState();
  openGame.classList.add("hidden");  /* it may still offer the game that ended here */
  _offerLastGame();
}

/** Take a message from the server, and with it the end of the request that it answers. */
function handleServerMessage(msg) {
  const answered = NO_ANSWER.has(msg.type) ? null : request;
  _keepFocus(() => {
    if (answered) request = null;
    _handleMessage(msg, answered);
    if (answered) _drawRequest(answered.about);
  });
  if (msg.type === "game_state" || msg.type === "error") {
    typing.waits = false;
    _typeNext();
  }
  /* The hint lies on the board, and the next step is to confirm it */
  if (answered?.about === "hint" && document.activeElement.matches(".cell:focus-visible, .rack-tile:focus-visible")) _goOn();
}

/* ---- Where the keyboard is ---- */

/** Whether the button that the player pressed has gone, and nothing has the focus yet. */
let focusIsLost = false;

/**
 * Draw something, and find a new place for the keyboard if this closes the button
 * that it was on. The browser itself forgets the place without a word.
 */
function _keepFocus(draw) {
  const held = document.querySelector("button:focus-visible");
  draw();
  if (held && (held.disabled || held.getClientRects().length === 0)) focusIsLost = true;
  /* From the first page this waits until the game is there */
  if (focusIsLost && game && !gameView.classList.contains("hidden")) _goOn();
}

/**
 * Go to what the player needs next: to the button that confirms the move, or to the
 * board, to type a word. The pairs of Doomino cannot be typed, so there it is the rack.
 */
function _goOn() {
  if (gameView.inert) return;  /* the result is open; the next game finds the place */
  focusIsLost = false;
  if (!submitBtn.disabled) submitBtn.focus();
  else if (!_isDomino()) focusBoard();
  else if (rackContainer.querySelector(".rack-tile")) focusRack();
  else arrangeBtn.focus();
}

/** Open a window over the game. When it closes, the browser goes back to where the player was. */
function _openWindow(dialog) {
  const byKeys = document.activeElement?.matches(":focus-visible");
  dialog.showModal();
  dialog.addEventListener("close", () => {
    /* The rack was drawn anew meanwhile, and the old tile is not there */
    if (byKeys && document.activeElement === document.body && game) _goOn();
  }, { once: true });
}

/**
 * Dispatch incoming server messages to the appropriate handler.
 * @param {object} msg
 * @param {typeof request} answered - the request that this message ends
 */
function _handleMessage(msg, answered) {
  switch (msg.type) {
    case "room_created":
      _onRoomCreated(msg, answered);
      break;
    case "room_joined":
      _onRoomJoined(msg);
      break;
    case "seat_moved":
      _onSeatMoved();
      break;
    case "visibility":
      room.isPublic = msg.public;
      _renderWaitingPlayers();
      break;
    case "player_joined":
      _onPlayerJoined(msg);
      break;
    case "player_left":
      _onPlayerLeft(msg);
      break;
    case "reconnected":
      _onReconnected(msg);
      break;
    case "player_disconnected":
      toast.show(EVENTS.disconnected(msg));
      break;
    case "player_reconnected":
      toast.show(EVENTS.reconnected(msg));
      playArrival();
      break;
    case "game_started":
      _onGameStarted();
      break;
    case "game_state":
      _onGameState(msg);
      break;
    case "move_refused":
      _onMoveRefused(msg);
      break;
    case "no_hint":
      game.noHint = true;
      _renderActions();
      break;
    case "game_over":
      _onGameOver(msg);
      break;
    case "chat":
      _onChat(msg);
      break;
    case "challenge":  /* the game state that follows holds it too */
      break;
    case "challenge_resolved":
      _onChallengeResolved(msg);
      break;
    case "result_offer":
      _onResultOffer(msg);
      break;
    case "result_added":
      _onResultAdded(msg);
      break;
    case "rematch":
      _onRematchStatus(msg);
      break;
    case "error":
      _onError(msg);
      break;
    case "connection_lost":
      _onConnectionLost(answered);
      break;
    default:
      console.warn("Unknown message type:", msg.type);
  }
}

/* ------------------------------------------------------------------ */
/*  Message handlers                                                   */
/* ------------------------------------------------------------------ */

function _onError(msg) {
  if (game) game.carried = null;
  if (!rejoin) {
    /* An invitation that no longer works: offer everything else again */
    if (["room_not_found", "game_started", "room_full"].includes(msg.code)) {
      _setInvited(false);
    }
    if (msg.code === "result_not_added") resultOffer.querySelector("button").disabled = false;
    showError(msg.message);
    if (msg.away) _offerAwayPlayers(msg.room_code, msg.away);
  } else if (msg.code === "room_not_found") {
    _endRejoin(rejoin.quiet ? TEXT.rematchGone : TEXT.roomGone);
  } else if (msg.code === "seat_gone" && rejoin.playAgain) {
    _tryRejoin();  /* the player asked meanwhile, and joins the others as somebody new */
  } else if (rejoin.quiet) {
    _endRejoin(msg.message);
  } else {
    /* The server may still hold the old connection as alive: try again */
    _scheduleRejoin();
  }
}

function _onConnectionLost(unanswered) {
  if (rejoin) {
    _scheduleRejoin();
    return;
  }
  const seat = _savedSeat();
  if (seat) {
    _startRejoin(seat, { delay: 500 });
  } else if (game?.winners) {
    _startRejoin(room.seat, { delay: 500, quiet: true, playAgain: unanswered?.about === "rematch" });
  } else if (unanswered) {
    showError(TEXT.serverUnreachable);  /* nothing else would tell why the button did nothing */
  }
}

/** The waiting room tells which game it is, how time is counted and whether hints are allowed. */
function _showRules(msg) {
  _showNote(waitingKind, msg.kind);
  document.getElementById("waiting-settings").textContent =
    `${timeInWords(msg.turn_time_limit, msg.game_time_limit)} ${TEXT.hintsInRoom(msg.hints)}`;
}

function _onRoomCreated(msg, answered) {
  room = { ..._newRoom(msg), isHost: true };
  _showRules(msg);
  _rememberSeat(msg);
  if (answered?.computer) {
    /* The game against the computer has no use for the waiting room */
    _startRequest("lobby");
    ws.addAi(answered.computer);
    ws.startGame();
    return;
  }
  _showWaitingRoom();
}

function _onRoomJoined(msg) {
  room = _newRoom(msg);
  _showRules(msg);
  if (rejoin) _endRejoin();
  _rememberSeat(msg);
  _clearTable();
  _showWaitingRoom();
}

function _onPlayerJoined(msg) {
  room.players = msg.players;
  room.notice = "";
  if (msg.is_ai) room.computers.add(msg.player_name);
  if (request?.about === "lobby") return;  /* a game against the computer starts */
  _renderWaitingPlayers();
  if (!msg.is_ai) playArrival();
}

/** Somebody left the waiting room, and the seats move: the first person may start the game. */
function _onPlayerLeft(msg) {
  room.notice = msg.is_host && !room.isHost ? TEXT.youStartNow(msg.player_name) : TEXT.left(msg.player_name);
  Object.assign(room, { players: msg.players, me: msg.player_index, isHost: msg.is_host });
  _renderWaitingPlayers();
}

/** Back in a running game. After a lost connection the page still shows it, and what happened meanwhile is news. */
function _onReconnected(msg) {
  const playAgain = rejoin?.playAgain;
  room = _newRoom(msg);
  if (rejoin) _endRejoin();
  _rememberSeat(msg);
  if (playAgain) ws.playAgain();
  /* The server will send a game_state right after, which switches to game view */
}

/** Who wants another game after this one, and who is still missing. */
/* ---- The tables of the best results ---- */

const resultOffer = document.getElementById("result-offer");
const resultAdded = document.getElementById("result-added");
const resultName = document.getElementById("result-name");
const bestResults = initResults(
  document.getElementById("results-dialog"),
  document.getElementById("results-btn"),
  document.getElementById("kind-row"),
  _openWindow
);

/** The result of this player is one of the best: ask whether everybody may see it. */
function _onResultOffer({ place, players }) {
  document.getElementById("result-place").textContent = TEXT.resultPlace(place, players, game.state.kind);
  const { name } = game.state.players[room.me];  /* room.players still has the seats of the waiting room */
  if (!resultName.value && name !== TEXT.soloName) resultName.value = name;
  resultOffer.querySelector("button").disabled = false;
  resultOffer.classList.remove("hidden");
}

resultOffer.addEventListener("submit", (e) => {
  e.preventDefault();
  const name = resultName.value.trim();
  if (!name) return;
  resultOffer.querySelector("button").disabled = true;
  _rememberName(name);
  ws.addResult(name);
});

function _onResultAdded({ place }) {
  resultAdded.textContent = TEXT.resultAdded(place);
  resultOffer.classList.add("hidden");
  resultAdded.classList.remove("hidden");
  _loadBestResults();
}

/** The tables open with the one where the game that just ended belongs. */
function _loadBestResults() {
  bestResults.load(game.state.kind, game.state.players.length);
}

function _onRematchStatus(msg) {
  if (rejoin?.quiet) {
    /* Back at the result, while others have asked for another game already */
    const { playAgain } = rejoin;
    _endRejoin();
    if (playAgain) ws.playAgain();
  }
  rematchLine.textContent = msg.players.length > 0 ? TEXT.rematch(msg.players) : "";
  rematchLine.classList.remove("game-over-overlay__rematch--error");
  if (game?.state.game_over) _renderActions();  /* the player may be looking at the board */
  if (waitingView.classList.contains("hidden")) return;
  /* The seats move here too */
  Object.assign(room, { missing: msg.waiting_for, players: msg.seats, me: msg.player_index, isHost: msg.is_host });
  _renderWaitingPlayers();
}

/** Clear away the game that ended here before; the chat stays, as do the people. */
function _clearTable() {
  game = null;
  finishLaying();
  resetRackOrder();
  setExchangeMode(false);
  rematchLine.textContent = "";
  _showResult(false);
}

function _onGameStarted() {
  _clearTable();
  room.gameStarts = true;
}

function _onGameState(msg) {
  room.me = msg.your_player_index;  /* the seats are mixed at the start of a game */
  /* The best offer is chosen until the player chooses another one, and that
     choice lasts as long as the offers stay the same */
  const offers = JSON.stringify(game?.state.form_offers);
  game ??= _newGame(msg);
  game.state = msg;
  if (offers !== JSON.stringify(msg.form_offers)) game.claim = msg.form_offers[0]?.field ?? null;
  game.refusal = null;
  learnForms(msg.move_history.flatMap((move) => move.words ?? []));
  if (gameView.classList.contains("hidden")) showView(gameView);
  /* Only here: the values are those of the moment when the server sent them,
     and drawing the same state again must not set the clocks back */
  _syncClocks(msg.turn_time_remaining, msg.game_clock, msg.clock_waits);
  _renderGame();
}

function _onMoveRefused(msg) {
  game.refusal = msg;
  _renderGame();
}

function _onGameOver(msg) {
  /* The result is on the screen, and there is no game to return to */
  _forgetSeat();
  if (game.winners) return;  /* told before, and then the connection was lost */
  resultOffer.classList.add("hidden");  /* the server asks right after this, if it asks at all */
  resultName.value = "";  /* somebody else may have played the game before on this page */
  resultAdded.classList.add("hidden");
  _loadBestResults();
  toast.hide();
  _closeSheets();
  infoModal.close();
  looksPanel.close();
  finishLaying();
  const best = Math.max(...msg.scores.map((s) => s.final_score));
  game.winners = msg.scores.filter((s) => s.final_score === best).map((s) => s.name);
  _renderActions();
  _renderGameOver(msg.scores);
}

/** The question to the challenged player; it stays until this player or the state answers it. */
function _renderChallenge() {
  const { challenge } = game.state;
  if (challenge?.yours) {
    challengeText.textContent = `${challenge.challenger} vaidlustab sinu käigu. Kas võtad tagasi?`;
  }
  const isOpen = Boolean(challenge?.yours) && request?.about !== "verdict";
  if (isOpen && !challengePrompt.open) _openWindow(challengePrompt);
  if (!isOpen) challengePrompt.close();
}
/* The game waits for the answer, so this window does not close without one */
challengePrompt.addEventListener("keydown", (e) => {
  if (e.key === "Escape") e.preventDefault();
});
challengePrompt.addEventListener("cancel", (e) => e.preventDefault());

function _onChallengeResolved(msg) {
  const text = EVENTS[msg.result]?.(msg);
  if (text) toast.show(text);
  if (msg.result === "accepted") playTile(0, 0.45);  /* the tiles leave the board */
}

/** Show the whole message that is being typed. The next message does it, and a tap on the list. */
let finishTyping = () => {};
chatMessages.addEventListener("click", () => finishTyping());

function _onChat(msg) {
  if (msg.about_move) return;  /* the moves come with the state of the game */

  const seen = _chatIsVisible();
  _forgetNewMarks();

  const isMine = !msg.system && msg.seat === room.me;
  const follow = isMine || atEnd(chatMessages);
  const item = addMessage(chatMessages, msg.system ? null : msg.player_name, msg.text);
  if (!seen && !msg.system && !isMine) {
    item.classList.add("is-new");
    unread++;
    _renderUnread();
  }
  if (follow) chatMessages.scrollTop = chatMessages.scrollHeight;
  if (game) _renderLine(_isMyTurn());  /* on a phone the message may have pushed the last move away */
  if (!msg.system && !isMine) {
    heard.textContent = `${msg.player_name}: ${msg.text}`;
    finishTyping();
    const times = typingTimes(msg.text);
    const silence = playTyping(msg.text, times);
    const showAll = seen ? typeMessage(item, times) : () => {};
    finishTyping = () => {
      silence();
      showAll();
    };
  }
}

/* ------------------------------------------------------------------ */
/*  Waiting room                                                       */
/* ------------------------------------------------------------------ */

function _showWaitingRoom() {
  _clearLobbyErrors();
  showView(waitingView);
  /* The code lies there in letter tiles; its text is still the plain code */
  waitingRoomCode.replaceChildren(...[...room.code].map(_letterTile));
  _renderWaitingPlayers();
}

/** Whether strangers see this game on the first page; only the host can change that. */
function _renderVisibility() {
  waitingPublicToggle.checked = room.isPublic;
  document.getElementById("waiting-public").classList.toggle("hidden", !room.isHost);
  document.getElementById("waiting-public-note").classList.toggle("hidden", room.isHost || !room.isPublic);
}

const SEATS = 4;

/** One of the four seats: a player with the first letter of the name on a tile, or a free one. */
function _seat(name, i) {
  const seat = document.createElement("li");
  seat.className = "seat";
  const tile = _letterTile(name?.[0].toUpperCase());
  tile.setAttribute("aria-hidden", "true");
  seat.append(tile);
  if (name === undefined) {
    seat.classList.add("seat--free");
    seat.setAttribute("aria-label", TEXT.freeSeat);
    return seat;
  }
  const isComputer = room.computers.has(name);
  seat.classList.toggle("seat--computer", isComputer);
  seat.classList.toggle("seat--you", i === room.me);
  seat.append(_span("seat__name", name));
  const roles = [...(i === 0 && !isComputer ? [TEXT.host] : []), ...(i === room.me ? [TEXT.you] : [])];
  if (roles.length > 0) seat.append(_span("seat__role", roles.join(" · ")));
  return seat;
}

/** The seats, and what this player may do: all of it changes when the seats move. */
function _renderWaitingPlayers() {
  _renderVisibility();
  waitingPlayerList.replaceChildren(...Array.from({ length: SEATS }, (_, i) => _seat(room.players[i], i)));
  waitingComputers.classList.toggle("hidden", !room.isHost || room.players.length >= SEATS);

  const tooFew = room.players.length < 2;
  startGameBtn.classList.toggle("hidden", !room.isHost);
  startGameBtn.disabled = tooFew;
  /* One button stands out: first the invitation, then the start */
  inviteBtn.classList.toggle("key--main", room.isHost && tooFew);

  let status = "";  /* why the game does not start yet */
  if (room.missing.length > 0) status = TEXT.rematchWaiting(room.missing);
  else if (!room.isHost) status = TEXT.whoStarts(room.players[0]);
  else if (tooFew) status = TEXT.tooFew(room.isPublic);
  waitingStatus.textContent = [room.notice, status].filter(Boolean).join(" ");
}

/* ------------------------------------------------------------------ */
/*  Turn notifications                                                 */
/* ------------------------------------------------------------------ */

/** Update browser tab title based on turn state. */
function _updateTabTitle(isMyTurn) {
  document.title = isMyTurn
    ? `Sinu käik! - ${DEFAULT_TITLE}`
    : DEFAULT_TITLE;
}

/* ------------------------------------------------------------------ */
/*  Game rendering                                                     */
/* ------------------------------------------------------------------ */

let boardInitialized = false;
let rackInitialized = false;

function _renderGame() {
  /* Initialize board and rack once */
  if (!boardInitialized) {
    initBoard(boardContainer, {
      onCellClick: _handleBoardCellClick,
      onCellRightClick: _handleBoardCellRightClick,
      onTileDrop: _handleBoardTileDrop,
      onKey: _handleBoardKey,
    });
    boardInitialized = true;
  }
  if (!rackInitialized) {
    initRack(rackContainer, {
      onTileSelect: () => {
        clearSupplySelection();
        _goToBoard();
      },
      onExchangeChange: _renderActions,
    });
    initCard(cardArea, {
      onChoose: _chooseClaim,
      onSelect: () => {
        clearSelection();
        _goToBoard();
      },
      onOpen: () => _setSheets({ formsOpen: true }),
      onClose: _closeSheets,
    });
    rackInitialized = true;
  }

  const isMyTurn = _isMyTurn();
  _updateTabTitle(isMyTurn);

  if (!isMyTurn) game.noHint = false;
  /* The time can run out while the player chooses tiles to exchange */
  if (!isMyTurn && isExchangeMode()) setExchangeMode(false);

  const isFirstLook = game.shown === null;
  const { turnStarts, exchanged, played, lay, stopLaying, added, takenBack } = newsOf(game.shown, game.state, room.me);
  game.shown = game.state;

  if (stopLaying) finishLaying();
  lay.forEach(({ index, tiles }) => layMove(index, _pieces(tiles)));
  _drawBoard();
  const { carried } = game;
  game.carried = null;
  if (carried?.from) {
    _settleMovedTile(carried);
  } else {
    _dropOwnTiles(added, carried?.to);
    if (takenBack.length > 0) playTile(0, 0.45);
  }

  const fromRack = game.state.current_turn_tiles.filter((tile) => !_isSupplyTile(tile));
  gameView.classList.toggle("table--domino", _isDomino());
  setRackOfPairs(_isDomino());
  /* A pair is one tile on two squares */
  const drawn = updateRack(game.state.rack, fromRack.length - game.state.current_pairs.length, played);

  /* One after another, in milliseconds: the bag is shaken, for the first tiles
     and when somebody exchanges some; the new tiles come to the rack; and then
     the others knock on the table */
  let time = 0;
  if ((isFirstLook && game.isNew) || exchanged) {
    playBag();
    time = BAG_TIME;
  }
  if (drawn.length > 0 && (!isFirstLook || game.isNew)) time = dropRackTiles(drawn, time + 100) + 200;
  if (lay.length > 0) startLaying(time);
  else if (turnStarts) playSignal(time / 1000);
  _renderNews();
  _renderChallenge();
  _renderControlsNow();
}

/** Whether this tile of the current turn came from beside the board. */
function _isSupplyTile({ row, col }) {
  const isBlank = game.state.blanks.some((blank) => blank.row === row && blank.col === col);
  return game.state.kind === "forms" && isFromSupply(game.state.board[row][col], isBlank);
}

/** The pairs of letters on the board, with those of this turn. */
function _pairs() {
  return [...game.state.laid_pairs, ...game.state.current_pairs];
}

/** For the board: which squares belong to a pair, and to which half of it. */
function _pairSquares() {
  return new Map(_pairs().flatMap((pair) => squaresOf(pair).map(({ row, col }, i) =>
    [`${row},${col}`, { down: pair.down, isFirst: i === 0 }])));
}

/** The card and the supply of a form game; the classic game has neither. */
function _renderCard() {
  const isShown = game.state.kind === "forms";
  gameView.classList.toggle("table--forms", isShown);
  cardArea.classList.toggle("hidden", !isShown);
  if (!isShown) return;
  const canAct = _canAct();
  updateCard({
    supply: game.state.supply,
    taken: _takenFields(),
    offers: game.refusal ? [] : game.state.form_offers,
    chosen: game.claim,
    canTake: canAct && !isExchangeMode() && !game.state.current_turn_tiles.some(_isSupplyTile),
  });
}

/** The claimed fields, but not yet that of a move whose tiles are still on their way. */
function _takenFields() {
  const untold = _untoldMoves().map((move) => move.claim?.field);
  return Object.fromEntries(Object.entries(game.state.form_card)
    .filter(([code]) => !untold.includes(code))
    .map(([code, { player, word }]) => {
      const { name } = game.state.players[player];
      return [code, { name, word, mine: player === room.me, colour: colourClass(name) }];
    }));
}

/** A tap on an offered field: claim this one, or none when it was chosen already. */
function _chooseClaim(code) {
  if (!game.state.form_offers.some((offer) => offer.field === code)) return;
  game.claim = game.claim === code ? null : code;
  if (gameView.classList.contains("table--open")) _closeSheets();  /* chosen on the open cards of a phone */
  _renderActions();
}

/** The offer that will be claimed with this move. */
function _chosenOffer() {
  return game.state.form_offers.find((offer) => offer.field === game.claim);
}

/** Draw the board without the tiles that the others are still laying. */
function _drawBoard() {
  /* Highlight what the others did since this player's own last move; right
     after that move, the move itself */
  const movesToShow = game.state.recent_moves.length > 0
    ? game.state.recent_moves
    : [game.state.last_move];
  const lastMoveTiles = movesToShow.flatMap((move) => move?.tiles ?? []);

  updateBoard({
    board: game.state.board,
    currentTurnTiles: game.state.current_turn_tiles,
    lastMoveTiles,
    blanks: game.state.blanks,
    placement: game.refusal ? "refused" : game.state.score_preview.length > 0 ? "valid" : "open",
    onTheWay: squaresOnTheWay(),
    pairs: _pairSquares(),
    isMyTurn: _isMyTurn(),
  });
}

function _isMyTurn() {
  return game.state.current_player_index === room.me && !game.state.game_over;
}

/* ---- Tiles on their way to the board ---- */

initLaying({
  onPiece: (squares, fall) => {
    _drawBoard();
    dropTile(squares, fall);
  },
  onMove: _renderNews,
});

/** The squares of these tiles in the order of reading; a pair is one piece of two squares. */
function _pieces(squares) {
  const rest = [...squares].sort((a, b) => a.row - b.row || a.col - b.col);
  const pairs = _pairs().map(squaresOf);
  const pieces = [];
  while (rest.length > 0) {
    const [first] = rest;
    const isFirst = ([start]) => start.row === first.row && start.col === first.col;
    const piece = pairs.find(isFirst) ?? [first];
    pieces.push(piece);
    rest.splice(0, rest.length, ...rest.filter((square) => !piece.some((p) => p.row === square.row && p.col === square.col)));
  }
  return pieces;
}

const _covers = (square) => (piece) => piece.some(({ row, col }) => row === square.row && col === square.col);

/**
 * The player's own tiles fall one by one too; there are several after a hint.
 * @param {{row: number, col: number}} [carriedTo] - the pointer has laid this one down already
 */
function _dropOwnTiles(added, carriedTo) {
  _pieces(added).forEach((squares, i) => {
    if (carriedTo && _covers(carriedTo)(squares)) {
      playTile();
      return;
    }
    dropTile(squares, 110, i * 130);
    playTile((i * 130 + 90) / 1000);
  });
}

/** The tile that the pointer carried over the board stays where it is; the one that made room for it slides over. */
function _settleMovedTile({ from, to }) {
  const pieces = _pieces(game.state.current_turn_tiles);
  const [moved, other] = [pieces.find(_covers(to)), pieces.find(_covers(from))];
  if (moved && other && moved !== other) slideTile(other, moved[0]);
  playTile(0, 0.7);  /* one knock, a little softer than for a tile that is laid */
}

/** The history without the moves whose tiles are still on their way. */
function _toldMoves() {
  return game.state.move_history.slice(0, firstMoveOnTheWay());
}

/** The moves whose tiles are still on their way. */
function _untoldMoves() {
  return game.state.move_history.slice(_toldMoves().length);
}

/** What the others did: the list, the scores and the line tell it when the tiles lie on the board. */
function _renderNews() {
  _tellMoves(game.state.move_history);
  _renderScores();
  _renderCard();
  _renderLine(_isMyTurn());
}

/** The line above the rack and the buttons below it. */
function _renderActions() {
  _renderLine(_isMyTurn());
  _renderControlsNow();
}

function _renderControlsNow() {
  _renderControls(_canAct());
}

/** Whether I may move: not while the last move waits for somebody's answer. */
function _canAct() {
  return _isMyTurn() && !game.state.must_wait;
}

function _span(className, text) {
  const span = document.createElement("span");
  span.className = className;
  span.textContent = text;
  return span;
}

/** A cell for each player: name, score, clock and last move. */
function _renderScores() {
  const computers = new Set(game.state.ai_players);
  const untold = _untoldMoves();
  const cells = game.state.players.map((player, i) => {
    const cell = document.createElement("div");
    cell.className = "player";
    cell.classList.toggle("player--turn", i === game.state.current_player_index && !game.state.game_over);
    cell.classList.toggle("player--me", i === room.me);

    const name = _span("player__name", player.name);
    if (computers.has(i)) {
      const short = _shortComputerName(player.name, computers.size > 1);
      name.replaceChildren(
        _span("on-desktop", game.state.players.length > 2 ? short : player.name),
        _span("on-phone", short)
      );
    }
    name.title = player.name;
    cell.classList.add(colourClass(player.name));

    const score = untold
      .filter((move) => move.seat === i)
      .reduce((sum, move) => sum - (move.total_score || 0), player.score);
    const nums = _span("player__nums", "");
    const clock = _span("player__clock", "");
    clock.dataset.player = String(i);
    nums.append(_span("player__score", String(score)));

    cell.append(name, nums, clock);
    return cell;
  });
  /* The line below stays in its place, or a button in it would lose the focus */
  scorePanel.querySelectorAll(".player").forEach((cell) => cell.remove());
  scorePanel.prepend(...cells);
  gameView.dataset.players = String(cells.length);
  gameView.classList.toggle("table--clock-game", clocks.game !== null);
  gameView.classList.toggle("table--clock-turn", Boolean(game.state.turn_time_limit) && clocks.game === null);
  gameView.style.setProperty("--players", String(cells.length));
  /* Against computers alone nobody would read a message */
  gameView.classList.toggle("table--solo", game.state.players.every((_, i) => i === room.me || computers.has(i)));

  const count = TEXT.bag(game.state.tiles_remaining);
  bag.setAttribute("aria-label", count);
  bag.querySelector(".bag__count").textContent = String(game.state.tiles_remaining);
  bag.querySelector(".bag__label").textContent = count;
  document.getElementById("table-room").textContent = TEXT.room(room.code);
  document.getElementById("menu-room").textContent = TEXT.room(room.code);
  _renderClocks();
}

/** "Arvuti (lihtne) 2" has no room on a phone: "Arvuti", or among several "Lihtne 2". */
function _shortComputerName(name, among) {
  const [, base, kind, number] = name.match(/^(.*?) \((.*?)\)(.*)$/) || [null, name];
  return among && kind ? kind[0].toUpperCase() + kind.slice(1) + number : base;
}

/* ---- Clocks ---- */

/** Take over the clocks of a new state, or stop showing any. */
function _syncClocks(turn, game, waits = 0) {
  clocks = { at: Date.now(), waits, turn: turn ?? null, game: game || null };
  clearInterval(clockInterval);
  clockInterval = clocks.turn !== null || clocks.game ? setInterval(_renderClocks, 1000) : null;
}

function _renderClocks() {
  if (!game) return;
  const current = game.state.game_over ? null : game.state.current_player_index;
  scorePanel.querySelectorAll(".player__clock").forEach((el) => {
    const i = Number(el.dataset.player);
    const left = secondsLeft(clocks, i, current, Date.now());
    if (left === null) {
      el.replaceChildren();
      return;
    }
    if (clocks.game && i === room.me) {
      if (left < 0 && game.timeLeft >= 0 && game.timeLeft !== null) toast.show(TEXT.timeIsOver);
      game.timeLeft = left;
    }
    const runs = clocks.game ? clocks.game.running_for === i : true;
    const urgent = clocks.game ? left < 0 || (left <= 30 && runs) : left <= 15;
    el.classList.toggle("player__clock--runs", runs);
    el.classList.toggle("player__clock--urgent", urgent);
    const share = Math.max(0, Math.min(1, left / (clocks.game?.limit ?? game.state.turn_time_limit)));
    el.innerHTML = clocks.game ? dial(share, `clock-${i}`, pointsLost(left)) : sandglass(share);
    el.append(_span("player__time", formatTime(left)));
  });
}

/* ---- The line above the rack ---- */

/**
 * What the line says and which of its buttons it needs. All of it comes from
 * the state, so that a reload cannot make a question disappear while the game
 * still waits for the answer.
 * @returns {{text?: string, turn?: string, kind?: "good"|"refused", buttons?: HTMLElement[], moves?: object[]}}
 *   *turn* stands before the text and says who plays now, *moves* are what the others did
 */
function _lineContent(isMyTurn) {
  const { approval, challenge, last_move: lastMove, recent_moves: recent } = game.state;
  if (game.state.game_over) {
    /* Seen when the player puts the result away to look at the board */
    const text = rematchLine.textContent || (game.winners ? TEXT.gameOver(game.winners) : "");
    return { text, buttons: [seeResultBtn] };
  }
  if (isExchangeMode()) return { text: TEXT.chooseTiles() };
  if (request?.about === "hint") return { text: TEXT.hintPending };

  if (approval) {
    return approval.yours && !approval.challenged
      ? {
          text: TEXT.notInDictionary(approval.player_name, approval.words),
          buttons: [challengeBtn, forcedWordOk],
        }
      : { text: TEXT.needsApproval(approval.words) };
  }
  if (challenge) return { text: TEXT.challenged(challenge) };

  if (game.refusal) {
    const { reason, words } = game.refusal;
    /* An approval can only help a word that the dictionary lacks, and only a
       person can give it: against computers alone the server refuses it too */
    const computers = new Set(game.state.ai_players);
    const canAsk = reason === "words" &&
      game.state.players.some((p, i) => i !== room.me && !computers.has(i));
    return {
      kind: "refused",
      text: reason === "words" ? TEXT.refused.words(words) : TEXT.refused[reason],
      buttons: canAsk ? [forceSubmitBtn] : [],
    };
  }

  if (game.state.score_preview.length > 0) return { kind: "good", text: _previewText() };
  if (_hasTilesPlaced()) return { text: "" };

  /* Placing a tile accepts the last move, so the button goes with it */
  const buttons = lastMove?.challengeable ? [challengeBtn] : [];
  if (game.noHint) return { text: _canExchange() ? TEXT.noHint() : TEXT.noHintNoExchange(), buttons };
  const turn = isMyTurn ? TEXT.yourTurn : TEXT.waiting(game.state.players[game.state.current_player_index].name);
  return { turn, buttons, moves: recent };
}

/** Whether the list shows the last *count* moves now; a small phone has no room for it. */
function _areInList(count) {
  const first = [...chatMessages.querySelectorAll(".story-move:not([hidden])")].at(-count);
  if (!first || !_listIsShown()) return false;
  return first.getBoundingClientRect().top >= chatMessages.getBoundingClientRect().top - 1;
}

/** What the others did. The list tells it better, so with the list in sight the line says it only aloud. */
function _movesInLine(moves) {
  if (moves.length === 0) return [];
  const { kind, players } = game.state;
  const [move] = moves;
  const isOne = moves.length === 1;
  const all = moves.map((m) => `${m.player_name}: ${shortMoveText(m, kind)}`).join(" · ");
  if (_areInList(moves.length)) return [_span("only-heard", isOne ? moveText(move, kind) : all)];
  if (!isOne) return linkWords(all, moves.flatMap((m) => (m.words || []).map((entry) => entry.word)));
  if (move.action !== "word") return [moveText(move, kind)];
  const { name, words, more, score } = storyOf(move, kind);
  const told = (players.length > 2 ? `${name}: ` : "") + words.join(", ").toUpperCase();
  return [...linkWords(told, words), " ", _span("line__score", score), ...(more ? [" ", _span("line__more", more)] : [])];
}

function _renderLine(isMyTurn) {
  /* Until their tiles lie on the board, the line keeps what it said before */
  const waits = firstMoveOnTheWay() < Infinity && !isExchangeMode() && request?.about !== "hint";
  const { text = "", turn, kind, buttons = [], moves = [] } = waits ? {} : _lineContent(isMyTurn);
  if (!waits) {
    const parts = [...(turn ? [_span("line__turn", turn), " "] : []), text, ..._movesInLine(moves)].filter(Boolean);
    const said = parts.map((part) => (part.className ?? "") + (part.textContent ?? part)).join("|");
    if (lineText.dataset.said !== said) {  /* read aloud once */
      lineText.dataset.said = said;
      lineText.replaceChildren(...parts);
    }
  }
  line.classList.toggle("line--mine", isMyTurn);
  line.classList.toggle("line--good", kind === "good");
  line.classList.toggle("line--refused", kind === "refused");
  for (const button of [forceSubmitBtn, challengeBtn, forcedWordOk, seeResultBtn]) {
    button.classList.toggle("hidden", !buttons.includes(button));
    button.disabled = request?.about === "verdict";
  }
}

/** The score of the tiles on the board, word by word. */
function _previewText() {
  const parts = game.state.score_preview.map((e) => `${e.word.toUpperCase()}: ${e.score}`);
  let total = game.state.score_preview.reduce((sum, e) => sum + e.score, 0);
  if (game.state.turn_bonus) {
    parts.push(`${game.state.turn_bonus} lisapunkti`);
    total += game.state.turn_bonus;
  }
  const offer = _chosenOffer();
  if (offer) {
    parts.push(`${fieldText(offer)}: ${offer.points}`);
    total += offer.points;
  }
  return `${parts.join(" + ")} = ${total}\u00a0punkti`;
}

/* ---- Buttons ---- */

/** The bag must hold a full rack for an exchange, as in the rules. */
function _canExchange() {
  return game.state.tiles_remaining >= 7;
}

/** Whether tiles of this turn lie on the board; the server tells only their owner. */
function _hasTilesPlaced() {
  return game.state.current_turn_tiles.length > 0;
}

function _renderControls(canAct) {
  const hasTilesPlaced = _hasTilesPlaced();
  _renderCard();
  _showKindHelp(game.state.kind);

  /* Open also for a move that will be refused, because the answer says what is
     wrong; the same tiles need no second answer */
  submitBtn.disabled = !canAct || !hasTilesPlaced || game.refusal !== null;
  arrangeBtn.textContent = hasTilesPlaced ? TEXT.recall : TEXT.shuffle;
  passBtn.disabled = !canAct;
  exchangeBtn.disabled = !canAct || !_canExchange() || hasTilesPlaced;
  hintBtn.classList.toggle("hidden", !game.state.hints);
  hintBtn.disabled = !canAct || request?.about === "hint" || game.noHint;

  controls.classList.toggle("controls--exchange", isExchangeMode());
  const chosen = getExchangeSelection().length;
  exchangeOkBtn.textContent = TEXT.exchangeSome(chosen);
  exchangeOkBtn.disabled = chosen === 0;

  /* Disable board interaction when not our turn */
  boardContainer.querySelector(".board").classList.toggle("board--disabled", !canAct && !game.state.game_over);
}

/* ------------------------------------------------------------------ */
/*  Game over                                                          */
/* ------------------------------------------------------------------ */

function _renderGameOver(scores) {
  /* A form game tells apart what the words brought and what the card did, and
     the penalty of a chess clock shows only when somebody has one */
  const hasCard = scores.some((s) => s.card_points !== undefined);
  const hasPenalty = scores.some((s) => s.time_penalty !== 0);
  const red = "var(--btn-danger)";
  const green = "var(--turn-green)";

  /* The heading of each column, and the text and the colour of its cells */
  const columns = [
    ["Mängija", (s) => [s.name]],
    ["Sõnad", (s) => [s.word_score - (s.card_points ?? 0)]],
    ...(hasCard ? [["Vormid", (s) => [s.card_points]]] : []),
    ["Tähed", (s) => (s.tile_deduction < 0 ? [s.tile_deduction, red] : ["—"])],
    ["Boonus", (s) => (s.tile_bonus > 0 ? [`+${s.tile_bonus}`, green] : ["—"])],
    ...(hasPenalty ? [["Aeg", (s) => (s.time_penalty < 0 ? [s.time_penalty, red] : ["—"])]] : []),
    ["Kokku", (s) => [s.final_score]],
  ];
  const row = (tag, cells) => {
    const tr = document.createElement("tr");
    for (const [text, colour = ""] of cells) {
      const cell = document.createElement(tag);
      cell.textContent = String(text);
      cell.style.color = colour;
      tr.append(cell);
    }
    return tr;
  };

  const head = document.createElement("thead");
  head.append(row("th", columns.map(([heading]) => [heading])));
  const best = Math.max(...scores.map((s) => s.final_score));
  const body = document.createElement("tbody");
  for (const s of scores) {
    const tr = row("td", columns.map(([, cell]) => cell(s)));
    tr.lastElementChild.style.fontWeight = "700";
    tr.classList.toggle("game-over-table__winner", s.final_score === best);
    body.append(tr);
  }
  const table = document.createElement("table");
  table.className = "game-over-table";
  table.classList.toggle("game-over-table--seven", columns.length === 7);
  table.append(head, body);

  const heading = document.createElement("h2");
  heading.textContent = "Mäng läbi";
  const notes = [];
  if (scores.some((s) => s.tile_deduction !== 0 || s.tile_bonus > 0)) {
    notes.push("Tähed: allesjäänud tähtede väärtus lahutatakse skoorist. " +
      "Boonus: tühjaks mänginud mängija saab teiste allesjäänud tähtede väärtuse.");
  }
  if (hasPenalty) notes.push("Aeg: kui mängija aeg saab otsa, läheb iga alanud 6 sekundi eest maha 1 punkt.");
  gameOverScores.replaceChildren(heading, table, ...notes.map((text) =>
    Object.assign(document.createElement("p"), { className: "game-over-note", textContent: text })));
  _showResult(true);
}

/** Put the result away and leave the finished board in sight, also for a picture of it. */
function _seeBoard() {
  _showResult(false);
  seeResultBtn.focus();
}
document.getElementById("see-board-btn").addEventListener("click", _seeBoard);
seeResultBtn.addEventListener("click", () => _showResult(true));
gameOverOverlay.addEventListener("click", (e) => {
  if (e.target === gameOverOverlay) _seeBoard();
});
gameOverOverlay.addEventListener("keydown", (e) => {
  if (e.key === "Escape") _seeBoard();
});

/** The result lies over the table, and the keyboard must not get behind it. */
function _showResult(show) {
  gameOverOverlay.classList.toggle("hidden", !show);
  gameView.inert = show;
  if (show) gameOverOverlay.querySelector(".game-over-overlay__card").focus();
}

/* ------------------------------------------------------------------ */
/*  User interactions                                                  */
/* ------------------------------------------------------------------ */

/** Whether the board takes a tile of this player now, or gives one back. */
function _mayLay() {
  return game !== null && _canAct() && !isExchangeMode();
}

/* With the keyboard, the player goes from the rack to the board with the chosen
   tile, and back for the next one. The Tab key alone would be a long way: the
   list of moves and the buttons are between the two. */

function _goToBoard() {
  if (_mayLay() && rackContainer.parentElement.querySelector(".rack-tile:focus-visible")) focusBoard();
}

/** After the last tile the player stays on the board. */
function _goToRack() {
  if (game.state.rack.length > 1) focusRack();
}

boardContainer.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  clearSelection();
  clearSupplySelection();
  focusRack();
});

/**
 * Take the tile of this turn back from this square, if there is one. It is then
 * the chosen tile, so the next tap can lay it on another square.
 */
function _takeBack(row, col) {
  const { board, current_turn_tiles, blanks } = game.state;
  const isHere = (tile) => tile.row === row && tile.col === col;
  if (!current_turn_tiles.some(isHere)) return false;
  ws.removeTile(row, col);
  clearSelection();
  clearSupplySelection();
  const pair = _pairOfTurn({ row, col });
  if (_isSupplyTile({ row, col })) chooseReturningLetter(board[row][col]);
  else if (pair) chooseReturning((pair.down ? "|" : "-") + pair.text);
  else chooseReturning(blanks.some(isHere) ? "_" : board[row][col]);
  return true;
}

/** The pair of this turn that covers this square. */
function _pairOfTurn({ row, col }) {
  return game.state.current_pairs.find((pair) =>
    squaresOf(pair).some((square) => square.row === row && square.col === col));
}

/**
 * Take a tile of this turn to another square. A pair can come to lie over one of
 * its own two squares, and two tiles of this turn change places if they have the
 * same shape.
 */
function _moveTile(from, to) {
  if (from.row === to.row && from.col === to.col) return;
  const isEmpty = game.state.board[to.row][to.col] === null;
  const isOwn = game.state.current_turn_tiles.some((tile) => tile.row === to.row && tile.col === to.col);
  const [pair, other] = [_pairOfTurn(from), _pairOfTurn(to)];
  if (!isEmpty && !(isOwn && pair?.down === other?.down)) return;
  game.carried = { from, to };
  ws.moveTile(from.row, from.col, to.row, to.col);
}

/* A player drags a tile to the board, or chooses it and then clicks on a
   square. Both ways end in one of the next two functions. */

function _laySupplyTile(row, col, letter) {
  if (game.state.board[row][col] !== null) return;
  ws.placeSupplyTile(row, col, letter);
  clearSupplySelection();
  if (isBoardInUse()) focusRack();
}

/**
 * @param {number} localIdx - the place of the tile on the rack, as the player sees it
 * @param {number} [half] - which letter of a pair belongs on this square: 0 or 1
 */
function _layRackTile(row, col, localIdx, half = 0) {
  const { board, rack } = game.state;
  const serverIdx = localToServerIdx(localIdx, rack);
  const letter = rack[serverIdx];
  if (letter === undefined) return;
  if (sortOf(letter) && half === 1) {
    if (stands(letter)) row -= 1;
    else col -= 1;
  }
  if (row < 0 || col < 0 || board[row][col] !== null) return;
  const byKeys = isBoardInUse();
  const lay = (chosenLetter) => {
    ws.placeTile(row, col, serverIdx, chosenLetter);
    giveAway([localIdx]);
    clearSelection();
    if (byKeys) _goToRack();
  };
  if (letter === "_") showBlankPicker(lay);
  else lay();
}

/* ---- A word that the player types on the board ---- */

/**
 * The keys wait here until the server has answered to the one before. A letter
 * is sent with its place on the rack, and that changes with each tile.
 */
const typing = { keys: [], waits: false, down: false };

/** A key on a square of the board. @returns {boolean} whether it had its effect here */
function _handleBoardKey(row, col, key) {
  if (!_mayLay()) return false;
  if (key === " ") {
    typing.down = !typing.down;
    showDirection(typing.down);
    return true;
  }
  const isTileChosen = getSelectedTileIdx() !== null || getSelectedSupplyLetter() !== null;
  if (key === "Enter" && isTileChosen) return false;  /* that one is laid, as with a click */
  clearSelection();
  clearSupplySelection();
  typing.keys.push(key);
  _typeNext();
  return true;
}

function _typeNext() {
  while (typing.keys.length > 0 && !typing.waits) {
    const here = focusedSquare();
    if (!here || !_mayLay()) {
      typing.keys = [];
      return;
    }
    const key = typing.keys.shift();
    if (key === "Enter") submitBtn.click();
    else _doStep(stepFor(key, _typingTable(), here, typing.down), key);
  }
}

function _typingTable() {
  const { board, rack, current_turn_tiles, supply, kind } = game.state;
  const maySupply = kind === "forms" && !current_turn_tiles.some(_isSupplyTile);
  return { board, own: current_turn_tiles, rack: rack.filter((tile) => !sortOf(tile)), supply: maySupply ? supply : [] };
}

/** @param {import("./typing.js").Step} step */
function _doStep({ lay, tile, ofSupply, takeBack, next, missing }, letter) {
  if (missing === "tile") {
    /* It lies beside the board, but this move has taken one already */
    const isBeside = game.state.kind === "forms" && game.state.supply.includes(letter);
    toast.show(isBeside ? TEXT.oneForeign : TEXT.noTile(letter.toUpperCase()));
  }
  if (takeBack) ws.removeTile(takeBack.row, takeBack.col);
  if (lay && ofSupply) ws.placeSupplyTile(lay.row, lay.col, tile);
  if (lay && !ofSupply) {
    const place = placeOf(tile);
    ws.placeTile(lay.row, lay.col, localToServerIdx(place, game.state.rack), tile === "_" ? letter : undefined);
    giveAway([place]);
  }
  typing.waits = Boolean(lay || takeBack);
  if (next) focusBoard(next);
}

/** @param {string} dragged - what the tile says about itself, see rack.js, card.js and board.js */
function _handleBoardTileDrop(row, col, dragged) {
  if (!_mayLay()) return;
  const supplyLetter = draggedSupplyLetter(dragged);
  const from = draggedSquare(dragged);
  if (from) {
    _moveTile(from, { row, col });
    return;
  }
  game.carried = { to: { row, col } };
  if (supplyLetter) {
    _laySupplyTile(row, col, supplyLetter);
  } else {
    const [localIdx, half] = dragged.split("/").map(Number);
    _layRackTile(row, col, localIdx, half);
  }
}

function _handleBoardCellClick(row, col) {
  if (!_mayLay() || _takeBack(row, col)) return;
  const supplyLetter = getSelectedSupplyLetter();
  const localIdx = getSelectedTileIdx();
  if (supplyLetter) _laySupplyTile(row, col, supplyLetter);
  else if (localIdx !== null) _layRackTile(row, col, localIdx);
}

function _handleBoardCellRightClick(row, col) {
  if (_mayLay()) _takeBack(row, col);
}

/* When something on the page is selected, a browser drags all of it, and the whole
   board seems to come along. At the table only a tile can be dragged */
gameView.addEventListener("dragstart", (e) => {
  const from = e.target.nodeType === Node.ELEMENT_NODE ? e.target : e.target.parentElement;
  if (!from.closest('[draggable="true"]')) e.preventDefault();
});

/* The words stand in the list of moves and in the line above the rack. With a
   key held down the browser follows the link, as it does everywhere */
gameView.addEventListener("click", (e) => {
  const link = e.target.closest("a[data-word]");
  if (!link || e.ctrlKey || e.metaKey || e.shiftKey) return;
  if (toggleSlip(link)) e.preventDefault();
});
/* The word would move away from its slip */
chatMessages.addEventListener("scroll", hideSlip);
addEventListener("resize", hideSlip);

function _toggleExchange(on) {
  const byKeys = controls.querySelector(":focus-visible") !== null;
  setExchangeMode(on);
  _renderActions();
  /* The button has just gone */
  if (byKeys && on) focusRack();
  else if (byKeys) _goOn();
}

/* ------------------------------------------------------------------ */
/*  Error display                                                      */
/* ------------------------------------------------------------------ */

/** The message box over the game. A new message replaces the old one and its timer. */
const toast = {
  timer: null,
  show(text, isError = false) {
    errorToast.textContent = text;
    errorToast.className = isError ? "toast toast--error" : "toast";
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.hide(), 4000);
  },
  hide() {
    clearTimeout(this.timer);
    errorToast.classList.add("hidden");
  },
};

/**
 * Ask a question that the player must answer before anything happens.
 * @param {boolean} [isFinal] - whether "yes" ends something, and so is red
 * @returns {Promise<boolean>} true for the first button; Esc counts as the second
 */
function _ask(question, yes, no, isFinal = true) {
  document.getElementById("ask-text").textContent = question;
  const yesBtn = document.getElementById("ask-yes");
  yesBtn.textContent = yes;
  yesBtn.classList.toggle("btn--danger", isFinal);
  yesBtn.classList.toggle("btn--secondary", !isFinal);
  document.getElementById("ask-no").textContent = no;
  askDialog.returnValue = "";
  askDialog.showModal();
  return new Promise((resolve) => {
    askDialog.addEventListener("close", () => resolve(askDialog.returnValue === "yes"), {
      once: true,
    });
  });
}

/** An error, on the first page or over the game. */
function showError(message) {
  if (!lobbyView.classList.contains("hidden")) {
    _lobbyError(message);
  } else if (!waitingView.classList.contains("hidden")) {
    waitingStatus.textContent = message;  /* the box for errors belongs to the table */
  } else if (!gameOverOverlay.classList.contains("hidden")) {
    rematchLine.textContent = message;  /* and lies in the dark behind the result */
    rematchLine.classList.add("game-over-overlay__rematch--error");
  } else {
    toast.show(message, true);
  }
}

/**
 * Show an error on the first page or in its open window, below the field that it is about.
 * On a phone that may be a screen away from the button, so the page moves there.
 * @param {HTMLInputElement} [field] - what the player has to fill in
 */
function _lobbyError(message, field = null) {
  _clearLobbyErrors();
  const place = field
    ? document.getElementById(field.getAttribute("aria-describedby"))
    : lobbyView.querySelector("dialog[open] [data-error]") ?? lobbyError;
  place.textContent = message;
  if (field) {
    field.setAttribute("aria-invalid", "true");
    field.focus();
  }
  (field || place).scrollIntoView({ block: "center" });
}

function _clearLobbyErrors() {
  lobbyView.querySelectorAll(".first__error").forEach((place) => { place.textContent = ""; });
  for (const field of [nameInput, roomCodeInput]) field.removeAttribute("aria-invalid");
}

/* The browser keeps the last name, so that nobody types it again on another day.
   A game against the computer asks for none and takes this one. */
const NAME_KEY = "scrabble-name";
try {
  nameInput.value = localStorage.getItem(NAME_KEY) ?? "";
} catch { /* no storage: the field stays empty */ }

function _rememberName(name) {
  nameInput.value = name;
  try {
    localStorage.setItem(NAME_KEY, name);
  } catch { /* no storage: the name lasts until the page closes */ }
}

/** The name on the first page, or null after asking for it. */
function _requiredName() {
  const name = nameInput.value.trim();
  if (name) {
    _rememberName(name);
    return name;
  }
  _lobbyError(TEXT.nameMissing, nameInput);
  return null;
}

/* ------------------------------------------------------------------ */
/*  Event listeners                                                    */
/* ------------------------------------------------------------------ */

const publicToggle = document.getElementById("public-toggle");
const waitingPublicToggle = document.getElementById("waiting-public-toggle");
waitingPublicToggle.addEventListener("change", () => ws.setPublic(waitingPublicToggle.checked));
const hintsToggle = document.getElementById("hints-toggle");

/* --- The settings of a game: how time is counted, and the hints --- */

const newDialog = document.getElementById("new-dialog");
const joinDialog = document.getElementById("join-dialog");
const timeDialog = document.getElementById("time-dialog");
const timeLimit = initTimeWindow(timeDialog, () => _showSettings());

/** What holds, on the line that opens the settings: "Käiguaeg 2 min · vihjetega". */
function _showSettings() {
  document.getElementById("settings-now").textContent =
    [nameOfTime(...timeLimit.limits()), ...(newDialog.dataset.with === "others" ? [TEXT.hints(hintsToggle.checked)] : [])].join(" · ");
}
hintsToggle.addEventListener("change", _showSettings);
document.getElementById("settings-btn").addEventListener("click", () => _openWindow(timeDialog));

/* --- The three doors: a game against the computer, a new one with others, or one that waits --- */

/** Whoever opened an invitation enters only a name: the window says so and hides the other games. */
function _setInvited(invited) {
  lobbyView.classList.toggle("lobby--invited", invited);
  document.getElementById("join-title").textContent = TEXT.joinTitle(invited);
  document.getElementById("code-label").textContent = TEXT.codeLabel(invited);
}

/** @param {"computer"|"others"|"join"} door */
function _openDoor(door) {
  _clearLobbyErrors();
  const dialog = door === "join" ? joinDialog : newDialog;
  if (door !== "join") {
    /* The same window and the same settings, but only people need a name and hints */
    newDialog.dataset.with = timeDialog.dataset.with = door;
    document.getElementById("new-title").textContent = TEXT.newGame[door];
    for (const id of ["settings-label", "time-title"]) document.getElementById(id).textContent = TEXT.settingsLabel[door];
    _showSettings();
  }
  if (door !== "computer") dialog.querySelector(".name-slot").append(document.getElementById("name-block"));
  _openWindow(dialog);
  /* On a phone the keyboard would cover half of what has just opened */
  if (door !== "computer" && matchMedia("(pointer: fine)").matches) {
    /* Whoever wants to join and has a name lacks only the code. Otherwise the name comes first, and Enter goes on with a kept one */
    const lacksCode = door === "join" && nameInput.value !== "" && roomCodeInput.value === "";
    (lacksCode ? roomCodeInput : nameInput).select();
  }
}
document.querySelectorAll("[data-door]").forEach((door) => door.addEventListener("click", () => _openDoor(door.dataset.door)));
joinDialog.addEventListener("close", () => _setInvited(false));
for (const dialog of [newDialog, joinDialog, timeDialog, document.getElementById("results-dialog")]) {
  dialog.querySelectorAll("[data-close]").forEach((button) => button.addEventListener("click", () => dialog.close()));
}

/* --- Classic or with the forms; the browser keeps the choice for the next game --- */

const KIND_KEY = "scrabble-kind";
const kindRow = document.getElementById("kind-row");
let kindOfGame = "classic";

function _chooseKind(kind) {
  const chosen = kindRow.querySelector(`[data-kind="${kind}"]`);
  if (!chosen) return;  /* nothing saved yet */
  kindOfGame = kind;
  choose(kindRow, chosen);
  _showNote(document.getElementById("kind-lines"), kind);
}
_chooseKind(kindOfGame);
chooseWithArrows(kindRow);

kindRow.querySelectorAll("[role=radio]").forEach((choice) => {
  choice.addEventListener("click", () => {
    _chooseKind(choice.dataset.kind);
    try {
      localStorage.setItem(KIND_KEY, choice.dataset.kind);
    } catch { /* no storage: the choice lasts until the page closes */ }
  });
});
try {
  _chooseKind(localStorage.getItem(KIND_KEY));
} catch { /* no storage: the classic game */ }

/** Offer only the games that this server can start; what the browser remembers stays for another day. */
function _offerKinds(kinds) {
  const choices = [...kindRow.querySelectorAll("[role=radio]")];
  for (const choice of choices) choice.classList.toggle("hidden", !kinds.includes(choice.dataset.kind));
  kindRow.parentElement.classList.toggle("hidden", kinds.length < 2);
  const chosen = choices.find((choice) => choice.getAttribute("aria-checked") === "true");
  if (!kinds.includes(chosen.dataset.kind)) _chooseKind("classic");
}

async function _playAgainstComputer(difficulty) {
  _clearLobbyErrors();
  if (!(await _connectFromLobby(difficulty))) return;
  ws.createRoom(nameInput.value.trim() || TEXT.soloName, false, ...timeLimit.limits(), true, kindOfGame);
}

document.getElementById("solo-easy-btn").addEventListener("click", () => {
  _playAgainstComputer("easy");
});
document.getElementById("solo-strong-btn").addEventListener("click", () => {
  _playAgainstComputer("strong");
});

createBtn.addEventListener("click", async () => {
  const name = _requiredName();
  if (!name) return;
  _clearLobbyErrors();
  if (!(await _connectFromLobby())) return;
  ws.createRoom(name, publicToggle.checked, ...timeLimit.limits(), hintsToggle.checked, kindOfGame);
});

nameInput.addEventListener("keydown", (e) => {
  if (e.key !== "Enter") return;
  if (newDialog.open) createBtn.click();
  else if (roomCodeInput.value.length === 4) joinBtn.click();
});

joinBtn.addEventListener("click", async () => {
  const name = _requiredName();
  if (!name) return;
  const code = roomCodeInput.value.trim().toUpperCase();
  if (code.length !== 4) {
    _lobbyError(TEXT.codeMissing, roomCodeInput);
    return;
  }
  _enterRoom(code, name);
});

arrangeBtn.addEventListener("click", () => {
  if (_hasTilesPlaced()) {
    ws.recallTiles();
  } else {
    shuffleRack();
  }
});

startGameBtn.addEventListener("click", () => {
  ws.startGame();
});

addAiBtn.addEventListener("click", () => {
  ws.addAi("easy");
});

addAiStrongBtn.addEventListener("click", () => {
  ws.addAi("strong");
});

/** On a phone the invitation goes through the phone's own sharing menu. */
const canShare = Boolean(navigator.share) && matchMedia("(pointer: coarse)").matches;
inviteBtn.textContent = canShare ? TEXT.invite : TEXT.copyLink;

inviteBtn.addEventListener("click", async () => {
  if (!room) return;
  const url = `${location.origin}${location.pathname}?join=${room.code}`;
  if (canShare) {
    try {
      await navigator.share({ text: TEXT.inviteMessage, url });
    } catch { /* the player closed the menu */ }
    return;
  }
  await _copyText(url);
  inviteBtn.textContent = TEXT.linkCopied;
  setTimeout(() => { inviteBtn.textContent = TEXT.copyLink; }, 2000);
});

async function _copyText(text) {
  /* navigator.clipboard requires HTTPS or localhost — use a fallback otherwise */
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(text);
      return;
    } catch { /* not allowed: fall through */ }
  }
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.select();
  document.execCommand("copy");
  document.body.removeChild(ta);
}

submitBtn.addEventListener("click", () => {
  ws.commitTurn(_chosenOffer()?.field);
});

forceSubmitBtn.addEventListener("click", () => {
  ws.forceCommit();
});

passBtn.addEventListener("click", async () => {
  if (game.state.pass_ends_game) {
    if (!(await _ask(TEXT.passEndsGame, TEXT.passEndsGameYes, TEXT.passEndsGameNo))) return;
  } else if (!_isPhone()) {
    /* On a phone the button is in the menu, where nobody touches it by accident */
    if (!(await _ask(TEXT.askPass, TEXT.askPassYes, TEXT.askPassNo, false))) return;
  }
  ws.passTurn();
});

hintBtn.addEventListener("click", () => {
  _startRequest("hint");
  ws.hint();
});

exchangeBtn.addEventListener("click", () => _toggleExchange(true));
exchangeCancelBtn.addEventListener("click", () => _toggleExchange(false));
exchangeOkBtn.addEventListener("click", () => {
  /* The player may have shuffled the rack, and the server knows its own order */
  ws.exchangeTiles(getExchangeSelection().map((idx) => localToServerIdx(idx, game.state.rack)));
  giveAway(getExchangeSelection());
  _toggleExchange(false);
});

challengeBtn.addEventListener("click", () => {
  _startRequest("verdict");
  ws.challenge();
});

forcedWordOk.addEventListener("click", () => {
  _startRequest("verdict");
  ws.forceAck();
});

challengeAcceptBtn.addEventListener("click", () => {
  _startRequest("verdict");
  ws.challengeAccept();
});

challengeRefuseBtn.addEventListener("click", () => {
  _startRequest("verdict");
  ws.challengeRefuse();
});

playAgainBtn.addEventListener("click", () => {
  if (rejoin) {
    rejoin.playAgain = true;
    _tryRejoinNow();
  } else if (ws?.isOpen) {
    _startRequest("rematch");
    ws.playAgain();
  } else {
    _startRejoin(room.seat, { quiet: true, playAgain: true });
  }
});
leaveBtn.addEventListener("click", () => _backToLobby());

/* The first page offers the way back, for whoever left the waiting room by accident */
leaveWaitingBtn.addEventListener("click", () => _backToLobby(true));
async function _askToLeave() {
  if (game?.state.game_over) {
    _backToLobby();
    return;
  }
  if (await _ask(TEXT.leaveGame(room.code), TEXT.leaveGameYes, TEXT.leaveGameNo)) _backToLobby();
}
document.getElementById("table-leave-btn").addEventListener("click", _askToLeave);

/* Info / Help modal */
infoBtn.addEventListener("click", () => {
  _openWindow(infoModal);
  helpTabs.find((tab) => tab.tabIndex === 0).focus();
});
infoClose.addEventListener("click", () => infoModal.close());

/** Open the help where it tells how to play with the keyboard. */
function _showKeyboardHelp() {
  _openWindow(infoModal);
  _showHelpPart(helpTabs[0]);
  infoModal.querySelector(".help__body").focus();  /* so the arrow keys move the text */
  document.getElementById("help-keyboard").scrollIntoView();
}

/* Whoever plays with the keyboard for the first time in this browser cannot know
   the keys, and learns here where they stand */
const KEYBOARD_HELP_KEY = "scrabble-keyboard-help";
gameView.addEventListener("focusin", (e) => {
  if (!e.target.matches(".rack-tile:focus-visible, .cell:focus-visible")) return;
  try {
    if (localStorage.getItem(KEYBOARD_HELP_KEY)) return;
    localStorage.setItem(KEYBOARD_HELP_KEY, "shown");
  } catch {
    return;  /* without a memory it would come again and again */
  }
  toast.show(TEXT.keyboardHelp);
});

/* The shortcuts. No single letter is one, because a letter can belong to a tile */
document.addEventListener("keydown", (e) => {
  if (!game || gameView.classList.contains("hidden") || gameView.inert) return;
  if (e.target.closest("input, dialog")) return;
  if (e.key === "?") {
    e.preventDefault();
    _showKeyboardHelp();
  } else if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
    e.preventDefault();
    if (!e.repeat) submitBtn.click();
  }
});

/* The panel for the looks */
const looksPanel = document.getElementById("looks");
const looksBtn = document.getElementById("looks-btn");

looksBtn.addEventListener("click", () => {
  _openWindow(looksPanel);
  looksBtn.setAttribute("aria-expanded", "true");
});
looksPanel.addEventListener("close", () => looksBtn.setAttribute("aria-expanded", "false"));
document.getElementById("looks-close").addEventListener("click", () => looksPanel.close());

/* A tap beside the window closes it */
for (const dialog of [infoModal, looksPanel, newDialog, joinDialog, timeDialog, document.getElementById("results-dialog")]) {
  dialog.addEventListener("click", (e) => {
    if (e.target === dialog) dialog.close();
  });
}

/* The parts of the help window behind their tabs; it stays where the player left it */
const helpTabs = [...infoModal.querySelectorAll("[role=tab]")];

function _showHelpPart(tab) {
  for (const other of helpTabs) {
    const chosen = other === tab;
    other.setAttribute("aria-selected", String(chosen));
    other.tabIndex = chosen ? 0 : -1;
    document.getElementById(other.getAttribute("aria-controls")).classList.toggle("hidden", !chosen);
  }
  infoModal.querySelector(".help__body").scrollTop = 0;
}

drawFormTables(document.getElementById("help-cases-table"), document.getElementById("help-verb-table"));

/** Each kind of game but the classic one has a part of its own in the help, which only that game shows. */
function _showKindHelp(kind) {
  for (const of of ["forms", "domino"]) {
    const tab = document.getElementById(`help-tab-${of}`);
    tab.classList.toggle("hidden", of !== kind);
    if (of !== kind && tab.tabIndex === 0) _showHelpPart(helpTabs[0]);
  }
}

helpTabs.forEach((tab) => {
  tab.addEventListener("click", () => _showHelpPart(tab));
  tab.addEventListener("keydown", (e) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (!step) return;
    let next = tab;
    do {
      next = helpTabs[(helpTabs.indexOf(next) + step + helpTabs.length) % helpTabs.length];
    } while (next.classList.contains("hidden"));
    _showHelpPart(next);
    next.focus();
  });
});

/* ---- The player's own choices of looks, kept in this browser ---- */

/**
 * A row of radio buttons that sets a data attribute of the table.
 * @param {string} attribute - the name in dataset, on the table and on the buttons
 * @param {(button: HTMLElement) => void} [onChange] - also called at the start
 */
function _keepChoice(row, attribute, storageKey, onChange = () => {}) {
  const buttons = [...row.querySelectorAll("[role=radio]")];
  const choose = (value) => {
    const chosen = buttons.find((button) => button.dataset[attribute] === value);
    if (!chosen) return;  /* nothing saved yet, or a look that no longer exists */
    gameView.dataset[attribute] = value;
    buttons.forEach((button) => button.setAttribute("aria-checked", String(button === chosen)));
    onChange(chosen);
  };
  for (const button of buttons) {
    button.addEventListener("click", () => {
      choose(button.dataset[attribute]);
      try {
        localStorage.setItem(storageKey, button.dataset[attribute]);
      } catch { /* no storage: the choice lasts until the page closes */ }
    });
  }
  choose(gameView.dataset[attribute]);
  try {
    choose(localStorage.getItem(storageKey));
  } catch { /* no storage: the first look stays */ }
}

const surfaceRow = document.getElementById("surface-row");
surfaceRow.querySelectorAll("button").forEach((button) => { button.title = button.getAttribute("aria-label"); });
_keepChoice(surfaceRow, "surface", "scrabble-surface");
_keepChoice(document.getElementById("board-look-row"), "board", "scrabble-board");

/**
 * A switch for something that is on until the player turns it off.
 * @param {string} on - the value that means on
 * @param {string} off
 * @param {(value: string) => void} apply - also called at the start
 */
function _keepSwitch(button, storageKey, on, off, apply) {
  const set = (value) => {
    button.setAttribute("aria-checked", String(value === on));
    apply(value);
  };
  button.addEventListener("click", () => {
    const value = button.getAttribute("aria-checked") === "true" ? off : on;
    set(value);
    try {
      localStorage.setItem(storageKey, value);
    } catch { /* no storage: the choice lasts until the page closes */ }
  });
  set(on);
  try {
    if (localStorage.getItem(storageKey) === off) set(off);
  } catch { /* no storage: it stays on */ }
}

_keepSwitch(document.getElementById("view-switch"), "scrabble-view", "3d", "flat", (view) => {
  gameView.dataset.view = view;
});
const soundSwitch = document.getElementById("sound-switch");
_keepSwitch(soundSwitch, "scrabble-sound", "on", "off", (value) => setSound(value === "on"));
soundSwitch.addEventListener("click", () => playTile());  /* a first example of what is on now */

_keepChoice(document.getElementById("talk-look-row"), "talk", "scrabble-talk", _showNewest);

roomCodeInput.addEventListener("input", () => {
  _clearLobbyErrors();
  _setRoomCode(roomCodeInput.value.toUpperCase().replace(/[^A-Z]/g, ""));
});
roomCodeInput.addEventListener("keydown", (e) => { if (e.key === "Enter") joinBtn.click(); });
nameInput.addEventListener("input", _clearLobbyErrors);

/* ---- Chat controls ---- */

function _sendChatMessage() {
  const text = chatInput.value.trim();
  if (!text || !ws) return;
  ws.sendChat(text);
  chatInput.value = "";
}

chatSendBtn.addEventListener("click", _sendChatMessage);

chatInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    _sendChatMessage();
  }
});

/* ------------------------------------------------------------------ */
/*  Messages and moves                                                 */
/* ------------------------------------------------------------------ */

/* On a wide screen both stand beside the board, or share a place with two
   tabs. On a phone they are a sheet over the board, as is the menu. */

/** Whether the buttons that open the sheet and the menu are on the screen. */
function _isPhone() {
  return menuBtn.offsetParent !== null;
}

function _setSheets({ talkOpen = false, menuOpen = false, formsOpen = false }) {
  showCards(formsOpen);
  talk.classList.toggle("talk--open", talkOpen);
  menu.classList.toggle("more--open", menuOpen);
  gameView.classList.toggle("table--open", talkOpen || menuOpen || formsOpen);
  talkBtn.setAttribute("aria-expanded", String(talkOpen));
  menuBtn.setAttribute("aria-expanded", String(menuOpen));
  if (!talkOpen) _forgetNewMarks();
  _markRead();
}

function _closeSheets() {
  _setSheets({});
}

/** The newest message or move is at the end of the list. */
function _showNewest() {
  chatMessages.scrollTop = chatMessages.scrollHeight;
  _markRead();
}

talkBtn.addEventListener("click", () => {
  _setSheets({ talkOpen: true });
  finishTyping();
  _showNewest();
});
menuBtn.addEventListener("click", () => {
  _setSheets({ menuOpen: !menu.classList.contains("more--open") });
});
menu.addEventListener("click", (e) => {
  if (e.target.closest("button")) _closeSheets();
});
document.getElementById("talk-close").addEventListener("click", _closeSheets);
/* On a phone the end of the list below the board opens the whole list */
talk.addEventListener("click", (e) => {
  if (_isPhone() && !talk.classList.contains("talk--open") && !e.target.closest("a, button")) talkBtn.click();
});
document.getElementById("shade").addEventListener("click", _closeSheets);
document.addEventListener("keydown", (e) => {
  /* The key closes the slip first, and the list under it stays */
  if (e.key === "Escape" && !isSlipOpen()) _closeSheets();
});

/* ---- Unread messages ---- */

function _listIsShown() {
  return chatMessages.offsetParent !== null && getComputedStyle(chatMessages).visibility === "visible";
}

function _chatIsVisible() {
  return document.visibilityState === "visible" && _listIsShown();
}

/** Whether the few lines below the board of a phone hold all the new messages. */
function _newAreInSight() {
  if (!_isPhone() || talk.classList.contains("talk--open")) return true;  /* the whole list can be read */
  const first = chatMessages.querySelector(".is-new");
  return !first || first.getBoundingClientRect().top >= chatMessages.getBoundingClientRect().top - 1;
}

/** The player sees the messages now; the marks show which of them are new. */
function _markRead() {
  if (unread === 0 || !_chatIsVisible() || !_newAreInSight()) return;
  unread = 0;
  _renderUnread();
}

function _forgetNewMarks() {
  if (unread > 0) return;
  chatMessages.querySelectorAll(".is-new").forEach((item) => item.classList.remove("is-new"));
}

function _renderUnread() {
  gameView.querySelectorAll(".unread").forEach((badge) => {
    badge.textContent = String(unread);
    badge.classList.toggle("hidden", unread === 0);
  });
  talkBtn.setAttribute("aria-label", unread ? `${TEXT.talk}, ${TEXT.unread(unread)}` : TEXT.talk);
}

/* The line, the cards of a form game or a question below take height from the
   list, and then the newest item must not disappear */
let followsNewest = true;
let listHeight = 0;
chatMessages.addEventListener("scroll", () => {
  /* When the height has just changed, it was not the player who left the end */
  if (chatMessages.clientHeight === listHeight) followsNewest = atEnd(chatMessages);
});
new ResizeObserver(() => {
  listHeight = chatMessages.clientHeight;
  if (followsNewest) chatMessages.scrollTop = chatMessages.scrollHeight;
  if (game) _renderLine(_isMyTurn());  /* it tells the last move when the list cannot */
}).observe(chatMessages);

document.addEventListener("visibilitychange", _markRead);
/* Turning the phone, or its keyboard, can open and shorten the list */
window.addEventListener("resize", _showNewest);

/* ---- Moves ---- */

/** What the list tells about a move, with the seat of the player and a name that is short enough. */
function _storyInList(move) {
  const { players, ai_players: computers } = game.state;
  const story = storyOf(move, game.state.kind);
  const seat = players.findIndex((player) => player.name === story.name);
  const label = computers.includes(seat) ? _shortComputerName(story.name, computers.length > 1) : story.name;
  return { ...story, seat, label };
}

/**
 * Add the new moves to the messages. They arrive in the same order as the
 * messages, so each stands where it happened; after a reload the server sends
 * the moves, but no old messages. A move takes its place at once, or a message
 * could come before it, but it shows only when its tiles lie on the board.
 */
function _tellMoves(history) {
  const follow = atEnd(chatMessages);
  history.slice(game.told).forEach((move) => addStoryMove(chatMessages, _storyInList(move)));
  game.told = history.length;
  chatMessages.querySelectorAll(".story-move").forEach((item, i) => { item.hidden = i >= firstMoveOnTheWay(); });
  if (follow) chatMessages.scrollTop = chatMessages.scrollHeight;
}

function _resetClientState() {
  hideSlip();
  room = null;
  game = null;
  boardInitialized = false;
  rackInitialized = false;
  resetRackOrder();
  _dropRequest();
  document.title = DEFAULT_TITLE;
  ws = null;

  /* Clear board and rack containers */
  while (boardContainer.firstChild) {
    boardContainer.removeChild(boardContainer.firstChild);
  }
  while (rackContainer.firstChild) {
    rackContainer.removeChild(rackContainer.firstChild);
  }
  cardArea.replaceChildren();

  /* Reset chat, sheets and clocks */
  finishTyping();
  chatMessages.replaceChildren();
  finishLaying();
  unread = 0;
  _renderUnread();
  _closeSheets();
  _syncClocks(null, null);
}

/* ------------------------------------------------------------------ */
/*  Initialize                                                         */
/* ------------------------------------------------------------------ */

showView(lobbyView);

/* Auto-fill room code from URL parameter (e.g. ?join=ABCD) */
const urlParams = new URLSearchParams(location.search);
const joinCode = urlParams.get("join")?.toUpperCase();
const savedSeat = _savedSeat();
if (savedSeat && (!joinCode || joinCode === savedSeat.code)) {
  _startRejoin(savedSeat);
} else if (joinCode) {
  _setRoomCode(joinCode);
  _setInvited(true);
  _openDoor("join");
}

/* ------------------------------------------------------------------ */
/*  Public lobby                                                       */
/* ------------------------------------------------------------------ */

const publicNow = document.getElementById("public-now");
const publicRoomsList = document.getElementById("public-rooms-list");

/** When a finger or a mouse last moved over the first page, in milliseconds. */
let lastPointed = 0;
for (const event of ["pointerdown", "pointermove"]) {
  document.getElementById("lobby-view").addEventListener(event, () => { lastPointed = Date.now(); }, { passive: true });
}

/** The public games: the door tells how many wait, and its window shows them. */
async function _refreshPublicRooms() {
  let rooms, kinds;
  try {
    ({ rooms, kinds } = await (await fetch("lobby")).json());
  } catch {
    return;  /* no answer: keep what is there */
  }
  _offerKinds(kinds);
  if (publicNow.textContent !== TEXT.publicNow(rooms.length)) {  /* a screen reader reads each change */
    publicNow.textContent = TEXT.publicNow(rooms.length);
    publicNow.classList.toggle("is-news", rooms.length > 0);
  }
  const look = JSON.stringify(rooms);
  if (publicRoomsList.dataset.look === look || lobbyView.classList.contains("lobby--busy")) return;
  /* The list moves the code below it, so a change waits while somebody points at a button there.
     The first list is no change: the page has only just come. */
  const isFirst = publicRoomsList.dataset.look === undefined;
  if (!isFirst && Date.now() - lastPointed < 1500) return;
  publicRoomsList.dataset.look = look;
  document.getElementById("public-none").classList.toggle("hidden", rooms.length > 0);
  publicRoomsList.replaceChildren(...rooms.map(_publicRoomItem));
}

function _publicRoomItem(room) {
  const item = document.createElement("li");
  const button = document.createElement("button");
  button.className = "key key--main";
  button.textContent = "Liitu";
  button.addEventListener("click", async () => {
    const name = _requiredName();
    if (!name) return;
    _enterRoom(room.code, name);
  });
  const { kind, turn_time_limit: turn, game_time_limit: limit } = room;
  const facts = [
    TEXT.seatsTaken(room.players),
    ...(TEXT.kinds[kind] ? [TEXT.kinds[kind]] : []),
    ...(turn || limit ? [nameOfTime(turn, limit).toLowerCase()] : []),
  ];
  const about = _span("rooms__game", "");
  about.append(_span("rooms__host", room.host), _span("rooms__facts", facts.join(" · ")));
  item.append(about, button);
  return item;
}

/* What the first page offers changes while it is on the screen */
function _refreshLobby() {
  if (lobbyView.classList.contains("hidden") || rejoin) return;
  _refreshPublicRooms();
  _offerLastGame();
}
_refreshLobby();
setInterval(_refreshLobby, 5000);
