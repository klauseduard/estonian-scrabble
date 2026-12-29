/**
 * The window in which whoever starts a game chooses how time is counted. The names
 * of the choices do not explain themselves, so it tells what the chosen one means,
 * how long a turn can take with it, and lets the player try what happens in the end.
 */

import { choose, chooseWithArrows } from "./choice.js?v=20261229t";
import { dial, formatTime, pointsLost, sandglass } from "./clock.js?v=20261229t";

/** The limits in seconds, as the server allows them, and the one that is chosen first. */
export const TIME_LIMITS = {
  turn: { values: [60, 120, 300], usual: 120 },
  game: { values: [300, 600, 900, 1500], usual: 600 },
};

/** How many turns a player has in a game, by the number of players; from simulated games. */
const TURNS = { 2: 17, 3: 10, 4: 8 };

/** So far beyond the limit goes the example, in seconds. */
const BEYOND = 300;

const TEXT = {
  none: "Ajapiiranguta",
  turn: "Käiguaeg",
  game: "Malekell",
  explain: {
    none: () => "Kella ei ole. Igaüks võib oma käigu üle mõelda nii kaua, kui tahab.",
    turn: (minutes) => `Igaks käiguks on aega ${minutes} ${minutes === 1 ? "minut" : "minutit"}. Kui aeg saab otsa, ` +
      "jääb käik vahele ja kinnitamata tähed tulevad riiulile tagasi, aga punkte maha ei lähe.",
    game: (minutes) => `Igal mängijal on kogu mänguks aega ${minutes} minutit ja kell käib ainult tema enda käigu ajal. ` +
      "Kui aeg saab otsa, võib edasi mängida, aga iga alanud 6 sekundi eest läheb skoorist maha 1 punkt ehk 10 punkti minutis.",
  },
  used: { turn: "Sinu käigule kulub", game: "Sinu käikudele kulub kokku" },
  inTime: { turn: "Jõuad käigu kinnitada.", game: "Punkte maha ei lähe." },
  over: {
    turn: "Käik jääb vahele, aga punkte maha ei lähe.",
    game: (points) => `Mängu lõpus läheb skoorist maha ${points} ${points === 1 ? "punkt" : "punkti"}.`,
  },
};

/** The time that a turn can take on average, in seconds, rounded to five of them. */
export function timeForTurn(limit, players) {
  return Math.round(limit / TURNS[players] / 5) * 5;
}

/** "35 s", "1 min", "1 min 15 s" */
function _length(seconds) {
  const [minutes, rest] = [Math.floor(seconds / 60), seconds % 60];
  return [minutes && `${minutes} min`, rest && `${rest} s`].filter(Boolean).join(" ");
}

/** The limits of a game in words: "Malekell 10 min". Both are in seconds, and at most one of them is set. */
export function nameOfTime(turn, game) {
  if (game) return `${TEXT.game} ${game / 60} min`;
  return turn ? `${TEXT.turn} ${turn / 60} min` : TEXT.none;
}

/** The same in a sentence, for guests who have not seen the window where the host chose it. */
export function timeInWords(turn, game) {
  if (game) return `Malekell: igal mängijal on kogu mänguks aega ${game / 60} minutit.`;
  if (turn) return `Igaks käiguks on aega ${turn / 60} ${turn === 60 ? "minut" : "minutit"}.`;
  return "Ajapiirangut ei ole.";
}

/**
 * @param {HTMLDialogElement} dialog
 * @param {() => void} onChange - another choice holds now
 * @returns {{limits: () => [number|null, number|null]}} the limit for a turn and for a game
 */
export function initTimeWindow(dialog, onChange) {
  const find = (id) => dialog.querySelector(`#${id}`);
  const [modeRow, valueRow, used] = ["timer-mode-row", "timer-value-row", "time-used"].map(find);
  let mode = "none";
  let seconds = null;

  function drawExample() {
    const left = seconds - Number(used.value);
    const lost = mode === "game" ? pointsLost(left) : 0;
    const share = Math.max(0, left / seconds);
    find("time-clock").innerHTML = mode === "game" ? dial(share, "clock-example", lost) : sandglass(share);
    find("time-clock").classList.toggle("time__clock--over", left < 0 || (mode === "turn" && left <= 0));
    find("time-left").textContent = formatTime(left);
    find("time-spent").textContent = formatTime(Number(used.value));
    const isOver = mode === "game" ? lost > 0 : left <= 0;
    find("time-result").textContent = !isOver ? TEXT.inTime[mode] : mode === "game" ? TEXT.over.game(lost) : TEXT.over.turn;
    find("time-result").classList.toggle("time__result--lost", isOver);
  }

  function draw() {
    find("time-explained").textContent = TEXT.explain[mode](seconds / 60);
    valueRow.classList.toggle("hidden", mode === "none");
    find("time-turns").classList.toggle("hidden", mode !== "game");
    find("time-try").classList.toggle("hidden", mode === "none");
    if (mode === "none") return;
    dialog.querySelectorAll("[data-players]").forEach((cell) => {
      cell.textContent = _length(timeForTurn(seconds, Number(cell.dataset.players)));
    });
    find("time-used-label").textContent = TEXT.used[mode];
    /* The example begins where it tells the most: a little beyond the chess clock, or in the middle of a turn */
    used.max = String(mode === "game" ? seconds + BEYOND : seconds);
    used.step = mode === "game" ? "6" : "5";
    used.value = String(mode === "game" ? seconds + 90 : Math.round(seconds / 2));
    used.style.setProperty("--limit", `${(100 * seconds) / Number(used.max)}%`);
    drawExample();
  }

  function setLimit(value) {
    seconds = value;
    draw();
    onChange();
  }

  function setMode(chosen) {
    mode = chosen;
    const limits = TIME_LIMITS[mode];
    valueRow.replaceChildren(...(limits?.values ?? []).map((value) => {
      const choice = document.createElement("button");
      choice.type = "button";
      choice.className = "key";
      choice.setAttribute("role", "radio");
      choice.textContent = `${value / 60} min`;
      choice.addEventListener("click", () => {
        choose(valueRow, choice);
        setLimit(value);
      });
      return choice;
    }));
    if (limits) choose(valueRow, valueRow.children[limits.values.indexOf(limits.usual)]);
    setLimit(limits?.usual ?? null);
  }

  modeRow.querySelectorAll("[role=radio]").forEach((choice) => {
    const picture = { turn: () => sandglass(0.6), game: () => dial(0.68, "clock-choice") }[choice.dataset.mode];
    if (picture) choice.insertAdjacentHTML("afterbegin", picture());
    choice.addEventListener("click", () => {
      choose(modeRow, choice);
      setMode(choice.dataset.mode);
    });
  });
  choose(modeRow, modeRow.querySelector('[aria-checked="true"]'));
  for (const row of [modeRow, valueRow]) chooseWithArrows(row);
  used.addEventListener("input", drawExample);
  draw();

  return {
    limits: () => [mode === "turn" ? seconds : null, mode === "game" ? seconds : null],
  };
}
