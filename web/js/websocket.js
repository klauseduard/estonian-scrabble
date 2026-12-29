/**
 * WebSocket client for Estonian Scrabble multiplayer.
 */

/** @typedef {(msg: object) => void} MessageHandler */

class ScrabbleWebSocket {
  /** @type {WebSocket|null} */
  #ws = null;
  /** @type {MessageHandler[]} */
  #handlers = [];
  /** @type {string} */
  #url;
  /** @type {boolean} */
  #intentionalClose = false;

  /**
   * @param {string} [url] - WebSocket URL. Defaults to ws(s)://currentHost/ws.
   */
  constructor(url) {
    if (url) {
      this.#url = url;
    } else {
      const protocol = location.protocol === "https:" ? "wss:" : "ws:";
      /* Derive WebSocket path from current page location so it works
         both at root (/) and behind a reverse proxy subdirectory (/scrabble/).
         Strip any filename (index.html) but keep the directory path. */
      let basePath = location.pathname;
      if (basePath.endsWith(".html")) {
        basePath = basePath.replace(/\/[^/]*$/, "");
      }
      if (!basePath.endsWith("/")) basePath += "/";
      this.#url = `${protocol}//${location.host}${basePath}ws`;
    }
  }

  /** Whether messages can be sent now. */
  get isOpen() {
    return this.#ws !== null && this.#ws.readyState === WebSocket.OPEN;
  }

  /**
   * Register a handler for incoming messages.
   * @param {MessageHandler} handler
   */
  onMessage(handler) {
    this.#handlers.push(handler);
  }

  /** Connect to the server. Returns a promise that resolves on open. */
  connect() {
    return new Promise((resolve, reject) => {
      this.#intentionalClose = false;
      this.#ws = new WebSocket(this.#url);

      this.#ws.onopen = () => resolve();

      this.#ws.onerror = (event) => {
        console.error("WebSocket error:", event);
        reject(new Error("WebSocket connection failed"));
      };

      this.#ws.onclose = () => {
        if (!this.#intentionalClose) {
          this.#dispatch({ type: "connection_lost" });
        }
      };

      this.#ws.onmessage = (event) => {
        /* An error of a handler goes on to the console of the browser: caught
           here, a broken page looks like a broken message */
        this.#dispatch(JSON.parse(event.data));
      };
    });
  }

  /**
   * Send a JSON action to the server.
   * @param {object} data
   */
  send(data) {
    if (this.#ws && this.#ws.readyState === WebSocket.OPEN) {
      this.#ws.send(JSON.stringify(data));
    }
  }

  /** Tell the room that the player leaves for good, and close the connection. */
  leave() {
    this.send({ action: "leave_room" });
    this.close();
  }

  /** Close the connection intentionally. */
  close() {
    this.#intentionalClose = true;
    if (this.#ws) {
      this.#ws.close();
    }
  }

  /** @param {object} msg */
  #dispatch(msg) {
    for (const handler of this.#handlers) {
      handler(msg);
    }
  }

  /* Convenience methods for each action */

  /**
   * @param {string} playerName
   * @param {boolean} [isPublic=false]
   * @param {number|null} [turnTimeLimit=null] - seconds per turn, or null
   * @param {number|null} [gameTimeLimit=null] - chess-clock seconds per player, or null
   * @param {boolean} [hints=true] - whether the players may ask for a hint
   * @param {"classic"|"forms"|"domino"} [kind="classic"]
   */
  createRoom(playerName, isPublic = false, turnTimeLimit = null, gameTimeLimit = null, hints = true, kind = "classic") {
    this.send({
      action: "create_room",
      player_name: playerName,
      public: isPublic,
      turn_time_limit: turnTimeLimit,
      game_time_limit: gameTimeLimit,
      hints,
      kind,
    });
  }

  /**
   * @param {string} roomCode
   * @param {string} playerName
   * @param {string|null} [seatToken] - opens the seat that this player had before
   * @param {boolean} [onlySeat] - take that seat or none, and do not join as somebody new
   */
  joinRoom(roomCode, playerName, seatToken = null, onlySeat = false) {
    this.send({
      action: "join_room", room_code: roomCode, player_name: playerName, seat_token: seatToken, only_seat: onlySeat,
    });
  }

  /** Put the result of the finished game into the tables, under this name. */
  addResult(playerName) {
    this.send({ action: "add_result", player_name: playerName });
  }

  /** Another game with the same people, after a game is over. */
  playAgain() {
    this.send({ action: "play_again" });
  }

  startGame() {
    this.send({ action: "start_game" });
  }

  /** Show the waiting game on the first page of everybody, or hide it again. */
  setPublic(isPublic) {
    this.send({ action: "set_public", public: isPublic });
  }

  /**
   * Add an AI player to the room (host only).
   * @param {string} [difficulty="medium"]
   */
  addAi(difficulty = "easy") {
    this.send({ action: "add_ai", difficulty });
  }

  /**
   * @param {number} row
   * @param {number} col
   * @param {number} tileIdx
   * @param {string} [designatedLetter]
   */
  placeTile(row, col, tileIdx, designatedLetter) {
    const msg = { action: "place_tile", row, col, tile_idx: tileIdx };
    if (designatedLetter) {
      msg.designated_letter = designatedLetter;
    }
    this.send(msg);
  }

  /**
   * Lay one of the foreign letters that lie beside the board of a form game.
   * @param {number} row
   * @param {number} col
   * @param {string} letter
   */
  placeSupplyTile(row, col, letter) {
    this.send({ action: "place_supply_tile", row, col, letter });
  }

  /**
   * @param {number} row
   * @param {number} col
   */
  removeTile(row, col) {
    this.send({ action: "remove_tile", row, col });
  }

  /** Take a tile of this turn to another square. */
  moveTile(row, col, toRow, toCol) {
    this.send({ action: "move_tile", row, col, to_row: toRow, to_col: toCol });
  }

  /** Take back all tiles placed this turn. */
  recallTiles() {
    this.send({ action: "recall_tiles" });
  }

  /** Ask the server to lay an allowed word on the board as a trial. */
  hint() {
    this.send({ action: "hint" });
  }

  /** @param {string|null} [claim] - the field that the player claims in a form game */
  commitTurn(claim) {
    this.send(claim ? { action: "commit_turn", claim } : { action: "commit_turn" });
  }

  /** Force-commit bypassing word validation. */
  forceCommit() {
    this.send({ action: "force_commit" });
  }

  /** Acknowledge (approve) a forced word. */
  forceAck() {
    this.send({ action: "force_ack" });
  }

  passTurn() {
    this.send({ action: "pass_turn" });
  }

  /**
   * @param {number[]} tileIndices
   */
  exchangeTiles(tileIndices) {
    this.send({ action: "exchange_tiles", tile_indices: tileIndices });
  }

  /**
   * @param {number} row
   * @param {number} col
   * @param {string} letter
   */
  designateBlank(row, col, letter) {
    this.send({ action: "designate_blank", row, col, letter });
  }

  /**
   * Send a chat message.
   * @param {string} text
   */
  sendChat(text) {
    this.send({ action: "chat", text });
  }

  /** Challenge the last committed word. */
  challenge() {
    this.send({ action: "challenge" });
  }

  /** Accept a challenge (undo your last move). */
  challengeAccept() {
    this.send({ action: "challenge_accept" });
  }

  /** Refuse a challenge (keep your move). */
  challengeRefuse() {
    this.send({ action: "challenge_refuse" });
  }
}

export default ScrabbleWebSocket;
