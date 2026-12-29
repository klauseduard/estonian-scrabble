/**
 * A group of elements that the keyboard sees as one: a single stop of the Tab
 * key. The arrow keys go from one element to the next, and Enter or Space does
 * the same as a click. The rack and the board are such groups.
 */

import { ESTONIAN_LETTERS } from "./constants.js?v=20261229j";

/** What an arrow key adds to the column and to the row. */
const STEPS = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };

/**
 * Where an arrow key leads in a grid that is numbered row by row.
 * @param {string} key
 * @param {number} at - the number of the place now
 * @param {number} count - how many places there are
 * @param {number} columns - how many of them stand in a row
 * @returns {number|null} the same place at an edge, and null for another key
 */
export function nextPlace(key, at, count, columns) {
  if (!Object.hasOwn(STEPS, key)) return null;
  const [across, down] = STEPS[key];
  const col = (at % columns) + across;
  const next = at + across + down * columns;
  return col < 0 || col >= columns || next < 0 || next >= count ? at : next;
}

/**
 * The letter that a key types, as a small one, or null. Some keyboards need AltGr
 * for Š and Ž, and a browser then reports Ctrl and Alt as well.
 * @param {KeyboardEvent} e
 */
export function letterOf(e) {
  const isShortcut = (e.ctrlKey || e.altKey || e.metaKey) && !e.getModifierState("AltGraph");
  const letter = e.key.toUpperCase();
  return !isShortcut && ESTONIAN_LETTERS.includes(letter) ? letter.toLowerCase() : null;
}

/**
 * @param {HTMLElement} container
 * @param {() => HTMLElement[]} all - the elements of the group as they are now, in the order
 *   in which the player sees them
 * @param {object} [options]
 * @param {number} [options.columns] - without it they stand in one row
 * @param {(from: HTMLElement, to: HTMLElement) => boolean} [options.carry] - an arrow key with
 *   Shift takes the element along to the place of the next one, if this returns true
 * @param {(item: HTMLElement, e: KeyboardEvent) => boolean} [options.press] - sees each key
 *   first, and returns true when nothing else shall happen
 */
export function keyGroup(container, all, { columns, carry, press } = {}) {
  /** The place that the Tab key leads to. */
  let stop = 0;

  const setStop = (items, place) => {
    if (items[stop]) items[stop].tabIndex = -1;
    stop = Math.max(0, Math.min(place, items.length - 1));
    if (items[stop]) items[stop].tabIndex = 0;
  };

  container.addEventListener("focusin", (e) => {
    const items = all();
    const place = items.indexOf(e.target);
    if (place >= 0) setStop(items, place);
  });

  container.addEventListener("keydown", (e) => {
    const items = all();
    const place = items.indexOf(e.target);
    if (place < 0) return;
    if (press?.(e.target, e)) {
      e.preventDefault();
      return;
    }
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      if (!e.repeat) e.target.click();  /* a key that is held down would lay a tile and take it back */
      return;
    }
    const next = nextPlace(e.key, place, items.length, columns ?? items.length);
    if (next === null) return;
    e.preventDefault();
    if (e.shiftKey && carry) {
      if (next === place || !carry(items[place], items[next])) return;
      setStop(all(), next);
      all()[next].focus();
    } else {
      items[next].focus();
    }
  });

  return {
    /** Whether somebody is at this group with the keyboard, and not with a mouse or a finger. */
    isInUse: () => all().some((item) => item.matches(":focus-visible")),

    /** Go to the element where the player was last. */
    focus: () => all()[stop]?.focus(),

    /** Make this one the stop, without going there. */
    startAt: (place) => setStop(all(), place),

    /** Draw the elements anew. The player stays at the same place, or at the last one that is left. */
    redraw(draw) {
      const wasInUse = this.isInUse();
      draw();
      const items = all();
      for (const item of items) item.tabIndex = -1;
      setStop(items, stop);
      if (wasInUse) this.focus();
    },
  };
}
