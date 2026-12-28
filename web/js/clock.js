/**
 * The clocks of a game with a time limit, as things that lie on a table. A chess
 * clock has a dial for each player, and the limit for a turn is a sandglass that
 * stands with whoever has the turn. On the score sheet both are drawn with a pen.
 * clock.css gives the colours and chooses between the two.
 */

/**
 * @typedef {object} Clocks - as the server sent them; between two states they run here
 * @property {number} at - when they came, in milliseconds
 * @property {number} waits - seconds until the running one starts: the tiles are still being laid
 * @property {number|null} turn - seconds left for this turn
 * @property {{remaining: number[], running_for: number|null, limit: number}|null} game
 */

/**
 * @param {Clocks} clocks
 * @param {number} i - the seat of the player
 * @param {number} current - the seat of whoever has the turn
 * @param {number} now - in milliseconds
 * @returns {number|null} the seconds that this player has left, or null without a clock
 */
export function secondsLeft(clocks, i, current, now) {
  const passed = Math.max(0, Math.round((now - clocks.at) / 1000 - clocks.waits));
  if (clocks.game) return clocks.game.remaining[i] - (clocks.game.running_for === i ? passed : 0);
  if (clocks.turn === null || i !== current) return null;
  return Math.max(0, Math.round(clocks.turn) - passed);
}

/** Beyond the limit, each started step of so many seconds costs a point; server/room.py has the same. */
export const SECONDS_PER_POINT = 6;

/** What a chess clock costs so far. @param {number} left - the seconds that are left, below zero beyond the limit */
export function pointsLost(left) {
  return left < 0 ? Math.ceil(-left / SECONDS_PER_POINT) : 0;
}

export function formatTime(seconds) {
  const all = Math.abs(seconds);
  return `${seconds < 0 ? "−" : ""}${Math.floor(all / 60)}:${String(all % 60).padStart(2, "0")}`;
}

/** The point of a dial in the direction that this share of a turn leads to; its middle is 20, 20. */
function _point(share, radius) {
  const round = (n) => Math.round(n * 100) / 100 || 0;  /* no "-0" */
  return `${round(20 + radius * Math.sin(2 * Math.PI * share))} ${round(20 - radius * Math.cos(2 * Math.PI * share))}`;
}

/** The path of the part of a dial that is left, from twelve o'clock on. */
export function sector(share, radius) {
  if (share <= 0) return "";
  const arc = `A${radius} ${radius} 0`;
  if (share >= 1) return `M${_point(0, radius)}${arc} 1 1 ${_point(0.5, radius)}${arc} 1 1 ${_point(0, radius)}Z`;
  return `M20 20V${20 - radius}${arc} ${share > 0.5 ? 1 : 0} 1 ${_point(share, radius)}Z`;
}

const _ticks = (hours, outer, inner) =>
  hours.map((hour) => `M${_point(hour / 12, outer)}L${_point(hour / 12, inner)}`).join("");

const TICKS = _ticks([...Array(12).keys()], 15.6, 13.4);
const QUARTERS = _ticks([0, 3, 6, 9], 16.4, 13.6);
const RIM = "M20 3.2C30 3 37 10.4 36.8 20.2 36.6 30 29.6 37 19.8 36.8 10 36.6 3 29.4 3.2 19.6 3.4 10.4 10.6 3.4 20.6 3.3";
const HATCHING = [...Array(16).keys()].map((i) => `M${i * 4 - 14} 40L${i * 4 + 6} 0`).join("");

/**
 * A dial that shows how much is left.
 * @param {number} share - between 0 and 1
 * @param {string} id - its own on the page, for the clip path of the drawing
 * @param {number} [lost] - the points that the time beyond the limit costs; they take the place of the hand
 */
export function dial(share, id, lost = 0) {
  if (lost > 0) {
    const points = `<text class="clock__lost${lost >= 100 ? " clock__lost--much" : ""}" x="20" y="20" text-anchor="middle" dominant-baseline="central">−${lost}</text>`;
    return `<svg class="clock clock--dial" viewBox="0 0 40 40" aria-hidden="true">
    <g class="clock__thing"><circle class="clock__edge" cx="20" cy="20" r="19"/><circle class="clock__ring" cx="20" cy="20" r="17.6"/>
      <circle class="clock__over" cx="20" cy="20" r="16.4"/></g>
    <g class="clock__drawing"><path d="${RIM}"/></g>${points}</svg>`;
  }
  const hand = `M20 20L${_point(share, 12.8)}`;
  return `<svg class="clock clock--dial" viewBox="0 0 40 40" aria-hidden="true">
    <g class="clock__thing"><circle class="clock__edge" cx="20" cy="20" r="19"/><circle class="clock__ring" cx="20" cy="20" r="17.6"/>
      <circle class="clock__face" cx="20" cy="20" r="16.4"/><path class="clock__left" d="${sector(share, 14.5)}"/>
      <path class="clock__ticks" d="${TICKS}"/><path class="clock__hand" d="${hand}"/><circle class="clock__hub" cx="20" cy="20" r="2"/></g>
    <g class="clock__drawing"><clipPath id="${id}"><path d="${sector(share, 13.5)}"/></clipPath>
      <path d="${RIM}"/>
      <path class="clock__hatching" clip-path="url(#${id})" d="${HATCHING}"/><path d="${QUARTERS}"/><path class="clock__hand" d="${hand}"/></g></svg>`;
}

/** A sandglass: the sand above is what is left. @param {number} share - between 0 and 1 */
export function sandglass(share) {
  const top = 8 + 11.5 * (1 - share);
  const half = 9.2 * (1 - ((top - 8) / 12.5) ** 1.4) + 0.8;
  const above = `M${14 - half} ${top}H${14 + half}Q${14 + half / 2} 17.8 14.6 21.4H13.4Q${14 - half / 2} 17.8 ${14 - half} ${top}Z`;
  const below = `M5.8 38.4Q14 ${38.4 - 20.5 * (1 - share)} 22.2 38.4Z`;
  const glass = "M4.8 5.4H23.2C23.2 14 16 18 15.2 22 16 26 23.2 30 23.2 38.6H4.8C4.8 30 12 26 12.8 22 12 18 4.8 14 4.8 5.4Z";
  const stream = share > 0 ? `<path class="clock__stream" d="M14 21V37.5"/>` : "";
  return `<svg class="clock clock--glass" viewBox="0 0 28 44" aria-hidden="true">
    <g class="clock__thing"><path class="clock__glass" d="${glass}"/>${stream}<path class="clock__sand" d="${above}${below}"/>
      <path class="clock__shine" d="M7.6 8.6C7.8 13 10 16 11.6 18M7.8 36C8 32 9.6 29.4 11.4 27.4"/>
      <path class="clock__caps" d="M2.6 1H25.4A1.4 1.4 0 0 1 25.4 5.6H2.6A1.4 1.4 0 0 1 2.6 1ZM2.6 38.4H25.4A1.4 1.4 0 0 1 25.4 43H2.6A1.4 1.4 0 0 1 2.6 38.4Z"/>
      <path class="clock__gleam" d="M3.4 2.3H24.6M3.4 39.7H24.6"/></g>
    <g class="clock__drawing"><path d="M3 4.2C10 3.6 18 4.4 25 3.9M3.2 40.2C10 40.8 18 39.8 25 40.3"/>
      <path d="M5 4.2C5 13 12.6 17.6 12.8 22 12.6 26.6 5 31 5 40M23 4C23 13 15.4 17.6 15.2 22 15.4 26.6 23 31 23 40"/>
      <path class="clock__sand" d="${above}${below}"/></g></svg>`;
}
