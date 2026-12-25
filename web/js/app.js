/**
 * Entry point for Estonian Scrabble web frontend.
 * Handles view routing (lobby <-> game) and orchestrates all modules.
 */

import ScrabbleWebSocket from "./websocket.js?v=20261225c";
import { initBoard, updateBoard, showBlankPicker } from "./board.js?v=20261225c";
import {
  initRack,
  updateRack,
  getSelectedTileIdx,
  getSelectedTileLetter,
  clearSelection,
  setExchangeMode,
  isExchangeMode,
  resetRackOrder,
  shuffleRack,
  localToServerIdx,
} from "./rack.js?v=20261225c";

/* ------------------------------------------------------------------ */
/*  State                                                              */
/* ------------------------------------------------------------------ */

/** @type {ScrabbleWebSocket} */
let ws;

/** @type {number|null} Our player index in the room. */
let myPlayerIndex = null;

/** @type {string|null} Current room code. */
let roomCode = null;

/** @type {boolean} Whether we are the host (first player). */
let isHost = false;

/** @type {object|null} Latest game state from the server. */
let gameState = null;

/**
 * Why the server refused this turn's move, until the next state arrives.
 * @type {{reason: string, words: string[]}|null}
 */
let refusal = null;

/** @type {string[]} Who still looks at the last result while others want a rematch. */
let rematchMissing = [];

/** @type {string|null} Difficulty of the computer while a solo game is being set up. */
let soloDifficulty = null;

/** @type {string[]} Player names in the waiting room. */
let waitingPlayers = [];

/** @type {Set<string>} Names of AI players in the waiting room. */
let aiPlayerNames = new Set();

/** @type {number|null} Previous current_player_index — used to detect turn changes. */
let prevCurrentPlayerIdx = null;

/** @type {boolean} Whether the game has started (to suppress initial notification). */
let gameHasStarted = false;

const DEFAULT_TITLE = "Eesti Scrabble";

/** Texts that code inserts in more than one place or chooses between. */
const TEXT = {
  reconnecting: "Ühendus on katkenud. Oota veidi, püüame seda taastada.",
  roomGone: "Pooleli jäänud mängu ei saa enam jätkata: mängutuba on kustutatud.",
  rejoinGaveUp: (code) =>
    "Ühendust ei õnnestunud taastada. Proovi veidi hiljem uuesti liituda: " +
    `sisesta sama nimi ja toa kood ${code}.`,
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
      `Sõnastikus ei ole ${words.length === 1 ? "sõna" : "sõnu"} ${_listOf(words)}.`,
  },
  soloName: "Mängija",
  invite: "Saada sõbrale link",
  copyLink: "Kopeeri mängu link",
  linkCopied: "Kopeeritud!",
  inviteMessage: "Tule minuga Eesti Scrabble'it mängima!",
  shuffle: "Sega tähed",
  recall: "Võta tagasi",
  rematch: (names) =>
    names.length === 1
      ? `${names[0]} tahab uuesti mängida ja ootab sind.`
      : `${_listOf(names)} tahavad uuesti mängida ja ootavad sind.`,
  rematchWaiting: (names) => `${_listOf(names)} on veel puudu. Mäng algab ise, kui kõik on kohal.`,
  exchanged: (name, n) => `${name} vahetas ${n === 1 ? "ühe tähe" : `${n} tähte`}`,
};

/** "A", "A ja B", "A, B ja C" */
function _listOf(words) {
  return words.length < 2 ? words.join() : `${words.slice(0, -1).join(", ")} ja ${words.at(-1)}`;
}

/** Where this tab sits: {code, name}. Survives a reload, not a closed tab. */
const SEAT_KEY = "scrabble-seat";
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
const inviteBtn = document.getElementById("invite-btn");
const waitingStatus = document.getElementById("waiting-status");

/* Game elements */
const boardContainer = document.getElementById("board-container");
const rackContainer = document.getElementById("rack-container");
const submitBtn = document.getElementById("submit-btn");
const arrangeBtn = document.getElementById("arrange-btn");
const passBtn = document.getElementById("pass-btn");
const exchangeBtn = document.getElementById("exchange-btn");
const forceSubmitBtn = document.getElementById("force-submit-btn");
const challengeBtn = document.getElementById("challenge-btn");
const challengePrompt = document.getElementById("challenge-prompt");
const challengeText = document.getElementById("challenge-text");
const challengeAcceptBtn = document.getElementById("challenge-accept-btn");
const challengeRefuseBtn = document.getElementById("challenge-refuse-btn");
const scorePanel = document.getElementById("score-panel");
const gameInfoPanel = document.getElementById("game-info-panel");
const turnIndicator = document.getElementById("turn-indicator");
const forcedWordAlert = document.getElementById("forced-word-alert");
const forcedWordText = document.getElementById("forced-word-text");
const forcedWordChallenge = document.getElementById("forced-word-challenge");
const forcedWordOk = document.getElementById("forced-word-ok");
const tilesRemaining = document.getElementById("tiles-remaining");
const scorePreview = document.getElementById("score-preview");
const errorToast = document.getElementById("error-toast");

/* Game over elements */
const gameOverScores = document.getElementById("game-over-scores");
const infoBtn = document.getElementById("info-btn");
const infoModal = document.getElementById("info-modal");
const infoClose = document.getElementById("info-close");
const playAgainBtn = document.getElementById("play-again-btn");
const leaveBtn = document.getElementById("leave-btn");
const leaveWaitingBtn = document.getElementById("leave-waiting-btn");
const leaveGameBtn = document.getElementById("leave-game-btn");
const rematchLine = document.getElementById("rematch-line");
const askDialog = document.getElementById("ask-dialog");
const connectionBanner = document.getElementById("connection-banner");

/* Chat elements */
const chatMessages = document.getElementById("chat-messages");
const chatInput = document.getElementById("chat-input");
const chatSendBtn = document.getElementById("chat-send");

/* Panel tab elements (chat / move history) */
const tabChatBtn = document.getElementById("tab-chat");
const tabHistoryBtn = document.getElementById("tab-history");
const chatSection = document.getElementById("chat-section");
const historySection = document.getElementById("history-section");
const moveHistoryEl = document.getElementById("move-history");

/* Turn timer elements/state (issue #38) */
const turnTimerEl = document.getElementById("turn-timer");
let turnTimerDeadline = null;
let turnTimerInterval = null;

/* Chess clock state (issue #39): server snapshot + when we received it */
let gameClock = null;
let gameClockReceivedAt = 0;
let gameClockInterval = null;

/* ------------------------------------------------------------------ */
/*  View routing                                                       */
/* ------------------------------------------------------------------ */

/** Show only the specified view. */
function showView(view) {
  lobbyView.classList.add("hidden");
  waitingView.classList.add("hidden");
  gameView.classList.add("hidden");
  gameOverOverlay.classList.add("hidden");
  view.classList.remove("hidden");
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

/** While a game is being set up the first page takes no other tap. */
function _setBusy(busy) {
  lobbyView.classList.toggle("lobby--busy", busy);
  lobbyView.querySelectorAll("button").forEach((button) => { button.disabled = busy; });
}

/** Connect from the lobby, where a failure needs a message and a fresh start. */
async function _connectFromLobby() {
  _setBusy(true);
  if (ws && ws.isOpen) return true;
  if (await connectWebSocket()) return true;
  _setBusy(false);
  ws = null;
  showError(TEXT.serverUnreachable);
  return false;
}

/* ------------------------------------------------------------------ */
/*  Returning to a game after a reload or a lost connection            */
/* ------------------------------------------------------------------ */

/* sessionStorage and not localStorage: two tabs are two players. Access can
   throw when the browser blocks site data; the game then works as before. */

function _rememberSeat(name) {
  try {
    sessionStorage.setItem(SEAT_KEY, JSON.stringify({ code: roomCode, name }));
  } catch { /* no storage: a reload loses the seat */ }
}

function _forgetSeat() {
  try {
    sessionStorage.removeItem(SEAT_KEY);
  } catch { /* nothing was stored either */ }
}

function _savedSeat() {
  try {
    return JSON.parse(sessionStorage.getItem(SEAT_KEY));
  } catch {
    return null;
  }
}

/**
 * @param {number} [delay] - After a lost connection, wait a moment: when the
 *   player reloads, the browser closes the connection while the old page still
 *   runs, and that page must not take the seat from the new one.
 */
function _startRejoin(seat, delay = 0) {
  rejoin = { seat, deadline: Date.now() + REJOIN_GIVE_UP_MS, timer: null };
  connectionBanner.textContent = TEXT.reconnecting;
  connectionBanner.classList.remove("hidden");
  rejoin.timer = setTimeout(_tryRejoin, delay);
}

async function _tryRejoin() {
  if (!rejoin) return;
  rejoin.timer = null;
  const { seat } = rejoin;
  if (ws && ws.isOpen) {
    ws.joinRoom(seat.code, seat.name);
  } else if (await connectWebSocket()) {
    ws.joinRoom(seat.code, seat.name);
  }
  /* A failed connection reports "connection_lost", which schedules the next try */
}

/** The last try failed: wait for the next one, or give up. */
function _scheduleRejoin() {
  if (rejoin.timer !== null) return;
  if (Date.now() > rejoin.deadline) {
    _endRejoin(TEXT.rejoinGaveUp(rejoin.seat.code));
    return;
  }
  rejoin.timer = setTimeout(_tryRejoin, REJOIN_EVERY_MS);
}

/**
 * Stop trying. With a message the player goes back to the lobby, where the
 * room code and the name are filled in for a try by hand.
 */
function _endRejoin(message = null) {
  const { seat, timer } = rejoin;
  if (timer !== null) clearTimeout(timer);
  rejoin = null;
  connectionBanner.classList.add("hidden");
  if (message === null) return;
  _backToLobby();
  nameInput.value = seat.name;
  roomCodeInput.value = seat.code;
  lobbyError.textContent = message;
}

/* A phone suspends the page while the player is in another app, so the time
   to give up starts again when the player returns. */
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState !== "visible" || !rejoin) return;
  rejoin.deadline = Date.now() + REJOIN_GIVE_UP_MS;
  if (rejoin.timer !== null) {
    clearTimeout(rejoin.timer);
    _tryRejoin();
  }
});

/** Leave the room for good and show the lobby. */
function _backToLobby() {
  _forgetSeat();
  if (ws) ws.leave();
  lobbyView.classList.remove("lobby--invited");
  gameOverOverlay.classList.add("hidden");
  infoModal.classList.add("hidden");
  showView(lobbyView);
  _resetClientState();
}

/**
 * Dispatch incoming server messages to the appropriate handler.
 * @param {object} msg
 */
function handleServerMessage(msg) {
  switch (msg.type) {
    case "room_created":
      _onRoomCreated(msg);
      break;
    case "room_joined":
      _onRoomJoined(msg);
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
      _showLastMoveBanner({ action: "disconnected", player_name: msg.player_name });
      break;
    case "player_reconnected":
      _showLastMoveBanner({ action: "reconnected_other", player_name: msg.player_name });
      _playTurnSound();
      break;
    case "game_started":
      _onGameStarted(msg);
      break;
    case "game_state":
      _onGameState(msg);
      break;
    case "move_refused":
      _onMoveRefused(msg);
      break;
    case "game_over":
      _onGameOver(msg);
      break;
    case "chat":
      _onChat(msg);
      break;
    case "challenge":
      _onChallenge(msg);
      break;
    case "challenge_resolved":
      _onChallengeResolved(msg);
      break;
    case "rematch":
      _onRematchStatus(msg);
      break;
    case "force_approved":
      forcedWordAlert.classList.add("hidden");
      break;
    case "error":
      _onError(msg);
      break;
    case "connection_lost":
      _onConnectionLost();
      break;
    default:
      console.warn("Unknown message type:", msg.type);
  }
}

/* ------------------------------------------------------------------ */
/*  Message handlers                                                   */
/* ------------------------------------------------------------------ */

function _onError(msg) {
  soloDifficulty = null;
  _setBusy(false);
  playAgainBtn.disabled = false;
  if (!rejoin) {
    /* An invitation that no longer works: offer everything else again */
    if (["room_not_found", "game_started", "room_full"].includes(msg.code)) {
      lobbyView.classList.remove("lobby--invited");
    }
    showError(msg.message);
  } else if (msg.code === "room_not_found") {
    _endRejoin(TEXT.roomGone);
  } else {
    /* The server may still hold the old connection as alive: try again */
    _scheduleRejoin();
  }
}

function _onConnectionLost() {
  soloDifficulty = null;
  _setBusy(false);
  if (rejoin) {
    _scheduleRejoin();
    return;
  }
  const seat = _savedSeat();
  if (seat) {
    _startRejoin(seat, 500);
  }
}

function _onRoomCreated(msg) {
  roomCode = msg.room_code;
  myPlayerIndex = msg.player_index;
  isHost = true;
  waitingPlayers = msg.players;
  _rememberSeat(waitingPlayers[myPlayerIndex]);
  if (soloDifficulty !== null) {
    /* The game against the computer has no use for the waiting room */
    ws.addAi(soloDifficulty);
    ws.startGame();
    return;
  }
  _showWaitingRoom();
}

function _onRoomJoined(msg) {
  roomCode = msg.room_code;
  myPlayerIndex = msg.player_index;
  isHost = msg.is_host;
  waitingPlayers = msg.players;
  aiPlayerNames = new Set(msg.ai_players);
  if (rejoin) _endRejoin();
  _rememberSeat(waitingPlayers[myPlayerIndex]);
  _clearLastGame();
  _showWaitingRoom();
}

function _onPlayerJoined(msg) {
  waitingPlayers = msg.players;
  if (msg.is_ai) {
    aiPlayerNames.add(msg.player_name);
  }
  if (soloDifficulty !== null) return;
  _renderWaitingPlayers();
  _playTurnSound();
  _showLastMoveBanner({
    action: "joined",
    player_name: msg.player_name,
  });
}

function _onPlayerLeft(msg) {
  waitingPlayers = msg.players;
  _renderWaitingPlayers();
}

function _onReconnected(msg) {
  roomCode = msg.room_code;
  myPlayerIndex = msg.player_index;
  waitingPlayers = msg.players;
  gameHasStarted = true;
  challengePrompt.classList.add("hidden");  /* the server dropped the challenge */
  if (rejoin) _endRejoin();
  _rememberSeat(waitingPlayers[myPlayerIndex]);
  /* The server will send a game_state right after, which switches to game view */
}

/** Who wants another game after this one, and who is still missing. */
function _onRematchStatus(msg) {
  rematchLine.textContent = msg.players.length > 0 ? TEXT.rematch(msg.players) : "";
  if (waitingView.classList.contains("hidden")) return;
  /* The seats move when somebody loses the connection, and with the first
     seat comes the right to start the game */
  rematchMissing = msg.waiting_for;
  waitingPlayers = msg.seats;
  myPlayerIndex = msg.player_index;
  isHost = msg.is_host;
  startGameBtn.classList.toggle("hidden", !isHost);
  _renderWaitingPlayers();
}

/** Forget the game that ended here before; the chat stays, as do the people. */
function _clearLastGame() {
  gameState = null;
  refusal = null;
  prevCurrentPlayerIdx = null;
  gameHasStarted = false;
  resetRackOrder();
  setExchangeMode(false);
  rematchLine.textContent = "";
  rematchMissing = [];
  playAgainBtn.disabled = false;
  gameOverOverlay.classList.add("hidden");
}

function _onGameStarted(msg) {
  _clearLastGame();
  const name = msg.first_player || "?";
  _showLastMoveBanner({
    action: "started",
    player_name: name,
  });
  _playTurnSound();
}

function _onGameState(msg) {
  gameState = msg;
  refusal = null;
  soloDifficulty = null;
  /* Update player index — may change after shuffle at game start */
  if (msg.your_player_index !== undefined) {
    myPlayerIndex = msg.your_player_index;
  }
  if (gameView.classList.contains("hidden")) {
    _setBusy(false);
    showView(gameView);
  }
  /* Only here: the values are those of the moment when the server sent them,
     and drawing the same state again must not set the clocks back */
  _syncTurnTimer(msg.turn_time_remaining);
  _syncGameClock(msg.game_clock);
  _renderGame();
}

function _onMoveRefused(msg) {
  refusal = msg;
  _renderGame();
}

function _onGameOver(msg) {
  /* The result is on the screen, and there is no game to return to */
  _forgetSeat();
  toast.hide();
  _renderGameOver(msg.scores);
}

function _onChallenge(msg) {
  const myName = _getMyName();
  /* The question to approve waits until the challenge is settled */
  forcedWordAlert.classList.add("hidden");
  if (myName === msg.challenged) {
    /* I'm being challenged — show accept/refuse prompt */
    challengeText.textContent = `${msg.challenger} vaidlustab sinu käigu. Kas võtad tagasi?`;
    challengePrompt.classList.remove("hidden");
  } else {
    /* Someone else is challenging — just show notification */
    _showLastMoveBanner({
      action: "challenge_pending",
      player_name: msg.challenger,
      challenged: msg.challenged,
    });
  }
}

function _onChallengeResolved(msg) {
  challengePrompt.classList.add("hidden");
  if (msg.result === "accepted") {
    _showLastMoveBanner({
      action: "challenge_accepted",
      player_name: msg.challenged,
      challenger: msg.challenger,
    });
    _playTurnSound();
  } else if (msg.result === "refused") {
    _showLastMoveBanner({
      action: "challenge_refused",
      player_name: msg.challenged,
      challenger: msg.challenger,
    });
  }
  /* result "dropped" (challenged player disconnected): the system chat
     message explains it — no banner needed */
}

/** Get the current player's name. */
function _getMyName() {
  if (gameState && gameState.players && myPlayerIndex !== null) {
    return gameState.players[myPlayerIndex]?.name;
  }
  return null;
}

function _onChat(msg) {
  const div = document.createElement("div");
  div.className = "chat-message";

  const nameSpan = document.createElement("span");
  nameSpan.className = "chat-message__name";
  nameSpan.textContent = msg.player_name;

  const textSpan = document.createElement("span");
  textSpan.className = "chat-message__text";
  textSpan.textContent = msg.text;

  div.appendChild(nameSpan);
  div.appendChild(textSpan);
  chatMessages.appendChild(div);

  /* Auto-scroll to bottom */
  chatMessages.scrollTop = chatMessages.scrollHeight;
}

/* ------------------------------------------------------------------ */
/*  Waiting room                                                       */
/* ------------------------------------------------------------------ */

function _showWaitingRoom() {
  _setBusy(false);
  lobbyError.textContent = "";
  showView(waitingView);
  waitingRoomCode.textContent = roomCode;
  startGameBtn.classList.toggle("hidden", !isHost);
  addAiBtn.classList.toggle("hidden", !isHost);
  addAiStrongBtn.classList.toggle("hidden", !isHost);
  _renderWaitingPlayers();
}

function _renderWaitingPlayers() {
  /* Clear existing children safely */
  while (waitingPlayerList.firstChild) {
    waitingPlayerList.removeChild(waitingPlayerList.firstChild);
  }
  waitingPlayers.forEach((name, i) => {
    const li = document.createElement("li");
    li.textContent = name;
    if (aiPlayerNames.has(name)) {
      const badge = document.createElement("span");
      badge.className = "badge badge--ai";
      badge.textContent = "arvuti";
      li.appendChild(badge);
    } else if (i === 0) {
      const badge = document.createElement("span");
      badge.className = "badge";
      badge.textContent = "looja";
      li.appendChild(badge);
    }
    if (i === myPlayerIndex) {
      const badge = document.createElement("span");
      badge.className = "badge badge--you";
      badge.textContent = "sina";
      li.appendChild(badge);
    }
    waitingPlayerList.appendChild(li);
  });

  /* Enable start if host and 2+ players */
  if (isHost) {
    startGameBtn.disabled = waitingPlayers.length < 2;
    /* Hide add-ai buttons when room is full */
    addAiBtn.classList.toggle("hidden", waitingPlayers.length >= 4);
    addAiStrongBtn.classList.toggle("hidden", waitingPlayers.length >= 4);
    /* Explain why the start button is disabled */
    waitingStatus.textContent =
      waitingPlayers.length < 2
        ? "Alustada saab, kui mängijaid on vähemalt kaks. Saada sõbrale link või lisa arvutivastane."
        : "";
  } else {
    waitingStatus.textContent = "Mängu alustab toa looja.";
  }
  if (rematchMissing.length > 0) {
    waitingStatus.textContent = TEXT.rematchWaiting(rematchMissing);
  }
}

/* ------------------------------------------------------------------ */
/*  Game rendering                                                     */
/* ------------------------------------------------------------------ */

/* ------------------------------------------------------------------ */
/*  Turn notifications                                                 */
/* ------------------------------------------------------------------ */

/**
 * Play a short notification tone using the Web Audio API.
 * No external audio files needed.
 */
function _playTurnSound() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.type = "sine";
    osc.frequency.setValueAtTime(587, ctx.currentTime);       // D5
    gain.gain.setValueAtTime(0.15, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.4);
    osc.start(ctx.currentTime);
    osc.stop(ctx.currentTime + 0.4);
    // Second tone for a pleasant chime
    const osc2 = ctx.createOscillator();
    const gain2 = ctx.createGain();
    osc2.connect(gain2);
    gain2.connect(ctx.destination);
    osc2.type = "sine";
    osc2.frequency.setValueAtTime(880, ctx.currentTime + 0.15); // A5
    gain2.gain.setValueAtTime(0.12, ctx.currentTime + 0.15);
    gain2.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.55);
    osc2.start(ctx.currentTime + 0.15);
    osc2.stop(ctx.currentTime + 0.55);
  } catch {
    /* Audio not available — ignore silently */
  }
}

/** Update browser tab title based on turn state. */
function _updateTabTitle(isMyTurn) {
  document.title = isMyTurn
    ? `Sinu käik! - ${DEFAULT_TITLE}`
    : DEFAULT_TITLE;
}

/**
 * Show a last-move banner above the board.
 * @param {object} lastMove - from server
 */
function _showLastMoveBanner(lastMove) {
  const text = _moveText(lastMove);
  if (text) toast.show(text, "error-toast last-move-toast");
}

/** All moves since this player's last one, a line for each. */
function _showRecentMoves(moves) {
  const lines = moves.map(_moveText).filter(Boolean);
  toast.show(lines.join("\n"), "error-toast last-move-toast", 2500 + 1500 * lines.length);
}

/** One sentence about a move or another event, or "" when there is nothing to say. */
function _moveText(lastMove) {
  if (!lastMove) return "";
  let text = "";
  if (lastMove.action === "word") {
    const words = (lastMove.words || []).map((w) => w.word.toUpperCase()).join(", ");
    text = `${lastMove.player_name} pani lauale ${words} — ${lastMove.total_score} punkti`;
    if (lastMove.bonus) text += `, neist ${lastMove.bonus} lisapunkti`;
  } else if (lastMove.action === "pass") {
    text = lastMove.timeout
      ? `Aeg sai otsa — ${lastMove.player_name} jättis käigu vahele`
      : `${lastMove.player_name} jättis käigu vahele`;
  } else if (lastMove.action === "exchange") {
    text = TEXT.exchanged(lastMove.player_name, lastMove.tile_count);
  } else if (lastMove.action === "started") {
    text = `Mäng algas! ${lastMove.player_name} alustab.`;
  } else if (lastMove.action === "joined") {
    text = `${lastMove.player_name} liitus mänguga`;
  } else if (lastMove.action === "disconnected") {
    text = `${lastMove.player_name} katkestas ühenduse`;
  } else if (lastMove.action === "reconnected_other") {
    text = `${lastMove.player_name} ühines uuesti`;
  } else if (lastMove.action === "challenge_pending") {
    text = `${lastMove.player_name} vaidlustab mängija ${lastMove.challenged} käigu`;
  } else if (lastMove.action === "challenge_accepted") {
    text = `${lastMove.challenged || lastMove.player_name} võttis käigu tagasi`;
  } else if (lastMove.action === "challenge_refused") {
    text = `${lastMove.challenged || lastMove.player_name} keeldus käiku tagasi võtmast`;
  }

  return text;
}

/**
 * Check for turn changes and fire notifications.
 * @param {boolean} isMyTurn
 */
function _handleTurnChange(isMyTurn) {
  const currentIdx = gameState.current_player_index;

  if (!gameHasStarted) {
    /* First state after game start — don't notify */
    gameHasStarted = true;
    prevCurrentPlayerIdx = currentIdx;
    _updateTabTitle(isMyTurn);
    return;
  }

  const turnChanged = prevCurrentPlayerIdx !== null && prevCurrentPlayerIdx !== currentIdx;
  prevCurrentPlayerIdx = currentIdx;

  if (turnChanged) {
    /* Show what the last player did, or at your turn what all of them did */
    if (isMyTurn && gameState.recent_moves.length > 1) {
      _showRecentMoves(gameState.recent_moves);
    } else if (gameState.last_move) {
      _showLastMoveBanner(gameState.last_move);
    }

    /* Notify if it's now our turn */
    if (isMyTurn) {
      _playTurnSound();
    }
  }

  _updateTabTitle(isMyTurn);
}

/**
 * Ask for approval of a word that is not in the dictionary, for as long as
 * the server waits for this player's answer. Drawn from the state and not
 * from the move itself, so that a reload or a refused challenge cannot make
 * the question disappear while the game still waits for the answer.
 */
function _renderApproval(approval) {
  const askMe = Boolean(approval && approval.yours && !approval.challenged);
  forcedWordAlert.classList.toggle("hidden", !askMe);
  if (askMe) {
    forcedWordText.textContent =
      `${approval.player_name}: ${_listOf(approval.words)} ei ole sõnastikus!`;
  }
}

/* ------------------------------------------------------------------ */

let boardInitialized = false;
let rackInitialized = false;

function _renderGame() {
  if (!gameState) return;

  /* Initialize board and rack once */
  if (!boardInitialized) {
    initBoard(boardContainer, {
      onCellClick: _handleBoardCellClick,
      onCellRightClick: _handleBoardCellRightClick,
      onTileDrop: _handleBoardTileDrop,
    });
    boardInitialized = true;
  }
  if (!rackInitialized) {
    initRack(rackContainer, {
      onTileSelect: () => {},
      onExchangeConfirm: _handleExchangeConfirm,
    });
    rackInitialized = true;
  }

  const isMyTurn =
    gameState.current_player_index === myPlayerIndex && !gameState.game_over;

  /* Detect turn changes and fire notifications */
  _handleTurnChange(isMyTurn);

  /* Highlight what the others did since this player's own last move; right
     after that move, the move itself */
  const movesToShow = gameState.recent_moves.length > 0
    ? gameState.recent_moves
    : [gameState.last_move];
  const lastMoveTiles = movesToShow.flatMap((move) => move?.tiles || []);

  updateBoard({
    board: gameState.board,
    currentTurnTiles: gameState.current_turn_tiles || [],
    lastMoveTiles,
    blanks: gameState.blanks,
    placement: refusal ? "refused" : gameState.score_preview.length > 0 ? "valid" : "open",
    isMyTurn,
  });

  updateRack(gameState.rack || []);
  _renderMoveHistory(gameState.move_history || []);

  _renderScorePanel();
  _renderGameInfo(isMyTurn);
  /* Nobody can move while a word waits for approval */
  _renderControls(isMyTurn && !gameState.approval);
  _renderApproval(gameState.approval);
  _renderScorePreview();
}

function _renderScorePanel() {
  /* Clear safely */
  while (scorePanel.firstChild) {
    scorePanel.removeChild(scorePanel.firstChild);
  }

  const heading = document.createElement("h2");
  heading.textContent = "Skoor";
  scorePanel.appendChild(heading);

  (gameState.players || []).forEach((player, i) => {
    const row = document.createElement("div");
    row.className = "score-row";
    if (i === gameState.current_player_index) {
      row.classList.add("score-row--active");
    }
    if (i === myPlayerIndex) {
      row.classList.add("score-row--me");
    }

    const nameSpan = document.createElement("span");
    nameSpan.className = "score-row__name";
    nameSpan.textContent = player.name;
    row.appendChild(nameSpan);

    const scoreSpan = document.createElement("span");
    scoreSpan.className = "score-row__score";
    scoreSpan.textContent = String(player.score);
    row.appendChild(scoreSpan);

    if (gameClock) {
      const clockSpan = document.createElement("span");
      clockSpan.className = "score-row__clock";
      clockSpan.dataset.playerIdx = String(i);
      row.appendChild(clockSpan);
    }

    scorePanel.appendChild(row);
  });
  _renderGameClocks();
}

/**
 * Compute a player's live remaining seconds from the last server snapshot.
 * The running player's clock ticks locally between broadcasts.
 */
function _clockRemainingFor(idx) {
  let remaining = gameClock.remaining[idx];
  if (gameClock.running_for === idx) {
    remaining -= Math.round((Date.now() - gameClockReceivedAt) / 1000);
  }
  return remaining;
}

function _formatClock(seconds) {
  const sign = seconds < 0 ? "-" : "";
  const abs = Math.abs(seconds);
  return `${sign}${Math.floor(abs / 60)}:${String(abs % 60).padStart(2, "0")}`;
}

function _renderGameClocks() {
  if (!gameClock) return;
  scorePanel.querySelectorAll(".score-row__clock").forEach((el) => {
    const idx = parseInt(el.dataset.playerIdx, 10);
    const remaining = _clockRemainingFor(idx);
    el.textContent = `⏱ ${_formatClock(remaining)}`;
    el.classList.toggle("score-row__clock--overtime", remaining < 0);
    el.classList.toggle(
      "score-row__clock--urgent",
      remaining >= 0 && remaining <= 30 && gameClock.running_for === idx
    );
  });
}

/** Sync chess-clock state from a game_state payload. */
function _syncGameClock(clock) {
  gameClock = clock || null;
  gameClockReceivedAt = Date.now();
  if (gameClock && !gameClockInterval) {
    gameClockInterval = setInterval(_renderGameClocks, 1000);
  } else if (!gameClock && gameClockInterval) {
    clearInterval(gameClockInterval);
    gameClockInterval = null;
  }
}

function _renderGameInfo(isMyTurn) {
  const currentPlayer = gameState.players[gameState.current_player_index];
  if (isMyTurn) {
    turnIndicator.textContent = "Sinu käik";
    turnIndicator.className = "turn-indicator turn-indicator--your-turn";
  } else {
    turnIndicator.textContent = `Ootab: ${currentPlayer ? currentPlayer.name : "..."}`;
    turnIndicator.className = "turn-indicator turn-indicator--waiting";
  }
  tilesRemaining.textContent = `Tähti kotis: ${gameState.tiles_remaining}`;

  const roomCodeEl = document.getElementById("game-room-code");
  if (roomCodeEl && roomCode) {
    while (roomCodeEl.firstChild) roomCodeEl.removeChild(roomCodeEl.firstChild);
    const label = document.createTextNode("Tuba: ");
    const codeSpan = document.createElement("span");
    codeSpan.textContent = roomCode;
    roomCodeEl.appendChild(label);
    roomCodeEl.appendChild(codeSpan);
  }
}

function _renderControls(isMyTurn) {
  const hasTilesPlaced = (gameState.current_turn_tiles || []).length > 0;

  /* Also for a move that will be refused: the answer says what is wrong */
  submitBtn.disabled = !isMyTurn || !hasTilesPlaced;
  arrangeBtn.textContent = hasTilesPlaced ? TEXT.recall : TEXT.shuffle;
  passBtn.disabled = !isMyTurn;
  exchangeBtn.disabled =
    !isMyTurn || gameState.tiles_remaining < 7 || hasTilesPlaced;

  /* Show "Palu heakskiitu" once the server refused a word as unknown, and not
     for tiles that lie wrong, because no approval can help those. Hidden without human opponents — there is nobody to ask for approval
     and the word would commit unopposed (the server rejects it too). */
  const aiSet = new Set(gameState.ai_players || []);
  const hasHumanOpponent = (gameState.players || []).some(
    (p, i) => i !== myPlayerIndex && !aiSet.has(i)
  );
  const showForce = isMyTurn && refusal?.reason === "words" && hasHumanOpponent;
  forceSubmitBtn.classList.toggle("hidden", !showForce);
  forceSubmitBtn.disabled = !showForce;

  /* Show challenge button when the last move is challengeable and it's not my
     move. Placing a tile accepts that move, so the button goes with it. */
  const lastMove = gameState.last_move;
  const canChallenge = lastMove && lastMove.challengeable && !hasTilesPlaced &&
    lastMove.player_name !== _getMyName();
  challengeBtn.classList.toggle("hidden", !canChallenge);
  challengeBtn.disabled = !canChallenge;

  /* Disable board interaction when not our turn */
  const board = document.querySelector(".board");
  if (board) {
    board.classList.toggle("board--disabled", !isMyTurn);
  }
}

function _renderScorePreview() {
  /* Clear safely */
  while (scorePreview.firstChild) {
    scorePreview.removeChild(scorePreview.firstChild);
  }

  scorePreview.classList.toggle("score-preview--refused", refusal !== null);
  if (refusal) {
    const { reason, words } = refusal;
    scorePreview.textContent = reason === "words" ? TEXT.refused.words(words) : TEXT.refused[reason];
    return;
  }

  const preview = gameState.score_preview || [];
  if (preview.length === 0) {
    scorePreview.textContent = "";
    return;
  }

  let total = 0;
  const parts = [];
  for (const entry of preview) {
    parts.push(`${entry.word.toUpperCase()}: ${entry.score}`);
    total += entry.score;
  }
  if (gameState.turn_bonus) {
    parts.push(`${gameState.turn_bonus} lisapunkti`);
    total += gameState.turn_bonus;
  }

  const text = document.createElement("span");
  text.className = "score-preview__text";
  text.textContent = parts.join(" + ") + ` = ${total} punkti`;
  scorePreview.appendChild(text);
}

/* ------------------------------------------------------------------ */
/*  Game over                                                          */
/* ------------------------------------------------------------------ */

function _renderGameOver(scores) {
  gameOverOverlay.classList.remove("hidden");

  /* Clear safely */
  while (gameOverScores.firstChild) {
    gameOverScores.removeChild(gameOverScores.firstChild);
  }

  const heading = document.createElement("h2");
  heading.textContent = "Mäng läbi";
  gameOverScores.appendChild(heading);

  /* Check if we have detailed breakdown */
  const hasDetails = scores.length > 0 && scores[0].word_score !== undefined;

  /* Find winner by final score */
  let maxScore = -Infinity;
  for (const s of scores) {
    const fs = hasDetails ? s.final_score : s.score;
    if (fs > maxScore) maxScore = fs;
  }

  const table = document.createElement("table");
  table.className = "game-over-table";

  /* Show the chess-clock penalty column only when someone was penalized */
  const hasTimePenalty = scores.some((s) => (s.time_penalty || 0) !== 0);

  const thead = document.createElement("thead");
  const headerRow = document.createElement("tr");
  const headers = hasDetails
    ? hasTimePenalty
      ? ["Mängija", "Sõnad", "Tähed", "Boonus", "Aeg", "Kokku"]
      : ["Mängija", "Sõnad", "Tähed", "Boonus", "Kokku"]
    : ["Mängija", "Skoor"];
  for (const h of headers) {
    const th = document.createElement("th");
    th.textContent = h;
    headerRow.appendChild(th);
  }
  thead.appendChild(headerRow);
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  for (const s of scores) {
    const finalScore = hasDetails ? s.final_score : s.score;
    const tr = document.createElement("tr");
    if (finalScore === maxScore) {
      tr.classList.add("game-over-table__winner");
    }

    const tdName = document.createElement("td");
    tdName.textContent = s.name;
    tr.appendChild(tdName);

    if (hasDetails) {
      const tdWords = document.createElement("td");
      tdWords.textContent = String(s.word_score);
      tr.appendChild(tdWords);

      const tdDeduction = document.createElement("td");
      tdDeduction.textContent = s.tile_deduction !== 0 ? String(s.tile_deduction) : "—";
      if (s.tile_deduction < 0) tdDeduction.style.color = "var(--btn-danger)";
      tr.appendChild(tdDeduction);

      const tdBonus = document.createElement("td");
      tdBonus.textContent = s.tile_bonus > 0 ? `+${s.tile_bonus}` : "—";
      if (s.tile_bonus > 0) tdBonus.style.color = "var(--turn-green)";
      tr.appendChild(tdBonus);

      if (hasTimePenalty) {
        const tdTime = document.createElement("td");
        const penalty = s.time_penalty || 0;
        tdTime.textContent = penalty !== 0 ? String(penalty) : "—";
        if (penalty < 0) tdTime.style.color = "var(--btn-danger)";
        tr.appendChild(tdTime);
      }

      const tdFinal = document.createElement("td");
      tdFinal.textContent = String(s.final_score);
      tdFinal.style.fontWeight = "700";
      tr.appendChild(tdFinal);
    } else {
      const tdScore = document.createElement("td");
      tdScore.textContent = String(finalScore);
      tr.appendChild(tdScore);
    }

    tbody.appendChild(tr);
  }
  table.appendChild(tbody);
  gameOverScores.appendChild(table);

  /* Add explanation note when deductions/bonuses apply */
  if (hasDetails && scores.some((s) => s.tile_deduction !== 0 || s.tile_bonus > 0)) {
    const note = document.createElement("p");
    note.className = "game-over-note";
    note.textContent = "Tähed: allesjäänud tähtede väärtus lahutatakse skoorist. " +
      "Boonus: tühjaks mänginud mängija saab teiste allesjäänud tähtede väärtuse.";
    gameOverScores.appendChild(note);
  }

  if (hasTimePenalty) {
    const note = document.createElement("p");
    note.className = "game-over-note";
    note.textContent = "Aeg: malekella ületamine maksab 10 punkti iga alanud minuti eest.";
    gameOverScores.appendChild(note);
  }
}

/* ------------------------------------------------------------------ */
/*  User interactions                                                  */
/* ------------------------------------------------------------------ */

/**
 * Handle click on a board cell.
 * @param {number} row
 * @param {number} col
 */
/**
 * Handle a tile dragged from the rack and dropped on a board cell.
 * Uses the dragged tile index directly (not the selection state).
 */
function _handleBoardTileDrop(row, col, localIdx) {
  if (!gameState || gameState.current_player_index !== myPlayerIndex) return;
  if (isExchangeMode()) return;
  if (gameState.board[row][col] !== null) return;

  const serverRack = gameState.rack || [];
  const serverIdx = localToServerIdx(localIdx, serverRack);
  if (serverIdx < 0 || serverIdx >= serverRack.length) return;

  const letter = serverRack[serverIdx];
  if (letter === "_") {
    showBlankPicker((chosenLetter) => {
      ws.placeTile(row, col, serverIdx, chosenLetter);
      clearSelection();
    });
  } else {
    ws.placeTile(row, col, serverIdx);
    clearSelection();
  }
}

function _handleBoardCellClick(row, col) {
  if (!gameState || gameState.current_player_index !== myPlayerIndex) return;
  if (isExchangeMode()) return;

  /* If the cell has a tile placed this turn, remove it */
  const turnTiles = gameState.current_turn_tiles || [];
  const isCurrentTurnTile = turnTiles.some((t) => t.row === row && t.col === col);
  if (isCurrentTurnTile) {
    ws.removeTile(row, col);
    return;
  }

  /* If a tile is selected in the rack, place it */
  const localIdx = getSelectedTileIdx();
  if (localIdx === null) return;

  /* If the board cell is already occupied, ignore */
  if (gameState.board[row][col] !== null) return;

  const serverRack = gameState.rack || [];
  const serverIdx = localToServerIdx(localIdx, serverRack);
  const letter = getSelectedTileLetter();
  if (letter === "_") {
    /* Blank tile — show picker */
    showBlankPicker((chosenLetter) => {
      ws.placeTile(row, col, serverIdx, chosenLetter);
      clearSelection();
    });
  } else {
    ws.placeTile(row, col, serverIdx);
    clearSelection();
  }
}

/**
 * Handle right-click on a board cell (remove tile placed this turn).
 * @param {number} row
 * @param {number} col
 */
function _handleBoardCellRightClick(row, col) {
  if (!gameState || gameState.current_player_index !== myPlayerIndex) return;

  const turnTiles = gameState.current_turn_tiles || [];
  const isCurrentTurnTile = turnTiles.some((t) => t.row === row && t.col === col);
  if (isCurrentTurnTile) {
    ws.removeTile(row, col);
  }
}

function _handleExchangeConfirm(tileIndices) {
  /* The player may have shuffled the rack, and the server knows its own order */
  ws.exchangeTiles(tileIndices.map((idx) => localToServerIdx(idx, gameState.rack)));
  setExchangeMode(false);
}

/* ------------------------------------------------------------------ */
/*  Error display                                                      */
/* ------------------------------------------------------------------ */

/** The message box over the game. A new message replaces the old one and its timer. */
const toast = {
  timer: null,
  show(text, className = "error-toast", ms = 4000) {
    errorToast.textContent = text;
    errorToast.className = className;
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.hide(), ms);
  },
  hide() {
    clearTimeout(this.timer);
    errorToast.classList.add("hidden");
  },
};

/**
 * Ask a question that the player must answer before anything happens.
 * @returns {Promise<boolean>} true for the first button; Esc counts as the second
 */
function _ask(question, yes, no) {
  document.getElementById("ask-text").textContent = question;
  document.getElementById("ask-yes").textContent = yes;
  document.getElementById("ask-no").textContent = no;
  askDialog.returnValue = "";
  askDialog.showModal();
  return new Promise((resolve) => {
    askDialog.addEventListener("close", () => resolve(askDialog.returnValue === "yes"), {
      once: true,
    });
  });
}

/**
 * Show a transient error toast.
 * @param {string} message
 */
function showError(message) {
  /* Show in lobby error area if on lobby view */
  if (!lobbyView.classList.contains("hidden")) {
    lobbyError.textContent = message;
    return;
  }

  toast.show(message);
}

/* ------------------------------------------------------------------ */
/*  Event listeners                                                    */
/* ------------------------------------------------------------------ */

const publicToggle = document.getElementById("public-toggle");

/* --- Time control chips (mode row + value row) --- */

const timerModeRow = document.getElementById("timer-mode-row");
const timerValueRow = document.getElementById("timer-value-row");

/** Per-turn vs chess-clock options: [seconds, label] */
const TIMER_VALUES = {
  turn: [[60, "1 min"], [120, "2 min"], [300, "5 min"]],
  game: [[300, "5 min"], [900, "15 min"], [1500, "25 min"]],
};

let timerMode = "none";
let timerSeconds = null;

function _selectChip(row, chip) {
  row.querySelectorAll(".chip").forEach((c) => c.classList.remove("chip--active"));
  chip.classList.add("chip--active");
}

function _renderTimerValueRow() {
  while (timerValueRow.firstChild) timerValueRow.removeChild(timerValueRow.firstChild);
  if (timerMode === "none") {
    timerValueRow.classList.add("hidden");
    timerSeconds = null;
    return;
  }
  timerValueRow.classList.remove("hidden");
  for (const [seconds, label] of TIMER_VALUES[timerMode]) {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "chip";
    chip.textContent = label;
    if (seconds === timerSeconds) chip.classList.add("chip--active");
    chip.addEventListener("click", () => {
      timerSeconds = seconds;
      _selectChip(timerValueRow, chip);
    });
    timerValueRow.appendChild(chip);
  }
}

timerModeRow.querySelectorAll(".chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    timerMode = chip.dataset.mode;
    /* Default to the first option of the newly chosen mode */
    timerSeconds = timerMode === "none" ? null : TIMER_VALUES[timerMode][0][0];
    _selectChip(timerModeRow, chip);
    _renderTimerValueRow();
  });
});

/** Time limits that the chips select: [per turn, per game]; at most one is set. */
function _timeLimits() {
  return [timerMode === "turn" ? timerSeconds : null, timerMode === "game" ? timerSeconds : null];
}

async function _playAgainstComputer(difficulty) {
  if (soloDifficulty !== null) return;  /* a second tap while the game starts */
  soloDifficulty = difficulty;
  lobbyError.textContent = "";
  if (!(await _connectFromLobby())) {
    soloDifficulty = null;
    return;
  }
  ws.createRoom(nameInput.value.trim() || TEXT.soloName, false, ..._timeLimits());
}

document.getElementById("solo-easy-btn").addEventListener("click", () => {
  _playAgainstComputer("easy");
});
document.getElementById("solo-strong-btn").addEventListener("click", () => {
  _playAgainstComputer("strong");
});

createBtn.addEventListener("click", async () => {
  const name = nameInput.value.trim();
  if (!name) {
    lobbyError.textContent = "Palun sisesta oma nimi.";
    return;
  }
  lobbyError.textContent = "";
  if (!(await _connectFromLobby())) return;
  ws.createRoom(name, publicToggle.checked, ..._timeLimits());
});

/* A friend who opened an invitation has only the name to enter */
nameInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && lobbyView.classList.contains("lobby--invited")) joinBtn.click();
});

joinBtn.addEventListener("click", async () => {
  const name = nameInput.value.trim();
  const code = roomCodeInput.value.trim().toUpperCase();
  if (!name) {
    lobbyError.textContent = "Palun sisesta oma nimi.";
    return;
  }
  if (!code || code.length !== 4) {
    lobbyError.textContent = "Palun sisesta 4-täheline toa kood.";
    return;
  }
  lobbyError.textContent = "";
  if (!(await _connectFromLobby())) return;
  ws.joinRoom(code, name);
});

arrangeBtn.addEventListener("click", () => {
  if ((gameState.current_turn_tiles || []).length > 0) {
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
  if (!roomCode) return;
  const url = `${location.origin}${location.pathname}?join=${roomCode}`;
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
  ws.commitTurn();
});

forceSubmitBtn.addEventListener("click", () => {
  ws.forceCommit();
});

passBtn.addEventListener("click", async () => {
  if (
    gameState.pass_ends_game &&
    !(await _ask(TEXT.passEndsGame, TEXT.passEndsGameYes, TEXT.passEndsGameNo))
  ) {
    return;
  }
  ws.passTurn();
});

exchangeBtn.addEventListener("click", () => {
  if (isExchangeMode()) {
    setExchangeMode(false);
  } else {
    setExchangeMode(true);
  }
});

challengeBtn.addEventListener("click", () => {
  ws.challenge();
  forcedWordAlert.classList.add("hidden");
});

forcedWordChallenge.addEventListener("click", () => {
  ws.challenge();
  forcedWordAlert.classList.add("hidden");
});

forcedWordOk.addEventListener("click", () => {
  ws.forceAck();
  forcedWordAlert.classList.add("hidden");
});

challengeAcceptBtn.addEventListener("click", () => {
  ws.challengeAccept();
  challengePrompt.classList.add("hidden");
});

challengeRefuseBtn.addEventListener("click", () => {
  ws.challengeRefuse();
  challengePrompt.classList.add("hidden");
});

playAgainBtn.addEventListener("click", () => {
  if (ws && ws.isOpen) {
    playAgainBtn.disabled = true;  /* until the server answers */
    ws.playAgain();
  } else {
    _backToLobby();  /* the connection dropped while the result was open */
  }
});
leaveBtn.addEventListener("click", _backToLobby);

leaveWaitingBtn.addEventListener("click", _backToLobby);
leaveGameBtn.addEventListener("click", async () => {
  if (await _ask(TEXT.leaveGame(roomCode), TEXT.leaveGameYes, TEXT.leaveGameNo)) _backToLobby();
});

/* Test tab — opens second window with room code pre-filled */
document.getElementById("open-test-tab").addEventListener("click", (e) => {
  e.preventDefault();
  if (roomCode) {
    /* noopener also keeps the new tab from getting a copy of this tab's
       sessionStorage, and with it this player's seat */
    window.open(`${location.pathname}?join=${roomCode}`, "_blank", "noopener");
  }
});

/* Info / Help modal */
infoBtn.addEventListener("click", () => {
  infoModal.classList.remove("hidden");
});
infoClose.addEventListener("click", () => {
  infoModal.classList.add("hidden");
});
infoModal.addEventListener("click", (e) => {
  if (e.target === infoModal) infoModal.classList.add("hidden");
});

/* Force uppercase on room code input */
roomCodeInput.addEventListener("input", () => {
  roomCodeInput.value = roomCodeInput.value.toUpperCase().replace(/[^A-Z]/g, "");
});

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
/*  Turn timer countdown (issue #38)                                   */
/* ------------------------------------------------------------------ */

/**
 * Sync the countdown to the server's remaining seconds (or hide it).
 * The client ticks locally between game_state broadcasts.
 * @param {number|null|undefined} remainingSeconds
 */
function _syncTurnTimer(remainingSeconds) {
  if (remainingSeconds === null || remainingSeconds === undefined) {
    turnTimerDeadline = null;
    if (turnTimerInterval) {
      clearInterval(turnTimerInterval);
      turnTimerInterval = null;
    }
    turnTimerEl.classList.add("hidden");
    return;
  }

  turnTimerDeadline = Date.now() + remainingSeconds * 1000;
  turnTimerEl.classList.remove("hidden");
  _renderTurnTimer();
  if (!turnTimerInterval) {
    turnTimerInterval = setInterval(_renderTurnTimer, 1000);
  }
}

function _renderTurnTimer() {
  if (turnTimerDeadline === null) return;
  const remaining = Math.max(0, Math.round((turnTimerDeadline - Date.now()) / 1000));
  const m = Math.floor(remaining / 60);
  const s = remaining % 60;
  turnTimerEl.textContent = `⏱ ${m}:${String(s).padStart(2, "0")}`;
  turnTimerEl.classList.toggle("turn-timer--urgent", remaining <= 15);
}

/* ------------------------------------------------------------------ */
/*  Panel tabs: chat / move history                                    */
/* ------------------------------------------------------------------ */

function _selectPanelTab(showHistory) {
  chatSection.classList.toggle("hidden", showHistory);
  historySection.classList.toggle("hidden", !showHistory);
  tabChatBtn.classList.toggle("panel-tab--active", !showHistory);
  tabHistoryBtn.classList.toggle("panel-tab--active", showHistory);
  tabChatBtn.setAttribute("aria-selected", String(!showHistory));
  tabHistoryBtn.setAttribute("aria-selected", String(showHistory));
  if (showHistory) {
    moveHistoryEl.scrollTop = moveHistoryEl.scrollHeight;
  } else {
    chatMessages.scrollTop = chatMessages.scrollHeight;
  }
}

tabChatBtn.addEventListener("click", () => _selectPanelTab(false));
tabHistoryBtn.addEventListener("click", () => _selectPanelTab(true));

/**
 * Rebuild the move history list from the server-provided history.
 * @param {object[]} history - list of move records
 */
function _renderMoveHistory(history) {
  while (moveHistoryEl.firstChild) {
    moveHistoryEl.removeChild(moveHistoryEl.firstChild);
  }

  if (!history || history.length === 0) {
    const empty = document.createElement("li");
    empty.className = "move-history__empty";
    empty.textContent = "Käike pole veel tehtud";
    moveHistoryEl.appendChild(empty);
    return;
  }

  for (const move of history) {
    const li = document.createElement("li");
    li.className = "move-history__entry";

    if (move.action === "word") {
      const nameSpan = document.createElement("span");
      nameSpan.className = "move-history__player";
      nameSpan.textContent = move.player_name;

      const scoreSpan = document.createElement("span");
      scoreSpan.className = "move-history__score";
      scoreSpan.textContent = `${move.total_score} p`;

      const words = (move.words || []).map((w) => w.word.toUpperCase()).join(", ");
      const textSpan = document.createElement("span");
      textSpan.textContent = move.forced ? `${words} ⚠` : words;
      if (move.bonus) {
        textSpan.textContent += ` (+${move.bonus})`;
        textSpan.title = `${move.bonus} lisapunkti kõigi seitsme tähe eest`;
      }
      if (move.forced) {
        textSpan.title = "Sõnastikuväline sõna, mängijate heakskiidul";
      }

      li.appendChild(nameSpan);
      li.appendChild(scoreSpan);
      li.appendChild(textSpan);
    } else {
      li.classList.add("move-history__entry--event");
      if (move.action === "pass") {
        li.textContent = move.timeout
          ? `${move.player_name} jättis vahele (aeg sai otsa)`
          : `${move.player_name} jättis vahele`;
      } else if (move.action === "exchange") {
        li.textContent = TEXT.exchanged(move.player_name, move.tile_count);
      } else if (move.action === "challenge_accepted") {
        li.textContent = `${move.challenged} võttis käigu tagasi`;
      } else {
        continue;
      }
    }

    moveHistoryEl.appendChild(li);
  }

  moveHistoryEl.scrollTop = moveHistoryEl.scrollHeight;
}

function _resetClientState() {
  myPlayerIndex = null;
  roomCode = null;
  isHost = false;
  gameState = null;
  waitingPlayers = [];
  aiPlayerNames = new Set();
  boardInitialized = false;
  rackInitialized = false;
  resetRackOrder();
  prevCurrentPlayerIdx = null;
  gameHasStarted = false;
  document.title = DEFAULT_TITLE;
  ws = null;

  /* Clear board and rack containers */
  while (boardContainer.firstChild) {
    boardContainer.removeChild(boardContainer.firstChild);
  }
  while (rackContainer.firstChild) {
    rackContainer.removeChild(rackContainer.firstChild);
  }

  /* Reset chat */
  while (chatMessages.firstChild) {
    chatMessages.removeChild(chatMessages.firstChild);
  }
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
  roomCodeInput.value = joinCode;
  lobbyView.classList.add("lobby--invited");
  nameInput.focus();
}

/* ------------------------------------------------------------------ */
/*  Public lobby                                                       */
/* ------------------------------------------------------------------ */

const publicRoomsList = document.getElementById("public-rooms-list");
let lobbyRefreshInterval = null;

async function _refreshPublicRooms() {
  try {
    const resp = await fetch("lobby");
    const data = await resp.json();
    while (publicRoomsList.firstChild) {
      publicRoomsList.removeChild(publicRoomsList.firstChild);
    }
    if (data.rooms.length === 0) {
      const p = document.createElement("p");
      p.className = "lobby__rooms-empty";
      p.textContent = "Avalikke mänge hetkel ei ole";
      publicRoomsList.appendChild(p);
    } else {
      data.rooms.forEach((rm) => {
        const item = document.createElement("div");
        item.className = "lobby__room-item";

        const info = document.createElement("div");
        info.className = "lobby__room-info";
        const host = document.createElement("span");
        host.className = "lobby__room-host";
        host.textContent = rm.host;
        const players = document.createElement("span");
        players.className = "lobby__room-players";
        players.textContent = `${rm.players}/4`;
        info.appendChild(host);
        info.appendChild(players);

        const joinBtn2 = document.createElement("button");
        joinBtn2.className = "btn btn--primary lobby__room-join";
        joinBtn2.textContent = "Liitu";
        joinBtn2.addEventListener("click", async () => {
          const name = nameInput.value.trim();
          if (!name) {
            lobbyError.textContent = "Palun sisesta oma nimi.";
            return;
          }
          lobbyError.textContent = "";
          if (!(await _connectFromLobby())) return;
          ws.joinRoom(rm.code, name);
        });

        item.appendChild(info);
        item.appendChild(joinBtn2);
        publicRoomsList.appendChild(item);
      });
    }
  } catch { /* ignore fetch errors */ }
}

/* Refresh lobby every 5 seconds while on the lobby view */
_refreshPublicRooms();
lobbyRefreshInterval = setInterval(() => {
  if (!lobbyView.classList.contains("hidden")) {
    _refreshPublicRooms();
  }
}, 5000);
