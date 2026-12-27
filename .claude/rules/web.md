---
paths:
  - "web/**"
---

# Rules for the page

- The same version `?v=` stands behind each file name in `web/index.html` and in the imports of `web/js/`. Raise all of them together when you change a script or a style. With two versions at a time, the browser loads a module twice, and each copy has its own state.

  ```bash
  grep -rl "v=OLD" web | xargs sed -i 's/v=OLD/v=NEW/g'
  ```

- What the page shows comes from the last `game_state`, not from a single event. After a reload the state is all that the page has.
- `web/js/constants.js` repeats numbers of `game/`. A test compares them.
- No test in this repository runs the page. Try a change in a browser, on a wide window and on a phone size, and look at it.
- Texts are in Estonian. The other players can be strangers, so no text calls them friends.
