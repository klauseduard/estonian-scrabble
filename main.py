import sys
from typing import List, NamedTuple, Optional, Sequence

import pygame

from game import GameState
from game.constants import LETTER_DISTRIBUTION
from ui import (
    BLACK,
    CURRENT_TURN_COLOR,
    INVALID_WORD_COLOR,
    SCORE_COLOR,
    SELECTED_COLOR,
    TURN_INDICATOR_COLOR,
    VALID_WORD_COLOR,
    WHITE,
    Board,
    Button,
    Rack,
    ScoreDisplay,
    Tile,
)
from ui.language import LanguageManager

# Initialize Pygame
pygame.init()

# Constants
WINDOW_SIZE = 800
BOARD_SIZE = 15
TILE_SIZE = 40
RACK_HEIGHT = 120  # Increased to accommodate buttons below rack
BUTTON_WIDTH = 120  # Slightly smaller width
BUTTON_HEIGHT = 40  # Slightly smaller height
PADDING = 20
BUTTON_TEXT_SIZE = 24  # Smaller text size for buttons
LANG_BUTTON_SIZE = 30  # Smaller language button
LANG_BUTTON_PADDING = 5  # Smaller padding for language button


class Presentation(NamedTuple):
    """The display surface, language manager and fonts.

    Bundled into one value so the setup screens can take a single argument
    instead of five, and so ScrabbleUI can be handed a ready-made one rather
    than always building its own.
    """

    screen: pygame.Surface
    lang_manager: LanguageManager
    font: pygame.font.Font
    score_font: pygame.font.Font
    button_font: pygame.font.Font
    lang_button_font: pygame.font.Font
    title_font: pygame.font.Font
    turn_font: pygame.font.Font


def _make_presentation() -> Presentation:
    """Open the window and load the fonts."""
    screen = pygame.display.set_mode((WINDOW_SIZE, WINDOW_SIZE + RACK_HEIGHT))
    lang_manager = LanguageManager()
    pygame.display.set_caption(lang_manager.get_string("window_title"))
    regular = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    bold = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    return Presentation(
        screen=screen,
        lang_manager=lang_manager,
        font=pygame.font.Font(regular, 22),
        score_font=pygame.font.Font(bold, 20),
        button_font=pygame.font.Font(regular, 16),
        lang_button_font=pygame.font.Font(regular, 13),
        title_font=pygame.font.Font(bold, 30),
        turn_font=pygame.font.Font(regular, 18),
    )


def ask_player_count(pres: Presentation) -> int:
    """Show a simple player count selection screen. Returns chosen count."""
    selection_buttons = []
    btn_width = 180
    btn_height = 50
    total_width = btn_width * 3 + PADDING * 2
    start_x = (WINDOW_SIZE - total_width) // 2
    btn_y = (WINDOW_SIZE + RACK_HEIGHT) // 2

    for i, count in enumerate((2, 3, 4)):
        noun = "Players" if pres.lang_manager.get_current_language() == "en" else "Mängijat"
        label = f"{count} {noun}"
        btn = Button(
            start_x + i * (btn_width + PADDING),
            btn_y,
            btn_width,
            btn_height,
            label,
            pres.button_font,
        )
        selection_buttons.append((btn, count))

    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit()
                sys.exit()
            for btn, count in selection_buttons:
                if btn.handle_event(event):
                    return count

        pres.screen.fill(WHITE)
        # Draw title
        title_text = pres.lang_manager.get_string("select_players")
        title_surface = pres.title_font.render(title_text, True, BLACK)
        title_rect = title_surface.get_rect(center=(WINDOW_SIZE // 2, btn_y - 60))
        pres.screen.blit(title_surface, title_rect)

        for btn, _ in selection_buttons:
            btn.draw(pres.screen)

        pygame.display.flip()


def ask_player_names(pres: Presentation, num_players: int) -> List[str]:
    """Show a name entry screen. Returns list of player names."""
    name_keys = ["player_1", "player_2", "player_3", "player_4"]
    defaults = [pres.lang_manager.get_string(name_keys[i]) for i in range(num_players)]
    names = [""] * num_players
    active_idx = 0

    # Layout: center the whole block (title + fields + button) vertically
    field_h = 40
    field_gap = 50
    total_h = WINDOW_SIZE + RACK_HEIGHT
    block_h = 50 + num_players * field_gap + 70  # title + fields + gap + button
    block_top = (total_h - block_h) // 2
    title_y = block_top
    first_field_y = block_top + 60
    btn_y = first_field_y + num_players * field_gap + 20
    field_x = WINDOW_SIZE // 2 - 120
    field_w = 240

    start_label = pres.lang_manager.get_string("start_game")
    start_btn = Button(
        (WINDOW_SIZE - 200) // 2,
        btn_y,
        200,
        50,
        start_label,
        pres.button_font,
    )

    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit()
                sys.exit()

            if start_btn.handle_event(event):
                return [n if n else defaults[i] for i, n in enumerate(names)]

            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                for i in range(num_players):
                    fy = first_field_y + i * field_gap
                    if (
                        field_x <= event.pos[0] <= field_x + field_w
                        and fy <= event.pos[1] <= fy + field_h
                    ):
                        active_idx = i

            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_TAB or event.key == pygame.K_RETURN:
                    active_idx = (active_idx + 1) % num_players
                elif event.key == pygame.K_BACKSPACE:
                    names[active_idx] = names[active_idx][:-1]
                elif event.unicode and len(names[active_idx]) < 15:
                    names[active_idx] += event.unicode

        pres.screen.fill(WHITE)

        # Title
        title = pres.lang_manager.get_string("enter_names")
        title_surface = pres.title_font.render(title, True, BLACK)
        pres.screen.blit(
            title_surface, title_surface.get_rect(center=(WINDOW_SIZE // 2, title_y + 20))
        )

        # Name fields
        for i in range(num_players):
            fy = first_field_y + i * field_gap
            border_color = TURN_INDICATOR_COLOR if i == active_idx else (180, 180, 180)
            pygame.draw.rect(pres.screen, border_color, (field_x, fy, field_w, field_h), 2)

            display_text = names[i] if names[i] else defaults[i]
            text_color = BLACK if names[i] else (180, 180, 180)
            text_surface = pres.font.render(display_text, True, text_color)
            pres.screen.blit(text_surface, (field_x + 8, fy + 8))

        start_btn.draw(pres.screen)
        pygame.display.flip()


class ScrabbleUI:
    def __init__(
        self,
        num_players: int = 2,
        player_names: Optional[Sequence[str]] = None,
        presentation: Optional[Presentation] = None,
    ):
        """Build the UI for a game of `num_players`.

        Takes its setup data rather than asking for it. Gathering it needs a
        running event loop, and a constructor that blocks on user input cannot
        be built in a test, reused, or driven from anywhere but the interactive
        entry point. See :meth:`from_setup_screens` for that path.
        """
        pres = presentation if presentation is not None else _make_presentation()
        self.screen = pres.screen
        self.lang_manager = pres.lang_manager
        self.font = pres.font
        self.score_font = pres.score_font
        self.button_font = pres.button_font
        self.lang_button_font = pres.lang_button_font
        self.title_font = pres.title_font
        self.turn_font = pres.turn_font

        # Initialize game components
        self.game = GameState(BOARD_SIZE, num_players=num_players)
        for i, name in enumerate(player_names or ()):
            self.game.players[i].name = name
        board_start = (WINDOW_SIZE - (BOARD_SIZE * TILE_SIZE)) // 2
        self.board = Board(BOARD_SIZE, TILE_SIZE, board_start, self.font)
        self.rack = Rack(WINDOW_SIZE - PADDING, TILE_SIZE, self.font)

        # Initialize UI controls
        button_y = WINDOW_SIZE + RACK_HEIGHT - BUTTON_HEIGHT - PADDING
        total_width = (BUTTON_WIDTH * 3) + (PADDING * 2)
        start_x = (WINDOW_SIZE - total_width) // 2

        # Position Pass button on the left
        self.pass_button = Button(
            start_x,
            button_y,
            BUTTON_WIDTH,
            BUTTON_HEIGHT,
            self.lang_manager.get_string("pass_turn"),
            self.button_font,
        )

        # Position Exchange button in the middle
        self.exchange_button = Button(
            start_x + BUTTON_WIDTH + PADDING,
            button_y,
            BUTTON_WIDTH,
            BUTTON_HEIGHT,
            self.lang_manager.get_string("exchange"),
            self.button_font,
        )

        # Position Submit button on the right
        self.submit_button = Button(
            start_x + (BUTTON_WIDTH + PADDING) * 2,
            button_y,
            BUTTON_WIDTH,
            BUTTON_HEIGHT,
            self.lang_manager.get_string("submit_turn"),
            self.button_font,
        )

        # Add language toggle button in bottom-right corner, above the buttons
        self.lang_button = Button(
            WINDOW_SIZE - LANG_BUTTON_SIZE - LANG_BUTTON_PADDING,
            button_y + (BUTTON_HEIGHT - LANG_BUTTON_SIZE) // 2,  # Vertically center
            LANG_BUTTON_SIZE,
            LANG_BUTTON_SIZE,
            self.lang_manager.get_string("lang_button"),
            self.lang_button_font,
        )

        # Initialize score displays arranged across the top
        self._init_score_displays()

        # Turn transition state
        self.show_transition = False
        self.transition_player_name = ""
        self.transition_font = pygame.font.Font(None, 56)
        ready_w, ready_h = 200, 60
        ready_x = (WINDOW_SIZE - ready_w) // 2
        ready_y = (WINDOW_SIZE + RACK_HEIGHT) // 2 + 20
        self.ready_button = Button(
            ready_x,
            ready_y,
            ready_w,
            ready_h,
            self.lang_manager.get_string("ready"),
            self.button_font,
        )

        # UI state
        self.selected_tile = None
        self.dragging = False
        self.drag_pos = (0, 0)
        self.show_game_over = False
        self._cached_breakdown = []
        self.exchange_mode = False
        self.exchange_selected: set = set()  # Indices of tiles selected for exchange
        self._update_submit_button()
        self._update_exchange_button()

        # Letter choices for blank tile dialog (all real letters, no '_')
        self._blank_letters = sorted([k for k in LETTER_DISTRIBUTION.keys() if k != "_"])
        # Pending blank placement (row, col, tile_idx) while dialog is open
        self._pending_blank: tuple = None

    @classmethod
    def from_setup_screens(cls) -> "ScrabbleUI":
        """Ask for the player count and names on screen, then build the UI.

        The interactive counterpart to ``__init__``. Python has no constructor
        overloading, so an alternative way of building an object is spelled as
        a classmethod returning ``cls(...)`` rather than a second ``__init__``.
        """
        pres = _make_presentation()
        num_players = ask_player_count(pres)
        player_names = ask_player_names(pres, num_players)
        return cls(num_players, player_names, presentation=pres)

    def _set_player_names(self):
        """Set player names based on the current language."""
        name_keys = ["player_1", "player_2", "player_3", "player_4"]
        for i, player in enumerate(self.game.players):
            player.name = self.lang_manager.get_string(name_keys[i])

    def _init_score_displays(self):
        """Create score displays arranged evenly across the top."""
        num = len(self.game.players)
        score_y = 8
        spacing = WINDOW_SIZE // num
        self.score_displays = [
            ScoreDisplay(spacing * i + PADDING, score_y, self.score_font) for i in range(num)
        ]

    def _update_submit_button(self):
        """Update submit button state and cached score breakdown."""
        if len(self.game.current_turn_tiles) == 0:
            self.submit_button.enabled = False
            self._cached_breakdown = []
        else:
            self.submit_button.enabled = self.game.word_validator.is_placement_valid()
            self._cached_breakdown = self.game.calculate_turn_score()

    def _update_exchange_button(self):
        """Update exchange button enabled state based on game conditions."""
        self.exchange_button.enabled = (
            len(self.game.tile_bag) >= 7 and len(self.game.current_turn_tiles) == 0
        )

    def _exit_exchange_mode(self):
        """Exit exchange mode and clear selection."""
        self.exchange_mode = False
        self.exchange_selected.clear()

    def _update_ui_text(self):
        """Update all UI text elements after language change."""
        pygame.display.set_caption(self.lang_manager.get_string("window_title"))
        self._set_player_names()
        self.submit_button.text = self.lang_manager.get_string("submit_turn")
        self.pass_button.text = self.lang_manager.get_string("pass_turn")
        self.exchange_button.text = self.lang_manager.get_string("exchange")
        self.lang_button.text = self.lang_manager.get_string("lang_button")
        self.ready_button.text = self.lang_manager.get_string("ready")

    def _start_transition(self):
        """Activate the turn transition overlay for the current (already-switched) player."""
        self.show_transition = True
        self.transition_player_name = self.game.current_player.name

    def _draw_transition(self):
        """Draw an opaque overlay with 'Pass to: Player' text and a Ready button."""
        overlay = pygame.Surface((WINDOW_SIZE, WINDOW_SIZE + RACK_HEIGHT))
        overlay.fill((30, 30, 30))
        self.screen.blit(overlay, (0, 0))

        text = self.lang_manager.get_string("pass_to_player").format(
            player=self.transition_player_name
        )
        text_surface = self.transition_font.render(text, True, WHITE)
        text_rect = text_surface.get_rect(
            center=(WINDOW_SIZE // 2, (WINDOW_SIZE + RACK_HEIGHT) // 2 - 40)
        )
        self.screen.blit(text_surface, text_rect)

        self.ready_button.draw(self.screen)

    def _draw_game_over(self):
        """Draw the game-over screen with a score breakdown table."""
        overlay = pygame.Surface((WINDOW_SIZE, WINDOW_SIZE + RACK_HEIGHT))
        overlay.fill((30, 30, 30))
        self.screen.blit(overlay, (0, 0))

        center_x = WINDOW_SIZE // 2
        total_h = WINDOW_SIZE + RACK_HEIGHT

        # Title
        title = self.lang_manager.get_string("game_over")
        title_surface = self.title_font.render(title, True, WHITE)
        self.screen.blit(title_surface, title_surface.get_rect(center=(center_x, total_h // 4)))

        details = getattr(self.game, "end_game_details", [])
        if not details:
            return

        # Sort by final score descending
        ranked = sorted(details, key=lambda d: d["final_score"], reverse=True)

        # Table header
        header_y = total_h // 4 + 50
        col_name = center_x - 250
        col_words = center_x - 50
        col_tiles = center_x + 70
        col_final = center_x + 200
        gray = (160, 160, 160)

        for col_x, label in [
            (col_name, self.lang_manager.get_string("player_1").split()[0]),
            (col_words, self.lang_manager.get_string("score_words")),
            (col_tiles, self.lang_manager.get_string("score_tiles")),
            (col_final, self.lang_manager.get_string("score_final")),
        ]:
            hdr = self.button_font.render(label, True, gray)
            self.screen.blit(hdr, (col_x, header_y))

        # Table rows
        for i, detail in enumerate(ranked):
            y = header_y + 35 + i * 35
            is_winner = i == 0
            color = (255, 215, 0) if is_winner else WHITE

            name_s = self.font.render(detail["name"], True, color)
            self.screen.blit(name_s, (col_name, y))

            words_s = self.font.render(str(detail["word_score"]), True, color)
            self.screen.blit(words_s, (col_words, y))

            adj = detail["tile_deduction"] + detail["tile_bonus"]
            adj_str = f"{adj:+d}" if adj != 0 else "0"
            tiles_s = self.font.render(adj_str, True, color)
            self.screen.blit(tiles_s, (col_tiles, y))

            final_s = self.font.render(str(detail["final_score"]), True, color)
            self.screen.blit(final_s, (col_final, y))

    def _draw_blank_dialog(self):
        """Draw a modal overlay with a grid of letters for blank tile designation."""
        # Semi-transparent overlay
        overlay = pygame.Surface((WINDOW_SIZE, WINDOW_SIZE + RACK_HEIGHT), pygame.SRCALPHA)
        overlay.fill((0, 0, 0, 150))
        self.screen.blit(overlay, (0, 0))

        letters = self._blank_letters
        cols = 7
        rows = (len(letters) + cols - 1) // cols
        cell_size = 50
        grid_w = cols * cell_size
        grid_h = rows * cell_size
        title_h = 50
        dialog_w = grid_w + 40
        dialog_h = grid_h + title_h + 40
        dx = (WINDOW_SIZE - dialog_w) // 2
        dy = (WINDOW_SIZE + RACK_HEIGHT - dialog_h) // 2

        # Dialog background
        pygame.draw.rect(self.screen, WHITE, (dx, dy, dialog_w, dialog_h), border_radius=12)
        pygame.draw.rect(self.screen, BLACK, (dx, dy, dialog_w, dialog_h), 2, border_radius=12)

        # Title
        title_text = self.lang_manager.get_string("choose_letter")
        title_surf = self.font.render(title_text, True, BLACK)
        title_rect = title_surf.get_rect(center=(dx + dialog_w // 2, dy + title_h // 2))
        self.screen.blit(title_surf, title_rect)

        # Letter grid
        grid_x = dx + 20
        grid_y = dy + title_h + 10
        for idx, letter in enumerate(letters):
            r = idx // cols
            c = idx % cols
            cx = grid_x + c * cell_size
            cy = grid_y + r * cell_size
            rect = pygame.Rect(cx, cy, cell_size, cell_size)
            pygame.draw.rect(self.screen, (245, 235, 220), rect)
            pygame.draw.rect(self.screen, BLACK, rect, 1)
            ltr_surf = self.font.render(letter.upper(), True, BLACK)
            ltr_rect = ltr_surf.get_rect(center=rect.center)
            self.screen.blit(ltr_surf, ltr_rect)

    def _handle_blank_dialog_click(self, pos) -> Optional[str]:
        """Return the chosen letter if the click lands on one, else None."""
        letters = self._blank_letters
        cols = 7
        rows = (len(letters) + cols - 1) // cols
        cell_size = 50
        grid_w = cols * cell_size
        grid_h = rows * cell_size
        title_h = 50
        dialog_w = grid_w + 40
        dialog_h = grid_h + title_h + 40
        dx = (WINDOW_SIZE - dialog_w) // 2
        dy = (WINDOW_SIZE + RACK_HEIGHT - dialog_h) // 2
        grid_x = dx + 20
        grid_y = dy + title_h + 10

        mx, my = pos
        if mx < grid_x or my < grid_y:
            return None
        c = (mx - grid_x) // cell_size
        r = (my - grid_y) // cell_size
        if 0 <= c < cols and 0 <= r < rows:
            idx = r * cols + c
            if idx < len(letters):
                return letters[idx]
        return None

    def draw_board(self):
        # Fill background
        self.screen.fill(WHITE)

        # Draw board squares
        for row in range(BOARD_SIZE):
            for col in range(BOARD_SIZE):
                # Determine square color based on state
                if (row, col) in self.game.word_validator.word_validity:
                    is_valid = self.game.word_validator.word_validity[(row, col)]
                    color = VALID_WORD_COLOR if is_valid else INVALID_WORD_COLOR
                elif (row, col) in self.game.current_turn_tiles:
                    color = CURRENT_TURN_COLOR
                else:
                    color = None  # Let the board handle premium square colors

                # Draw square and tile
                self.board.draw_square(self.screen, row, col, color)
                tile = self.game.board[row][col]
                if tile:
                    x, y = self.board.get_square_position(row, col)
                    is_blank = (row, col) in self.game.blank_designations
                    pts = 0 if is_blank else LETTER_DISTRIBUTION.get(tile.lower(), {}).get("points")
                    Tile(tile, TILE_SIZE, self.font, is_blank=is_blank, points=pts).draw(
                        self.screen, x, y
                    )

    def draw_rack(self):
        rack_x = self.rack.get_rack_position(len(self.game.current_player.rack))
        for i, letter in enumerate(self.game.current_player.rack):
            if self.selected_tile != i or self.dragging:
                x = rack_x + i * TILE_SIZE
                is_blank = letter == "_"
                pts = LETTER_DISTRIBUTION.get(letter.lower(), {}).get("points")
                Tile(letter, TILE_SIZE, self.font, is_blank=is_blank, points=pts).draw(
                    self.screen, x, self.rack.y
                )
                # Draw selection highlight for exchange mode
                if self.exchange_mode and i in self.exchange_selected:
                    highlight = pygame.Surface((TILE_SIZE - 4, TILE_SIZE - 4), pygame.SRCALPHA)
                    highlight.fill(SELECTED_COLOR)
                    self.screen.blit(highlight, (x + 2, self.rack.y + 2))

    def draw_dragged_tile(self):
        if self.dragging and self.selected_tile is not None:
            letter = self.game.current_player.rack[self.selected_tile]
            x, y = self.drag_pos
            x -= TILE_SIZE // 2
            y -= TILE_SIZE // 2
            is_blank = letter == "_"
            pts = LETTER_DISTRIBUTION.get(letter.lower(), {}).get("points")
            Tile(letter, TILE_SIZE, self.font, is_blank=is_blank, points=pts).draw(
                self.screen, x, y
            )

    def draw_ui(self):
        # Draw submit button
        self.submit_button.draw(self.screen)
        # Draw pass button
        self.pass_button.draw(self.screen)
        # Draw exchange button
        self.exchange_button.draw(self.screen)
        # Draw language toggle button
        self.lang_button.draw(self.screen)

        # Draw player scores
        for i, player in enumerate(self.game.players):
            self.score_displays[i].draw(
                self.screen, player.name, player.score, i == self.game.current_player_idx
            )

        # Draw turn indicator below the score row
        turn_text = f"{self.lang_manager.get_string('turn')}: {self.game.current_player.name}"
        turn_surface = self.turn_font.render(turn_text, True, TURN_INDICATOR_COLOR)
        turn_rect = turn_surface.get_rect(center=(WINDOW_SIZE // 2, 38))
        self.screen.blit(turn_surface, turn_rect)

        # Draw remaining tile count near the rack
        bag_count = len(self.game.tile_bag)
        bag_text = self.lang_button_font.render(
            f"{self.lang_manager.get_string('tiles_left')}: {bag_count}", True, SCORE_COLOR
        )
        self.screen.blit(bag_text, (PADDING, self.rack.y + TILE_SIZE + 5))

        # Draw move score preview when tiles are placed
        if self._cached_breakdown:
            breakdown = self._cached_breakdown
            if breakdown:
                parts = [f"{word}: {score}" for word, score in breakdown]
                if self.game.turn_bonus:
                    parts.append(str(self.game.turn_bonus))
                total = sum(s for _, s in breakdown) + self.game.turn_bonus
                if len(parts) == 1:
                    preview = parts[0]
                else:
                    preview = " + ".join(parts) + f" = {total}"
                preview_surface = self.button_font.render(preview, True, TURN_INDICATOR_COLOR)
                preview_rect = preview_surface.get_rect(center=(WINDOW_SIZE // 2, self.rack.y - 12))
                self.screen.blit(preview_surface, preview_rect)

    # ---- Event loop ----------------------------------------------------

    def run(self):
        """Main loop: drain the event queue, then draw one frame."""
        while True:
            for event in pygame.event.get():
                self._handle_event(event)
            self._draw_frame()

    def _handle_event(self, event: pygame.event.Event) -> None:
        """Route one event to whatever owns it right now.

        The order here is precedence, and it is the whole point of this
        method: quitting always wins, then each modal overlay swallows
        everything beneath it, and only when none is up does the event reach
        the control buttons and then the board.
        """
        if event.type == pygame.QUIT:
            pygame.quit()
            sys.exit()
        if self.show_game_over:
            return
        if self.show_transition:
            if self.ready_button.handle_event(event):
                self.show_transition = False
            return
        if self._pending_blank is not None:
            self._handle_blank_dialog_event(event)
            return
        if self._handle_control_buttons(event):
            return
        self._handle_pointer_event(event)

    def _handle_blank_dialog_event(self, event: pygame.event.Event) -> None:
        """Choose a letter for a blank tile, or escape out of the dialog."""
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            chosen = self._handle_blank_dialog_click(event.pos)
            if chosen is None:
                return
            row, col, tile_idx = self._pending_blank
            self._pending_blank = None
            if self.game.place_tile(row, col, tile_idx, designated_letter=chosen):
                self.game.validate_current_placement()
                self._update_submit_button()
        elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
            self._pending_blank = None

    def _handle_control_buttons(self, event: pygame.event.Event) -> bool:
        """Offer the event to the control buttons; True if one consumed it.

        Deliberately still one if/elif chain. Button.handle_event has side
        effects — it tracks press and hover state — and the original loop
        relied on short-circuiting to stop at the first button that fired.
        """
        if self.lang_button.handle_event(event):
            self.lang_manager.toggle_language()
            self._update_ui_text()
        elif self.submit_button.handle_event(event):
            if self.game.commit_turn():
                self._finish_turn()
        elif self.exchange_button.handle_event(event):
            self._press_exchange_button()
        elif self.pass_button.handle_event(event):
            self.game.next_player()
            self._finish_turn()
        else:
            return False
        return True

    def _press_exchange_button(self) -> None:
        """First press arms exchange mode; the next one performs the swap."""
        if self.exchange_mode and self.exchange_selected:
            if self.game.exchange_tiles(sorted(self.exchange_selected)):
                self._finish_turn()
        else:
            self.exchange_mode = not self.exchange_mode
            self.exchange_selected.clear()

    def _finish_turn(self) -> None:
        """The shared tail of every action that ends a turn.

        Submitting a word, exchanging tiles and passing all did these five
        steps inline, three copies of the same thing.
        """
        self._exit_exchange_mode()
        self._update_submit_button()
        self._update_exchange_button()
        if self.game.game_over:
            self.show_game_over = True
        else:
            self._start_transition()

    def _handle_pointer_event(self, event: pygame.event.Event) -> None:
        if event.type == pygame.MOUSEBUTTONDOWN:
            self._handle_mouse_down(event)
        elif event.type == pygame.MOUSEBUTTONUP:
            self._handle_mouse_up(event)
        elif event.type == pygame.MOUSEMOTION:
            self._handle_mouse_motion(event)

    def _handle_mouse_down(self, event: pygame.event.Event) -> None:
        if event.button == 1:
            self._select_rack_tile(event)
        elif event.button == 3:
            self._take_back_board_tile(event.pos)

    def _select_rack_tile(self, event: pygame.event.Event) -> None:
        """Left click on the rack: toggle for exchange, or start dragging."""
        rack_idx = self.rack.get_tile_index(event.pos, len(self.game.current_player.rack))
        if rack_idx is None:
            return
        if self.exchange_mode:
            if rack_idx in self.exchange_selected:
                self.exchange_selected.discard(rack_idx)
            else:
                self.exchange_selected.add(rack_idx)
        else:
            self.selected_tile = rack_idx
            self.dragging = True
            self.drag_pos = event.pos

    def _take_back_board_tile(self, pos) -> None:
        """Right click on a tile placed this turn: return it to the rack."""
        board_pos = self.board.get_board_position(pos)
        if board_pos is None:
            return
        row, col = board_pos
        if self.game.remove_tile(row, col):
            self.game.validate_current_placement()
            self._update_submit_button()
            self._update_exchange_button()

    def _handle_mouse_up(self, event: pygame.event.Event) -> None:
        """End of a drag: drop on the rack to reorder, or on the board to play."""
        if event.button != 1 or not self.dragging:
            return
        if self.selected_tile is not None and not self._try_reorder_rack(event.pos):
            self._try_place_on_board(event.pos)
        self.dragging = False
        self.selected_tile = None

    def _try_reorder_rack(self, pos) -> bool:
        """Move the dragged tile within the rack. True if it landed there."""
        rack = self.game.current_player.rack
        drop_idx = self.rack.get_tile_index(pos, len(rack))
        if drop_idx is None or drop_idx == self.selected_tile:
            return False
        rack.insert(drop_idx, rack.pop(self.selected_tile))
        return True

    def _try_place_on_board(self, pos) -> None:
        """Play the dragged tile onto a square, asking for a letter if blank."""
        board_pos = self.board.get_board_position(pos)
        if board_pos is None:
            return
        row, col = board_pos
        letter = self.game.current_player.rack[self.selected_tile]
        if letter == "_":
            if self.game.board[row][col] is None:
                self._pending_blank = (row, col, self.selected_tile)
        elif self.game.place_tile(row, col, self.selected_tile):
            self.game.validate_current_placement()
            self._update_submit_button()
            self._update_exchange_button()

    def _handle_mouse_motion(self, event: pygame.event.Event) -> None:
        if self.dragging:
            self.drag_pos = event.pos
        for button in (
            self.submit_button,
            self.pass_button,
            self.exchange_button,
            self.lang_button,
        ):
            button.handle_event(event)

    def _draw_frame(self) -> None:
        """One frame, back to front."""
        self.draw_board()
        self.draw_rack()
        self.draw_ui()
        if self.dragging:
            self.draw_dragged_tile()
        if self._pending_blank is not None:
            self._draw_blank_dialog()
        if self.show_transition:
            self._draw_transition()
        if self.show_game_over:
            self._draw_game_over()
        pygame.display.flip()


if __name__ == "__main__":
    ScrabbleUI.from_setup_screens().run()
