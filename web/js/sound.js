/**
 * The sounds of the table.
 *
 * All are recordings in the public domain (CC0): the tiles and the signal from
 * the packs "Casino Audio" and "Impact Sounds" by Kenney (kenney.nl), the keys
 * from "Keyboard Soundpack 1" by unicaegames (opengameart.org). A tile sounds as in reality: the
 * click of the tile and the wood under it, each in several versions, so that
 * two tiles in a row never sound the same. To change the signal, replace
 * snd/signal.wav.
 */

const CLICKS = ["click1", "click2", "click3"];
const WOODS = ["wood1", "wood2", "wood3", "wood4", "wood5"];
const KEYS = ["key1", "key2", "key3", "key4", "key5", "key6"];
const SIGNAL = "signal";

/** @type {AudioContext|null} */
let context = null;
/** @type {Map<string, AudioBuffer>} */
const samples = new Map();
let soundOn = true;

export function setSound(on) {
  soundOn = on;
}

async function _load(name) {
  const response = await fetch(`snd/${name}.wav?v=20261226s`);
  if (!response.ok) throw new Error(`${response.status} ${name}`);
  samples.set(name, await context.decodeAudioData(await response.arrayBuffer()));
}

/* A browser lets a page make sounds only after the player has done something
   there, and a phone silences it again when another program takes the sound */
function _wake() {
  if (!context) {
    context = new (window.AudioContext || window.webkitAudioContext)();
    for (const name of [...CLICKS, ...WOODS, ...KEYS, SIGNAL]) {
      _load(name).catch((error) => console.warn("No sound:", error));
    }
  }
  if (context.state !== "running") context.resume().catch(() => {});
}
for (const event of ["pointerup", "click", "keydown"]) window.addEventListener(event, _wake);

function _canPlay() {
  return soundOn && context !== null && context.state === "running";
}

function _play(name, { delay = 0, volume = 1, rate = 1 } = {}) {
  if (!_canPlay() || !samples.has(name)) return;
  const source = context.createBufferSource();
  const gain = context.createGain();
  source.buffer = samples.get(name);
  source.playbackRate.value = rate;
  gain.gain.value = volume;
  source.connect(gain).connect(context.destination);
  source.start(context.currentTime + delay);
}

function _between(low, high) {
  return low + Math.random() * (high - low);
}

/** @type {Map<string[], string>} */
const lastPlayed = new Map();

/** One of the versions, but not the last one again. */
function _another(versions) {
  const others = versions.filter((name) => name !== lastPlayed.get(versions));
  const name = others[Math.floor(Math.random() * others.length)];
  lastPlayed.set(versions, name);
  return name;
}

/**
 * A tile meets the board.
 * @param {number} [delay] - seconds until then
 * @param {number} [force] - 1 for a tile that is laid, less for one that is taken back
 */
export function playTile(delay = 0, force = 1) {
  const volume = _between(0.8, 1) * force;
  const rate = _between(0.94, 1.06);
  _play(_another(CLICKS), { delay, volume: 0.34 * volume, rate });
  _play(_another(WOODS), { delay, volume: 0.5 * volume, rate: rate * 1.12 });
}

/** Somebody knocks on the table: another player has moved, or it is the player's turn. */
export function playSignal() {
  _play(SIGNAL, { volume: 0.64 });
}

/**
 * Somebody types a message.
 * @param {number} time - in milliseconds
 */
export function playTyping(time) {
  for (let at = 0; at < time - 40; at += _between(62, 98)) {
    _play(_another(KEYS), { delay: at / 1000, volume: _between(0.4, 0.62), rate: _between(0.93, 1.07) });
  }
}

/** Two notes for an event outside the moves, such as a player who joins. */
export function playChime() {
  if (!_canPlay()) return;
  for (const [delay, pitch, volume] of [[0, 587, 0.15], [0.15, 880, 0.12]]) {
    const start = context.currentTime + delay;
    const note = context.createOscillator();
    const gain = context.createGain();
    note.frequency.value = pitch;
    gain.gain.setValueAtTime(volume, start);
    gain.gain.exponentialRampToValueAtTime(0.001, start + 0.4);
    note.connect(gain).connect(context.destination);
    note.start(start);
    note.stop(start + 0.4);
  }
}
