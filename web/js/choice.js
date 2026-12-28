/**
 * A row of buttons of which one is chosen: a radio group for a screen reader and
 * for the keyboard. Only the chosen one is reached by Tab, and the arrow keys go
 * on from there.
 */

/** Mark one choice of a group. */
export function choose(row, chosen) {
  row.querySelectorAll("[role=radio]").forEach((choice) => {
    choice.setAttribute("aria-checked", String(choice === chosen));
    choice.tabIndex = choice === chosen ? 0 : -1;
  });
}

export function chooseWithArrows(row) {
  row.addEventListener("keydown", (e) => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
    if (!step) return;
    e.preventDefault();
    const choices = [...row.querySelectorAll("[role=radio]:not(.hidden)")];
    const next = choices[(choices.indexOf(document.activeElement) + step + choices.length) % choices.length];
    next.focus();
    next.click();
  });
}
