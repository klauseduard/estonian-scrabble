/**
 * The sounds of the table.
 *
 * All are recordings in the public domain (CC0): the tiles and the signal from
 * the packs "Casino Audio" and "Impact Sounds" by Kenney (kenney.nl), the bag
 * from his "Casino Audio" and "RPG Audio", the keys
 * from "Keyboard Soundpack 1" by unicaegames (opengameart.org). A tile sounds as in reality: the
 * click of the tile and the wood under it, each in several versions, so that
 * two tiles in a row never sound the same. To change the signal, replace
 * snd/signal.wav.
 */

const CLICKS = ["click1", "click2", "click3"];
const WOODS = ["wood1", "wood2", "wood3", "wood4", "wood5"];
const KEYS = ["key1", "key2", "key3", "key4", "key5", "key6"];
const BAGS = ["bag1", "bag2"];
const SIGNAL = "signal";

/** @type {AudioContext|null} */
let context = null;
let soundOn = true;

export function setSound(on) {
  soundOn = on;
}

async function _fetch(name) {
  const response = await fetch(`snd/${name}.wav?v=20261226v`, { priority: "low" });
  if (!response.ok) throw new Error(`${response.status} ${name}`);
  return response.arrayBuffer();
}

/* The files come at once and not with the first sound, which would be too late
   then; those that a game needs first come first.
   @type {Map<string, Promise<ArrayBuffer|null>>} */
const files = new Map([...BAGS, ...CLICKS, ...WOODS, SIGNAL, ...KEYS].map((name) => [
  name,
  _fetch(name).catch((error) => {
    console.warn("No sound:", error);
    return null;
  }),
]));

/** @type {Map<string, Promise<AudioBuffer|null>>} */
const samples = new Map();
/** @type {Promise<void>} Settled when the browser has let the context run. */
let running = Promise.resolve();

/* A browser lets a page make sounds only after the player has done something
   there, and a phone silences it again when another program takes the sound */
function _wake() {
  if (!context) {
    context = new (window.AudioContext || window.webkitAudioContext)();
    for (const [name, file] of files) {
      samples.set(name, file.then((bytes) => bytes && context.decodeAudioData(bytes)).catch(() => null));
    }
  } else if (context.state === "running") {
    return;
  }
  running = context.resume();
}
for (const event of ["pointerup", "click", "keydown"]) window.addEventListener(event, _wake);

/** In seconds. A sound that is not ready by then would no longer belong to what it tells of. */
const TOO_LATE = 0.8;

/**
 * Do *start* as soon as the context runs and *sample* is there, and tell how late it is.
 * @param {(late: number, buffer: AudioBuffer|null) => void} start
 * @param {Promise<AudioBuffer|null>} [sample] - a sound waits for no other file than its own
 */
async function _whenReady(start, sample = Promise.resolve(null)) {
  if (!soundOn || context === null) return;
  const asked = performance.now();
  let buffer;
  try {
    [buffer] = await Promise.all([sample, running]);
  } catch {
    return;  /* the browser does not allow sounds yet */
  }
  const late = (performance.now() - asked) / 1000;
  if (context.state === "running" && late < TOO_LATE) start(late, buffer);
}

/**
 * @param {string} name
 * @param {object} [options]
 * @param {number} [options.delay] - in seconds
 * @param {number} [options.volume]
 * @param {number} [options.rate] - higher and shorter above 1
 * @param {AudioNode} [options.output]
 */
function _play(name, { delay = 0, volume = 1, rate = 1, output = context?.destination } = {}) {
  _whenReady((late, buffer) => {
    if (!buffer) return;  /* the file did not come */
    const source = context.createBufferSource();
    const gain = context.createGain();
    source.buffer = buffer;
    source.playbackRate.value = rate;
    gain.gain.value = volume;
    source.connect(gain).connect(output);
    source.start(context.currentTime + Math.max(0, delay - late));
  }, samples.get(name));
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

/**
 * Tiles meet the rack: lighter than on the board, because they only tip over.
 * @param {number[]} times - for each tile, in milliseconds
 */
export function playRackTiles(times) {
  for (const time of times) playTile(time / 1000, 0.5);
}

/** How long the bag is shaken, in milliseconds. */
export const BAG_TIME = 880;

/** Somebody shakes the bag of tiles. */
export function playBag() {
  _play(_another(BAGS), { volume: 0.6, rate: _between(0.95, 1.05) });
}

/**
 * Somebody knocks on the table: another player has moved, or it is the player's turn.
 * @param {number} [delay] - in seconds
 */
export function playSignal(delay = 0) {
  _play(SIGNAL, { delay, volume: 0.64 });
}

/**
 * Somebody types a message: one key for each symbol, a lower one for a space.
 * @param {string} text
 * @param {number[]} times - when each symbol is typed, in milliseconds
 * @returns {() => void} silences the keys that are still to come
 */
export function playTyping(text, times) {
  if (context === null) return () => {};
  const output = context.createGain();
  output.connect(context.destination);
  [...text].forEach((symbol, i) => _play(_another(KEYS), {
    delay: times[i] / 1000,
    volume: _between(0.4, 0.62),
    rate: _between(0.93, 1.07) * (symbol === " " ? 0.8 : 1),
    output,
  }));
  return () => output.disconnect();
}

/** Two notes for an event outside the moves, such as a player who joins. */
export function playChime() {
  _whenReady(() => {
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
  });
}
