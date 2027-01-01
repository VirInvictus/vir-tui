import base64
import builtins
import fcntl
import itertools
import os
import pty
import re
import select
import signal
import struct
import subprocess
import sys
import termios
import time

from vir_tui import core, menu, review, richtext

import pytest
import vir_tui


def test_formatters():
    # Since we can't easily mock sys.stdout.isatty without side effects,
    # we just test that they return strings without crashing
    assert isinstance(core.info("test"), str)
    assert isinstance(core.warn("test"), str)
    assert isinstance(core.error("test"), str)
    assert isinstance(core.success("test"), str)


def test_build_fallback():
    sections = [("Header", ["Item 1", "Item 2"]), ("Header 2", ["Item 3", "Quit"])]
    aliases = {"i1": (0, 0), "q": None}
    letter_keys = {"Quit": ("q", None), "Item 1": ("s", "self")}

    display, mapping, max_n = menu.build_fallback(sections, aliases, letter_keys)

    # max_n should count non-letter items. Item 1 is 's', Quit is 'q'.
    # Item 2 is 1, Item 3 is 2.
    assert max_n == 2
    assert "i1" in mapping
    assert mapping["s"] == (0, 0)
    assert mapping["q"] is None
    assert mapping["1"] == (0, 1)  # Item 2
    assert mapping["2"] == (1, 0)  # Item 3


def test_session_screen_reflects_state():
    # No interactive session in tests: accessor mirrors the module state.
    assert menu.session_screen() is menu._SCREEN
    sentinel = object()
    menu._SCREEN = sentinel
    try:
        assert menu.session_screen() is sentinel
    finally:
        menu._SCREEN = None


# --- Phase 3 primitives -----------------------------------------------------


def test_text_mode_reflects_fallback_flag(monkeypatch):
    monkeypatch.setattr(menu, "_USE_CURSES", False)
    assert menu.text_mode() is True
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    assert menu.text_mode() is False


def test_out_note_public_form(monkeypatch):
    monkeypatch.chdir("/tmp")
    assert menu.out_note("x.txt") == "Report written to /tmp/x.txt"
    assert menu.out_note(None) == ""
    assert menu.out_note("") == ""


def test_prompt_float_converts_and_bounds(monkeypatch):
    answers = iter(["3.5"])
    monkeypatch.setattr(menu, "ask", lambda label, default: next(answers))
    assert menu.prompt_float("Rating", 0.0, lo=0, hi=5) == 3.5

    # Non-number and out-of-range inputs re-ask with the reason appended.
    answers = iter(["abc", "7", "4.5"])
    seen = []
    monkeypatch.setattr(
        menu, "ask", lambda label, default: (seen.append(label), next(answers))[1]
    )
    assert menu.prompt_float("Rating", 0.0, lo=0, hi=5) == 4.5
    assert "not a number" in seen[1]
    assert "between 0 and 5" in seen[2]


def test_prompt_path_loops_until_exists(monkeypatch, tmp_path):
    target = tmp_path / "real.txt"
    target.write_text("x")
    answers = iter([str(tmp_path / "missing.txt"), str(target)])
    monkeypatch.setattr(menu, "ask", lambda label, default: next(answers))
    got = menu.prompt_path("Path")
    assert got == str(target)

    # must_exist=False returns the (absolute) path immediately.
    monkeypatch.setattr(menu, "ask", lambda label, default: str(tmp_path / "nope"))
    assert menu.prompt_path("Path", must_exist=False) == str(tmp_path / "nope")


def test_confirm_wording_and_default(monkeypatch):
    calls = []

    def fake_ask_yn(label, default):
        calls.append((label, default))
        return default.lower().startswith("y")

    def fake_ask(label, default):
        calls.append((label, default))
        return (default or "").lower()  # the danger path reads exact tokens

    monkeypatch.setattr(menu, "ask_yn", fake_ask_yn)
    monkeypatch.setattr(menu, "ask", fake_ask)
    assert menu.confirm("Permanently delete book 7", danger=True) is False
    assert calls[-1][0].startswith("DANGER: ")
    assert calls[-1][1] == "N"  # danger forces the safe default
    assert menu.confirm("Keep going", default=True) is True
    assert calls[-1][0] == "Keep going"
    assert calls[-1][1] == "y"  # ordinary keeps the caller's default


def test_interactive_session_closes_and_degrades(monkeypatch):
    closed = []
    monkeypatch.setattr(menu, "open_screen", lambda: None)
    monkeypatch.setattr(menu, "close_screen", lambda: closed.append(True))
    with menu.interactive_session() as scr:
        assert scr is None  # degrade path: no curses screen
    assert closed == [True]

    # A real screen is yielded and closed afterwards.
    sentinel = object()
    monkeypatch.setattr(menu, "open_screen", lambda: sentinel)
    with menu.interactive_session() as scr:
        assert scr is sentinel
    assert len(closed) == 2


def test_interactive_session_reraises_keyboardinterrupt(monkeypatch):
    monkeypatch.setattr(menu, "open_screen", lambda: None)
    monkeypatch.setattr(menu, "close_screen", lambda: None)
    try:
        with menu.interactive_session():
            raise KeyboardInterrupt
    except KeyboardInterrupt:
        pass  # hosts translate this into exit code 130 themselves
    else:
        raise AssertionError("KeyboardInterrupt must propagate")


def test_match_lines_forward_backward_wrap():
    lines = ["alpha", "beta gamma", "Gamma two", "delta"]
    assert menu._match_lines(lines, "gamma") == 1  # first hit from the top
    assert menu._match_lines(lines, "gamma", start=2) == 2
    assert menu._match_lines(lines, "gamma", start=3) == 1  # wraps once
    assert menu._match_lines(lines, "gamma", start=1, reverse=True) == 1
    # Reverse search includes the start line itself: "Gamma two" matches at 2.
    assert menu._match_lines(lines, "gamma", start=2, reverse=True) == 2
    assert menu._match_lines(lines, "gamma", start=0, reverse=True) == 2  # wraps back
    assert menu._match_lines(lines, "zebra") is None
    assert menu._match_lines(lines, "") is None
    # Case-insensitive in both directions.
    assert menu._match_lines(lines, "BETA") == 1


def test_progressbox_text_fallback_is_safe(monkeypatch, capsys):
    # No session screen and a non-tty stdout (pytest capture): drawing must
    # be a no-op that never raises, and close() stays idempotent.
    monkeypatch.setattr(menu, "_SCREEN", None)
    bar = menu.ProgressBox(10, "Scanning")
    bar.update(4)
    bar.update()  # throttled updates must not blow up either
    bar.close()
    bar.close()  # idempotent
    bar.update()  # after close: ignored
    assert bar.current == 5
    captured = capsys.readouterr()
    # Non-tty stdout: nothing written (writes would corrupt pipes/redirects).
    assert captured.out == ""


def test_progressbox_counts_and_context_manager(monkeypatch):
    monkeypatch.setattr(menu, "_SCREEN", None)
    with menu.progress_box(3, "Work") as bar:
        bar.update()
        bar.update()
        bar.update()
    assert bar.current == 3
    assert bar._closed


# --- Theme overrides + type-to-filter (2.3.0) --------------------------------


@pytest.fixture(autouse=True)
def _clean_overrides():
    """Every test sees default theming; overrides never leak between tests."""
    menu._GLYPHS.clear()
    menu._PAIR_OVERRIDES.clear()
    menu._EXPLICIT_PRESET = None
    core._set_cli_theme(None)
    yield
    menu._GLYPHS.clear()
    menu._PAIR_OVERRIDES.clear()
    menu._EXPLICIT_PRESET = None
    core._set_cli_theme(None)


def test_configure_theme_glyph_override_applies_and_validates():
    menu.configure_theme(glyphs={"pointer": "→"})
    assert menu._glyph("pointer") == "→"
    assert menu._glyph("tl") == "╔"  # untouched default

    with pytest.raises(ValueError):
        menu.configure_theme(glyphs={"nope": "x"})


def test_configure_theme_color_pair_names_validate():
    menu.configure_theme(color_pairs={"selected": (1, 0)})
    assert menu._PAIR_OVERRIDES["selected"] == (1, 0)

    with pytest.raises(ValueError):
        menu.configure_theme(color_pairs={"frames": (1, 0)})


def test_configure_theme_value_validation_is_atomic():
    # A wrong-shaped value raises and applies nothing (the old code stored
    # the good entries before dying on the bad one, and a wrong-shaped pair
    # could escape mid-initscr with the terminal left broken).
    with pytest.raises(ValueError):
        menu.configure_theme(color_pairs={"selected": ("cyan", "nope")})
    assert menu._PAIR_OVERRIDES == {}

    with pytest.raises(ValueError):
        menu.configure_theme(color_pairs={"frame": (1, 0)}, glyphs={"pointer": 7})
    assert menu._PAIR_OVERRIDES == {}
    assert menu._GLYPHS == {}

    with pytest.raises(ValueError):
        menu.configure_theme(glyphs={"tl": "<<"})  # not a single character
    assert menu._GLYPHS == {}


def test_init_tui_colors_survives_one_bad_pair(monkeypatch):
    # Per-pair try: a pair the terminal rejects must not abort the loop and
    # leave every later pair uninitialized.
    attempted = []

    def fake_init_pair(cp, fg, bg):
        attempted.append(cp)
        if cp == menu._CP_HEADER:
            raise menu.curses.error

    monkeypatch.setattr(menu.curses, "start_color", lambda: None)
    monkeypatch.setattr(menu.curses, "use_default_colors", lambda: None)
    monkeypatch.setattr(menu.curses, "init_pair", fake_init_pair)
    menu._init_tui_colors()
    assert attempted == [
        menu._CP_FRAME,
        menu._CP_TITLE,
        menu._CP_HEADER,
        menu._CP_ITEM,
        menu._CP_SELECTED,
        menu._CP_HINT,
    ]


def test_glyph_defaults_cover_every_name_the_widgets_use():
    for name in [
        "tl",
        "tr",
        "bl",
        "br",
        "join_l",
        "join_r",
        "soft_l",
        "soft_r",
        "hline",
        "hline_light",
        "vline",
        "pointer",
        "block",
        "block_light",
    ]:
        assert menu._glyph(name), f"{name} must resolve"


def test_filter_visible_narrows_casefold():
    flat = [(0, 0, "Ambient"), (0, 1, "Jazz"), (1, 0, "ambient works")]
    assert menu._filter_visible(flat, "") == flat
    assert menu._filter_visible(flat, "AMB") == [
        (0, 0, "Ambient"),
        (1, 0, "ambient works"),
    ]
    assert menu._filter_visible(flat, "zzz") == []


def test_filter_threshold_keeps_small_menus_unchanged():
    # Below the threshold every key keeps its simple meaning: q quits,
    # arrows and j/k navigate, other letters are inert. The constant is the
    # contract; the dispatch itself is exercised by the one-shot tests below.
    assert menu._FILTER_MIN_ITEMS >= 15


# --- Terminal safety: the one-shot screen lifecycle --------------------------------


class _FakeScr:
    """Minimal stdscr double: records addstr calls, feeds scripted keys."""

    def __init__(self, keys, h=24, w=80):
        self.keys = iter(keys)
        self.h, self.w = h, w
        self.drawn = []
        self.moves = []

    def getmaxyx(self):
        return (self.h, self.w)

    def erase(self):
        pass

    def refresh(self):
        pass

    def addstr(self, y, x, text, attr=0):
        self.drawn.append((y, x, text))

    def move(self, y, x):
        self.moves.append((y, x))

    def get_wch(self):
        return next(self.keys)


def test_one_shot_screen_published_and_restored(monkeypatch):
    # A one-shot widget boot publishes its screen for the wrapper's duration:
    # nested widgets, ProgressBox, and session_screen() must see it, and it
    # must be gone again once the wrapper returns.
    fake = _FakeScr(["q"])
    monkeypatch.setattr(menu.curses, "wrapper", lambda boot: boot(fake))

    seen = {}

    def body(scr):
        seen["scr"] = scr
        seen["session"] = menu.session_screen()
        return "ok"

    assert menu._with_screen(body) == "ok"
    assert seen["scr"] is fake
    assert seen["session"] is fake  # visible mid-one-shot
    assert menu._SCREEN is None  # restored after the wrapper returns


@pytest.fixture
def one_shot_screen(monkeypatch):
    """A one-shot curses.wrapper routed through a fake screen. color_pair is
    stubbed to its real (started-session) shape: without a terminal behind
    pytest it would raise curses.error and trip every degrade path."""
    scr = _FakeScr(())
    monkeypatch.setattr(menu.curses, "color_pair", lambda n: n << 8)
    monkeypatch.setattr(menu.curses, "wrapper", lambda boot: boot(scr))
    return scr


def test_pager_search_reuses_the_one_shot_screen(monkeypatch, one_shot_screen):
    # The concrete corruption path: "/" search inside a one-shot tui_page
    # (what run_with_capture produces with no session). The search prompt
    # must render into the pager's screen, not re-enter curses.wrapper.
    one_shot_screen.keys = iter(["/", "q"])
    monkeypatch.setattr(menu, "_USE_CURSES", True)

    seen = {}

    def fake_prompt(label, default):
        # Mid-one-shot the published screen must be the pager's, or the
        # prompt boots a second wrapper whose teardown kills the outer one.
        seen["screen"] = menu._SCREEN

    monkeypatch.setattr(menu, "_tui_prompt_str", fake_prompt)
    menu.tui_page("Report", "hello world")
    assert seen["screen"] is one_shot_screen


# --- Type-to-filter dispatch ---------------------------------------------------------


def test_filter_menu_dispatches_jk_to_the_filter(monkeypatch, one_shot_screen):
    # The 2026-09 audit's HIGH: on a 15+ menu, j/k are filter text (the
    # documented contract is "printable characters type a filter"), so
    # typing "jazz" must land whole in the query. "Razzberry" placed before
    # "Jazz standards" makes the old dispatch observable: the hijack moved
    # the cursor on "j" and narrowed to "azz", returning Razzberry.
    items = [f"Item {i:02d}" for i in range(14)] + ["Razzberry", "Jazz standards"]
    one_shot_screen.keys = iter(["j", "a", "z", "z", "\r"])
    got = menu._tui_select("Pick", [("Music", items)])
    assert got == (0, 15)


def test_small_menu_j_still_navigates(monkeypatch, one_shot_screen):
    # Below the filter threshold every key keeps its classic meaning.
    items = ["Alpha", "Beta", "Gamma", "Delta", "Epsilon"]
    one_shot_screen.keys = iter(["j", "\r"])
    assert menu._tui_select("Pick", [("Music", items)]) == (0, 1)


def test_open_screen_degrades_without_curses(monkeypatch):
    # The documented contract: no curses module means open_screen returns
    # None and interactive_session degrades to the text menu. The old code
    # crashed first: its except clause evaluated the unbound curses name.
    monkeypatch.setattr(menu, "HAVE_CURSES", False)
    assert menu.open_screen() is None
    assert menu._SCREEN is None

    closed = []
    monkeypatch.setattr(menu, "close_screen", lambda: closed.append(True))
    with menu.interactive_session() as scr:
        assert scr is None
    assert closed == [True]


def test_close_screen_restores_text_mode(monkeypatch):
    # After a real session closes, no TUI is active: text_mode() must be
    # True again (it used to stay False, steering prompts at a dead screen).
    monkeypatch.setattr(menu, "_SCREEN", object())
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    menu.close_screen()
    assert menu._SCREEN is None
    assert menu.text_mode() is True

    # A defensive close with no session owns nothing to reset: one-shot
    # routing stays as it was.
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    menu.close_screen()
    assert menu.text_mode() is False


def test_esc_clearing_the_filter_widens_the_menu(monkeypatch, one_shot_screen):
    # Esc used to reset the query string but leave the narrowed view on
    # screen, so the hints promised the full menu while Enter picked from
    # the filter's leftovers.
    items = [f"Item {i:02d}" for i in range(15)] + ["Zebra finale"]
    one_shot_screen.keys = iter(["z", "e", "b", "\x1b", "\r"])
    got = menu._tui_select("Pick", [("Music", items)])
    assert got == (0, 0)


def test_short_terminal_keeps_the_menu_on_screen(monkeypatch, one_shot_screen):
    # A terminal shorter than the menu: the shift up must clamp at the top
    # edge. It used to go negative, where every draw failed silently and
    # left a blank screen with keys working blind.
    items = [f"Item {i:02d}" for i in range(16)]
    one_shot_screen.h = 4
    one_shot_screen.keys = iter(["\r"])
    got = menu._tui_select("Pick", [("Music", items)])
    assert got == (0, 0)
    assert one_shot_screen.drawn  # rows did draw
    assert min(y for y, _x, _t in one_shot_screen.drawn) >= 0


def test_pager_strips_carriage_returns(monkeypatch, one_shot_screen):
    # Captured stderr carries tqdm's \r progress frames; they used to
    # scramble the pager's addstr rendering.
    one_shot_screen.keys = iter(["q"])
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    menu.tui_page("Report", "Scan\rScan: 1\rScan: 2\nplain\r")
    drawn_text = "".join(t for _y, _x, t in one_shot_screen.drawn)
    assert "\r" not in drawn_text
    assert "Scan: 2" in drawn_text  # the last frame survived, as text


def test_progressbox_close_forces_the_final_state(monkeypatch):
    # A run ending short of total: the throttled update left the new count
    # undrawn, and close() must land it anyway ("final update always
    # draws" was false on exactly this path).
    monkeypatch.setattr(menu, "_SCREEN", None)
    bar = menu.ProgressBox(10, "Scanning")
    bar.update(4)  # inside the redraw window: throttled
    assert bar._dirty
    bar.close()
    assert bar._dirty is False  # the final state was forced out


# --- Cell-based widths (CJK) ------------------------------------------------------------


def test_cell_width_helpers():
    assert menu._cell_width("abc") == 3
    assert menu._cell_width("日本語") == 6  # wide: 2 cells each
    assert menu._cell_width("ｆｕｌｌ") == 8  # fullwidth forms: 2 cells each
    assert menu._cell_width("e\u0301") == 1  # combining mark adds nothing
    assert menu._cell_width("") == 0

    # Truncation never splits a wide character.
    assert menu._fit_cells("日本語", 5) == "日本"
    assert menu._fit_cells("abc", 10) == "abc"

    # Slicing by cells keeps pan positions aligned with what renders.
    assert menu._slice_cells("日本語", 0, 4) == "日本"
    assert menu._slice_cells("日本語", 2, 4) == "本語"
    assert menu._slice_cells("日本語", 1, 2) == ""  # a wide char straddles the edge
    assert menu._slice_cells("abcdef", 2, 3) == "cde"

    # The tail keeps the rightmost cells (the input field shows the tail).
    assert menu._tail_cells("日本語", 4) == "本語"
    assert menu._tail_cells("abcdef", 2) == "ef"

    # Padding and centering land on exact cell widths.
    assert menu._cell_width(menu._pad_cells("日", 5)) == 5
    assert menu._cell_width(menu._center_cells("日", 7)) == 7
    assert menu._center_cells("toolongtitle", 5) == "toolo"


def test_cjk_items_render_within_the_box(monkeypatch, one_shot_screen):
    # Wide labels used to overflow the 46-column box: padding and
    # truncation went by code points, not display cells.
    items = ["Ｗｉｄｅラベルその１ " * 3 for _ in range(16)]
    one_shot_screen.keys = iter(["\r"])
    menu._tui_select("日本語タイトル", [("ライブラリ", items)])
    inner_rows = [t for _y, x, t in one_shot_screen.drawn if x == 18]  # bx + 1
    assert inner_rows
    for t in inner_rows:
        assert menu._cell_width(t) <= menu._TUI_INNER


def test_pager_pans_cjk_by_cells(monkeypatch, one_shot_screen):
    # Panning used to slice by code points, so wide characters rendered
    # past the right border and the pan range under-measured.
    line = "日本語のテキスト " * 8
    one_shot_screen.keys = iter(["l", "q"])
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    menu.tui_page("レポート", f"{line}\nplain\n")
    assert one_shot_screen.drawn
    for _y, _x, t in one_shot_screen.drawn:
        assert menu._cell_width(t) <= 80  # nothing renders past the screen


# --- Honesty fixes (final audit) ---------------------------------------------------


def test_cancelled_alias_deprecated():
    # vir_tui._Cancelled still resolves (backwards compatibility) but warns;
    # the public CancelledError is the documented name.
    with pytest.warns(DeprecationWarning):
        alias = vir_tui._Cancelled
    assert alias is vir_tui.CancelledError


def test_build_fallback_rejects_digit_letter_keys():
    # A digit letter key used to collide silently with the auto numbers:
    # whichever mapping entry came last won.
    sections = [("Header", ["One", "Two", "Three"])]
    with pytest.raises(ValueError):
        menu.build_fallback(sections, letter_keys={"One": ("1", None)})
    # Non-digit letter keys keep working; a None target stays the
    # quit-style mapping, and auto-numbering skips the lettered item.
    display, mapping, max_n = menu.build_fallback(
        sections, letter_keys={"One": ("a", None)}
    )
    assert mapping["a"] is None
    assert mapping["1"] == (0, 1)


def test_progress_bar_draws_through_block_glyphs(monkeypatch):
    # The bars used to hardcode their fill characters, so the documented
    # block/block_light glyph overrides silently did nothing.
    monkeypatch.setattr(menu, "_SCREEN", None)
    menu.configure_theme(glyphs={"block": "=", "block_light": "-"})
    bar = menu.ProgressBox(4, "Work")
    bar.update(2)
    line = bar._text_line()
    assert "=" in line and "-" in line
    assert "█" not in line and "░" not in line


def test_reset_terminal_gates_on_curses_engagement(monkeypatch):
    # A terminal curses never touched gets no `stty sane`: it used to run
    # unconditionally, even in pure-text sessions.

    class _TtyStdin:
        def isatty(self):
            return True

    calls = []
    monkeypatch.setattr(menu.sys, "stdin", _TtyStdin())
    monkeypatch.setattr(menu, "_SCREEN", None)
    monkeypatch.setattr(menu.subprocess, "run", lambda cmd, **k: calls.append(cmd))

    monkeypatch.setattr(menu, "_CURSES_TOUCHED", False)
    menu.reset_terminal()
    assert calls == []

    monkeypatch.setattr(menu, "_CURSES_TOUCHED", True)
    menu.reset_terminal()
    assert calls == [["stty", "sane"]]


# --- Session awareness, viewport, flash (2.5.0) ------------------------------------


def test_tui_active_requires_a_published_screen(monkeypatch):
    # tui_active() means "a curses surface owns the terminal right now",
    # not "curses could boot here": a plain interactive CLI (capability
    # present, no screen open) used to read as active and strip its own
    # ANSI color (#3).
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    monkeypatch.setattr(menu, "_SCREEN", None)
    assert menu.tui_active() is False

    # Mid-one-shot: no session flag, but a screen is published.
    monkeypatch.setattr(menu, "_SCREEN", object())
    assert menu.tui_active() is True


def test_progress_factory_is_session_aware(monkeypatch):
    # Only a live session screen earns a ProgressBox; a plain CLI keeps
    # the tqdm re-export even when curses could boot a one-shot (#3).
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    monkeypatch.setattr(menu, "_SCREEN", None)
    assert isinstance(menu.progress(5, "Work"), core.tqdm)

    monkeypatch.setattr(menu, "_SCREEN", object())
    assert isinstance(menu.progress(5, "Work"), menu.ProgressBox)


def test_color_gates_on_an_active_tui(monkeypatch):
    # Hosts printing through color()/info() during a curses session used to
    # inject raw ANSI under the screen; the gate drops styling instead.

    class _TtyOut:
        def isatty(self):
            return True

    monkeypatch.setattr(core.sys, "stdout", _TtyOut())
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setattr(menu, "_USE_CURSES", False)
    monkeypatch.setattr(menu, "_SCREEN", None)
    assert core.color("x", core.RED).startswith("\033[")

    monkeypatch.setattr(menu, "_SCREEN", object())  # a one-shot is live
    assert core.color("x", core.RED) == "x"


def test_no_color_empty_string_keeps_color(monkeypatch):
    # The no-color.org spec: an empty NO_COLOR="" must not disable color;
    # any non-empty value does. Presence alone used to strip it (#3).
    class _TtyOut:
        def isatty(self):
            return True

    monkeypatch.setattr(core.sys, "stdout", _TtyOut())
    monkeypatch.setattr(menu, "_SCREEN", None)
    monkeypatch.setenv("NO_COLOR", "")
    assert core.color("x", core.RED).startswith("\033[")
    monkeypatch.setenv("NO_COLOR", "1")
    assert core.color("x", core.RED) == "x"


def test_sentinel_constants_keep_their_contract_values():
    assert menu.INVALID == "invalid"
    with pytest.warns(DeprecationWarning):
        assert vir_tui.FALLBACK == "fallback"
    with pytest.warns(DeprecationWarning):
        assert menu.FALLBACK == "fallback"


def test_fallback_input_returns_the_invalid_sentinel(monkeypatch):
    monkeypatch.setattr("builtins.input", lambda prompt: "zzz")
    assert menu.fallback_input("Sel: ", {"1": (0, 0)}) == menu.INVALID


def test_public_pause_routes_by_mode(monkeypatch):
    hit = []
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    monkeypatch.setattr(menu, "_tui_pause", lambda: hit.append("tui"))
    menu.pause()
    assert hit == ["tui"]

    monkeypatch.setattr(menu, "_USE_CURSES", False)
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    menu.pause()  # text path: must not raise


def test_flash_draws_one_line_and_dismisses(monkeypatch, one_shot_screen):
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    one_shot_screen.keys = iter([" "])
    menu.flash("Not found: /x")
    drawn = "".join(t for _y, _x, t in one_shot_screen.drawn)
    assert "Not found: /x" in drawn


def test_prompt_path_flashes_misses(monkeypatch, tmp_path):
    target = tmp_path / "real.txt"
    target.write_text("x")
    answers = iter([str(tmp_path / "nope"), str(target)])
    monkeypatch.setattr(menu, "ask", lambda label, default: next(answers))
    flashed = []
    monkeypatch.setattr(menu, "flash", lambda msg: flashed.append(msg))
    got = menu.prompt_path("Path")
    assert got == str(target)
    assert flashed and "nope" in flashed[0]


def test_match_span_finds_the_highlight_range():
    assert menu._match_span("the beta release", "beta") == (4, 8)
    assert menu._match_span("any", "") is None
    assert menu._match_span("nope", "beta") is None
    # Casefolded matching, like the search itself.
    assert menu._match_span("The BETA", "beta") == (4, 8)


def test_pager_highlights_matches_and_shows_the_indicator(monkeypatch, one_shot_screen):
    one_shot_screen.keys = iter(["/", "q"])
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    monkeypatch.setattr(menu, "_tui_prompt_str", lambda label, default: "beta")
    menu.tui_page("Report", "the beta release\nnothing here\nbeta two")
    texts = [t for _y, _x, t in one_shot_screen.drawn]
    # The matched span is drawn as its own run between the plain runs.
    assert "the " in texts and "beta" in texts and " release" in texts
    # The hints line carries the position and the match count.
    hints = [t for t in texts if "match" in t]
    assert hints and "3" in hints[0] and "2 matches" in hints[0]


def test_tall_menu_scrolls_and_counts(monkeypatch, one_shot_screen):
    # 30 items on a 24-row screen: the box is a window that follows the
    # selection, with an i/N counter in the hints.
    items = [f"Item {i:02d}" for i in range(30)]
    keys = [menu.curses.KEY_DOWN] * 20 + ["\r"]
    one_shot_screen.keys = iter(keys)
    got = menu._tui_select("Pick", [("Music", items)])
    assert got == (0, 20)
    texts = [t for _y, _x, t in one_shot_screen.drawn]
    assert any("item 21/30" in t for t in texts)


def test_small_menu_does_not_scroll_or_count(monkeypatch, one_shot_screen):
    items = ["Alpha", "Beta", "Gamma", "Delta", "Epsilon"]
    one_shot_screen.keys = iter(["\r"])
    got = menu._tui_select("Pick", [("Music", items)])
    assert got == (0, 0)
    texts = [t for _y, _x, t in one_shot_screen.drawn]
    assert not any("item 1/5" in t for t in texts)


def test_filter_menu_arrows_navigate_and_q_still_quits(monkeypatch, one_shot_screen):
    # The arrows carry navigation on every menu, and q/Q stay reserved for
    # quit while no query is armed (their own guard predates the j/k fix).
    items = [f"Item {i:02d}" for i in range(16)]
    one_shot_screen.keys = iter([menu.curses.KEY_DOWN, "\r"])
    assert menu._tui_select("Pick", [("Music", items)]) == (0, 1)

    one_shot_screen.keys = iter(["q"])
    assert menu._tui_select("Pick", [("Music", items)]) is None


# --- Terminal safety: real descriptor combinations (2.5.1, #2/#3) ------------
# The gating contract is about descriptors, so these tests drive real ones:
# a child process with a genuine pty, wired per test. Mocks cannot see the
# difference between "stdin is a TTY" and "stdout is a TTY".


_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _child_env():
    # NO_COLOR is stripped so the color tests observe the default gate; TERM
    # gives a real curses database to boot into.
    env = {k: v for k, v in os.environ.items() if k != "NO_COLOR"}
    env["PYTHONPATH"] = os.path.join(_REPO_ROOT, "src")
    env["TERM"] = "xterm-256color"
    return env


def test_pty_plain_cli_keeps_color_and_tqdm(tmp_path):
    # A real both-TTY process with no session: tui_active() is False, the
    # formatters keep their ANSI, and progress() hands out the tqdm
    # re-export. Import-time capability used to read as "active" (#3). The
    # child reports through a file: tqdm's construction bar owns stderr and
    # would interleave with the report.
    pytest.importorskip("pty")
    master, slave = pty.openpty()
    report = tmp_path / "report.txt"
    try:
        code = (
            "import sys, vir_tui\n"
            "ansi = chr(27) in vir_tui.info('hi')\n"
            "bar = vir_tui.progress(5, 'x')\n"
            "with open(sys.argv[1], 'w') as fh:\n"
            "    fh.write('%s|%s|%s|%s\\n' % (ansi, type(bar).__name__,"
            " vir_tui.tui_active(), vir_tui.text_mode()))\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code, str(report)],
            stdin=slave,
            stdout=slave,
            stderr=subprocess.DEVNULL,
            env=_child_env(),
            timeout=20,
            check=False,
        )
        assert proc.returncode == 0
        ansi, bar, active, text = report.read_text().strip().split("|")
        assert (ansi, active, text) == ("True", "False", "False")
        assert bar != "ProgressBox"
    finally:
        os.close(master)
        os.close(slave)


def test_pty_open_screen_refuses_piped_stdout():
    # stdin TTY + stdout pipe: initscr must never run, so the redirect stays
    # clean (0 bytes), open_screen() returns None, and text_mode() agrees
    # with what actually happened (#2/#3).
    pytest.importorskip("pty")
    master, slave = pty.openpty()
    try:
        code = (
            "import sys, vir_tui\n"
            "screen = vir_tui.open_screen()\n"
            "sys.stderr.write('%s|%s|%s\\n' % (screen is None,"
            " vir_tui.text_mode(), vir_tui.menu._USE_CURSES))\n"
            "vir_tui.close_screen()\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            stdin=slave,
            capture_output=True,
            env=_child_env(),
            timeout=20,
            check=False,
        )
        assert proc.stdout == b""
        none_flag, text, use = proc.stderr.decode().strip().split("|")
        assert (none_flag, text, use) == ("True", "True", "False")
    finally:
        os.close(master)
        os.close(slave)


def test_pty_pager_into_piped_stdout_is_plain_text():
    # stdin TTY + stdout pipe: the pager takes the text path, so the pipe
    # sees the report and zero escape bytes (#2).
    pytest.importorskip("pty")
    master, slave = pty.openpty()
    try:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-c",
                "import vir_tui; vir_tui.tui_page('Audit', 'Plain report')",
            ],
            stdin=slave,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=_child_env(),
        )
        os.close(slave)
        os.write(master, b"\n")  # the text path's acknowledgement pause
        out, _ = proc.communicate(timeout=20)
        assert proc.returncode == 0
        assert b"Plain report" in out
        assert b"\x1b" not in out
    finally:
        os.close(master)


def test_pty_pager_still_renders_curses_on_a_real_terminal():
    # Both descriptors TTY: the one-shot curses path must keep working on a
    # genuine terminal (escape bytes reach the terminal) and exit clean on
    # `q`. Guards the gating fix against killing the healthy path.
    pytest.importorskip("pty")
    if not menu.HAVE_CURSES:
        pytest.skip("curses unavailable")
    master, slave = pty.openpty()
    try:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-c",
                "import vir_tui; vir_tui.tui_page('T', 'line one\\nline two')",
            ],
            stdin=slave,
            stdout=slave,
            stderr=subprocess.DEVNULL,
            env=_child_env(),
        )
        os.close(slave)
        os.set_blocking(master, False)
        chunks = []
        sent = False
        deadline = time.time() + 30
        while time.time() < deadline and proc.poll() is None:
            ready, _, _ = select.select([master], [], [], 0.2)
            if ready:
                try:
                    data = os.read(master, 65536)
                except OSError:
                    break
                if not data:
                    break
                chunks.append(data)
                if not sent:
                    # 'q' only after the pager has produced output: writing
                    # against an un-booted curses once stranded the run on a
                    # cold CI runner (the newline also frees a degrade path).
                    os.write(master, b"q\n")
                    sent = True
        # The child closes its end of the PTY just before the kernel reports
        # its exit, so EIO is not yet proof of a hang: wait it out (#84).
        try:
            rc = proc.wait(timeout=max(1.0, deadline - time.time()))
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)
            pytest.fail(
                "pager did not exit on q; tail: {!r}".format(b"".join(chunks)[-400:])
            )
        # Drain anything still buffered after exit.
        while True:
            ready, _, _ = select.select([master], [], [], 0.1)
            if not ready:
                break
            try:
                data = os.read(master, 65536)
            except OSError:
                break
            if not data:
                break
            chunks.append(data)
        assert rc == 0
        assert b"\x1b" in b"".join(chunks)
    finally:
        os.close(master)


def test_pty_import_survives_closed_stdout_fd():
    # `app 1>&-`: a closed stdout descriptor makes CPython set sys.stdout to
    # None. The TTY gate reads the raw fd, so the import must degrade to
    # text mode, not crash with an AttributeError (#2/#3, review finding).
    pytest.importorskip("pty")
    master, slave = pty.openpty()
    try:
        proc = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys, vir_tui; sys.stderr.write('ok %d\\n' % vir_tui.text_mode())",
            ],
            stdin=slave,
            stderr=subprocess.PIPE,
            env=_child_env(),
            timeout=20,
            check=False,
            preexec_fn=lambda: os.close(1),  # child-only: close stdout fd
        )
        assert proc.returncode == 0
        assert proc.stderr.decode().strip() == "ok 1"  # text_mode() is True
    finally:
        os.close(master)
        os.close(slave)


def test_pty_open_screen_refuses_piped_stdin():
    # stdin pipe + stdout TTY: the same refusal rule from the other side
    # (#2 acceptance: curses never initializes with a piped stdin either).
    pytest.importorskip("pty")
    master, slave = pty.openpty()
    try:
        code = (
            "import sys, vir_tui\n"
            "screen = vir_tui.open_screen()\n"
            "sys.stderr.write('%s|%s|%s\\n' % (screen is None,"
            " vir_tui.text_mode(), vir_tui.menu._USE_CURSES))\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            stdin=subprocess.DEVNULL,
            stdout=slave,
            stderr=subprocess.PIPE,
            env=_child_env(),
            timeout=20,
            check=False,
        )
        none_flag, text, use = proc.stderr.decode().strip().split("|")
        assert (none_flag, text, use) == ("True", "True", "False")
    finally:
        os.close(master)
        os.close(slave)


def test_pty_open_screen_ignores_python_level_stdout_swap():
    # A Python-level stdout swap (capture_output, redirect_stdout) leaves fd
    # 1 a healthy terminal: the gate checks the descriptor, so a session
    # still opens and nothing latches text mode for the rest of the process
    # (review risk finding on the object-based isatty sketch).
    pytest.importorskip("pty")
    if not menu.HAVE_CURSES:
        pytest.skip("curses unavailable")
    master, slave = pty.openpty()
    try:
        code = (
            "import io, sys, vir_tui\n"
            "real = sys.stdout\n"
            "sys.stdout = io.StringIO()\n"
            "screen = vir_tui.open_screen()\n"
            "use = vir_tui.menu._USE_CURSES\n"
            "vir_tui.close_screen()\n"
            "sys.stdout = real\n"
            "sys.stderr.write('%s|%s\\n' % (screen is not None, use))\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            stdin=slave,
            stdout=slave,
            stderr=subprocess.PIPE,
            env=_child_env(),
            timeout=20,
            check=False,
        )
        opened, use = proc.stderr.decode().strip().split("|")
        assert (opened, use) == ("True", "True")
    finally:
        os.close(master)
        os.close(slave)


# --- Rendering geometry and pager search (2.5.2, #4/#8/#1/#5) ----------------


def test_hborder_spans_the_full_inner_width():
    # _hborder subtracted the corner widths from a parameter every caller
    # already excludes them from, so every curses box drew 2 columns short
    # and the right corners floated inside the side walls (#4).
    class _Scr:
        def __init__(self):
            self.drawn = []

        def addstr(self, y, x, t, a=0):
            self.drawn.append((y, x, t))

    scr = _Scr()
    menu._hborder(scr, 0, 10, menu._TUI_INNER, "╔", "═", "╗", 0)
    drawn = scr.drawn[0][2]
    assert menu._cell_width(drawn) == menu._TUI_INNER + 2
    assert drawn.startswith("╔") and drawn.endswith("╗")


def test_pad_and_center_cells_fill_the_truncated_width():
    # Padding was computed from the pre-truncation width, so a wide
    # character dropped at an odd boundary left the row a cell short of
    # the box (#4).
    assert menu._cell_width(menu._pad_cells("日本語", 5)) == 5
    assert menu._cell_width(menu._center_cells("日本語", 5)) == 5
    assert menu._pad_cells("日本語", 5) == "日本 "


def test_char_cells_measures_zero_width_formats_as_zero():
    # ZWSP/ZWNJ/ZWJ and variation selectors have combining class 0 but
    # occupy no cell; counting them as 1 drifted every width (#4).
    assert menu._char_cells("\u200b") == 0
    assert menu._char_cells("\u200d") == 0
    assert menu._char_cells("\ufe0f") == 0


def test_box_menu_respects_theme_glyphs_and_cell_widths(capsys):
    # The text fallback hardcoded double-line glyphs and formatted by code
    # points, so configure_theme glyphs were ignored and CJK or long labels
    # broke the right border (#8).
    menu.configure_theme(
        glyphs={
            "tl": "+",
            "tr": "+",
            "bl": "+",
            "br": "+",
            "join_l": "+",
            "join_r": "+",
            "soft_l": "+",
            "soft_r": "+",
            "hline": "-",
            "hline_light": ".",
            "vline": "|",
        }
    )
    try:
        menu.box_menu("日本語タイトル", [("Section", ["日本語アイテム", "A" * 55])])
    finally:
        menu._GLYPHS.clear()
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.strip()]
    widths = {menu._cell_width(ln) for ln in lines}
    assert len(widths) == 1  # every row exactly as wide as the frame
    assert "+" in lines[0] and "|" in lines[1]  # themed glyphs, not ╔ ═ ║


def test_menu_wheel_scrolls_outside_item_rows(monkeypatch, one_shot_screen):
    # The wheel branches ran after the hit check, so scrolling with the
    # pointer over the title, a header, or a margin did nothing (#8).
    one_shot_screen.keys = iter([menu.curses.KEY_MOUSE, "\r"])
    monkeypatch.setattr(
        menu.curses,
        "getmouse",
        lambda: (0, 10, 0, 0, menu.curses.BUTTON5_PRESSED),
    )
    assert menu._tui_select("Menu", [("Sec", ["A", "B", "C"])]) == (0, 1)


def test_pager_search_wraps_across_the_last_viewport(monkeypatch, one_shot_screen):
    # The viewport offset doubled as the search origin, and the paint clamp
    # rewrote it: once the view sat on the last viewport, n kept re-finding
    # the same hit instead of wrapping (#1, #5's boundary half).
    lines = [f"filler {i}" for i in range(30)]
    lines[0] = "X top"
    lines[10] = "X middle"
    lines[25] = "X deep"
    one_shot_screen.keys = iter(["/", "n", "n", "n", "q"])
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    monkeypatch.setattr(menu, "_tui_prompt_str", lambda label, default: "X")
    menu.tui_page("T", "\n".join(lines))
    hints = [t for _y, _x, t in one_shot_screen.drawn if "matches" in t]
    assert hints and "line 1/30" in hints[-1]  # third n wrapped back to line 0


def test_pager_panned_highlight_stays_aligned(monkeypatch, one_shot_screen):
    # With the left ellipsis in play, the content shifted a cell right while
    # the highlight math assumed it had not, so the reversed run covered the
    # ellipsis and dropped the match's first cell (#5).
    one_shot_screen.keys = iter(["/", "l", "q"])
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    monkeypatch.setattr(menu, "_tui_prompt_str", lambda label, default: "ab")
    menu.tui_page("T", "x" * 100 + "\n01234567abZZ")
    texts = [t for _y, _x, t in one_shot_screen.drawn]
    assert "…a" not in texts  # the shift artifact: ellipsis inside the match
    assert "…" in texts  # the indicator drawn plain, outside the runs
    # The clipped first line's suffix lands after the content: prefix at 2,
    # 74 content cells at 3..76, right ellipsis at 77. The first 2.5.2 cut
    # drew it at the last run's start column, wiping a real character.
    row1 = [(x, t) for y, x, t in one_shot_screen.drawn if y == 1]
    assert (77, "…") in row1


def test_pager_clipped_line_draws_ellipsis_after_the_content(
    monkeypatch, one_shot_screen
):
    # No search armed, one over-long line: the pager's default state. The
    # right ellipsis must follow the visible text, never overwrite its
    # first cell (the fake screen records draws without modeling
    # overwrite, so the column positions are pinned explicitly).
    one_shot_screen.keys = iter(["q"])
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    menu.tui_page("T", "y" * 100)
    row1 = [(x, t) for y, x, t in one_shot_screen.drawn if y == 1]
    assert [(x, t) for x, t in row1 if t == "y" * 75] == [(2, "y" * 75)]
    assert [x for x, t in row1 if t == "…"] == [2 + 76 - 1]


def test_pager_title_truncates_inside_the_border(monkeypatch, one_shot_screen):
    # Long titles were drawn verbatim over the top border, overwriting the
    # right corner (#5).
    one_shot_screen.keys = iter(["q"])
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    menu.tui_page("A" * 60, "body")
    ends = [x + menu._cell_width(t) for y, x, t in one_shot_screen.drawn if y == 0]
    # 80 columns, 4-cell body: content_w = 46, bx = 17; nothing may pass
    # the right corner at bx + content_w.
    assert ends and max(ends) <= 17 + 46


# --- Input safety (2.5.3, #6/#7/#10/#11) -------------------------------------


def test_confirm_danger_needs_an_explicit_yes(monkeypatch):
    # danger only used to reword the label: default=True still approved a
    # bare Enter, and any input starting with y ("yesterday") approved with
    # the safe default (#11).
    seen_labels = []
    answers = iter([""])

    def fake_ask(label, default):
        seen_labels.append(label)
        return next(answers)

    monkeypatch.setattr(menu, "ask", fake_ask)
    assert menu.confirm("Apply?", default=True, danger=True) is False
    assert seen_labels == ["DANGER: Apply?"]  # the safe default, not "y"

    answers = iter(["yesterday"])
    monkeypatch.setattr(menu, "ask", lambda label, default: next(answers))
    assert menu.confirm("Apply?", danger=True) is False

    answers = iter(["y"])
    monkeypatch.setattr(menu, "ask", lambda label, default: next(answers))
    assert menu.confirm("Apply?", danger=True) is True

    answers = iter(["YES"])
    monkeypatch.setattr(menu, "ask", lambda label, default: next(answers))
    assert menu.confirm("Apply?", danger=True) is True


def test_confirm_ordinary_keeps_default_and_lenient_reading(monkeypatch):
    # Bare Enter through the real text prompt picks up the caller's
    # default; a word merely starting with y still reads as yes (lenient,
    # unlike danger mode).
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    assert menu.confirm("Continue?", default=True) is True

    monkeypatch.setattr("builtins.input", lambda prompt: "yesterday")
    assert menu.confirm("Continue?", default=False) is True


def test_prompt_float_rejects_non_finite(monkeypatch):
    # float("nan")/float("inf") parsed fine and slipped past one-sided
    # bounds, so prompt_float could hand back NaN/Inf (#6).
    seen = []
    answers = iter(["nan", "inf", "-inf", "3.5"])

    def fake_ask(label, default):
        seen.append(label)
        return next(answers)

    monkeypatch.setattr(menu, "ask", fake_ask)
    assert menu.prompt_float("Rating", 1.0, lo=0.0) == 3.5
    assert len(seen) == 4
    assert all("not a number" in s for s in seen[1:])


def test_prompt_path_reprompts_on_blank_enter(monkeypatch, tmp_path):
    # Bare Enter with no default used to resolve abspath("") == cwd, which
    # always exists, and silently return it (#6).
    target = tmp_path / "real.txt"
    target.write_text("x")
    answers = iter(["", str(target)])
    monkeypatch.setattr(menu, "ask", lambda label, default: next(answers))
    flashed = []
    monkeypatch.setattr(menu, "flash", lambda msg: flashed.append(msg))
    got = menu.prompt_path("Path", default="", must_exist=True)
    assert got == str(target)
    assert flashed and "empty" in flashed[0]


def test_tui_prompt_ctrl_u_clears_the_default(monkeypatch, one_shot_screen):
    # The field starts pre-filled with the default, so returning
    # `result or default` resurrected the default after an explicit clear;
    # Ctrl-U + Enter must really clear (#6).
    monkeypatch.setattr(menu, "_USE_CURSES", True)

    one_shot_screen.keys = iter(["\r"])
    assert menu._tui_prompt_str("Search", "old_query") == "old_query"

    one_shot_screen.keys = iter(["\x15", "\r"])
    assert menu._tui_prompt_str("Search", "old_query") == ""


def test_tui_prompt_inserts_before_the_cursor(monkeypatch, one_shot_screen):
    # #31's repro: Left then X used to append after the tail ("abcX");
    # with cursor editing the insertion point moves and X lands before c.
    import curses as _curses

    monkeypatch.setattr(menu, "_USE_CURSES", True)
    one_shot_screen.keys = iter([_curses.KEY_LEFT, "X", "\r"])
    assert menu._tui_prompt_str("T", "abc") == "abXc"


def test_tui_prompt_home_end_delete_and_insert(monkeypatch, one_shot_screen):
    import curses as _curses

    monkeypatch.setattr(menu, "_USE_CURSES", True)
    # Home parks at the head, Delete removes the first character, End
    # jumps to the tail, and a typed character appends there.
    keys = [
        _curses.KEY_HOME,
        _curses.KEY_DC,
        _curses.KEY_END,
        "z",
        "\r",
    ]
    one_shot_screen.keys = iter(keys)
    assert menu._tui_prompt_str("T", "abc") == "bcz"

    # Backspace at the cursor removes the character before it, not the
    # buffer's last (the cursor sits between "ab" and "c").
    keys = [_curses.KEY_LEFT, "\x7f", "\r"]
    one_shot_screen.keys = iter(keys)
    assert menu._tui_prompt_str("T", "abc") == "ac"


def test_tui_prompt_wide_value_keeps_the_cursor_visible(monkeypatch, one_shot_screen):
    # #31 + #26: a CJK value wider than the viewport must not split a
    # wide character, and editing deep inside it slides the window; the
    # recorded cursor move stays inside the box.
    import curses as _curses

    monkeypatch.setattr(menu, "_USE_CURSES", True)
    value = "\u65e5" * 30  # 30 wide characters = 60 cells > the 46-cell box
    keys = [_curses.KEY_HOME, "X", "\r"]
    one_shot_screen.keys = iter(keys)
    got = menu._tui_prompt_str("T", value)
    assert got == "X" + value
    moves = one_shot_screen.moves
    bx = (80 - menu._TUI_BOX_W) // 2
    last = bx + menu._TUI_BOX_W - 2
    assert moves and all(bx + 4 <= x <= last for _y, x in moves)


@pytest.mark.parametrize(
    "keys, expected",
    [
        ("\x01\x04\x06X\x05\x02Y\r", "bXcYd"),
        ("\x01X\r", "Xabcd"),
        ("\x02X\r", "abcXd"),
        ("\x01\x04\r", "bcd"),
        ("\x01\x05X\r", "abcdX"),
        ("\x01\x06X\r", "aXbcd"),
    ],
)
def test_tui_prompt_ctrl_keys_arrive_as_strings(
    monkeypatch, one_shot_screen, keys, expected
):
    # get_wch() returns control characters as str; the int-only checks
    # matched nothing a real terminal sends (#80).
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    one_shot_screen.keys = iter(keys)
    assert menu._tui_prompt_str("T", "abcd") == expected


def _prompt_field(scr):
    """(text inside the frame, cursor offset into it) of the last frame."""
    row, x = scr.moves[-1]
    fields = [(dx, t) for y, dx, t in scr.drawn if y == row and t.startswith(" > ")]
    dx, text = fields[-1]
    return text, x - dx


@pytest.mark.parametrize("width", [18, 80])
@pytest.mark.parametrize("value", ["0123456789" * 5, "\u65e5" * 30, "a\u65e5" * 20])
def test_tui_prompt_viewport_budgets_its_ellipses(
    monkeypatch, one_shot_screen, value, width
):
    # At every cursor position both ellipses fit in the frame and the cursor
    # sits on the character it would insert before (#80).
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    one_shot_screen.w = width
    inner = min(menu._TUI_BOX_W, width) - 2
    for pos in range(len(value) + 1):
        lefts = [menu.curses.KEY_LEFT] * (len(value) - pos)
        one_shot_screen.keys = iter([*lefts, "\r"])
        assert menu._tui_prompt_str("T", value) == value
        text, cursor = _prompt_field(one_shot_screen)
        assert menu._cell_width(text) == inner
        body = text[3:].rstrip()
        shown = body.strip("\u2026")
        assert body.startswith("\u2026") or value.startswith(shown)
        assert body.endswith("\u2026") or value.endswith(shown)
        assert cursor <= inner - 1
        before = menu._fit_cells(text, cursor)
        assert menu._cell_width(before) == cursor
        under = text[len(before) :][:1]
        assert under == (value[pos] if pos < len(value) else " ")


def test_tui_prompt_marks_both_truncated_sides(monkeypatch, one_shot_screen):
    # The issue's case: 50 characters, cursor at 45, 80 columns.
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    one_shot_screen.keys = iter([menu.curses.KEY_LEFT] * 5 + ["\r"])
    menu._tui_prompt_str("T", "0123456789" * 5)
    text, cursor = _prompt_field(one_shot_screen)
    assert text.startswith(" > \u2026") and text.rstrip().endswith("\u2026")
    assert text[cursor] == "5"


def test_pty_prompt_ctrl_keys_edit_the_field():
    # The same keys through real curses, where the bug lived (#80).
    if not menu.HAVE_CURSES:
        pytest.skip("curses unavailable")
    master, slave = pty.openpty()
    code = (
        "import sys, vir_tui.menu as m; "
        "sys.stderr.write(repr(m._tui_prompt_str('T', 'abcd')))"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", code],
        stdin=slave,
        stdout=slave,
        stderr=subprocess.PIPE,
        env=_child_env(),
    )
    os.close(slave)
    try:
        ready, _, _ = select.select([master], [], [], 20)
        assert ready, "the prompt never drew"
        os.read(master, 65536)
        os.write(master, b"\x01\x04\x06X\x05\x02Y\r")
        _out, err = proc.communicate(timeout=20)
        assert err.decode().strip() == "'bXcYd'"
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)
        os.close(master)


def test_pager_search_clears_on_an_emptied_prompt(monkeypatch, one_shot_screen):
    # Ctrl-U + Enter at the pager's "/" prompt used to silently keep the
    # old query (#6).
    one_shot_screen.keys = iter(["/", "/", "q"])
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    prompts = iter(["needle", ""])

    def fake_prompt(label, default):
        return next(prompts)

    monkeypatch.setattr(menu, "_tui_prompt_str", fake_prompt)
    menu.tui_page("T", "needle in line one\nnothing here")
    # The live search frames carry the "line i/N · M matches" indicator;
    # after the emptied prompt clears the query the hints drop back to the
    # base line, which has no "·" position marker.
    hints = [t for _y, _x, t in one_shot_screen.drawn if "n/N Match" in t]
    assert any("·" in t for t in hints)  # the search was live for a while
    assert "·" not in hints[-1]  # then the emptied prompt cleared it


def test_progress_bar_clamps_when_current_exceeds_total(monkeypatch):
    # percent was unclamped, so an over-budget total drew a bar wider than
    # bar_len (160%) and pushed the curses percent readout off the box (#7).
    monkeypatch.setattr(menu, "_SCREEN", None)
    bar = menu.ProgressBox(5, "Work")
    bar.current = 8
    line = bar._text_line()
    assert line.count(menu._glyph("block")) == 30  # bar_len, never more
    assert "(100%)" in line and "160%" not in line


def test_progress_emits_exactly_one_trailing_newline(monkeypatch):
    # draw() wrote a newline on completion AND close() wrote another, so
    # every finished bar left a blank line; total=0 even emitted one in
    # __init__ (#7). The single terminating newline belongs to close().
    writes = []

    class _TtyOut:
        def isatty(self):
            return True

        def write(self, s):
            writes.append(s)

        def flush(self):
            pass

    monkeypatch.setattr(menu, "_SCREEN", None)
    monkeypatch.setattr(menu.sys, "stdout", _TtyOut())

    with menu.progress_box(2, "Scan") as bar:
        bar.update(1)
        bar.update(1)
    assert "".join(writes).count("\n") == 1

    writes.clear()
    with menu.progress_box(5, "Slow") as bar:
        bar.update(1)  # ends short of total: close still terminates once
    assert "".join(writes).count("\n") == 1

    writes.clear()
    with menu.progress_box(0, "Nothing") as bar:
        pass  # total == 0: no newline before any work happens
    assert "".join(writes).count("\n") == 1


def test_fallback_tqdm_supports_with_when_tqdm_missing(tmp_path):
    # progress() hands back core.tqdm when tqdm is not installed, and the
    # stub was not a context manager, so the documented `with` shape
    # crashed with TypeError on stdlib-only installs (#7). This venv has
    # real tqdm, so the stub runs in a child with the import forced to
    # fail (a None sys.modules entry raises ImportError).
    report = tmp_path / "report.txt"
    code = (
        "import sys\n"
        "sys.modules['tqdm'] = None\n"
        "from vir_tui import core\n"
        "with core.tqdm(total=3, desc='W', disable=True) as bar:\n"
        "    bar.update()\n"
        "n_with = bar.n\n"
        "it = core.tqdm(total=None, iterable=[1, 2, 3], disable=True)\n"
        "listed = list(it)\n"
        "with open(sys.argv[1], 'w') as fh:\n"
        "    fh.write('%d|%s|%d\\n' % (n_with, listed, it.n))\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code, str(report)],
        capture_output=True,
        env=_child_env(),
        timeout=20,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    n_with, listed, n_iter = report.read_text().strip().split("|")
    assert (n_with, listed, n_iter) == ("1", "[1, 2, 3]", "3")


def test_fallback_normalizes_uppercase_letter_keys(monkeypatch):
    # Registration stored the literal key while input lowercases, so an
    # uppercase shortcut displayed but could never match (#10).
    display, mapping, max_n = menu.build_fallback(
        [("Actions", ["Inspect", "Quit"])],
        letter_keys={"Inspect": ("I", "self"), "Quit": ("q", None)},
    )
    assert mapping["i"] == (0, 0)
    assert mapping["q"] is None
    assert "I) Inspect" in display[0][1]  # the row keeps its display case

    monkeypatch.setattr(menu, "_USE_CURSES", False)
    monkeypatch.setattr("builtins.input", lambda prompt: "i")
    got = menu.tui_select(
        "Menu",
        [("Actions", ["Inspect", "Quit"])],
        letter_keys={"Inspect": ("I", "self"), "Quit": ("q", None)},
    )
    assert got == (0, 0)


def test_fallback_rejects_conflicting_shortcuts():
    # Two actions sharing a normalized key used to shadow the first
    # silently while both rows displayed it (#10).
    try:
        menu.build_fallback(
            [("Actions", ["Inspect", "Quit"])],
            letter_keys={"Inspect": ("x", "self"), "Quit": ("X", None)},
        )
    except ValueError as exc:
        assert "collide" in str(exc)
    else:
        raise AssertionError("conflicting shortcuts were accepted")


def test_fallback_allows_same_target_repeats():
    # An alias and a letter key agreeing on the same target are aliases,
    # not collisions.
    display, mapping, max_n = menu.build_fallback(
        [("Actions", ["Inspect"])],
        aliases={"i": (0, 0)},
        letter_keys={"Inspect": ("I", "self")},
    )
    assert mapping["i"] == (0, 0)


# --- Maintenance pass (2.5.4, #9) --------------------------------------------


def test_configure_theme_rejects_bool_color_ints():
    # isinstance(True, int) is True, so bools slipped through pair
    # validation and reached curses as color ids (#9).
    menu._PAIR_OVERRIDES.clear()
    menu._GLYPHS.clear()
    try:
        menu.configure_theme(color_pairs={"frame": (True, -1)})
    except ValueError:
        pass
    else:
        raise AssertionError("bool color ints accepted")
    assert menu._PAIR_OVERRIDES == {}  # nothing half-applied


def test_configure_theme_rejects_control_glyphs():
    # len(ch) == 1 accepted "\n" or "\x1b" as box glyphs, which corrupt
    # curses rendering (#9).
    for bad in ("\n", "\x1b", "\x00"):
        menu._PAIR_OVERRIDES.clear()
        menu._GLYPHS.clear()
        try:
            menu.configure_theme(glyphs={"hline": bad})
        except ValueError:
            pass
        else:
            raise AssertionError(f"control glyph {bad!r} accepted")
        assert menu._GLYPHS == {}


def test_configure_theme_rejects_wide_frame_glyphs():
    # A wide border glyph overshoots the frame (the fill helper spaces it,
    # corners have no such guard); frame-position glyphs must be one cell.
    # The pointer draws inside padded rows, so it stays free.
    menu._PAIR_OVERRIDES.clear()
    menu._GLYPHS.clear()
    try:
        menu.configure_theme(glyphs={"tl": "日"})
    except ValueError:
        pass
    else:
        raise AssertionError("wide frame glyph accepted")
    menu.configure_theme(glyphs={"pointer": "日"})  # allowed
    assert menu._GLYPHS.get("pointer") == "日"
    menu._GLYPHS.clear()


def test_tui_select_never_returns_fallback(monkeypatch):
    # Documented contract: tui_select() handles a mid-menu curses death
    # inline by running the text fallback, so hosts branching on FALLBACK
    # were writing dead code; pin that (#9, #55).
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    monkeypatch.setattr(menu, "_tui_select", lambda *a, **k: menu._FALLBACK)
    monkeypatch.setattr("builtins.input", lambda prompt: "1")
    got = menu.tui_select("T", [("S", ["Only"])])
    assert got == (0, 0)


def test_match_lines_folded_param_matches_the_plain_helper():
    # The pager passes pre-casefolded lines so a jump skips the per-line
    # casefold; results must be identical in both directions (#9).
    lines = ["Alpha", "beta", "GAMMA", "alpha two", "beta"]
    folded = [ln.casefold() for ln in lines]
    for start in range(len(lines)):
        for reverse in (False, True):
            plain = menu._match_lines(lines, "ALPHA", start, reverse)
            fast = menu._match_lines(lines, "ALPHA", start, reverse, folded=folded)
            assert plain == fast
    assert menu._match_lines(lines, "zz", 0, folded=folded) is None


# --- Theme presets (2.6.0, #12) ----------------------------------------------


def test_available_themes_lists_the_presets():
    assert menu.available_themes() == ("default", "hacker")
    assert vir_tui.available_themes() == ("default", "hacker")


def test_configure_theme_rejects_unknown_presets():
    try:
        menu.configure_theme(preset="nope")
    except ValueError as exc:
        assert "nope" in str(exc)
    else:
        raise AssertionError("unknown preset accepted")


def test_hacker_preset_applies_pairs_glyphs_and_cli_theme(monkeypatch):
    class _TtyOut:
        def isatty(self):
            return True

    monkeypatch.setattr(core.sys, "stdout", _TtyOut())
    monkeypatch.delenv("VIR_TUI_THEME", raising=False)
    menu._PAIR_OVERRIDES.clear()
    menu._GLYPHS.clear()
    try:
        menu.configure_theme(preset="hacker")
        assert menu._glyph("tl") == "┏"
        assert menu._PAIR_OVERRIDES["selected"] == (
            menu.curses.COLOR_BLACK,
            menu.curses.COLOR_GREEN,
        )
        assert core._active_theme() == "hacker"
        assert core.info("hi") == core.color("[>>] hi", core.GREEN_BRIGHT)

        menu.configure_theme(preset="default")
        assert menu._glyph("tl") == "╔"
        assert menu._PAIR_OVERRIDES == {}
        assert core._active_theme() == "default"
        assert core.info("hi") == core.color("ℹ hi", core.CYAN)
    finally:
        menu._PAIR_OVERRIDES.clear()
        menu._GLYPHS.clear()
        core._set_cli_theme(None)
        menu._EXPLICIT_PRESET = None


def test_preset_and_explicit_overrides_combine_atomically():
    menu._PAIR_OVERRIDES.clear()
    menu._GLYPHS.clear()
    try:
        menu.configure_theme(preset="hacker", glyphs={"pointer": ">"})
        assert menu._glyph("pointer") == ">"  # explicit override wins
        assert menu._glyph("tl") == "┏"  # preset fills the rest
        assert menu._PAIR_OVERRIDES["frame"] == (
            menu.curses.COLOR_GREEN,
            -1,
        )
    finally:
        menu._PAIR_OVERRIDES.clear()
        menu._GLYPHS.clear()
        core._set_cli_theme(None)
        menu._EXPLICIT_PRESET = None


def test_hacker_cli_styling_gates_like_the_default(monkeypatch):
    class _TtyOut:
        def isatty(self):
            return True

    class _PipeOut:
        def isatty(self):
            return False

    monkeypatch.setattr(menu, "_SCREEN", None)
    monkeypatch.delenv("VIR_TUI_THEME", raising=False)
    core._set_cli_theme("hacker")
    try:
        # A TTY: themed prefixes, colored.
        monkeypatch.setattr(core.sys, "stdout", _TtyOut())
        assert core.info("hi") == core.color("[>>] hi", core.GREEN_BRIGHT)
        assert core.success("ok") == core.color(
            "[OK] ok", core.BOLD + core.GREEN_BRIGHT
        )
        assert core.warn("w") == core.color("[!!] w", core.BOLD + core.YELLOW_BRIGHT)
        assert core.error("e") == core.color("[ERR] e", core.BOLD + core.RED_BRIGHT)
        assert core.dry_run("d") == f"{core.color('[SIM]', core.YELLOW_BRIGHT)} d"

        # Piped: plain, but the themed prefixes keep the machine-readable shape.
        monkeypatch.setattr(core.sys, "stdout", _PipeOut())
        assert core.info("hi") == "[>>] hi"
        assert core.success("ok") == "[OK] ok"

        # NO_COLOR=1: plain too.
        monkeypatch.setattr(core.sys, "stdout", _TtyOut())
        monkeypatch.setenv("NO_COLOR", "1")
        assert core.info("hi") == "[>>] hi"

        # A live curses surface: plain.
        monkeypatch.delenv("NO_COLOR", raising=False)
        monkeypatch.setattr(menu, "_SCREEN", object())
        assert core.info("hi") == "[>>] hi"
    finally:
        monkeypatch.setattr(menu, "_SCREEN", None)
        core._set_cli_theme(None)
        menu._EXPLICIT_PRESET = None


def test_default_theme_output_is_byte_identical(monkeypatch):
    class _TtyOut:
        def isatty(self):
            return True

    monkeypatch.setattr(core.sys, "stdout", _TtyOut())
    monkeypatch.delenv("VIR_TUI_THEME", raising=False)
    monkeypatch.setattr(menu, "_SCREEN", None)
    assert core.info("hi") == core.color("ℹ hi", core.CYAN)
    assert core.success("ok") == core.color("✓ ok", core.GREEN)
    assert core.warn("w") == core.color("⚠ w", core.YELLOW)
    assert core.error("e") == core.color("✗ e", core.RED)
    assert core.dry_run("d") == f"{core.color('[DRY]', core.YELLOW)} d"


def test_env_theme_selects_without_host_code(monkeypatch, one_shot_screen):
    # VIR_TUI_THEME=hacker themes the CLI and seeds the curses glyphs at
    # boot; an unknown value falls back safely to default (#12).
    monkeypatch.setattr(menu, "_SCREEN", None)
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    monkeypatch.setenv("VIR_TUI_THEME", "hacker")
    assert core._active_theme() == "hacker"

    menu._GLYPHS.clear()
    one_shot_screen.keys = iter(["q"])
    assert menu._tui_select("T", [("S", ["a"])]) is None
    assert menu._glyph("tl") == "┏"  # seeded at boot
    menu._GLYPHS.clear()

    monkeypatch.setenv("VIR_TUI_THEME", "nope")
    assert core._active_theme() == "default"
    one_shot_screen.keys = iter(["q"])
    assert menu._tui_select("T", [("S", ["a"])]) is None
    assert menu._glyph("tl") == "╔"  # unknown env: safe fallback


def test_explicit_preset_wins_over_the_env(monkeypatch):
    monkeypatch.setenv("VIR_TUI_THEME", "hacker")
    core._set_cli_theme("default")
    try:
        assert core._active_theme() == "default"
    finally:
        core._set_cli_theme(None)
        menu._EXPLICIT_PRESET = None


def test_hacker_header_and_summary_shapes(monkeypatch):
    # Real tqdm.write lands on sys.stdout, so a TTY sink with a write()
    # captures the banners directly.
    writes: list[str] = []

    class _TtyOut:
        def isatty(self):
            return True

        def write(self, s):
            writes.append(s)

        def flush(self):
            pass

    monkeypatch.setattr(core.sys, "stdout", _TtyOut())
    monkeypatch.setattr(menu, "_SCREEN", None)
    core._set_cli_theme("hacker")
    try:
        core.print_header("SYS")
        assert any("╔" in s and "[ SYS ]" in s and "╗" in s for s in writes)
        assert any("╚" in s and "╝" in s for s in writes)

        core.print_summary({"done": 3, "skipped": 0})
        joined = "".join(writes)
        assert "[ READOUT ]" in joined
        # Nonzero counters highlight; zero ones stay plain.
        assert "done: " + core.color("3", core.GREEN_BRIGHT) in joined
        assert "skipped: 0" in joined
    finally:
        core._set_cli_theme(None)
        menu._EXPLICIT_PRESET = None


# --- Correctness sweep (2.6.1: #19-#25, #34) ---------------------------------


def test_fallback_q_quits_when_unclaimed(monkeypatch):
    # The menu prints Select [1-N/q] but never registered q, so piped q
    # returned INVALID while the README advertises q as Quit (#19). An
    # unclaimed q now defaults to Quit, matching the curses menu.
    monkeypatch.setattr("builtins.input", lambda prompt: "q")
    assert menu.tui_select("Tools", [("Tasks", ["Scan", "Quit"])]) is None
    monkeypatch.setattr("builtins.input", lambda prompt: "Q")
    assert menu.tui_select("Tools", [("Tasks", ["Scan", "Quit"])]) is None


def test_fallback_explicit_q_assignment_wins(monkeypatch):
    # Only an unclaimed q defaults to Quit: a host that mapped q keeps its
    # mapping, whatever it points at (#19).
    monkeypatch.setattr("builtins.input", lambda prompt: "q")
    got = menu.tui_select("Tools", [("Tasks", ["Scan"])], aliases={"q": (0, 0)})
    assert got == (0, 0)
    got = menu.tui_select("Tools", [("Tasks", ["Scan"])], aliases={"q": None})
    assert got is None
    # An unknown key still reads as INVALID so the menu re-asks.
    monkeypatch.setattr("builtins.input", lambda prompt: "zzz")
    got = menu.tui_select("Tools", [("Tasks", ["Scan"])])
    assert got == menu.INVALID


def test_formatters_survive_a_closed_stdout(monkeypatch):
    # A closed fd 1 makes CPython set sys.stdout to None, and the TTY gate
    # called isatty() straight on it: every formatter raised AttributeError
    # instead of degrading (#20).
    monkeypatch.setattr(core.sys, "stdout", None)
    monkeypatch.delenv("NO_COLOR", raising=False)
    assert core.color("x", core.RED) == "x"
    assert isinstance(core.info("m"), str)
    assert isinstance(core.error("m"), str)


def test_reset_terminal_ignores_a_closed_stdin(monkeypatch):
    # The same closed-fd class as #20 on the other side: a None stdin has
    # no isatty, and the recovery call must degrade, not crash.
    monkeypatch.setattr(menu, "_CURSES_TOUCHED", True)
    monkeypatch.setattr(menu, "_SCREEN", None)
    monkeypatch.setattr(menu.sys, "stdin", None)
    ran = []
    monkeypatch.setattr(menu.subprocess, "run", lambda *a, **k: ran.append(a))
    menu.reset_terminal()
    assert ran == []


def test_open_screen_failure_clears_the_curses_flag(monkeypatch):
    # A failed boot returned None but left _USE_CURSES True, so manual
    # open_screen callers saw text_mode() keep reporting curses mode after
    # the failure (#21 — interactive_session compensated, its callers had
    # no way to).
    monkeypatch.setattr(menu, "_fd_is_tty", lambda fd: True)
    # Seed the True precondition: captured pytest starts with the flag
    # False, and only a True-before boot proves the failure path flips it.
    monkeypatch.setattr(menu, "_USE_CURSES", True)

    def dead_initscr():
        raise menu.curses.error("boot failed")

    monkeypatch.setattr(menu.curses, "initscr", dead_initscr)
    assert menu.open_screen() is None
    assert menu._USE_CURSES is False
    assert menu.text_mode() is True
    assert menu._SCREEN is None


def test_nested_session_inner_exit_keeps_the_outer_alive(monkeypatch):
    # An inner interactive_session used to open and close its own screen,
    # so the inner finally cleared the shared state and the outer session
    # dropped to text mode mid-run (#22). Borrowing: only the owning
    # context opens and closes.
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    fake = object()

    def fake_open():
        # Publish the screen exactly like the real open_screen does: the
        # owner path under test is the session state, not curses itself.
        menu._SCREEN = fake
        return fake

    monkeypatch.setattr(menu, "open_screen", fake_open)
    with menu.interactive_session() as outer:
        assert outer is fake
        with menu.interactive_session() as inner:
            assert inner is fake
            assert menu.tui_active() is True
            assert menu.text_mode() is False
        # The inner exit changed nothing: the screen is still up.
        assert menu.tui_active() is True
        assert menu.text_mode() is False
        # A nested exception the caller handles also leaves the outer
        # session alive (the census acceptance case).
        try:
            with menu.interactive_session():
                raise RuntimeError("inner died")
        except RuntimeError:
            pass
        assert menu.tui_active() is True
    # The owner's exit still tears down and restores text mode.
    assert menu._SCREEN is None
    assert menu.text_mode() is True


def test_match_span_survives_length_changing_casefold():
    # ß casefolds to "ss" (6 -> 7 code points): the old length guard bailed
    # with None, and the swapped direction passed the guard yet highlighted
    # one character short (#23).
    assert menu._match_span("die straße", "strasse") == (4, 10)
    assert menu._match_span("die STRASSE", "straße") == (4, 11)
    # A query spanning one character's multi-character fold highlights the
    # character whole.
    assert menu._match_span("reißwolf", "ss") == (3, 4)


def test_pager_highlights_a_length_changing_casefold_match(
    monkeypatch, one_shot_screen
):
    # The jump lands on the ß line (folded matching) and the highlight must
    # cover the whole "straße" as its own run (#23).
    one_shot_screen.keys = iter(["/", "q"])
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    monkeypatch.setattr(menu, "_tui_prompt_str", lambda label, default: "STRASSE")
    menu.tui_page("T", "die straße\nplain line")
    texts = [t for _y, _x, t in one_shot_screen.drawn]
    assert "die " in texts  # plain run before the match
    assert "straße" in texts  # the matched run carries the fold-mapped span


def test_menu_click_outside_the_box_does_not_select(monkeypatch, one_shot_screen):
    # row_map is keyed by row alone, so a same-row click beside the centered
    # box selected or moved the selection (#24). Double-click and click must
    # land inside the frame; the wheel still works anywhere (#8).
    mouse = menu.curses.KEY_MOUSE
    # 80 columns, a 46-column box: bx is 17, so x=79 is outside the frame
    # and x=20 is inside. The fake screen's layout draws the header on row
    # 10 and the items on rows 11/12/13, so item B lives on row 12.
    outside_double = (0, 79, 12, 0, menu.curses.BUTTON1_DOUBLE_CLICKED)
    replies = iter([outside_double])
    monkeypatch.setattr(menu.curses, "getmouse", lambda: next(replies))
    # Under the old code the outside double-click returned B immediately;
    # now it does nothing and the Enter selects A.
    one_shot_screen.keys = iter([mouse, "\r"])
    got = menu._tui_select("Menu", [("Sec", ["A", "B", "C"])])
    assert got == (0, 0)

    click_outside = (0, 79, 12, 0, menu.curses.BUTTON1_CLICKED)
    replies = iter([click_outside])
    monkeypatch.setattr(menu.curses, "getmouse", lambda: next(replies))
    one_shot_screen.keys = iter([mouse, "\r"])
    got = menu._tui_select("Menu", [("Sec", ["A", "B", "C"])])
    assert got == (0, 0)  # an outside click must not even move the selection

    inside_double = (0, 20, 12, 0, menu.curses.BUTTON1_DOUBLE_CLICKED)
    replies = iter([inside_double])
    monkeypatch.setattr(menu.curses, "getmouse", lambda: next(replies))
    one_shot_screen.keys = iter([mouse])
    got = menu._tui_select("Menu", [("Sec", ["A", "B", "C"])])
    assert got == (0, 1)  # inside the box, the click still selects


def test_prompt_path_notice_ctrl_c_cancels(monkeypatch):
    # flash used to swallow KeyboardInterrupt, so Ctrl-C during the "Not
    # found" notice was consumed and the prompt re-asked (#25). The notice
    # now translates it into the prompt's cancel contract.
    monkeypatch.setattr(menu, "ask", lambda label, default: "/nope")

    def interrupting_flash(msg):
        raise KeyboardInterrupt

    monkeypatch.setattr(menu, "flash", interrupting_flash)
    try:
        menu.prompt_path("Path")
    except menu.CancelledError:
        pass
    else:
        raise AssertionError("Ctrl-C at the notice must cancel, not re-ask")


def test_flash_lets_ctrl_c_through(monkeypatch, one_shot_screen):
    # The swallow itself: Ctrl-C at a flash notice now propagates so callers
    # can translate it (#25).
    monkeypatch.setattr(menu, "_USE_CURSES", True)

    def raising_get_wch():
        raise KeyboardInterrupt

    monkeypatch.setattr(one_shot_screen, "get_wch", raising_get_wch)
    try:
        menu.flash("notice")
    except KeyboardInterrupt:
        pass
    else:
        raise AssertionError("flash must not swallow KeyboardInterrupt")


def test_init_tui_colors_survives_an_out_of_palette_pair(monkeypatch):
    # init_pair raises ValueError (not curses.error) for a color id past the
    # terminal palette; configure_theme cannot check the live palette at
    # configure time because curses is not initialized yet, so the pair loop
    # degrades that pair instead of aborting startup (#34).
    attempted = []

    def fake_init_pair(cp, fg, bg):
        attempted.append(cp)
        if cp == menu._CP_FRAME:
            raise ValueError("color number is greater than COLORS-1 (255).")

    monkeypatch.setattr(menu.curses, "start_color", lambda: None)
    monkeypatch.setattr(menu.curses, "use_default_colors", lambda: None)
    monkeypatch.setattr(menu.curses, "init_pair", fake_init_pair)
    menu._init_tui_colors()
    assert attempted == [
        menu._CP_FRAME,
        menu._CP_TITLE,
        menu._CP_HEADER,
        menu._CP_ITEM,
        menu._CP_SELECTED,
        menu._CP_HINT,
    ]


def test_open_screen_survives_a_theme_color_error(monkeypatch):
    # Defense in depth under #34: a ValueError escaping the boot sequence
    # (an out-of-palette pair at color init) must clean the terminal up and
    # return None — escaping past interactive_session's try used to strand
    # noecho/cbreak with no endwin (#34's echo-disabled half).
    monkeypatch.setattr(menu, "_fd_is_tty", lambda fd: True)

    class _Scr:
        def keypad(self, on):
            pass

    monkeypatch.setattr(menu.curses, "initscr", lambda: _Scr())
    monkeypatch.setattr(menu.curses, "noecho", lambda: None)
    monkeypatch.setattr(menu.curses, "cbreak", lambda: None)

    def out_of_palette():
        raise ValueError("color number is greater than COLORS-1 (255).")

    monkeypatch.setattr(menu, "_init_tui_colors", out_of_palette)
    assert menu.open_screen() is None
    assert menu._USE_CURSES is False
    assert menu._SCREEN is None
    assert menu.text_mode() is True


def test_pty_nested_session_inner_exit_keeps_the_terminal_alive():
    # Real-terminal half of #22: the inner session's exit must not endwin
    # the outer session's live screen — an outer widget used to find the
    # terminal in cooked mode with the session flag cleared.
    pytest.importorskip("pty")
    if not menu.HAVE_CURSES:
        pytest.skip("curses unavailable")
    master, slave = pty.openpty()
    try:
        code = (
            "import sys, curses, vir_tui\n"
            "with vir_tui.interactive_session():\n"
            "    with vir_tui.interactive_session():\n"
            "        pass\n"
            # Checked while the outer session is still open: the inner exit
            # must not have ended the screen. After the owner's own exit the
            # terminal IS restored, which the last line pins.
            "    alive = not curses.isendwin() and vir_tui.tui_active()\n"
            "    sys.stderr.write('alive %d\\n' % alive)\n"
            "sys.stderr.write('restored %d\\n' % curses.isendwin())\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            stdin=slave,
            stdout=slave,
            stderr=subprocess.PIPE,
            env=_child_env(),
            timeout=20,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr.decode()
        out = proc.stderr.decode().split()
        assert out == ["alive", "1", "restored", "1"]
    finally:
        os.close(master)
        os.close(slave)


# --- Capture policy and coverage (2.7.0: #33, #35) ----------------------------


def test_run_with_capture_success_pages_result_footer_and_streams(monkeypatch):
    # Direct public-API coverage of the capture wrapper (#35): a successful
    # callback pages its string result plus the footer, captured stdout
    # groups in, captured stderr under [Errors/Warnings], and both streams
    # come back as the original objects.
    paged = []
    monkeypatch.setattr(
        menu, "tui_page", lambda title, text: paged.append((title, text))
    )
    monkeypatch.setattr(menu, "_pause", lambda: paged.append(("pause", "")))

    def mode():
        print("stdout line")
        sys.stderr.write("warn line\n")
        return "the result"

    before = (sys.stdout, sys.stderr)
    menu.run_with_capture("Report", mode, footer="Report written to /tmp/x")
    assert (sys.stdout, sys.stderr) == before  # streams restored
    assert paged and paged[0][0] == "Report"
    text = paged[0][1]
    assert "the result" in text
    assert "Report written to /tmp/x" in text  # footer rides success
    assert "stdout line" in text
    assert "[Errors/Warnings]" in text and "warn line" in text


def test_run_with_capture_cancel_pages_cancelled_without_footer(monkeypatch):
    # KeyboardInterrupt becomes [Cancelled]; the footer must not assert a
    # file was written when the mode died (#35).
    paged = []
    monkeypatch.setattr(
        menu, "tui_page", lambda title, text: paged.append((title, text))
    )
    before = (sys.stdout, sys.stderr)

    def cancelled():
        print("partial output")
        raise KeyboardInterrupt

    menu.run_with_capture("Report", cancelled, footer="Report written to /tmp/x")
    assert (sys.stdout, sys.stderr) == before
    text = paged[0][1]
    assert "[Cancelled]" in text
    assert "partial output" in text
    assert "Report written" not in text  # footer suppressed


def test_run_with_capture_failure_pages_traceback_without_footer(monkeypatch):
    # A mode error pages the [Error] traceback (never a raw crash) and
    # suppresses the footer (#35).
    paged = []
    monkeypatch.setattr(
        menu, "tui_page", lambda title, text: paged.append((title, text))
    )
    before = (sys.stdout, sys.stderr)

    def failing():
        raise ValueError("boom")

    menu.run_with_capture("Report", failing, footer="Report written to /tmp/x")
    assert (sys.stdout, sys.stderr) == before
    text = paged[0][1]
    assert "[Error]" in text and "ValueError: boom" in text
    assert "Report written" not in text


def test_capture_output_restores_streams_through_nesting_and_errors():
    # Nested capture keeps the buffers separate, and a raise unwinding
    # through both layers restores the original objects (#35).
    out0, err0 = sys.stdout, sys.stderr
    with (
        pytest.raises(ValueError),
        menu.capture_output() as (outer_out, _outer_err),
    ):
        print("outer")
        with menu.capture_output() as (inner_out, _inner_err):
            print("inner")
            raise ValueError("boom")
    assert (sys.stdout, sys.stderr) == (out0, err0)
    assert outer_out.getvalue().strip() == "outer"
    assert inner_out.getvalue().strip() == "inner"


def test_capture_no_longer_resets_a_healthy_terminal(monkeypatch):
    # The approved feature cut (#33): a capture after any past curses
    # engagement ran `stty sane` unconditionally and clobbered PTY
    # settings. The implicit reset is gone; only the defensive endwin for
    # a screen stranded mid-run remains.
    monkeypatch.setattr(menu, "_SCREEN", None)
    monkeypatch.setattr(menu, "_USE_CURSES", False)
    monkeypatch.setattr(menu, "_CURSES_TOUCHED", True)
    # Patch the recovery call itself, not subprocess.run: reset_terminal's
    # own stdin gate short-circuits under captured pytest, so a subprocess
    # recorder cannot fail on pre-#33 code in CI.
    resets = []
    monkeypatch.setattr(menu, "reset_terminal", lambda: resets.append(True))
    monkeypatch.setattr(menu, "tui_page", lambda title, text: None)
    menu.run_with_capture("Report", lambda: "data")
    assert resets == []  # no implicit recovery, even with a curses-touched past


def test_capture_endwins_a_screen_stranded_mid_run(monkeypatch):
    # The exceptional-cleanup half of #33: if the captured mode died with
    # curses still engaged (no session owns it), the capture endwins it
    # before paging so the terminal leaves curses mode.
    monkeypatch.setattr(menu, "_SCREEN", None)
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    ended = []
    monkeypatch.setattr(
        menu.curses, "isendwin", lambda: bool(ended)
    )  # False = stranded until endwin runs
    monkeypatch.setattr(menu.curses, "endwin", lambda: ended.append(True))
    monkeypatch.setattr(menu, "tui_page", lambda title, text: None)
    menu.run_with_capture("Report", lambda: "data")
    assert ended == [True]


def test_pty_verase_survives_session_and_capture():
    # The PTY regression for #33: a custom erase key survives a normal
    # session followed by a capture, and a capture whose callback fails
    # leaves no active TUI. The old implicit `stty sane` reset VERASE to
    # DEL right here.
    pytest.importorskip("pty")
    if not menu.HAVE_CURSES:
        pytest.skip("curses unavailable")
    master, slave = pty.openpty()
    try:
        code = (
            "import subprocess, sys, vir_tui\n"
            "subprocess.run(['stty', 'erase', chr(8)], stdin=sys.stdin, check=True)\n"
            "with vir_tui.interactive_session():\n"
            "    pass\n"
            "vir_tui.menu.tui_page = lambda title, text: None\n"
            "vir_tui.run_with_capture('Report', lambda: 'data')\n"
            "stty_a = subprocess.run(['stty', '-a'], stdin=sys.stdin,"
            " capture_output=True, text=True).stdout\n"
            "parts = stty_a.split()\n"
            "erase = parts[parts.index('erase') + 2]\n"
            "def failing():\n"
            "    raise ValueError('boom')\n"
            "vir_tui.run_with_capture('Broken', failing)\n"
            "active = vir_tui.tui_active()\n"
            "sys.stderr.write('%s|%d\\n' % (erase, active))\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            stdin=slave,
            stdout=slave,
            stderr=subprocess.PIPE,
            env=_child_env(),
            timeout=20,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr.decode()
        erase, active = proc.stderr.decode().strip().split("|")
        # `stty -a` renders VERASE as `erase = ^H;` (DEL would be ^?).
        assert erase.startswith("^H")  # ^H preserved
        assert "^?" not in erase  # the old implicit reset landed here
        assert active == "0"  # a failed capture leaves no live TUI
    finally:
        os.close(master)
        os.close(slave)


# --- Narrow-pane geometry (2.7.0: #26) ------------------------------------------


def test_narrow_prompt_shows_the_tail_and_keeps_the_cursor_in_bounds(
    monkeypatch, one_shot_screen
):
    # An 18-column pane used to clip the fixed 46-column prompt from the
    # right, hiding the filename being edited (#26). The frame now fits,
    # the visible tail carries the suffix, and the cursor stays inside.
    one_shot_screen.w = 18
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    one_shot_screen.keys = iter(["\r"])
    long_path = "/this/ordinary/example/is/long/file.epub"
    got = menu._tui_prompt_str("Path", long_path)
    assert got == long_path  # the value round-trips whole
    input_row = [t for _y, _x, t in one_shot_screen.drawn if "file.epub" in t]
    assert input_row  # the tail is what's on screen
    for _y, x, t in one_shot_screen.drawn:
        assert x + menu._cell_width(t) <= 18  # nothing clips the pane
    for _y, x in one_shot_screen.moves:
        assert x < 18  # cursor within bounds


def test_narrow_prompt_cjk_tail_and_cursor(monkeypatch, one_shot_screen):
    # CJK input on a narrow pane: the tail drops straddling wide characters
    # and the cursor still lands inside the frame (#26).
    one_shot_screen.w = 18
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    cjk = "資料フォルダ/とても長いパス/ファイル名.txt"
    one_shot_screen.keys = iter(["\r"])
    got = menu._tui_prompt_str("Path", cjk)
    assert got == cjk
    assert one_shot_screen.moves and one_shot_screen.moves[-1][1] < 18


def test_narrow_menu_fits_and_mouse_respects_the_real_frame(
    monkeypatch, one_shot_screen
):
    # An 18-column pane: the menu box fits the terminal, rows stay inside,
    # and the click hit-test uses the effective frame, not the fixed 46
    # columns (#26, coordinated with #24).
    one_shot_screen.w = 18
    mouse = menu.curses.KEY_MOUSE
    inside = (0, 17, 11, 0, menu.curses.BUTTON1_DOUBLE_CLICKED)
    replies = iter([inside])
    monkeypatch.setattr(menu.curses, "getmouse", lambda: next(replies))
    one_shot_screen.keys = iter([mouse])
    got = menu._tui_select("Library", [("Sec", ["Alpha", "Beta"])])
    assert got == (0, 0)  # x=17 is inside the 18-column frame
    for _y, x, t in one_shot_screen.drawn:
        assert x + menu._cell_width(t) <= 18

    outside = (0, 79, 12, 0, menu.curses.BUTTON1_DOUBLE_CLICKED)
    replies = iter([outside])
    monkeypatch.setattr(menu.curses, "getmouse", lambda: next(replies))
    one_shot_screen.keys = iter([mouse, "q"])
    got = menu._tui_select("Library", [("Sec", ["Alpha", "Beta"])])
    assert got is None  # far outside the real frame: no selection


def test_normal_width_keeps_the_fixed_layout(monkeypatch, one_shot_screen):
    # The stability half of #26: a typical terminal still draws the
    # 46-column box, byte for byte.
    one_shot_screen.w = 80
    one_shot_screen.keys = iter(["\r"])
    got = menu._tui_select("Library", [("Sec", ["Alpha", "Beta"])])
    assert got == (0, 0)
    borders = [
        t
        for _y, _x, t in one_shot_screen.drawn
        if t.startswith(menu._glyph("tl")) and t.endswith(menu._glyph("tr"))
    ]
    assert borders and menu._cell_width(borders[0]) == menu._TUI_BOX_W


# --- Batch 1 (2.7.1: #36-#45, #47, #52, #53) ---------------------------------


def test_flash_and_pager_hints_truncate_in_narrow_pane(monkeypatch, one_shot_screen):
    # #36: flash notices and pager hints must truncate cleanly inside narrow
    # panes without touching the bottom-right corner cell (h-1, w-1), while
    # normal widths keep their exact bytes.
    monkeypatch.setattr(menu, "_USE_CURSES", True)

    one_shot_screen.w = 18
    one_shot_screen.keys = iter([" "])
    menu.flash("Not found: /very/long/path/to/file.epub")
    assert one_shot_screen.drawn
    for _y, x, t in one_shot_screen.drawn:
        assert x + menu._cell_width(t) < 18

    one_shot_screen.drawn.clear()
    one_shot_screen.keys = iter(["q"])
    menu.tui_page("T", "hello")
    last_row = [(x, t) for y, x, t in one_shot_screen.drawn if y == 23]
    assert last_row
    for x, t in last_row:
        assert x + menu._cell_width(t) < 18

    # Normal 80-column pane stays byte-identical.
    one_shot_screen.drawn.clear()
    one_shot_screen.w = 80
    one_shot_screen.keys = iter(["q"])
    menu.tui_page("T", "hello")
    hints = [t for y, _x, t in one_shot_screen.drawn if y == 23]
    assert hints == [
        "↑↓ Scroll  PgUp/PgDn  ←→ Pan  / Search  n/N Match  g/G Top/Bottom  q/Esc Close"
    ]


def test_pager_panned_cjk_highlight_stays_aligned(monkeypatch):
    # #37: panning onto a straddling CJK wide char must keep the search
    # highlight aligned to the matched characters rather than shifting right.
    runs: list[tuple[int, int, str, int]] = []

    class _AttrScr(_FakeScr):
        def addstr(self, y, x, text, attr=0):
            runs.append((y, x, text, attr))

    scr = _AttrScr(["/", "l", "q"], h=24, w=46)
    monkeypatch.setattr(menu.curses, "color_pair", lambda n: n << 8)
    monkeypatch.setattr(menu.curses, "wrapper", lambda boot: boot(scr))
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    monkeypatch.setattr(menu, "_tui_prompt_str", lambda label, default: "ABC")

    ln = "X" * 8 + "日本語ABCZZZ" + "Y" * 40
    menu.tui_page("T", ln)
    reversed_runs = [
        t for y, _x, t, attr in runs if y == 1 and (attr & menu.curses.A_REVERSE)
    ]
    assert reversed_runs
    assert reversed_runs[-1] == "ABC"


def test_slice_and_tail_drop_orphaned_combining_marks():
    # #37: zero-width combining marks whose base character was skipped or
    # truncated must not be emitted orphaned at index 0, while intact clusters
    # inside the slice/tail remain preserved.
    assert menu._slice_cells("e\u0301bc", 1, 2) == "bc"
    assert menu._tail_cells("e\u0301abc", 3) == "abc"
    assert menu._slice_cells("e\u0301bc", 0, 2) == "e\u0301b"
    assert menu._tail_cells("ae\u0301bc", 3) == "e\u0301bc"


def test_progressbox_update_stays_throttled_at_zero_and_over_budget(monkeypatch):
    # #38: total == 0 and over-budget updates must remain throttled instead
    # of firing a full redraw on every update; crossing into positive total
    # still draws immediately and close() flushes any dirty final count.
    monkeypatch.setattr(menu, "_SCREEN", None)
    draws: list[int] = []
    orig_draw = menu.ProgressBox.draw

    def spy(self):
        draws.append(self.current)
        orig_draw(self)

    monkeypatch.setattr(menu.ProgressBox, "draw", spy)

    with menu.progress_box(0, "Zero") as bar:
        for _ in range(100):
            bar.update()
    assert len(draws) < 10
    assert draws[-1] == 100  # close() flushed final dirty count

    draws.clear()
    with menu.progress_box(5, "Under") as bar:
        for _ in range(100):
            bar.update()
    assert len(draws) < 10
    assert 5 in draws  # exact crossing into positive total drew immediately
    assert draws[-1] == 100  # close() flushed final over-budget count


def test_scrolled_menu_restores_first_section_header_on_wrap_and_upward_scroll(
    monkeypatch,
):
    # #39: scrolling past or wrapping around a tall menu must still bring
    # the first section header back when returning to item 0, while a 1-row
    # viewport keeps the selected item visible.
    class _ClearScr(_FakeScr):
        def erase(self):
            self.drawn.clear()

    scr = _ClearScr([menu.curses.KEY_UP, menu.curses.KEY_DOWN, "\r"], h=12, w=80)
    monkeypatch.setattr(menu.curses, "color_pair", lambda n: n << 8)
    monkeypatch.setattr(menu.curses, "wrapper", lambda boot: boot(scr))
    items = [f"Item {i:02d}" for i in range(20)]
    got = menu._tui_select("Pick", [("First Section", items)])
    assert got == (0, 0)
    assert any("First Section" in t for _y, _x, t in scr.drawn)

    # Scrolling down one row past the header (first_row == 1) and back up to
    # item 0 must also restore the header.
    keys = [menu.curses.KEY_DOWN] * 6 + [menu.curses.KEY_UP] * 6 + ["\r"]
    scr2 = _ClearScr(keys, h=12, w=80)
    monkeypatch.setattr(menu.curses, "wrapper", lambda boot: boot(scr2))
    assert menu._tui_select("Pick", [("First Section", items)]) == (0, 0)
    assert any("First Section" in t for _y, _x, t in scr2.drawn)

    # Very short terminal (shown == 1): selected item stays visible.
    scr3 = _ClearScr([menu.curses.KEY_UP, menu.curses.KEY_DOWN, "\r"], h=4, w=80)
    monkeypatch.setattr(menu.curses, "wrapper", lambda boot: boot(scr3))
    assert menu._tui_select("Pick", [("First Section", items)]) == (0, 0)
    assert any("Item 00" in t for _y, _x, t in scr3.drawn)


def test_package_all_exports_public_surface_and_hides_internals():
    # #40: PEP 561 typed re-exports require __all__ and star-import must not
    # leak stdlib warnings or internal submodules.
    assert hasattr(vir_tui, "__all__")
    exported = set(vir_tui.__all__)
    # Both directions: a public name imported at the top level but missing
    # from __all__ breaks typed re-exports (#81).
    submodules = {"core", "menu", "graphics", "mouse", "richtext", "review"}
    bound = {name for name in vars(vir_tui) if not name.startswith("_")}
    assert bound - submodules - {"warnings", "Any"} == exported
    assert "warnings" not in exported
    assert "core" not in exported
    assert "menu" not in exported
    assert "_Cancelled" not in exported
    for name in vir_tui.__all__:
        assert hasattr(vir_tui, name)

    # Verify star-import in a fresh interpreter binds exactly __all__.
    code = (
        "from vir_tui import *; import json; "
        "print(json.dumps(sorted(k for k in globals() "
        "if not k.startswith('__') and k != 'json')))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env=_child_env(),
        timeout=20,
        check=True,
    )
    import json

    assert set(json.loads(proc.stdout)) == exported
    assert "warnings" not in json.loads(proc.stdout)

    with pytest.warns(DeprecationWarning):
        assert vir_tui._Cancelled is vir_tui.CancelledError


def test_tui_select_fallback_omits_invalid_range_when_no_numbered_items(
    monkeypatch, capsys
):
    # #41: when every item has a letter key (max_n == 0), the prompt must not
    # display 'Select [1-0/q]: '.
    seen: list[str] = []
    monkeypatch.setattr(menu, "_USE_CURSES", False)
    monkeypatch.setattr("builtins.input", lambda p: (seen.append(p), "q")[1])

    menu.tui_select(
        "Actions",
        [("Tools", ["Inspect", "Quit"])],
        letter_keys={"Inspect": ("i", "self"), "Quit": ("q", None)},
    )
    assert seen and "1-0" not in seen[-1]

    # Empty menu with no letter keys: prompt [q].
    menu.tui_select("Empty", [("Tools", [])])
    assert "1-0" not in seen[-1] and "[q]" in seen[-1]

    # Normal numbered menu keeps Select [1-N/q]: .
    menu.tui_select("Normal", [("Tools", ["One", "Two"])])
    assert seen[-1] == "  Select [1-2/q]: "
    capsys.readouterr()


def test_run_with_capture_preserves_line_one_indentation_and_pauses_on_whitespace(
    monkeypatch,
):
    # #42: leading horizontal indentation on line 1 must survive capture,
    # while whitespace-only output still routes to _pause().
    pages: list[str] = []
    pauses: list[bool] = []
    monkeypatch.setattr(menu, "tui_page", lambda title, content: pages.append(content))
    monkeypatch.setattr(menu, "_pause", lambda: pauses.append(True))

    menu.run_with_capture("Tree", lambda: print("  Parent\n    Child 1\n    Child 2"))
    assert pages == ["  Parent\n    Child 1\n    Child 2"]
    assert pauses == []

    pages.clear()
    menu.run_with_capture("Blank", lambda: print("   \n  \t \n"))
    assert pages == []
    assert pauses == [True]


def test_pause_and_flash_redraw_on_key_resize(monkeypatch):
    # #43: KEY_RESIZE must redraw both _tui_pause() and flash() at the new
    # geometry instead of staying stale or dismissing flash unread.
    sizes = [(24, 80), (12, 30)]

    class _ResizeScr(_FakeScr):
        def __init__(self, keys):
            super().__init__(keys)
            self.size_calls = 0

        def getmaxyx(self):
            idx = min(self.size_calls, len(sizes) - 1)
            self.size_calls += 1
            return sizes[idx]

    monkeypatch.setattr(menu.curses, "color_pair", lambda n: n << 8)
    monkeypatch.setattr(menu, "_USE_CURSES", True)

    scr_pause = _ResizeScr([menu.curses.KEY_RESIZE, "\r"])
    monkeypatch.setattr(menu.curses, "wrapper", lambda boot: boot(scr_pause))
    menu._tui_pause()
    assert scr_pause.size_calls == 2

    scr_flash = _ResizeScr([menu.curses.KEY_RESIZE, " "])
    monkeypatch.setattr(menu.curses, "wrapper", lambda boot: boot(scr_flash))
    menu.flash("Resized notice")
    assert scr_flash.size_calls == 2
    assert list(scr_flash.keys) == []  # consumed the real key after resize


def test_hacker_print_header_aligns_cjk_and_long_titles(monkeypatch):
    # #44: hacker print_header must align top rail, middle line, and bottom
    # rail by display cells for short ASCII, long ASCII, and CJK titles.
    writes: list[str] = []

    class _TtyOut:
        def isatty(self):
            return True

        def write(self, s):
            writes.append(s)

        def flush(self):
            pass

    monkeypatch.setattr(core.sys, "stdout", _TtyOut())
    monkeypatch.setattr(menu, "_SCREEN", None)
    core._set_cli_theme("hacker")

    for title in ("SYS", "A" * 60, "日本語の非常に長いヘッダータイトル"):
        writes.clear()
        core.print_header(title)
        # Strip ANSI escapes before measuring display width.
        import re

        plain_lines = [
            plain
            for ln in "".join(writes).splitlines()
            if (plain := re.sub(r"\x1b\[[0-9;]*m", "", ln)).strip()
        ]
        assert len(plain_lines) == 3
        widths = [menu._cell_width(ln) for ln in plain_lines]
        assert len(set(widths)) == 1, f"misaligned rails for {title!r}: {widths}"
        if title == "SYS":
            assert widths[0] == 60


def test_print_summary_does_not_highlight_booleans(monkeypatch):
    # #44: bool subclasses int, so True must stay unstyled in both themes.
    writes: list[str] = []

    class _TtyOut:
        def isatty(self):
            return True

        def write(self, s):
            writes.append(s)

        def flush(self):
            pass

    monkeypatch.setattr(core.sys, "stdout", _TtyOut())
    monkeypatch.setattr(menu, "_SCREEN", None)
    monkeypatch.delenv("NO_COLOR", raising=False)

    for theme, color_code in (("default", core.GREEN), ("hacker", core.GREEN_BRIGHT)):
        writes.clear()
        core._set_cli_theme(theme)
        core.print_summary({"ok": True, "done": 3})
        joined = "".join(writes)
        assert "ok: True\n" in joined
        assert f"done: {core.color('3', color_code)}" in joined


def test_progressbox_draw_curses_normal_narrow_clamped_and_themed(monkeypatch):
    # #45: direct unit coverage of ProgressBox._draw_curses across normal
    # width, narrow 18-column pane, over-budget clamping, and custom glyphs.
    monkeypatch.setattr(menu.curses, "color_pair", lambda n: n << 8)
    scr = _FakeScr((), h=24, w=80)
    monkeypatch.setattr(menu, "_SCREEN", scr)
    menu.configure_theme(glyphs={"block": "#", "block_light": "."})

    bar = menu.ProgressBox(5, "Indexing")
    bar.current = 8  # over-budget: must clamp to 100%
    scr.drawn.clear()
    bar.draw()
    joined = "".join(t for _y, _x, t in scr.drawn)
    assert "Indexing" in joined
    assert "100%" in joined
    assert "8/5" in joined
    assert "#" in joined and "." not in joined

    # Narrow 18-column pane: every drawn write stays inside the pane width.
    narrow = _FakeScr((), h=24, w=18)
    monkeypatch.setattr(menu, "_SCREEN", narrow)
    bar.current = 2
    bar.draw()
    assert narrow.drawn
    for _y, x, t in narrow.drawn:
        assert x + menu._cell_width(t) <= 18


def test_prompt_int_parses_and_reasks(monkeypatch):
    # #45: direct coverage of prompt_int.
    answers = iter(["nope", "42"])
    seen: list[str] = []
    monkeypatch.setattr(
        menu, "ask", lambda label, default: (seen.append(label), next(answers))[1]
    )
    assert menu.prompt_int("Count", 10) == 42
    assert len(seen) == 2 and "not a number" in seen[1]


def test_prompt_out_expands_tilde_keeps_relative_and_uses_default(monkeypatch):
    # #45: direct coverage of prompt_out.
    monkeypatch.setattr(menu, "ask", lambda label, default: "~/report.txt")
    assert menu.prompt_out("Out", "out.txt") == os.path.expanduser("~/report.txt")

    monkeypatch.setattr(menu, "ask", lambda label, default: "rel/out.txt")
    assert menu.prompt_out("Out", "out.txt") == "rel/out.txt"

    monkeypatch.setattr(menu, "ask", lambda label, default: "")
    assert menu.prompt_out("Out", "default.txt") == "default.txt"


def test_notify_routes_by_mode(monkeypatch, capsys):
    # #45: notify routes to tui_page in curses mode and prints in text mode.
    paged: list[tuple[str, str]] = []
    monkeypatch.setattr(menu, "tui_page", lambda t, m: paged.append((t, m)))
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    menu.notify("heads up")
    assert paged == [("Notice", "heads up")]

    monkeypatch.setattr(menu, "_USE_CURSES", False)
    menu.notify("plain notice")
    assert "plain notice" in capsys.readouterr().out


def test_safe_addstr_forwards_and_swallows_curses_error():
    # #45: public safe_addstr forwards normal writes and swallows curses.error.
    writes: list[tuple[int, int, str, int]] = []

    class _Good:
        def addstr(self, y, x, text, attr):
            writes.append((y, x, text, attr))

    class _Bad:
        def addstr(self, y, x, text, attr):
            raise menu.curses.error("oob")

    vir_tui.safe_addstr(_Good(), 1, 2, "hi", 7)
    assert writes == [(1, 2, "hi", 7)]
    vir_tui.safe_addstr(_Bad(), 99, 99, "hi", 0)  # must not raise


def test_single_line_widgets_collapse_control_whitespace(
    monkeypatch, one_shot_screen, capsys
):
    # #47: embedded newlines/tabs/carriage returns in dynamic host labels must
    # not break single-line box frames, while ordinary internal spaces remain.
    menu.box_menu(
        "Bad\nTitle",
        [("Sec\tHdr", ["Line1\nLine2", "Keep  spaces"])],
    )
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.strip()]
    widths = {menu._cell_width(ln) for ln in lines}
    assert len(widths) == 1
    joined = "\n".join(lines)
    assert "Line1 Line2" in joined
    assert "Keep  spaces" in joined

    one_shot_screen.keys = iter(["\r"])
    menu._tui_select("T\n1", [("H\r\n2", ["Item\tA", "Item\nB"])])
    for _y, _x, t in one_shot_screen.drawn:
        assert "\n" not in t and "\r" not in t and "\t" not in t


def test_env_theme_glyphs_resolve_lazily_without_mutating_state(monkeypatch, capsys):
    # #52: setting and unsetting VIR_TUI_THEME updates _glyph() and box_menu()
    # dynamically without mutating _GLYPHS, and _builtin_pairs() uses cyan=6
    # when curses is absent.
    monkeypatch.setenv("VIR_TUI_THEME", "hacker")
    assert menu._glyph("tl") == "┏"
    assert menu._GLYPHS == {}
    menu.box_menu("Env", [("S", ["A"])])
    assert "┏" in capsys.readouterr().out

    monkeypatch.delenv("VIR_TUI_THEME", raising=False)
    assert menu._glyph("tl") == "╔"
    assert menu._GLYPHS == {}
    menu.box_menu("Env", [("S", ["A"])])
    assert "╔" in capsys.readouterr().out

    # Verify curses-less COLOR_CYAN literal is 6 (not 3).
    monkeypatch.setattr(menu, "HAVE_CURSES", False)
    monkeypatch.setattr(menu, "_BUILTIN_PAIRS", {})
    assert menu._builtin_pairs()["frame"] == (6, -1)


# --- Batch 2 (2.8.0: #46, #50, #51, #55) -------------------------------------


def test_pager_highlights_active_match_and_ordinal_in_final_viewport(monkeypatch):
    # #46: pressing n/N across two matches inside a clamped final viewport must
    # visibly advance the bold active-match highlight and the k/M match ordinal.
    frames: list[list[tuple[int, int, str, int]]] = []
    current: list[tuple[int, int, str, int]] = []

    class _FrameScr(_FakeScr):
        def erase(self):
            current.clear()

        def addstr(self, y, x, text, attr=0):
            current.append((y, x, text, attr))

        def refresh(self):
            frames.append(list(current))

    lines = [f"filler {i}" for i in range(30)]
    lines[22] = "hit alpha"
    lines[27] = "hit beta"
    scr = _FrameScr(["/", "n", "N", "q"], h=24, w=80)
    monkeypatch.setattr(menu.curses, "color_pair", lambda n: n << 8)
    monkeypatch.setattr(menu.curses, "wrapper", lambda boot: boot(scr))
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    monkeypatch.setattr(menu, "_tui_prompt_str", lambda label, default: "hit")

    menu.tui_page("Report", "\n".join(lines))
    # frames: [0] initial, [1] after "/" (match 1/2), [2] after "n" (match 2/2),
    # [3] after "N" (back to match 1/2).
    assert len(frames) >= 4

    def _active_rows(frame):
        return [
            y
            for y, _x, t, attr in frame
            if t == "hit"
            and (attr & menu.curses.A_REVERSE)
            and (attr & menu.curses.A_BOLD)
        ]

    def _hint(frame):
        return next(t for y, _x, t, _a in frame if y == 23)

    assert "1/2 matches" in _hint(frames[1])
    assert "2/2 matches" in _hint(frames[2])
    assert "1/2 matches" in _hint(frames[3])
    assert _active_rows(frames[1]) != _active_rows(frames[2])
    assert _active_rows(frames[1]) == _active_rows(frames[3])


def test_tui_select_page_home_end_and_default_selection(monkeypatch, one_shot_screen):
    # #50: PageUp/PageDown/Home/End jump cleanly across tall menus without
    # wrapping or crashing on empty filtered views, and default=(si, ii)
    # initializes the cursor to that item (falling back to 0 when invalid).
    items_a = [f"Alpha {i:02d}" for i in range(15)]
    items_b = [f"Beta {i:02d}" for i in range(15)]
    sections = [("Section A", items_a), ("Section B", items_b)]

    # End jumps to last item; Home jumps back to first.
    one_shot_screen.keys = iter([menu.curses.KEY_END, "\r"])
    assert menu._tui_select("Pick", sections) == (1, 14)

    one_shot_screen.keys = iter([menu.curses.KEY_END, menu.curses.KEY_HOME, "\r"])
    assert menu._tui_select("Pick", sections) == (0, 0)

    # PageDown steps forward by viewport height (clamped), PageUp steps back.
    one_shot_screen.h = 12  # shown = 6
    one_shot_screen.keys = iter([menu.curses.KEY_NPAGE, "\r"])
    assert menu._tui_select("Pick", sections) == (0, 6)

    one_shot_screen.keys = iter(
        [menu.curses.KEY_NPAGE, menu.curses.KEY_NPAGE, menu.curses.KEY_PPAGE, "\r"]
    )
    assert menu._tui_select("Pick", sections) == (0, 6)

    # Empty filtered view: page/home/end must not crash.
    one_shot_screen.keys = iter(
        [
            "z",
            "z",
            "z",
            menu.curses.KEY_NPAGE,
            menu.curses.KEY_PPAGE,
            menu.curses.KEY_HOME,
            menu.curses.KEY_END,
            "q",
            "\x1b",
            "\x1b",
        ]
    )
    assert menu._tui_select("Pick", sections) is None

    # Optional default=(si, ii) positions cursor at the chosen item.
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    one_shot_screen.keys = iter(["\r"])
    assert menu.tui_select("Pick", sections, default=(1, 5)) == (1, 5)

    # Out-of-range default safely falls back to item 0.
    one_shot_screen.keys = iter(["\r"])
    assert menu.tui_select("Pick", sections, default=(99, 99)) == (0, 0)


def test_ascii_fallback_on_non_utf8_locale():
    # #51: strict ASCII stdout must not crash box_menu, formatters, or
    # print_header with UnicodeEncodeError, while UTF-8 remains unchanged.
    env = _child_env()
    env["LC_ALL"] = "C"
    env["PYTHONCOERCECLOCALE"] = "0"
    env["PYTHONUTF8"] = "0"
    env["PYTHONIOENCODING"] = "ascii"
    code = (
        "import vir_tui\n"
        "vir_tui.box_menu('Menu', [('Sec', ['A', 'B'])])\n"
        "print(vir_tui.info('hi'))\n"
        "print(vir_tui.success('ok'))\n"
        "print(vir_tui.warn('careful'))\n"
        "print(vir_tui.error('bad'))\n"
        "vir_tui.configure_theme(preset='hacker')\n"
        "vir_tui.box_menu('Hacker', [('Sec', ['X'])])\n"
        "vir_tui.print_header('SYS')\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env=env,
        timeout=20,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "+---" in proc.stdout
    assert "[i] hi" in proc.stdout
    assert "[OK] ok" in proc.stdout
    assert "[!] careful" in proc.stdout
    assert "[ERR] bad" in proc.stdout


def test_dead_out_note_removed_and_fallback_deprecated():
    # #55: menu._out_note is gone; FALLBACK is excluded from __all__ and
    # emits DeprecationWarning while still returning "fallback" until 3.0.
    assert not hasattr(menu, "_out_note")
    assert "FALLBACK" not in vir_tui.__all__
    with pytest.warns(DeprecationWarning):
        assert vir_tui.FALLBACK == "fallback"
    with pytest.warns(DeprecationWarning):
        assert menu.FALLBACK == "fallback"


# --- 2.8.1 (#58): untrusted terminal controls never execute --------------------


def test_sanitize_controls_maps_every_control_class():
    # #58: ESC and the C1 CSI (U+009B) both render as ^[, DEL as ^?, C0 CR
    # as ^M; layout whitespace passes and clean strings stay byte-identical.
    assert core._sanitize_controls("\x1b[31mred") == "^[[" + "31mred"
    assert core._sanitize_controls("a\x9b2Jb") == "a^[" + "2Jb"
    assert core._sanitize_controls("x\x7fy") == "x^?y"
    assert core._sanitize_controls("go\rback") == "go^Mback"
    assert core._sanitize_controls("a\nb\tc") == "a\nb\tc"
    assert core._sanitize_controls("plain text") == "plain text"


def test_color_and_formatters_neutralize_untrusted_payloads(monkeypatch):
    # #58: payloads sanitize on both color branches. The plain (NO_COLOR)
    # branch sanitizes too: a piped or NO_COLOR terminal still executes
    # escapes, so the gate must not decide safety.
    monkeypatch.setenv("NO_COLOR", "1")
    assert core.color("x\x1b[31my", "") == "x^[[" + "31my"

    tainted = "File \x9b31mnot found"
    out = core.info(tainted)
    assert "\x1b" not in out and "\x9b" not in out
    assert "^[" + "31m" in out

    # dry_run's message bypasses color(): sanitize there too.
    assert "\x1b" not in core.dry_run("wipe \x1b[31meverything")

    # Clean payloads render byte-identical: no caret artifacts appear.
    clean = core.info("plain text")
    assert "^" not in clean and "\x1b" not in clean


def test_print_header_neutralizes_title_before_width_math(monkeypatch, capsys):
    # #58: the hacker banner measures the title before drawing rails, so the
    # controls must be neutralized first or the rails misalign.
    monkeypatch.setenv("NO_COLOR", "1")
    core.print_header("Scan \x9b31meverything\x9b0m")
    out = capsys.readouterr().out
    assert "\x9b" not in out and "\x1b" not in out
    rails = [ln for ln in out.splitlines() if "=" * 10 in ln or "═" * 10 in ln]
    assert len(rails) >= 2
    assert len({len(rails[0]), len(rails[-1])}) == 1


def test_print_summary_neutralizes_keys_and_values(monkeypatch, capsys):
    # #58: print_summary wrote keys and non-highlighted values without
    # color(); both must sanitize or a stats key can carry OSC hyperlinks.
    monkeypatch.setenv("NO_COLOR", "1")
    core.print_summary({"good": 1, "bad\x9bkey": 0, "path": "x\x1b]8;;http://x\x07y"})
    out = capsys.readouterr().out
    assert "\x1b" not in out and "\x9b" not in out and "\x07" not in out
    assert "bad^[key" in out


def test_single_line_drops_c1_and_esc_in_framed_rows(monkeypatch, capsys):
    # #58: the C1 range passed _single_line's C0/DEL filter straight into
    # framed rows (the frame survived but the controls reached the terminal);
    # drops must keep every rendered row one uniform cell width (#47 shape).
    menu.box_menu("T\x9b3m\x1b0m", [("S\x9b", ["item\x1b[31mx", "keep  spaces"])])
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.strip()]
    assert len({menu._cell_width(ln) for ln in lines}) == 1
    joined = "\n".join(lines)
    assert "\x1b" not in joined and "\x9b" not in joined
    assert "item[31mx" in joined and "T3m0m" in joined


def test_pager_plain_path_prints_caret_pictures(monkeypatch, capsys):
    # #58: the plain path printed captured content raw while the curses path
    # one branch over stripped \x00 and \r; both sanitize in parity now.
    monkeypatch.setattr(menu, "_USE_CURSES", False)
    monkeypatch.setattr(menu, "_pause", lambda: None)
    menu.tui_page("t", "line1\x1b[31mRED\nline2\x9b0m\r\nline3\x00x")
    out = capsys.readouterr().out
    for ctrl in ("\x1b", "\x9b", "\r", "\x00"):
        assert ctrl not in out
    assert "line1^[[" + "31mRED" in out
    assert "line2^[" + "0m" in out
    assert "line3x" in out


def test_pager_curses_path_draws_caret_pictures(monkeypatch):
    # #58: the curses pager sanitizes before measuring line widths, so pan
    # and truncate math sees the same cells the terminal will show.
    scr = _FakeScr(["q"], h=24, w=80)
    monkeypatch.setattr(menu.curses, "color_pair", lambda n: n << 8)
    monkeypatch.setattr(menu.curses, "wrapper", lambda boot: boot(scr))
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    menu.tui_page("t", "bad\x1b[31mline\x9b0m\nplain")
    drawn = "".join(t for _y, _x, t in scr.drawn)
    assert "\x1b" not in drawn and "\x9b" not in drawn
    assert "bad^[[" + "31mline" in drawn
    assert "plain" in drawn


# --- 2.9.0 (#56): rich text model, HTML adapter, renderer, panels --------------


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("<b>Hello</b> <i>world</i>", "Hello world"),
        ("<a href='x'>one</a> \n <a href='y'>two</a>", "one two"),
        ("<u>underline</u>.", "underline."),
        ("<b>one</b><i>two</i>", "onetwo"),
    ],
)
def test_html_inline_spacing(source, expected):
    doc = richtext.html_to_document(f"<p>{source}</p>")
    assert richtext.render_document(doc, 40, ansi=False) == [expected]


@pytest.mark.parametrize(
    ("source", "first"),
    [
        ("<blockquote>quoted</blockquote>", richtext.Quote),
        ("<ul><li>item</ul>", richtext.ListItem),
        ("<ol><li>item</ol>", richtext.ListItem),
    ],
)
def test_html_text_after_container_starts_a_paragraph(source, first):
    doc = richtext.html_to_document(source + "after")
    assert [type(block) for block in doc.blocks] == [first, richtext.Paragraph]
    assert doc.blocks[1].spans[0].text == "after"


def test_html_nested_quote_restores_outer_quote():
    doc = richtext.html_to_document(
        "<blockquote>outer<blockquote>inner</blockquote>more</blockquote>after"
    )
    assert [type(block) for block in doc.blocks] == [
        richtext.Quote,
        richtext.Quote,
        richtext.Quote,
        richtext.Paragraph,
    ]


def test_html_adapter_allowlist_and_degradation():
    # #56: the semantic allowlist maps to styles and blocks; unknown tags
    # are transparent containers; script/style content drops; attributes
    # never render (links degrade to text, images to alt text).
    doc = richtext.html_to_document(
        "<h2>Title</h2><p><b>bold</b> and <strong>strong</strong>, "
        "<i>it</i>/<em>em</em>, <u>u</u>, <s>s</s>/<del>del</del>, "
        "<code>code</code>.</p>"
        "<ul><li>one</li><li>two</li></ul><ol><li>first</li><li>second</li></ol>"
        "<blockquote>quoted</blockquote><pre>a  b</pre>"
        "<p><a href='http://x'>link text</a><img src='x' alt='alt text'>tail</p>"
        "<script>alert(1)</script><style>.x{}</style><p>after</p>"
    )
    kinds = [type(b).__name__ for b in doc.blocks]
    assert kinds == [
        "Heading",
        "Paragraph",
        "ListItem",
        "ListItem",
        "ListItem",
        "ListItem",
        "Quote",
        "Paragraph",
        "Paragraph",
        "Paragraph",
    ]
    para = doc.blocks[1].spans
    assert richtext.Span("bold", richtext.Style(bold=True)) in para
    assert richtext.Span("em", richtext.Style(italic=True)) in para
    assert richtext.Span("del", richtext.Style(strike=True)) in para
    assert richtext.Span("code", richtext.Style(code=True)) in para
    # Ordered list markers count; bullets stay dashes.
    assert doc.blocks[4].marker == "1." and doc.blocks[5].marker == "2."
    assert doc.blocks[2].marker == "-"
    assert doc.blocks[6].spans[0].text == "quoted"
    # pre keeps interior spaces as one Paragraph with the flag set.
    assert doc.blocks[7].preformatted is True
    assert doc.blocks[7].spans[0].text == "a  b"
    # The link's href never renders; the image degrades to its alt text.
    link_para = "".join(s.text for s in doc.blocks[8].spans)
    assert "link text" in link_para and "href" not in link_para
    assert "alt text" in link_para
    all_text = "".join(s.text for b in doc.blocks for s in b.spans)
    assert "alert(1)" not in all_text and ".x{}" not in all_text
    assert "after" in all_text


def test_html_adapter_nested_styles_entities_and_controls():
    # #56: nested inline tags combine; entities decode; and untrusted
    # control sequences in the markup are neutralized before becoming spans.
    doc = richtext.html_to_document(
        "<p><b><i>both</i></b> &amp; &lt;tag&gt; tail "
        "<span class='x'>unknown ok</span></p><p>x\x1b[31my\x9b2J</p>"
    )
    assert (
        richtext.Span("both", richtext.Style(bold=True, italic=True))
        in doc.blocks[0].spans
    )
    plain = "".join(s.text for s in doc.blocks[0].spans)
    assert "& <tag> tail" in plain and "unknown ok" in plain
    for span in doc.blocks[1].spans:
        assert "\x1b" not in span.text and "\x9b" not in span.text
    assert "^[" in doc.blocks[1].spans[0].text


def test_renderer_wraps_by_cells_and_preserves_unicode():
    # #56: wrapping measures display cells; CJK never splits mid-character;
    # combining marks stay with their base; long words hard-break.
    doc = richtext.Document((richtext.Paragraph((richtext.Span("コンニチハ 世界"),)),))
    lines = richtext.render_document(doc, 8, ansi=False)
    for ln in lines:
        assert menu._cell_width(ln) <= 8
    joined = "".join(lines)
    assert "コンニチハ" in joined and "世界" in joined

    doc2 = richtext.Document(
        (richtext.Paragraph((richtext.Span("e\u0301clair abcdefghij"),)),)
    )
    lines2 = richtext.render_document(doc2, 5, ansi=False)
    assert lines2[0].startswith("e\u0301")  # the mark stays with its base
    # "eclair" overflows width 5 and hard-breaks, so the r wraps alone.
    assert lines2[0] == "e\u0301clai" and lines2[1] == "r"
    assert lines2[2] == "abcde" and lines2[3] == "fghij"


def test_renderer_ansi_resets_and_gates(monkeypatch):
    # #56: styled runs re-emit their codes on wrapped lines with a hard
    # reset after each run; NO_COLOR and a live session both take plain.
    doc = richtext.Document(
        (
            richtext.Paragraph(
                (richtext.Span("aaa bbb ccc", richtext.Style(bold=True)),)
            ),
        )
    )
    lines = richtext.render_document(doc, 7, ansi=True)
    assert len(lines) >= 2
    for ln in lines:
        assert ln.count("\x1b[") == 2 * ln.count("\x1b[0m")
        assert ln.startswith("\x1b[1m")  # style re-emitted, never leaked
    monkeypatch.setenv("NO_COLOR", "1")
    assert not any("\x1b" in ln for ln in richtext.render_document(doc, 7))
    monkeypatch.delenv("NO_COLOR")
    monkeypatch.setattr(menu, "tui_active", lambda: True)
    assert not any("\x1b" in ln for ln in richtext.render_document(doc, 7))


def test_renderer_headings_lists_quotes_and_pre():
    doc = richtext.Document(
        (
            richtext.Heading(2, (richtext.Span("Head"),)),
            richtext.ListItem("-", 0, (richtext.Span("one"),)),
            richtext.ListItem("1.", 1, (richtext.Span("two"),)),
            richtext.Quote((richtext.Span("said"),)),
            richtext.Paragraph((richtext.Span("a\nb"),), preformatted=True),
        )
    )
    lines = richtext.render_document(doc, 20, ansi=False)
    assert lines[0] == "Head"
    assert lines[1] == "- one"
    assert lines[2] == "  1. two"
    assert lines[3] == "> said"
    assert "a" in lines and "b" in lines


def test_panel_golden_and_geometry(monkeypatch):
    # #56: the tiny panel is golden; full panels keep every row one width;
    # the themed glyph table restyles frames like the rest of the library.
    tiny = richtext.panel_lines("T", width=20, ansi=False)
    assert tiny == [
        "  ╔══[ T ]═══════════╗",
        "  ╚══════════════════╝",
    ]
    doc = richtext.Document((richtext.Paragraph((richtext.Span("Hello world"),)),))
    rows = richtext.panel_lines(
        "Book",
        subtitle="Sub",
        body=doc,
        metadata=(("Size", "2.1 MB"),),
        width=40,
        ansi=False,
    )
    assert rows[0] == "  ╔" + "═" * 2 + "[ Book ]" + "═" * 28 + "╗"
    assert rows[-1] == "  ╚" + "═" * 38 + "╝"
    inner = {menu._cell_width(ln[4:-2]) for ln in rows[1:-1]}
    assert inner == {36}
    assert any("Sub" in ln for ln in rows)
    assert any("Hello world" in ln for ln in rows)
    assert any("Size: 2.1 MB" in ln for ln in rows)

    monkeypatch.setattr(menu, "_GLYPHS", {})
    menu.configure_theme(preset="hacker")
    try:
        hacker = richtext.panel_lines("T", width=20, ansi=False)
        assert hacker[0].startswith("  ┏")
    finally:
        menu.configure_theme(preset="default")


def test_panel_ansi_padding_ignores_escape_codes():
    doc = richtext.html_to_document(
        "<p><b>hi</b> <i>there</i> <u>你好</u> <code>x</code></p><p>plain</p>"
    )
    rows = richtext.panel_lines("T", body=doc, width=24, ansi=True)
    plain = [re.sub(r"\x1b\[[0-9;]*m", "", row) for row in rows]
    assert plain == richtext.panel_lines("T", body=doc, width=24, ansi=False)
    assert {menu._cell_width(row) for row in plain} == {26}
    assert any("\x1b[1mhi\x1b[0m" in row for row in rows)


@pytest.mark.parametrize("ansi", [False, True])
def test_panel_wraps_long_subtitle_and_metadata(ansi):
    rows = richtext.panel_lines(
        "T",
        subtitle="标题" * 8,
        metadata=(("LongKey", "A" * 40), ("名字" * 6, "结束")),
        width=20,
        ansi=ansi,
    )
    plain = [re.sub(r"\x1b\[[0-9;]*m", "", row) for row in rows]
    assert {menu._cell_width(row) for row in plain} == {22}
    content = "".join(row[4:-2].strip() for row in plain[1:-1])
    assert (
        content.replace(" ", "")
        == "标题" * 8 + "LongKey:" + "A" * 40 + "名字" * 6 + ":结束"
    )


def test_panel_keeps_fitting_fields_verbatim():
    rows = richtext.panel_lines(
        "T", subtitle="a  b", metadata=(("x", "1  2"),), width=14, ansi=False
    )
    assert rows[1] == "  ║ a  b       ║"
    assert rows[-2] == "  ║ x: 1  2    ║"


@pytest.mark.parametrize("width", [3, 5, 6, 8])
def test_panel_narrow_frame_with_wide_text(width):
    doc = richtext.Document((richtext.Quote((richtext.Span("宽"),)),))
    rows = richtext.panel_lines("T", body=doc, subtitle="中文", width=width, ansi=False)
    assert {menu._cell_width(row) for row in rows} == {max(5, width) + 2}


@pytest.mark.parametrize("width", [5, 6, 7, 8, 12, 20])
def test_panel_narrow_prefix_preserves_fitting_body_text(width):
    # A prefix may be wider than the entire body. Shorten it before
    # wrapping instead of letting it displace the actual content.
    doc = richtext.Document(
        (
            richtext.Quote((richtext.Span("abc", richtext.Style(bold=True)),)),
            richtext.ListItem(
                "123.", 5, (richtext.Span("xyz宽", richtext.Style(italic=True)),)
            ),
        )
    )
    styled = richtext.panel_lines("T", body=doc, width=width, ansi=True)
    plain = [re.sub(r"\x1b\[[0-9;]*m", "", row) for row in styled]
    assert plain == richtext.panel_lines("T", body=doc, width=width, ansi=False)
    assert {menu._cell_width(row) for row in plain} == {width + 2}
    content = "".join(row[4:-2] for row in plain[1:-1])
    assert "".join(ch for ch in content if ch in "abcxyz") == "abcxyz"
    if width >= 6:
        assert "宽" in content
    assert any("\x1b[1m" in row for row in styled)
    assert any("\x1b[3m" in row for row in styled)


def test_document_deep_list_prefix_does_not_overflow_or_hide_text():
    doc = richtext.Document(
        (richtext.ListItem("123.", 11, (richtext.Span("visible 宽"),)),)
    )
    rows = richtext.render_document(doc, width=20, ansi=False)
    assert all(menu._cell_width(row) <= 20 for row in rows)
    assert "visible宽" in "".join(rows).replace(" ", "").replace("123.", "")


@pytest.mark.parametrize("preformatted", [False, True])
def test_panel_expands_tab_whitespace_before_wrapping(preformatted):
    doc = richtext.Document(
        (richtext.Paragraph((richtext.Span("a\tb"),), preformatted=preformatted),)
    )
    rows = richtext.panel_lines("T", body=doc, width=12, ansi=False)
    assert not any("\t" in row for row in rows)
    assert {menu._cell_width(row) for row in rows} == {14}
    assert ("a   b" if preformatted else "a b") in rows[1]


def test_panel_overflow_title_and_narrow_width():
    # #56: a title too wide for the top rail drops to its own centered row
    # and the frame stays intact at narrow widths.
    rows = richtext.panel_lines("A very long panel title indeed", width=16, ansi=False)
    assert len(rows) >= 3
    assert len({len(ln) for ln in rows}) == 1
    assert rows[0] == "  ╔══════════════╗"
    assert any("A very" in ln for ln in rows[1:-1])


def test_panel_untrusted_strings_never_execute(monkeypatch):
    # #56 + #58: titles, subtitles, metadata, and HTML bodies cannot carry
    # terminal controls through the panel.
    doc = richtext.html_to_document("<p>body\x1b[31mtext</p>")
    rows = richtext.panel_lines(
        "T\x9b3m",
        subtitle="s\x1bit",
        body=doc,
        metadata=(("k\x9b", "v\x1b]8;;x\x07"),),
        width=30,
        ansi=True,
    )
    # The library may emit its OWN SGR styling; strip those first, then
    # no control of any kind may remain.
    joined = re.sub(r"\x1b\[[0-9;]*m", "", "\n".join(rows))
    for ctrl in ("\x1b", "\x9b", "\x07"):
        assert ctrl not in joined


def test_print_panel_writes_stdout(capsys):
    richtext.print_panel("T", metadata=(("k", "v"),), width=20, ansi=False)
    out = capsys.readouterr().out
    assert out.startswith("  ╔") and "k: v" in out and out.endswith("╝\n")


# --- 2.11.0 (#60): draw rich text into the session screen -----------------------


class _AttrScr(_FakeScr):
    """The fake screen plus attribute recording; the older ``drawn`` rows
    keep their shape so existing assertions stay untouched."""

    def __init__(self, keys=(), h=24, w=80):
        super().__init__(list(keys), h=h, w=w)
        self.attrs: list[int] = []

    def addstr(self, y, x, text, attr=0):
        super().addstr(y, x, text, attr)
        self.attrs.append(attr)


def _draw(monkeypatch, scr, doc, y=2, x=3, width=40, **kw):
    monkeypatch.setattr(menu.curses, "color_pair", lambda n: n << 8)
    return richtext.draw_document(scr, doc, y, x, width, **kw)


def test_draw_document_attribute_map_and_offsets(monkeypatch):
    # #60: bold -> A_BOLD, underline -> A_UNDERLINE, dim and code -> A_DIM;
    # italic and strike degrade to the bare pair; runs ride the caller's
    # CP_* pair and x advances by display cells.
    scr = _AttrScr()
    doc = richtext.Document(
        (
            richtext.Paragraph(
                (
                    richtext.Span("big", richtext.Style(bold=True)),
                    richtext.Span(" under", richtext.Style(underline=True)),
                    richtext.Span(" soft", richtext.Style(dim=True)),
                    richtext.Span(" code", richtext.Style(code=True)),
                    richtext.Span(" it", richtext.Style(italic=True)),
                    richtext.Span(" gone", richtext.Style(strike=True)),
                    richtext.Span(" end", richtext.Style()),
                )
            ),
        )
    )
    rows = _draw(monkeypatch, scr, doc, pair=menu.CP_HEADER)
    assert rows == 1
    pairs = list(zip(scr.drawn, scr.attrs))
    assert pairs[0] == ((2, 3, "big"), (menu.CP_HEADER << 8) | menu.curses.A_BOLD)
    assert pairs[2][0] == (2, 7, "under")
    assert pairs[2][1] == (menu.CP_HEADER << 8) | menu.curses.A_UNDERLINE
    assert pairs[4][0][2] == "soft"
    assert pairs[4][1] == (menu.CP_HEADER << 8) | menu.curses.A_DIM
    assert pairs[6][0][2] == "code"
    assert pairs[6][1] == (menu.CP_HEADER << 8) | menu.curses.A_DIM
    assert pairs[8][0][2] == "it"
    assert pairs[8][1] == menu.CP_HEADER << 8
    assert pairs[10][0][2] == "gone"
    assert pairs[10][1] == menu.CP_HEADER << 8
    # The default pair is CP_ITEM.
    scr2 = _AttrScr()
    bold_only = richtext.Document(
        (richtext.Paragraph((richtext.Span("x", richtext.Style(bold=True)),)),)
    )
    _draw(monkeypatch, scr2, bold_only, y=0, x=0, width=10)
    assert scr2.attrs[0] == (menu.CP_ITEM << 8) | menu.curses.A_BOLD


def test_draw_document_matches_render_document_breaks(monkeypatch):
    # #60: the curses path shares render_document's wrap math, so the same
    # document at the same width breaks identically; runs join back to the
    # plain renderer's lines and heading runs carry the bold flag.
    doc = richtext.Document(
        (
            richtext.Heading(2, (richtext.Span("The Long Road Home"),)),
            richtext.Paragraph(
                (
                    richtext.Span("wrapped words travel "),
                    richtext.Span("across", richtext.Style(bold=True)),
                    richtext.Span(" lines"),
                )
            ),
            richtext.ListItem("-", 0, (richtext.Span("bullet"),)),
            richtext.Quote((richtext.Span("quoted"),)),
        )
    )
    scr = _AttrScr()
    n = _draw(monkeypatch, scr, doc, y=1, x=0, width=12)
    expected = richtext.render_document(doc, 12, ansi=False)
    by_row: dict[int, list[tuple[int, str]]] = {}
    for yy, xx, text in scr.drawn:
        by_row.setdefault(yy, []).append((xx, text))
    joined = ["".join(t for _x, t in sorted(by_row.get(1 + i, []))) for i in range(n)]
    assert joined == expected
    heading_attrs = [a for (yy, _x, _t), a in zip(scr.drawn, scr.attrs) if yy == 1]
    assert heading_attrs and all(a & menu.curses.A_BOLD for a in heading_attrs)


def test_draw_document_out_of_bounds_safe(monkeypatch):
    # #60: rows past the screen bottom and runs past the right edge ride
    # safe_addstr, which swallows curses.error instead of crashing a live
    # session draw; the row count reflects the document, not the screen.
    scr = _AttrScr(h=3, w=10)

    def guarded(y, x, text, attr=0):
        if y >= scr.h or x + menu._cell_width(text) > scr.w:
            raise menu.curses.error("out of bounds")
        _AttrScr.addstr(scr, y, x, text, attr)

    monkeypatch.setattr(scr, "addstr", guarded)
    doc = richtext.Document(
        (richtext.Paragraph((richtext.Span("w" * 80),), preformatted=True),)
    )
    rows = _draw(monkeypatch, scr, doc, y=1, x=0, width=60)
    assert rows == 2
    assert scr.drawn == []


def test_draw_document_empty_document_draws_nothing(monkeypatch):
    scr = _AttrScr()
    assert _draw(monkeypatch, scr, richtext.Document(), width=20) == 0
    assert scr.drawn == []


# --- 2.10.0 (#57): generic multi-item decision queue ----------------------------


def _boot_queue(monkeypatch, keys, items, h=24, w=80, **kw):
    scr = _FakeScr(keys, h=h, w=w)
    monkeypatch.setattr(menu.curses, "color_pair", lambda n: n << 8)
    monkeypatch.setattr(menu.curses, "wrapper", lambda boot: boot(scr))
    # The one-shot boot's own setup is not under test here: color init and
    # mouse enable need a real curses environment.
    monkeypatch.setattr(menu, "_init_tui_colors", lambda: None)
    monkeypatch.setattr(menu, "_enable_mouse", lambda: None)
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    return scr, review.review_queue("Queue", items, **kw)


def test_queue_reuses_the_open_session(monkeypatch):
    # #61: review_queue used to end in curses.wrapper, whose finally runs
    # endwin() on the LIVE session and leaves it in cooked mode. Through
    # _with_screen the queue draws into the open session, never re-enters
    # the wrapper, and leaves the session's screen active.
    items = [review.ReviewItem("x", "alpha")]
    session = _FakeScr(["c"], h=24, w=80)
    monkeypatch.setattr(menu, "_SCREEN", session)
    monkeypatch.setattr(menu.curses, "color_pair", lambda n: n << 8)

    def no_wrapper(boot):
        raise AssertionError(
            "review_queue re-entered curses.wrapper over a live session"
        )

    monkeypatch.setattr(menu.curses, "wrapper", no_wrapper)
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    res = review.review_queue("Queue", items)
    assert res is not None
    assert [r.id for r in res] == ["x"]
    # The session's screen is still the one review_queue drew into.
    assert menu._SCREEN is session
    assert session.drawn


def test_queue_decide_and_commit(monkeypatch):
    # #57: a/r/d set typed decisions; c commits one ReviewResult per input
    # item, in input order, including untouched rows.
    items = [
        review.ReviewItem("x", "alpha"),
        review.ReviewItem("y", "beta"),
        review.ReviewItem("z", "gamma"),
    ]
    scr, res = _boot_queue(monkeypatch, ["a", "j", "r", "c"], items)
    assert res is not None
    assert [(r.id, r.decision) for r in res] == [
        ("x", review.Decision.ACCEPT),
        ("y", review.Decision.REJECT),
        ("z", review.Decision.PENDING),
    ]
    drawn = "".join(t for _y, _x, t in scr.drawn)
    assert "[a]" in drawn and "[r]" in drawn and "[ ]" in drawn


def test_queue_bulk_targets_visible_only(monkeypatch):
    # #57: capital bulk keys apply to the rows the filter currently shows;
    # hidden filtered rows are never touched.
    items = [
        review.ReviewItem("x", "alpha one"),
        review.ReviewItem("y", "beta two"),
        review.ReviewItem("z", "gamma three"),
    ]
    monkeypatch.setattr(menu, "_tui_prompt_str", lambda label, default: "two")
    scr, res = _boot_queue(monkeypatch, ["/", "A", "c"], items)
    assert res is not None
    assert [(r.id, r.decision) for r in res] == [
        ("x", review.Decision.PENDING),
        ("y", review.Decision.ACCEPT),
        ("z", review.Decision.PENDING),
    ]


def test_queue_cancel_and_empty(monkeypatch):
    items = [review.ReviewItem("x", "alpha")]
    assert _boot_queue(monkeypatch, ["\x1b"], items)[1] is None
    monkeypatch.setattr(menu, "_USE_CURSES", False)
    assert review.review_queue("Q", []) == []


def _queue_frames(monkeypatch, keys, default_id=None):
    frames = []

    def capture(scr):
        frames.append("\n".join(text for _, _, text in scr.drawn))
        scr.drawn.clear()

    monkeypatch.setattr(_FakeScr, "refresh", capture)
    items = [review.ReviewItem(f"id{i}", f"Row {i}") for i in range(30)]
    lines = "\n".join(f"Line {i:02d}" for i in range(40))
    items[20].detail = lines
    items[20].diff = review.DiffView("old", lines)
    _boot_queue(monkeypatch, [*keys, "q"], items, h=12, w=80, default_id=default_id)
    return frames


@pytest.mark.parametrize(
    "keys, default_id",
    [
        ([menu.curses.KEY_END], None),
        (["j"] * 29, None),
        ([menu.curses.KEY_NPAGE] * 4, None),
        ([], "id29"),
    ],
)
def test_queue_keeps_selection_visible(monkeypatch, keys, default_id):
    frames = _queue_frames(monkeypatch, keys, default_id)
    assert ">[ ] Row 29" in frames[-1]


@pytest.mark.parametrize("pane", ["v", "\t"])
def test_queue_scrolls_pane_without_moving_selection(monkeypatch, pane):
    c = menu.curses
    keys = [pane, c.KEY_DOWN, "j", c.KEY_NPAGE, c.KEY_END]
    keys += [c.KEY_UP, "k", c.KEY_PPAGE, c.KEY_HOME, pane]
    frames = _queue_frames(monkeypatch, keys, "id20")
    bottom = [
        max(map(int, re.findall(r"Line (\d+)", frame)), default=-1)
        for frame in frames[1:-1]
    ]
    assert 0 <= bottom[0] < bottom[1] < bottom[2] < bottom[3] < bottom[4] == 39
    assert 39 > bottom[5] > bottom[6] > bottom[7] > bottom[8] == bottom[0]
    assert ">[ ] Row 20" in frames[-1]


def test_queue_switching_pane_or_layout_resets_scroll(monkeypatch):
    end = menu.curses.KEY_END
    frames = _queue_frames(monkeypatch, ["v", end, "\t", end, "s"], "id20")
    assert "Line 39" in frames[2] and "Line 39" in frames[4]
    assert "+Line 00" in frames[3]
    assert "| Line 00" in frames[5]


def test_queue_default_id_and_sort_key(monkeypatch):
    items = [
        review.ReviewItem("x", "bbb"),
        review.ReviewItem("y", "aaa"),
        review.ReviewItem("z", "ccc"),
    ]
    # default_id starts the cursor on y: the first a hits y, not x.
    scr, res = _boot_queue(monkeypatch, ["a", "c"], items, default_id="y")
    assert res is not None
    assert {r.id: r.decision for r in res}["y"] == review.Decision.ACCEPT
    assert {r.id: r.decision for r in res}["x"] == review.Decision.PENDING
    # sort_key orders the rows before the loop: the sorted-first row shows
    # in the top viewport slot.
    scr2, res2 = _boot_queue(
        monkeypatch, ["a", "c"], items, sort_key=lambda it: it.label
    )
    drawn = [t for _y, _x, t in scr2.drawn]
    assert any(t.strip().startswith(">") and "aaa" in t for t in drawn)
    assert res2 is not None
    assert [r.id for r in res2] == ["x", "y", "z"]
    assert {r.id: r.decision for r in res2}["y"] == review.Decision.ACCEPT


def test_queue_fallback_sorts_only_the_display(monkeypatch, capsys):
    items = [review.ReviewItem("x", "bbb"), review.ReviewItem("y", "aaa")]
    monkeypatch.setattr(menu, "_USE_CURSES", False)
    commands = iter(["a 1", "c"])
    monkeypatch.setattr(builtins, "input", lambda prompt: next(commands))
    result = review.review_queue(
        "Queue", items, sort_key=lambda it: it.label, default_id="x"
    )
    output = capsys.readouterr().out
    assert "1. [ ] aaa" in output and ">2. [ ] bbb" in output
    assert result == [
        review.ReviewResult("x", review.Decision.PENDING),
        review.ReviewResult("y", review.Decision.ACCEPT),
    ]


def test_queue_rejects_duplicate_ids_before_prompting(monkeypatch):
    monkeypatch.setattr(menu, "_USE_CURSES", False)
    monkeypatch.setattr(builtins, "input", lambda prompt: "c")
    with pytest.raises(ValueError, match="unique"):
        review.review_queue("Q", [review.ReviewItem("x", s) for s in ("a", "b")])


def test_queue_fits_wide_text_to_screen_cells(monkeypatch):
    class StrictScreen(_FakeScr):
        def addstr(self, y, x, text, attr=0):
            assert x + core._cell_width(text) <= self.w
            super().addstr(y, x, text, attr)

    text = "日本語" * 12
    item = review.ReviewItem(
        "x", text, detail=text, diff=review.DiffView("old", text, filename=text)
    )
    screen = StrictScreen(["v", "\t", "q"], w=20)
    monkeypatch.setattr(menu.curses, "color_pair", lambda n: n << 8)
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    monkeypatch.setattr(menu, "_with_screen", lambda run: run(screen))
    assert review.review_queue(text, [item]) is None
    drawn = [line for _, _, line in screen.drawn]
    assert any(">[ ] 日本語" in line for line in drawn)
    assert any(x == 1 and line.startswith("+日本語") for _, x, line in screen.drawn)


def test_queue_side_by_side_pads_and_clips_by_cells():
    wide = "界" * 30
    view = review.DiffView(
        f"{wide}\nsame\n短", "new\nsame\n" + "新" * 30, filename=wide
    )
    rows = review._diff_lines(view, side_by_side=True, width=47)
    assert all(core._cell_width(row) <= 47 for row in rows)
    first, second = [row for row in rows if "|" in row]
    assert "界" in first and "新" in second
    assert core._cell_width(first.split("|")[0]) == core._cell_width(
        second.split("|")[0]
    )


def test_queue_curses_failure_keeps_decisions(monkeypatch):
    items = [review.ReviewItem("x", "first"), review.ReviewItem("y", "second")]
    screen = _FakeScr(["r"])

    def read_key():
        if (key := next(screen.keys, None)) is None:
            raise menu.curses.error("screen lost")
        return key

    monkeypatch.setattr(screen, "get_wch", read_key)
    monkeypatch.setattr(menu.curses, "color_pair", lambda n: n << 8)
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    monkeypatch.setattr(menu, "_with_screen", lambda run: run(screen))
    monkeypatch.setattr(menu, "close_screen", lambda: None)
    monkeypatch.setattr(builtins, "input", lambda prompt: "c")
    assert review.review_queue("Q", items, default_id="y") == [
        review.ReviewResult("x", review.Decision.PENDING),
        review.ReviewResult("y", review.Decision.REJECT),
    ]
    assert not menu._USE_CURSES


def test_queue_curses_loss_preserves_filter_and_selection(monkeypatch, capsys):
    items = [
        review.ReviewItem("x", "hidden"),
        review.ReviewItem("y", "match one"),
        review.ReviewItem("z", "match two"),
    ]
    screen = _FakeScr(["/", "j"])

    def read_key():
        if (key := next(screen.keys, None)) is None:
            raise menu.curses.error("screen lost")
        return key

    monkeypatch.setattr(screen, "get_wch", read_key)
    monkeypatch.setattr(menu.curses, "color_pair", lambda n: n << 8)
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    monkeypatch.setattr(menu, "_with_screen", lambda run: run(screen))
    monkeypatch.setattr(menu, "_tui_prompt_str", lambda label, default: "match")
    monkeypatch.setattr(menu, "close_screen", lambda: None)
    commands = iter(["A", "c"])
    monkeypatch.setattr(builtins, "input", lambda prompt: next(commands))
    result = review.review_queue("Q", items)
    output = capsys.readouterr().out
    assert "hidden" not in output
    assert ">2. [ ] match two" in output
    assert result == [
        review.ReviewResult("x", review.Decision.PENDING),
        review.ReviewResult("y", review.Decision.ACCEPT),
        review.ReviewResult("z", review.Decision.ACCEPT),
    ]


@pytest.mark.parametrize("query, expected", [("missing", False), ("match", True)])
def test_queue_curses_loss_keeps_bulk_scope(monkeypatch, query, expected):
    screen = _FakeScr(["/"])

    def read_key():
        if (key := next(screen.keys, None)) is None:
            raise menu.curses.error("screen lost")
        return key

    monkeypatch.setattr(screen, "get_wch", read_key)
    monkeypatch.setattr(menu.curses, "color_pair", lambda n: n << 8)
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    monkeypatch.setattr(menu, "_with_screen", lambda run: run(screen))
    monkeypatch.setattr(menu, "_tui_prompt_str", lambda label, default: query)
    monkeypatch.setattr(menu, "close_screen", lambda: None)
    commands = iter(["A", "c"])
    monkeypatch.setattr(builtins, "input", lambda prompt: next(commands))
    assert review.review_queue("Q", [review.ReviewItem("x", "match")]) == [
        review.ReviewResult(
            "x", review.Decision.ACCEPT if expected else review.Decision.PENDING
        )
    ]


def test_queue_curses_loss_preserves_diff_layout(monkeypatch, capsys):
    screen = _FakeScr(["s"])

    def read_key():
        if (key := next(screen.keys, None)) is None:
            raise menu.curses.error("screen lost")
        return key

    monkeypatch.setattr(screen, "get_wch", read_key)
    monkeypatch.setattr(menu.curses, "color_pair", lambda n: n << 8)
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    monkeypatch.setattr(menu, "_with_screen", lambda run: run(screen))
    monkeypatch.setattr(menu, "close_screen", lambda: None)
    commands = iter(["diff 1", "c"])
    monkeypatch.setattr(builtins, "input", lambda prompt: next(commands))
    item = review.ReviewItem("x", "first", diff=review.DiffView("old", "new"))
    assert review.review_queue("Q", [item]) is not None
    assert "| new" in capsys.readouterr().out


def test_queue_curses_loss_sanitizes_diff_filename(monkeypatch, capsys):
    item = review.ReviewItem(
        "x", "first", diff=review.DiffView("old", "new", filename="bad\x1b[31m.txt")
    )
    monkeypatch.setattr(menu.curses, "color_pair", lambda n: n << 8)
    monkeypatch.setattr(menu, "_USE_CURSES", True)

    def fail(run):
        raise menu.curses.error("screen lost")

    monkeypatch.setattr(menu, "_with_screen", fail)
    monkeypatch.setattr(menu, "close_screen", lambda: None)
    commands = iter(["diff 1", "c"])
    monkeypatch.setattr(builtins, "input", lambda prompt: next(commands))
    assert review.review_queue("Q", [item]) is not None
    assert "\x1b" not in capsys.readouterr().out


def test_queue_detail_and_diff_panes(monkeypatch):
    # #57: v opens the detail pane (rich or plain), Tab opens the diff pane
    # (unified by default), s flips a wide diff to side-by-side columns.
    doc = richtext.Document((richtext.Paragraph((richtext.Span("rich detail"),)),))
    items = [
        review.ReviewItem("x", "with detail", detail=doc),
        review.ReviewItem("y", "with diff", detail="plain detail"),
        review.ReviewItem(
            "z",
            "edited",
            diff=review.DiffView("old line\nshared", "new line\nshared", "f.txt"),
        ),
    ]
    scr, res = _boot_queue(monkeypatch, ["v", "q"], items)
    drawn = "".join(t for _y, _x, t in scr.drawn)
    assert "rich detail" in drawn
    scr1, _res1 = _boot_queue(monkeypatch, ["j", "v", "q"], items)
    assert "plain detail" in "".join(t for _y, _x, t in scr1.drawn)
    scr2, res2 = _boot_queue(monkeypatch, ["j", "j", "\t", "q"], items)
    drawn2 = "".join(t for _y, _x, t in scr2.drawn)
    assert "-old line" in drawn2 and "+new line" in drawn2 and "shared" in drawn2
    scr3, _res3 = _boot_queue(monkeypatch, ["j", "j", "\t", "s", "q"], items)
    drawn3 = "".join(t for _y, _x, t in scr3.drawn)
    assert "|" in drawn3 and "old line" in drawn3
    scr4, _res4 = _boot_queue(monkeypatch, ["v", "q"], items)  # no detail on x
    scr5, _res5 = _boot_queue(monkeypatch, ["\t", "q"], items)
    assert "(no diff for this row)" in "".join(t for _y, _x, t in scr5.drawn)


def test_queue_narrow_diff_falls_back_to_unified(monkeypatch):
    # #57: side-by-side needs two 20-cell columns; a narrow terminal gets
    # unified even when s is pressed.
    items = [
        review.ReviewItem(
            "z",
            "edited",
            diff=review.DiffView("old", "new"),
        ),
    ]
    scr, _res = _boot_queue(monkeypatch, ["\t", "s", "q"], items, w=40)
    drawn = "".join(t for _y, _x, t in scr.drawn)
    assert "-old" in drawn and "+new" in drawn


def test_queue_untrusted_text_never_executes(monkeypatch):
    # #57 + #58: labels, details, and diff content carry no live controls.
    items = [
        review.ReviewItem("x", "bad\x1b[31mlabel\x9b2J"),
        review.ReviewItem("y", "diffy", diff=review.DiffView("o\x9bld", "n\x1bnew")),
    ]
    monkeypatch.setattr(menu, "_tui_prompt_str", lambda label, default: "")
    # Labels drop controls outright (#58 convention); diff content renders
    # them as caret pictures, so the diff pane is where "^[" shows up.
    scr, _res = _boot_queue(monkeypatch, ["/", "j", "\t", "q"], items)
    drawn = "".join(t for _y, _x, t in scr.drawn)
    assert "\x1b" not in drawn and "\x9b" not in drawn
    assert "bad[31mlabel2J" in drawn  # dropped controls, frame-safe label
    assert "^[" in drawn  # caret pictures in the diff pane


def test_queue_fallback_commands(monkeypatch, capsys):
    # #57: the text fallback runs the same semantics as a command loop:
    # decide, filter, bulk visible, commit, cancel.
    items = [
        review.ReviewItem("x", "alpha one"),
        review.ReviewItem("y", "beta two"),
        review.ReviewItem("z", "gamma three"),
    ]
    monkeypatch.setattr(menu, "_USE_CURSES", False)
    commands = iter(["a 1", "f two", "R", "f", "c"])
    monkeypatch.setattr(builtins, "input", lambda prompt="": next(commands))
    res = review.review_queue("Queue title", items)
    assert res is not None
    assert [(r.id, r.decision) for r in res] == [
        ("x", review.Decision.ACCEPT),
        ("y", review.Decision.REJECT),
        ("z", review.Decision.PENDING),
    ]
    out = capsys.readouterr().out
    assert "Queue title" in out and "[a]" in out

    commands = iter(["q"])
    monkeypatch.setattr(builtins, "input", lambda prompt="": next(commands))
    assert review.review_queue("Q", items) is None


# --- 2.12.0 (#59): optional Kitty graphics placement -----------------------------


def _graphics_enabled(monkeypatch):
    from vir_tui import graphics

    monkeypatch.setenv("VIR_TUI_IMAGES", "1")
    monkeypatch.setattr(graphics, "_stdout_is_tty", lambda: True)
    monkeypatch.setattr(menu, "tui_active", lambda: False)


@pytest.mark.parametrize("stream", [None, object()])
def test_images_without_a_stdout_descriptor(monkeypatch, stream):
    from vir_tui import graphics

    monkeypatch.setenv("VIR_TUI_IMAGES", "1")
    monkeypatch.setattr(sys, "stdout", stream)
    assert graphics.images_enabled() is False
    assert graphics.place_image(b"x", columns=1, rows=1) is None


@pytest.mark.parametrize("descriptor", [None, 1 << 80])
def test_graphics_invalid_stdout_descriptor_degrades(monkeypatch, descriptor):
    from vir_tui import graphics

    class InvalidStream:
        def fileno(self):
            return descriptor

    monkeypatch.setenv("VIR_TUI_IMAGES", "1")
    monkeypatch.setattr(sys, "stdout", InvalidStream())
    assert graphics.images_enabled() is False


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("wire_format", [100.0, 32.0])
def test_graphics_format_code_is_integral(monkeypatch, capsys, enabled, wire_format):
    from vir_tui import graphics

    monkeypatch.setattr(graphics, "images_enabled", lambda: enabled)
    for place in (
        graphics.place_image,
        graphics.place_image_block,
        graphics._place_image_beside,
        graphics.transmit_image_placeholders,
    ):
        extra = {"col_offset": 1} if place is graphics._place_image_beside else {}
        with pytest.raises(ValueError):
            place(
                b"xxxx",
                columns=1,
                rows=1,
                format=wire_format,
                pixel_size=(1, 1),
                **extra,
            )
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("bad", [True, False, 0, -1, 1.5])
def test_graphics_validate_dimensions_before_writing(monkeypatch, capsys, enabled, bad):
    from vir_tui import graphics

    monkeypatch.setattr(graphics, "images_enabled", lambda: enabled)
    for place in (
        graphics.place_image,
        graphics.place_image_block,
        graphics._place_image_beside,
        graphics.transmit_image_placeholders,
    ):
        extra = {"col_offset": 1} if place is graphics._place_image_beside else {}
        with pytest.raises(ValueError):
            place(b"x", columns=bad, rows=1, **extra)
        with pytest.raises(ValueError):
            place(b"x", columns=1, rows=bad, **extra)
        with pytest.raises(ValueError):
            place(b"x", columns=1, rows=1, pixel_size=(1, bad), **extra)
        for size in ((bad, 1), (1, bad)):
            with pytest.raises(ValueError):
                place(b"x", columns=1, rows=1, format=32, pixel_size=size, **extra)
    with pytest.raises(ValueError):
        graphics._reserve_rows(bad)
    with pytest.raises(ValueError):
        graphics._place_image_beside(b"x", columns=1, rows=1, col_offset=bad)
    with pytest.raises(ValueError):
        graphics.placeholder_lines(bad, 1, 1)
    with pytest.raises(ValueError):
        graphics.placeholder_lines(1, bad, 1)
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("image_id", [True, False, 0, -1, 1.5, 0x1000000])
def test_graphics_reject_invalid_image_ids(monkeypatch, capsys, enabled, image_id):
    from vir_tui import graphics

    monkeypatch.setattr(graphics, "images_enabled", lambda: enabled)
    with pytest.raises(ValueError):
        graphics.placeholder_lines(1, 1, image_id)
    with pytest.raises(ValueError):
        graphics.delete_image(image_id)
    assert capsys.readouterr().out == ""


def test_placeholder_rgb_and_later_rows(monkeypatch):
    from vir_tui import graphics

    _graphics_enabled(monkeypatch)
    grid = graphics.placeholder_lines(2, 9, 0x123456)
    assert grid[7] == "\x1b[38;2;18;52;86m\U0010eeee\u033f\U0010eeee\x1b[39m"
    assert grid[8] == "\x1b[38;2;18;52;86m\U0010eeee\u0346\U0010eeee\x1b[39m"
    white = graphics.placeholder_lines(1, 1, 0xFFFFFF)
    assert white == ["\x1b[38;2;255;255;255m\U0010eeee\u0305\x1b[39m"]


def test_place_image_chunks_and_pairs_with_delete(monkeypatch, capsys):
    from vir_tui import graphics

    _graphics_enabled(monkeypatch)
    image_id = graphics.place_image(b"JPEG!" * 2000, columns=20, rows=6)
    assert image_id >= 1  # urandom-seeded per process (2026-12-28 id reuse fix)
    stream = capsys.readouterr().out
    # The APC wraps every chunk (the head carries the geometry and id),
    # and only the last chunk closes the continuation: 10000 source
    # bytes are 13336 base64 chars, ceil(13336/4096) = 4 chunks.
    assert stream.count("\x1b_G") == 4
    assert f"i={image_id}" in stream and "c=20" in stream and "r=6" in stream
    # No empty control fields: ",," made Ghostty reject the whole
    # transmission silently under q=2 (live smoke 2026-12-28).
    assert ",," not in stream
    # The head control carries q=2 (continuations ride the head's
    # settings): an unread ACK would echo into the shell after the
    # process exits (observed live 2026-12-28).
    assert "q=2" in stream
    assert "m=1;" in stream and "m=0;" in stream
    graphics.delete_image(image_id)
    tail = capsys.readouterr().out
    assert f"a=d,d=i,i={image_id}" in tail
    graphics.delete_all_images()
    assert "a=d,d=A" in capsys.readouterr().out


def test_place_image_carries_the_declared_format(monkeypatch, capsys):
    from vir_tui import graphics

    _graphics_enabled(monkeypatch)
    image_id = graphics.place_image(b"\x89PNG-bytes", columns=10, rows=4, format=100)
    assert image_id is not None
    stream = capsys.readouterr().out
    assert "f=100" in stream
    graphics.delete_image(image_id)
    for bad in (0, 1, 200):
        try:
            graphics.place_image(b"x", columns=1, rows=1, format=bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"format {bad} must refuse")


def test_place_image_block_reserves_and_places(monkeypatch, capsys):
    # The dance (2026-12-28 live smoke): newlines first, DECSC, CUU, the
    # placement, DECRC -- the host prints its card at the block's end
    # without ever touching cursor codes itself.
    from vir_tui import graphics

    _graphics_enabled(monkeypatch)
    image_id = graphics.place_image_block(b"PNG!", columns=26, rows=20, format=100)
    assert image_id >= 1
    stream = capsys.readouterr().out
    assert stream.startswith("\n" * 20)
    assert "\x1b7" in stream and "\x1b[20A" in stream and "\x1b8" in stream
    assert "a=T," in stream and "f=100,c=26,r=20,q=2" in stream
    assert ",," not in stream


def test_reserve_rows_scrolls_and_marks(monkeypatch, capsys):
    from vir_tui import graphics

    _graphics_enabled(monkeypatch)
    graphics._reserve_rows(20)
    stream = capsys.readouterr().out
    assert stream.startswith("\n" * 20)
    assert stream.endswith("\x1b7")
    # Disabled images: balanced no-op.
    monkeypatch.setenv("VIR_TUI_IMAGES", "0")
    graphics._reserve_rows(20)
    assert capsys.readouterr().out == ""


def test_mark_and_beside_place_in_the_margin(monkeypatch, capsys):
    # The beside layout: mark before the text prints, restore + CUF +
    # C=1-pinned placement after, so the host's cursor never leaves its
    # own text.
    from vir_tui import graphics

    _graphics_enabled(monkeypatch)
    graphics._mark_cursor()
    mark = capsys.readouterr().out
    assert mark == "\x1b7"
    image_id = graphics._place_image_beside(
        b"PNG!", columns=26, rows=20, col_offset=42, format=100
    )
    assert image_id >= 1
    stream = capsys.readouterr().out
    assert stream.startswith("\x1b8\x1b[42C")
    assert "a=T," in stream and "C=1," in stream
    assert "c=26,r=20" in stream
    # Disabled images: both calls are balanced no-ops.
    monkeypatch.setenv("VIR_TUI_IMAGES", "0")
    graphics._mark_cursor()
    graphics._place_image_beside(b"PNG!", columns=1, rows=1, col_offset=1)
    assert capsys.readouterr().out == ""


def test_transmit_placeholders_and_grid(monkeypatch, capsys):
    # U=1 placeholder mode: the transmission carries U=1 + c/r + q=2 and
    # no display; the grid lines carry the image id in SGR fg with the
    # row diacritic on each row's first cell (2026-12-28 beside-layout
    # rebuild: placeholders flow with text, no cursor dances).
    from vir_tui import graphics

    _graphics_enabled(monkeypatch)
    image_id = graphics.transmit_image_placeholders(
        b"PNG!", columns=26, rows=20, format=100
    )
    assert image_id >= 1  # the module-wide id counter, not per-test
    stream = capsys.readouterr().out
    assert "a=T," in stream and "U=1," in stream
    assert "c=26,r=20" in stream
    assert "C=" not in stream  # no cursor pinning in placeholder mode
    grid = graphics.placeholder_lines(26, 20, image_id)
    assert len(grid) == 20
    assert all(chr(0x10EEEE) in line for line in grid)
    assert "\x1b[38;2;" in grid[0]  # the id in 24-bit SGR fg
    # Row diacritics are kitty's real table indexed by row -- NOT a
    # cycling stub (the 7-char stub made rows 8+ re-render rows 1-7,
    # live smoke 2026-12-28: the cover came out a corrupted strip).
    assert chr(0x0305) in grid[0]
    assert chr(0x030D) in grid[1]
    assert chr(0x030E) in grid[2]
    with pytest.raises(ValueError):  # past the table's 297-row reach
        graphics.transmit_image_placeholders(b"PNG!", columns=26, rows=298)
    with pytest.raises(ValueError):
        graphics.placeholder_lines(26, 298, image_id)


def test_placeholders_disabled_are_balanced_nones(monkeypatch, capsys):
    from vir_tui import graphics

    monkeypatch.delenv("VIR_TUI_IMAGES", raising=False)
    monkeypatch.setattr(graphics, "_stdout_is_tty", lambda: True)
    monkeypatch.setattr(menu, "tui_active", lambda: False)
    assert graphics.transmit_image_placeholders(b"PNG!", columns=2, rows=2) is None
    assert graphics.placeholder_lines(2, 2, 1) == []
    assert capsys.readouterr().out == ""


def test_place_image_png_omits_pixel_fields_and_32_requires_them(monkeypatch, capsys):
    # Live smoke 2026-12-28: a payload byte count in the protocol's `s`
    # field (pixel width) blew the cover up to the full screen. PNG
    # carries no pixel fields at all; raw RGBA requires pixel_size.
    from vir_tui import graphics

    _graphics_enabled(monkeypatch)
    image_id = graphics.place_image(b"\x89PNG-bytes", columns=24, rows=36, format=100)
    assert image_id is not None
    stream = capsys.readouterr().out
    assert "a=T," in stream and "f=100,c=24,r=36,q=2" in stream
    assert "s=" not in stream and "h=" not in stream and "v=" not in stream

    try:
        graphics.place_image(b"\x00" * 16, columns=2, rows=2, format=32)
    except ValueError as exc:
        assert "pixel_size" in str(exc)
    else:
        raise AssertionError("format=32 without pixel_size must refuse")

    image_id = graphics.place_image(
        b"\x00" * 16, columns=2, rows=2, format=32, pixel_size=(2, 2)
    )
    assert image_id is not None
    stream = capsys.readouterr().out
    # The height key is v; h is the crop height per the protocol.
    assert "s=2,v=2," in stream


def test_place_image_bounds_are_host_bug_errors():
    from vir_tui import graphics

    for payload, columns, rows in (
        (b"", 2, 2),
        (b"x" * (graphics.MAX_PAYLOAD_BYTES + 1), 2, 2),
        (b"x", 0, 2),
        (b"x", 2, 0),
    ):
        try:
            graphics.place_image(payload, columns=columns, rows=rows)
        except ValueError:
            pass
        else:
            raise AssertionError(
                f"expected ValueError for {(columns, rows, len(payload))}"
            )


def test_images_default_off_and_explicit_disable_overrides(monkeypatch, capsys):
    from vir_tui import graphics

    monkeypatch.delenv("VIR_TUI_IMAGES", raising=False)
    monkeypatch.setattr(graphics, "_stdout_is_tty", lambda: True)
    monkeypatch.setattr(menu, "tui_active", lambda: False)
    assert graphics.images_enabled() is False
    assert graphics.place_image(b"x", columns=1, rows=1) is None
    assert capsys.readouterr().out == ""

    monkeypatch.setenv("VIR_TUI_IMAGES", "0")
    assert graphics.images_enabled() is False
    assert graphics.place_image(b"x", columns=1, rows=1) is None
    assert capsys.readouterr().out == ""


def test_images_fall_back_for_pipes_and_curses_sessions(monkeypatch, capsys):
    from vir_tui import graphics

    monkeypatch.setenv("VIR_TUI_IMAGES", "1")
    monkeypatch.setattr(graphics, "_stdout_is_tty", lambda: False)
    monkeypatch.setattr(menu, "tui_active", lambda: False)
    assert graphics.images_enabled() is False

    monkeypatch.setattr(graphics, "_stdout_is_tty", lambda: True)
    monkeypatch.setattr(menu, "tui_active", lambda: True)
    assert graphics.images_enabled() is False
    assert graphics.place_image(b"x", columns=1, rows=1) is None
    assert capsys.readouterr().out == ""


# --- 2.15.0: a host may turn images on in known terminals ------------------------


@pytest.fixture
def auto_images(monkeypatch):
    from vir_tui import graphics

    for name in ("VIR_TUI_IMAGES", *graphics._BETWEEN):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TERM", "xterm-kitty")
    monkeypatch.setattr(graphics, "_stdout_is_tty", lambda: True)
    monkeypatch.setattr(graphics.menu, "tui_active", lambda: False)
    monkeypatch.setattr(graphics, "_auto", False)
    vir_tui.configure_images(auto=True)
    return graphics


@pytest.mark.parametrize("term", ["xterm-kitty", "xterm-ghostty"])
def test_auto_images_reach_every_entry_point(auto_images, monkeypatch, capsys, term):
    monkeypatch.setenv("TERM", term)
    assert auto_images.images_enabled() is True
    image_id = auto_images.transmit_image_placeholders(b"PNG!", columns=2, rows=2)
    assert len(auto_images.placeholder_lines(2, 2, image_id)) == 2
    assert auto_images.place_image(b"PNG!", columns=1, rows=1)
    auto_images.delete_image(image_id)
    assert f"a=d,d=i,i={image_id}" in capsys.readouterr().out


@pytest.mark.parametrize(
    "term", ["xterm-256color", "dumb", "", "tmux-256color", "xterm-kitty-direct", None]
)
def test_auto_images_need_a_known_terminal(auto_images, monkeypatch, capsys, term):
    if term is None:
        monkeypatch.delenv("TERM")
    else:
        monkeypatch.setenv("TERM", term)
    assert auto_images.images_enabled() is False
    assert auto_images.place_image(b"PNG!", columns=1, rows=1) is None
    assert capsys.readouterr().out == ""
    monkeypatch.setenv("VIR_TUI_IMAGES", "1")
    assert auto_images.images_enabled() is True


@pytest.mark.parametrize(
    "name",
    ["TMUX", "STY", "ZELLIJ", "SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY", "CI"],
)
def test_auto_images_stop_at_anything_between(auto_images, monkeypatch, name):
    monkeypatch.setenv(name, "1")
    assert auto_images.images_enabled() is False
    monkeypatch.setenv("VIR_TUI_IMAGES", "1")
    assert auto_images.images_enabled() is True


@pytest.mark.parametrize("value", ["0", "off", "no", "false", "", "maybe"])
def test_a_set_variable_beats_auto_images(auto_images, monkeypatch, value):
    monkeypatch.setenv("VIR_TUI_IMAGES", value)
    assert auto_images.images_enabled() is False


def test_auto_images_keep_the_other_gates(auto_images, monkeypatch):
    monkeypatch.setattr(auto_images.menu, "tui_active", lambda: True)
    assert auto_images.images_enabled() is False
    monkeypatch.setattr(auto_images.menu, "tui_active", lambda: False)
    monkeypatch.setattr(auto_images, "_stdout_is_tty", lambda: False)
    assert auto_images.images_enabled() is False


def test_images_stay_off_until_the_host_asks(auto_images):
    vir_tui.configure_images(auto=False)
    assert auto_images.images_enabled() is False
    for bad in (1, None, "yes"):
        with pytest.raises(TypeError):
            vir_tui.configure_images(auto=bad)
    assert auto_images.images_enabled() is False


# --- Untrusted text on the notice and prompt paths (#77) ------------------------------

_HOSTILE = "bad\x1b[31mred\x9b2J\x07\x7f"


def _raw_controls(text, allowed="\n"):
    return [
        ch
        for ch in text
        if (ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F) and ch not in allowed
    ]


def test_text_notices_neutralize_controls(monkeypatch, capsys):
    monkeypatch.setattr(menu, "_USE_CURSES", False)
    menu.flash(_HOSTILE + "\nnext")
    out = capsys.readouterr().out
    assert not _raw_controls(out)
    assert out == "  bad[31mred2J next\n"
    # notify keeps its line breaks, like the pager it stands in for.
    menu.notify(_HOSTILE + "\nnext")
    out = capsys.readouterr().out
    assert not _raw_controls(out)
    assert out == "  bad^[[31mred^[2J^G^?\nnext\n"
    menu.notify("日本 café")
    assert capsys.readouterr().out == "  日本 café\n"


def test_flash_neutralizes_controls_when_curses_dies(monkeypatch, capsys):
    monkeypatch.setattr(menu, "_USE_CURSES", True)

    def dead(_run):
        raise menu.curses.error("gone")

    monkeypatch.setattr(menu, "_with_screen", dead)
    menu.flash(_HOSTILE)
    assert not _raw_controls(capsys.readouterr().out)


def test_text_prompt_neutralizes_label_and_default(monkeypatch):
    monkeypatch.setattr(menu, "_USE_CURSES", False)
    prompts = []
    monkeypatch.setattr(builtins, "input", lambda p: prompts.append(p) or "")
    # Only the display changes: bare Enter still returns the exact default.
    assert menu._prompt_str(_HOSTILE, _HOSTILE + "\n") == _HOSTILE + "\n"
    assert not _raw_controls(prompts[0], allowed="")
    assert "[bad^[[31mred^[2J^G^?^J]" in prompts[0]


def test_curses_prompt_and_menu_hints_draw_no_controls(monkeypatch, one_shot_screen):
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    value = _HOSTILE + "\tend"
    one_shot_screen.keys = iter([menu.curses.KEY_LEFT, "\r"])
    assert menu._tui_prompt_str("T", value) == value
    text, cursor = _prompt_field(one_shot_screen)
    assert text[cursor] == "d"  # two-cell pictures keep the cursor aligned
    one_shot_screen.keys = iter(["q"])
    menu._tui_select("T", [("", ["one"])], hints=_HOSTILE)
    assert any("bad[31mred2J" in t for _y, _x, t in one_shot_screen.drawn)
    assert not [t for _y, _x, t in one_shot_screen.drawn if _raw_controls(t, "")]


def test_review_diff_header_and_fallback_title_neutralize_controls(capsys):
    view = review.DiffView("a", "b", filename=_HOSTILE + "\n")
    for side_by_side in (False, True):
        lines = review._diff_lines(view, side_by_side=side_by_side, width=80)
        assert not _raw_controls(lines[0], allowed="")
    row = review.ReviewItem("x", "ok")
    review._print_fallback_list(_HOSTILE, [row], {"x": review.Decision.PENDING}, 0)
    assert not _raw_controls(capsys.readouterr().out)


# --- One image wire path, recovery, and the deprecated helpers -------------------------


def _expected_wire(payload, image_id, fields, tail):
    """The byte-exact transmission, chunked at 4096 base64 characters."""
    encoded = base64.b64encode(payload).decode("ascii")
    chunks = [encoded[i : i + 4096] for i in range(0, len(encoded), 4096)]
    more = [int(i + 1 < len(chunks)) for i in range(len(chunks))]
    wire = f"\x1b_Ga=T,{fields.format(i=image_id)}{tail},q=2,m={more[0]};"
    wire += chunks[0] + "\x1b\\"
    for flag, chunk in zip(more[1:], chunks[1:]):
        wire += f"\x1b_Gm={flag};{chunk}\x1b\\"
    return wire


@pytest.mark.parametrize("payload", [b"PNG!", bytes(range(256)) * 40])
def test_image_wire_format_is_byte_exact(monkeypatch, capsys, payload):
    # Placeholders and placements share one emitter (#92); U=1 is the only
    # difference between them.
    from vir_tui import graphics

    _graphics_enabled(monkeypatch)
    size = {"columns": 26, "rows": 20}
    image_id = graphics.transmit_image_placeholders(payload, **size)
    assert capsys.readouterr().out == _expected_wire(
        payload, image_id, "U=1,i={i},f=100,", "c=26,r=20"
    )
    image_id = graphics.place_image(payload, **size)
    assert capsys.readouterr().out == _expected_wire(
        payload, image_id, "i={i},f=100,", "c=26,r=20"
    )
    rgba = {"format": 32, "pixel_size": (len(payload) // 4, 1)}
    image_id = graphics.transmit_image_placeholders(payload, **size, **rgba)
    assert capsys.readouterr().out == _expected_wire(
        payload, image_id, "U=1,i={i},f=32,", f"s={len(payload) // 4},v=1,c=26,r=20"
    )


class _BreakingStdout:
    """A stdout whose first graphics write fails part way through."""

    def __init__(self, error, stays_broken=False):
        self.error, self.stays_broken = error, stays_broken
        self.text = ""

    def write(self, text):
        if self.error is not None:
            error = self.error
            if not self.stays_broken:
                self.error = None
            self.text += text[: len(text) // 2]
            raise error
        self.text += text

    def flush(self):
        pass


@pytest.mark.parametrize("name", ["place_image", "transmit_image_placeholders"])
def test_interrupted_image_write_closes_the_transmission(monkeypatch, name):
    # A half-written escape sequence makes the terminal swallow whatever is
    # printed next (#90).
    from vir_tui import graphics

    _graphics_enabled(monkeypatch)
    send = getattr(graphics, name)
    closing = "\x1b\\\x1b_Gq=2,m=0;\x1b\\"

    stdout = _BreakingStdout(KeyboardInterrupt())
    monkeypatch.setattr(sys, "stdout", stdout)
    with pytest.raises(KeyboardInterrupt):
        send(b"x" * 9000, columns=2, rows=2)
    assert stdout.text.endswith(closing)

    stdout = _BreakingStdout(OSError("gone"))
    monkeypatch.setattr(sys, "stdout", stdout)
    assert send(b"x" * 9000, columns=2, rows=2) is None
    assert stdout.text.endswith(closing)

    # A terminal that is really gone stays a quiet None.
    stdout = _BreakingStdout(OSError("gone"), stays_broken=True)
    monkeypatch.setattr(sys, "stdout", stdout)
    assert send(b"x" * 9000, columns=2, rows=2) is None


def test_pty_ctrl_c_during_an_image_leaves_no_open_sequence():
    # A real interrupt against a write the terminal is not draining.
    code = (
        "import signal, vir_tui\n"
        # A shell's background job starts with SIGINT ignored.
        "signal.signal(signal.SIGINT, signal.default_int_handler)\n"
        "try:\n"
        "    vir_tui.transmit_image_placeholders(b'x' * 4_000_000, columns=2, rows=2)\n"
        "except KeyboardInterrupt:\n"
        "    print('PROMPT')\n"
    )
    master, slave = pty.openpty()
    proc = subprocess.Popen(
        [sys.executable, "-c", code],
        stdin=slave,
        stdout=slave,
        stderr=subprocess.DEVNULL,
        env=dict(_child_env(), VIR_TUI_IMAGES="1"),
    )
    os.close(slave)
    try:
        ready, _, _ = select.select([master], [], [], 20)
        assert ready, "the image was never sent"
        time.sleep(0.2)
        proc.send_signal(signal.SIGINT)
        stream = b""
        deadline = time.time() + 20
        while time.time() < deadline:
            ready, _, _ = select.select([master], [], [], 0.2)
            if not ready:
                if proc.poll() is not None:
                    break
                continue
            try:
                data = os.read(master, 65536)
            except OSError:
                break
            if not data:
                break
            stream += data
        assert proc.wait(timeout=10) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)
        os.close(master)
    assert len(stream) < 4_000_000  # it really was cut short
    # What the terminal shows once every complete sequence is consumed.
    shown = re.sub(rb"\x1b_G.*?\x1b\\", b"", stream, flags=re.DOTALL)
    assert shown.strip() == b"PROMPT"


def test_raw_rgba_payload_must_match_pixel_size(monkeypatch, capsys):
    from vir_tui import graphics

    _graphics_enabled(monkeypatch)
    size = {"columns": 2, "rows": 2, "format": 32, "pixel_size": (2, 2)}
    for place in (
        graphics.place_image,
        graphics.place_image_block,
        graphics.transmit_image_placeholders,
    ):
        for wrong in (12, 15, 17):
            with pytest.raises(ValueError, match=rf"16 bytes.*got {wrong}"):
                place(b"\x00" * wrong, **size)
        assert capsys.readouterr().out == ""
        assert place(b"\x00" * 16, **size) is not None
        capsys.readouterr()
    # PNG is compressed, so its length says nothing about its dimensions.
    assert graphics.place_image(b"PNG", columns=2, rows=2, pixel_size=(9, 9))


@pytest.mark.parametrize("name", ["mark_cursor", "reserve_rows", "place_image_beside"])
def test_cursor_anchored_image_helpers_are_deprecated(name):
    from vir_tui import graphics

    for module in (vir_tui, graphics):
        with pytest.warns(DeprecationWarning, match=f"{name} is deprecated") as seen:
            helper = getattr(module, name)
        assert helper is getattr(graphics, f"_{name}")
        assert seen[0].filename == __file__
    assert name not in vir_tui.__all__
    with pytest.raises(AttributeError):
        getattr(graphics, "no_such" + "_name")


# --- Every match highlighted (#86, #91) and the themed review queue (#85) ---------------


def test_match_spans_finds_every_occurrence():
    assert menu._match_spans("foo bar FOO baz", "foo") == [(0, 3), (8, 11)]
    assert menu._match_spans("aaaa", "aa") == [(0, 2), (2, 4)]
    assert menu._match_spans("nope", "foo") == []
    assert menu._match_spans("any", "") == []
    # Length-changing casefolds map back to the original characters.
    assert menu._match_spans("straße und straße", "STRASSE") == [(0, 6), (11, 17)]
    # Both hits land inside one character: it is highlighted once.
    assert menu._match_spans("aßb", "s") == [(1, 2)]
    assert menu._match_spans("ßs", "s") == [(0, 1), (1, 2)]


def _page_runs(monkeypatch, text, keys, query, w=80):
    """(text, attr) runs of the pager's first content row, last frame."""
    scr = _AttrScr([], w=w)
    frames = []

    def refresh():
        frames.append(list(zip(scr.drawn, scr.attrs)))
        scr.drawn.clear()
        scr.attrs.clear()

    scr.refresh = refresh
    scr.keys = iter(["/", *keys, "q"])
    monkeypatch.setattr(menu.curses, "color_pair", lambda n: n << 8)
    monkeypatch.setattr(menu, "_SCREEN", scr)
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    monkeypatch.setattr(menu, "_tui_prompt_str", lambda label, default: query)
    menu.tui_page("T", text)
    bars = {menu._glyph("vline")}
    return [(x, t, a) for (y, x, t), a in frames[-1] if y == 1 and t not in bars]


def _marked(runs, flag):
    return [t for _x, t, a in runs if a & flag]


def test_pager_highlights_every_match_on_a_line(monkeypatch):
    c = menu.curses
    runs = _page_runs(monkeypatch, "foo bar foo baz", [], "foo")
    assert _marked(runs, c.A_REVERSE) == ["foo", "foo"]
    assert _marked(runs, c.A_BOLD) == ["foo", "foo"]  # the active match line
    assert "".join(t for _x, t, _a in runs) == "foo bar foo baz"
    runs = _page_runs(monkeypatch, "日本 straße 日本 straße", [], "STRASSE")
    assert _marked(runs, c.A_REVERSE) == ["straße", "straße"]
    # Runs stay contiguous in cells, wide characters included.
    for (x, text, _a), (following, _t, _b) in itertools.pairwise(runs):
        assert following == x + menu._cell_width(text)


def test_pager_highlights_a_later_match_when_panned(monkeypatch):
    c = menu.curses
    line = "foo " + "-" * 60 + " foo " + "=" * 40
    pan = [c.KEY_RIGHT] * 4
    runs = _page_runs(monkeypatch, line, pan, "foo", w=60)
    assert _marked(runs, c.A_REVERSE) == ["foo"]


def _menu_rows(monkeypatch, labels, keys, w=80):
    scr = _AttrScr([*keys, "\x1b", "\x1b"], h=40, w=w)
    frames = []

    def refresh():
        frames.append(list(zip(scr.drawn, scr.attrs)))
        scr.drawn.clear()
        scr.attrs.clear()

    scr.refresh = refresh
    monkeypatch.setattr(menu.curses, "color_pair", lambda n: n << 8)
    monkeypatch.setattr(menu, "_SCREEN", scr)
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    menu._tui_select("T", [("", labels)])
    return frames


def test_filtered_menu_underlines_the_match(monkeypatch):
    c = menu.curses
    labels = [f"Item {i}" for i in range(14)] + ["日本 straße Report", "Repair REP"]
    frames = _menu_rows(monkeypatch, labels, list("rep"))
    plain, filtered = frames[0], frames[3]
    assert not [t for (_y, _x, t), a in plain if a & c.A_UNDERLINE]
    marked = [(t, a) for (_y, _x, t), a in filtered if a & c.A_UNDERLINE]
    assert [t for t, _a in marked] == ["Rep", "Rep", "REP"]
    selected = c.color_pair(menu.CP_SELECTED) | c.A_BOLD | c.A_UNDERLINE
    item = c.color_pair(menu.CP_ITEM) | c.A_UNDERLINE
    assert [a for _t, a in marked] == [selected, item, item]
    # Every row still meets both borders exactly.
    rows = {}
    for (y, x, text), _a in filtered:
        rows.setdefault(y, []).append((x, text))
    left = (80 - menu._TUI_BOX_W) // 2
    framed = [r for r in rows.values() if any("Rep" in t for _x, t in r)]
    assert len(framed) == 2
    for row in framed:
        inside = [(x, t) for x, t in row if left < x < left + menu._TUI_BOX_W - 1]
        assert inside[0][0] == left + 1
        assert sum(menu._cell_width(t) for _x, t in inside) == menu._TUI_BOX_W - 2
    frames = _menu_rows(monkeypatch, labels, list("STRASSE"))
    marked = [t for (_y, _x, t), a in frames[7] if a & c.A_UNDERLINE]
    assert marked == ["straße"]


def test_short_menu_rows_are_drawn_whole(monkeypatch):
    frames = _menu_rows(monkeypatch, ["Report", "Repair"], [])
    drawn = [t for (_y, _x, t), _a in frames[0]]
    assert any(t.startswith("   Repair") and len(t) == 44 for t in drawn)


def _queue_screens(monkeypatch, keys, items, h=12, w=80, **kw):
    """One {(row, x): (text, attr)} dict per frame of the curses queue."""
    scr = _AttrScr([*keys, "q"], h=h, w=w)
    frames = []

    def refresh():
        cells = zip(scr.drawn, scr.attrs)
        frames.append({(y, x): (t, a) for (y, x, t), a in cells})
        scr.drawn.clear()
        scr.attrs.clear()

    scr.refresh = refresh
    monkeypatch.setattr(menu.curses, "color_pair", lambda n: n << 8)
    monkeypatch.setattr(menu, "_SCREEN", scr)
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    review.review_queue("Queue", items, **kw)
    return frames


def test_queue_uses_the_theme_pairs(monkeypatch):
    c = menu.curses
    items = [review.ReviewItem("x", "alpha", "plain"), review.ReviewItem("y", "beta")]
    frame, pane = _queue_screens(monkeypatch, ["v"], items)
    assert frame[0, 0][1] == c.color_pair(menu.CP_TITLE) | c.A_BOLD
    assert frame[1, 0][1] == c.color_pair(menu.CP_SELECTED) | c.A_BOLD
    assert frame[2, 0][1] == c.color_pair(menu.CP_ITEM)
    assert frame[10, 0][1] == c.color_pair(menu.CP_HINT) | c.A_DIM
    assert pane[1, 1] == ("plain", c.color_pair(menu.CP_ITEM))


def test_queue_status_row_shows_position_tally_and_pane(monkeypatch):
    items = [review.ReviewItem(c, f"row {c}", "d") for c in "vwxyz"]
    items[1].diff = review.DiffView("a", "b")
    keys = ["a", "j", "r", "v", "\t", "s"]
    tops = [f[0, 0][0] for f in _queue_screens(monkeypatch, keys, items)]
    assert tops[0].startswith(" Queue ")
    assert tops[0].endswith("row 1/5 · a:0 r:0 d:0 p:5 ")
    assert tops[3].endswith("row 2/5 · a:1 r:1 d:0 p:3 ")
    assert tops[4].startswith(" [Detail] row w ")
    assert tops[5].startswith(" [Diff: unified] row w ")
    assert tops[6].startswith(" [Diff: side-by-side] row w ")
    assert all(menu._cell_width(t) == 80 for t in tops)
    # Position and tally survive a long title; tiny panes clip in cells.
    for w in (4, 20, 40):
        for frame in _queue_screens(
            monkeypatch, ["v"], [review.ReviewItem("x", "日本" * 30)], w=w
        ):
            assert menu._cell_width(frame[0, 0][0]) == w
            if w == 40:
                assert frame[0, 0][0].endswith("row 1/1 · a:0 r:0 d:0 p:1 ")


def test_queue_shows_the_filter_on_an_80_column_terminal(monkeypatch):
    items = [review.ReviewItem(c, f"row {c}") for c in "xyz"]
    replies = iter(["row y", "nothing"])
    monkeypatch.setattr(menu, "_tui_prompt_str", lambda label, default: next(replies))
    frames = _queue_screens(monkeypatch, ["/", "/", "v"], items)
    assert frames[1][10, 0][0].startswith("a Accept  r Reject")
    assert "/ Filter: row y  v Detail" in frames[1][11, 0][0]
    assert "row 1/1" in frames[1][0, 0][0]
    assert "row 0/0" in frames[2][0, 0][0]
    assert frames[3][0, 0][0].startswith(" [Detail] ")


def test_queue_detail_pane_keeps_document_styling(monkeypatch):
    c = menu.curses
    doc = richtext.html_to_document(
        "<h2>Head</h2><p>plain <b>bold</b> <u>under</u></p>"
        + "".join(f"<p>line {i}</p>" for i in range(20))
    )
    items = [review.ReviewItem("x", "alpha", doc)]
    frames = _queue_screens(monkeypatch, ["v", "j", c.KEY_END], items)
    base = c.color_pair(menu.CP_ITEM)

    def attrs(frame):
        return {t.strip(): a for (y, _x), (t, a) in frame.items() if 0 < y < 10}

    assert attrs(frames[1])["Head"] == base | c.A_BOLD
    assert attrs(frames[1])["bold"] == base | c.A_BOLD
    assert attrs(frames[1])["under"] == base | c.A_UNDERLINE
    assert attrs(frames[1])["plain"] == base
    # Styling follows the viewport.
    assert "Head" not in attrs(frames[2]) and "bold" in attrs(frames[2])
    assert attrs(frames[3])["19"] == base


# --- Mouse control (#65) -----------------------------------------------------------------


def test_hit_map_clips_and_resolves_overlaps():
    hits = vir_tui.HitMap(10, 20)
    hits.add(2, 5, 2, 4, "box")
    hits.add(3, 6, 1, 1, "button")
    assert [hits.at(y, 5) for y in (1, 2, 3, 4)] == [None, "box", "box", None]
    assert [hits.at(2, x) for x in (4, 5, 8, 9)] == [None, "box", "box", None]
    assert hits.at(3, 6) == "button"  # the last region added wins
    hits.add(-3, -3, 5, 5, "corner")
    assert hits.at(0, 0) == hits.at(1, 1) == "corner" and hits.at(-1, -1) is None
    hits.add(9, 18, 50, 50, "edge")
    assert hits.at(9, 19) == "edge"
    assert hits.at(10, 19) is None and hits.at(9, 20) is None
    hits.add(5, 0, 0, 5, "empty")
    hits.add(30, 30, 2, 2, "outside")
    assert hits.at(5, 0) is None and hits.at(30, 30) is None


def _feed_mouse(monkeypatch, events):
    """Script curses.getmouse with (y, x, names) events."""
    c = menu.curses

    def state(names):
        return sum(getattr(c, name) for name in names.split())

    replies = iter([(0, x, y, 0, state(names)) for y, x, names in events])
    monkeypatch.setattr(c, "getmouse", lambda: next(replies))


def test_read_mouse_describes_each_event(monkeypatch):
    monkeypatch.setattr(vir_tui.mouse, "_pressed", None)
    names = [
        ("BUTTON1_CLICKED", "click", 1),
        ("BUTTON1_DOUBLE_CLICKED", "double", 1),
        ("BUTTON1_TRIPLE_CLICKED", "double", 1),
        ("BUTTON3_CLICKED", "click", 3),
        ("BUTTON2_PRESSED", "press", 2),
        ("BUTTON3_RELEASED", "release", 3),
        ("BUTTON4_PRESSED", "wheel_up", 0),
        ("BUTTON5_PRESSED", "wheel_down", 0),
    ]
    _feed_mouse(monkeypatch, [(4, 7, name) for name, _a, _b in names])
    for _name, action, button in names:
        event = vir_tui.read_mouse()
        assert (event.y, event.x) == (4, 7)
        assert (event.action, event.button) == (action, button)
        assert event.activates == (button == 1)
    _feed_mouse(monkeypatch, [(0, 0, "BUTTON1_CLICKED BUTTON_CTRL BUTTON_ALT")])
    event = vir_tui.read_mouse()
    assert event.ctrl and event.alt and not event.shift

    # Unknown and missing events are None, never an exception.
    _feed_mouse(monkeypatch, [(0, 0, "")])
    assert vir_tui.read_mouse() is None

    def nothing():
        raise menu.curses.error("no event")

    monkeypatch.setattr(menu.curses, "getmouse", nothing)
    assert vir_tui.read_mouse() is None


def test_slow_click_counts_only_on_one_cell(monkeypatch):
    down, up = "BUTTON1_PRESSED", "BUTTON1_RELEASED"

    def actions(*events):
        _feed_mouse(monkeypatch, events)
        return [vir_tui.read_mouse().action for _ in events]

    monkeypatch.setattr(vir_tui.mouse, "_pressed", None)
    assert actions((2, 3, down), (2, 3, up)) == ["press", "click"]
    assert actions((2, 3, down), (2, 4, up)) == ["press", "release"]
    assert actions((2, 3, up)) == ["release"]
    assert actions((2, 3, down), (2, 3, "BUTTON4_PRESSED"), (2, 3, up)) == [
        "press",
        "wheel_up",
        "release",
    ]
    # A key in between may have redrawn the screen under the pointer.
    actions((2, 3, down))
    menu._next_key(_FakeScr(["j"]))
    assert actions((2, 3, up)) == ["release"]


@pytest.mark.parametrize(
    "env, host, wanted",
    [
        (None, True, True),
        (None, False, False),
        ("0", True, False),
        ("off", True, False),
        ("1", False, True),
        ("", False, False),
        ("maybe", True, True),
    ],
)
def test_mouse_switch(monkeypatch, env, host, wanted):
    masks = []
    monkeypatch.setattr(menu.curses, "mousemask", masks.append)
    monkeypatch.setattr(vir_tui.mouse, "_enabled", True)
    monkeypatch.setattr(menu, "_SCREEN", _FakeScr([]))
    if env is None:
        monkeypatch.delenv("VIR_TUI_MOUSE", raising=False)
    else:
        monkeypatch.setenv("VIR_TUI_MOUSE", env)
    vir_tui.configure_mouse(enabled=host)  # applies to the open session
    assert masks == [menu.curses.ALL_MOUSE_EVENTS if wanted else 0]
    for bad in (1, "yes", None):
        with pytest.raises(TypeError):
            vir_tui.configure_mouse(enabled=bad)


def _click(text, nth=0, action="BUTTON1_CLICKED", offset=0):
    """A scripted click on the ``nth`` place ``text`` is drawn."""
    return (text, nth, action, offset)


def _run_with_clicks(monkeypatch, run, steps, h=24, w=80):
    """Drive a widget with keys and ``_click`` steps, each aimed at the frame
    that is on the screen when it is read. Returns (result, frames)."""
    c = menu.curses
    scr = _FakeScr([], h=h, w=w)
    frames = []
    pending = []

    def refresh():
        frames.append(list(scr.drawn))
        scr.drawn.clear()

    def get_wch():
        step = steps.pop(0)
        if not isinstance(step, tuple):
            return step
        text, nth, action, offset = step
        if isinstance(text, int):
            pending.append((text, nth, action))
            return c.KEY_MOUSE
        spots = [
            (y, x + menu._cell_width(row[: match.start()]) + offset)
            for y, x, row in frames[-1]
            for match in re.finditer(re.escape(text), row)
        ]
        pending.append((*spots[nth], action))
        return c.KEY_MOUSE

    def getmouse():
        y, x, action = pending.pop(0)
        return (0, x, y, 0, getattr(c, action))

    scr.refresh, scr.get_wch = refresh, get_wch
    monkeypatch.setattr(vir_tui.mouse, "_pressed", None)
    monkeypatch.setattr(c, "getmouse", getmouse)
    monkeypatch.setattr(c, "color_pair", lambda n: n << 8)
    monkeypatch.setattr(menu, "_SCREEN", scr)
    monkeypatch.setattr(menu, "_USE_CURSES", True)
    result = run()
    assert not steps
    return result, frames


def _pick(labels, **kw):
    return lambda: menu.tui_select("T", [("", labels)], **kw)


@pytest.mark.parametrize(
    "steps, expected",
    [
        ([_click("↓"), _click("⏎ Select")], (0, 1)),
        ([_click("↓"), _click("↓"), _click("↑"), "\r"], (0, 1)),
        ([_click("Two"), _click("Select")], (0, 1)),
        ([_click("Three", action="BUTTON1_DOUBLE_CLICKED")], (0, 2)),
        ([_click("q Quit")], None),
        # Slow presses count; other buttons and the gaps do nothing.
        ([_click("q", 0, "BUTTON1_PRESSED"), _click("q", 0, "BUTTON1_RELEASED")], None),
        ([_click("q Quit", action="BUTTON3_CLICKED"), "\r"], (0, 0)),
        ([_click("  q", 0), _click("Two", offset=60), "\r"], (0, 0)),
    ],
)
def test_menu_hints_and_rows_are_clickable(monkeypatch, steps, expected):
    run = _pick(["One", "Two", "Three"])
    assert _run_with_clicks(monkeypatch, run, list(steps))[0] == expected


def test_menu_host_hints_are_clickable(monkeypatch):
    run = _pick(["One"], hints="↑↓ Navigate  ⏎ Select  Esc Back  Quit later")
    assert _run_with_clicks(monkeypatch, run, [_click("Back")])[0] is None
    steps = [_click("Quit later"), "\r"]
    assert _run_with_clicks(monkeypatch, run, steps)[0] == (0, 0)


def test_filtered_menu_click_keeps_the_original_item(monkeypatch):
    labels = [f"Item {i}" for i in range(18)]
    steps = [*"17", _click("Item ", action="BUTTON1_DOUBLE_CLICKED")]
    assert _run_with_clicks(monkeypatch, _pick(labels), steps)[0] == (0, 17)
    # Clear and edit are buttons; the typed text before them is not.
    steps = [*"17", _click("⌫ Edit"), _click("Esc Clear"), "\r"]
    _result, frames = _run_with_clicks(monkeypatch, _pick(labels), steps)
    text = ["\n".join(t for _y, _x, t in frame) for frame in frames]
    assert "/1 " in text[3] and "type to filter" in text[4]
    labels = [f"a  q {i}" for i in range(18)]
    steps = [*"a  q 1", _click("/a  q", offset=4), "\r"]
    assert _run_with_clicks(monkeypatch, _pick(labels), steps)[0] == (0, 1)


def test_pager_hints_are_clickable(monkeypatch):
    text = "\n".join(f"Line {i:02d} {'x' * 90}" for i in range(80))
    monkeypatch.setattr(menu, "_tui_prompt_str", lambda label, default: "Line 5")

    steps = [
        _click("→ Pan"),
        _click("←"),
        _click("↓ Scroll"),
        _click("PgDn"),
        _click("PgUp/"),
        _click("G Top"),
        _click("g/"),
        _click("/ Search"),
        _click("N Match"),
        _click("n/"),
        _click("q/Esc Close"),
    ]
    run = lambda: menu.tui_page("T", text)
    _result, frames = _run_with_clicks(monkeypatch, run, steps)
    flat = ["\n".join(t for _y, _x, t in frame) for frame in frames]
    assert "Line 00" not in flat[1]  # panned right, then back
    tops = [min(map(int, re.findall(r"Line (\d\d) x", f)), default=None) for f in flat]
    assert tops[2:8] == [0, 1, 22, 1, 59, 0]
    # Search lands on the first match; N wraps back to the last, n forward.
    assert "1/10 matches" in flat[8]
    assert "10/10 matches" in flat[9] and "1/10 matches" in flat[10]
    # The way out stays on an 80-column screen while searching.
    assert all("q/Esc Close" in frame for frame in flat)


def test_pager_wheel_and_stray_clicks(monkeypatch):
    text = "\n".join(f"Line {i:02d}" for i in range(80))
    steps = [
        (5, 40, "BUTTON5_PRESSED", 0),
        (23, 10, "BUTTON5_PRESSED", 0),
        (5, 40, "BUTTON1_CLICKED", 0),
        (0, 0, "BUTTON1_DOUBLE_CLICKED", 0),
        (5, 40, "BUTTON4_PRESSED", 0),
        "q",
    ]
    run = lambda: menu.tui_page("T", text)
    _result, frames = _run_with_clicks(monkeypatch, run, steps)
    tops = [
        min(int(n) for n in re.findall(r"Line (\d\d)", str(frame))) for frame in frames
    ]
    assert tops == [0, 3, 6, 6, 6, 3]


def test_clipped_hints_never_map_past_the_screen(monkeypatch):
    for w in range(1, 90):
        hits = vir_tui.HitMap(1, w)
        text = menu._fit_cells("日本 x  q/Esc Close  n/N Match", w)
        menu._map_hints(hits, 0, 0, text)
        spots = [x for x in range(-2, 95) if hits.at(0, x)]
        assert all(x < min(w, menu._cell_width(text)) for x in spots)
        if w >= 90:
            assert spots[0] == menu._cell_width("日本 x  ")


def _click_child(code, clicks, keys=b"", term="xterm-256color", **env):
    """Run ``code`` on a PTY, click SGR cells once it draws, then send
    ``keys``. Returns (its stderr, everything it wrote to the terminal)."""
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
    proc = subprocess.Popen(
        [sys.executable, "-c", code],
        stdin=slave,
        stdout=slave,
        stderr=subprocess.PIPE,
        env=dict(_child_env(), TERM=term, **env),
    )
    slave_fd = slave  # kept open for resizes
    stream = b""

    def drain(quiet):
        nonlocal stream
        while select.select([master], [], [], quiet)[0]:
            try:
                data = os.read(master, 65536)
            except OSError:
                return
            if not data:
                return
            stream += data

    try:
        assert select.select([master], [], [], 20)[0], "the widget never drew"
        drain(0.3)
        for y, x, *times in clicks:
            if not times:  # (rows, columns): resize instead
                size = struct.pack("HHHH", y, x, 0, 0)
                fcntl.ioctl(slave_fd, termios.TIOCSWINSZ, size)
                proc.send_signal(signal.SIGWINCH)
            for _ in range(*times or [0]):
                os.write(master, f"\x1b[<0;{x + 1};{y + 1}M".encode())
                os.write(master, f"\x1b[<0;{x + 1};{y + 1}m".encode())
            drain(0.4)
        os.write(master, keys)
        _out, err = proc.communicate(timeout=20)
        drain(0.1)
        return err.decode(), stream
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)
        os.close(master)
        os.close(slave_fd)


_MENU_CHILD = (
    "import sys, vir_tui\n"
    "got = vir_tui.tui_select('T', [('', ['One', 'Two', 'Three'])])\n"
    "sys.stderr.write(repr(got))\n"
)


def _find_on_screen(run, text):
    """Where ``text`` lands on an 80x24 screen, from the drawing code."""
    with pytest.MonkeyPatch.context() as patch:
        _result, frames = _run_with_clicks(patch, run, ["q"])
    y, x, row = next(d for d in frames[0] if text in d[2])
    return y, x + menu._cell_width(row[: row.index(text)])


def test_pty_mouse_drives_a_real_menu():
    if not menu.HAVE_CURSES:
        pytest.skip("curses unavailable")
    run = _pick(["One", "Two", "Three"])
    two = _find_on_screen(run, "Two")
    select_hint = _find_on_screen(run, "⏎ Select")
    err, stream = _click_child(_MENU_CHILD, [(*two, 1), (*select_hint, 1)])
    assert err == "(0, 1)"
    # Mouse reporting is switched on, and off again on the way out.
    modes = re.findall(rb"\x1b\[\?[0-9;]*1000([hl])", stream)
    assert b"h" in modes and modes[-1] == b"l"
    err, _stream = _click_child(_MENU_CHILD, [(*_find_on_screen(run, "Three"), 2)])
    assert err == "(0, 2)"


def test_pty_mouse_switched_off_is_never_requested():
    if not menu.HAVE_CURSES:
        pytest.skip("curses unavailable")
    err, stream = _click_child(_MENU_CHILD, [], keys=b"q", VIR_TUI_MOUSE="0")
    assert err == "None"
    assert not re.search(rb"\?[0-9;]*1000h", stream) and b"One" in stream


def _confirm(**kw):
    return lambda: menu.confirm("Delete it?", **kw)


@pytest.mark.parametrize(
    "keys, default, danger, expected",
    [
        ("y\r", False, False, True),
        ("n\r", True, False, False),  # used to append to the default: "yn" was a yes
        ("\r", False, False, False),
        ("\r", True, False, True),
        ("yes\r", False, False, True),
        ("yn\r", True, False, False),
        ("\t\r", False, False, True),
        ("x\r", True, False, True),
        ("y\r", False, True, True),
        ("\r", True, True, False),  # danger ignores a Yes default
        ("yn\r", False, True, False),
    ],
)
def test_yes_no_box_keys(monkeypatch, keys, default, danger, expected):
    run = _confirm(default=default, danger=danger)
    result, frames = _run_with_clicks(monkeypatch, run, list(keys))
    assert result is expected
    first = [t for _y, _x, t in frames[0]]
    assert ("[ Yes ]" in first) == (default and not danger)
    assert ("[ No ]" in first) != ("[ Yes ]" in first)


def test_yes_no_box_arrows_and_cancel(monkeypatch):
    c = menu.curses
    run = _confirm()
    assert _run_with_clicks(monkeypatch, run, [c.KEY_RIGHT, "\r"])[0] is True
    steps = [c.KEY_LEFT, c.KEY_RIGHT, "\r"]
    assert _run_with_clicks(monkeypatch, run, steps)[0] is False
    for steps in (["\x1b"], ["y", "\x1b"], [_click("Esc Cancel")]):
        with pytest.raises(menu.CancelledError):
            _run_with_clicks(monkeypatch, run, steps)
    assert _run_with_clicks(monkeypatch, lambda: menu.ask_yn("Go?", "Y"), ["\r"])[0]


def test_yes_no_box_clicks(monkeypatch):
    run = _confirm()
    assert _run_with_clicks(monkeypatch, run, [_click("Yes")])[0] is True
    run_yes = _confirm(default=True)
    assert _run_with_clicks(monkeypatch, run_yes, [_click("No")])[0] is False
    steps = [_click("y Yes"), _click("⏎ Accept")]
    assert _run_with_clicks(monkeypatch, run, steps)[0] is True


def test_danger_needs_a_choice_and_an_accept(monkeypatch):
    run = _confirm(danger=True)
    # No amount of clicking on Yes, scrolling, or clicking around approves.
    yes_only = [
        _click("Yes"),
        _click("Yes", action="BUTTON1_DOUBLE_CLICKED"),
        _click("Yes", action="BUTTON4_PRESSED"),
        _click("DANGER"),
        "\x1b",
    ]
    with pytest.raises(menu.CancelledError):
        _run_with_clicks(monkeypatch, run, yes_only)
    steps = [_click("Yes"), _click("⏎ Accept")]
    assert _run_with_clicks(monkeypatch, run, steps)[0] is True
    assert _run_with_clicks(monkeypatch, run, [_click("⏎ Accept")])[0] is False
    assert _run_with_clicks(monkeypatch, run, [_click("No")])[0] is False


@pytest.mark.parametrize("w", [6, 12, 20, 80])
def test_yes_no_box_fits_narrow_panes(monkeypatch, w):
    run = _confirm(danger=True)
    result, frames = _run_with_clicks(monkeypatch, run, ["y", "\r"], w=w)
    assert result is True
    for frame in frames:
        assert all(x + menu._cell_width(t) <= w for _y, x, t in frame if t)


def test_yes_no_box_degrades_to_text(monkeypatch):
    def dead(_run):
        raise menu.curses.error("gone")

    for danger, typed, expected in (
        (False, "yep", True),
        (True, "yep", False),
        (True, "yes", True),
    ):
        monkeypatch.setattr(menu, "_USE_CURSES", True)
        monkeypatch.setattr(menu, "_with_screen", dead)
        monkeypatch.setattr(builtins, "input", lambda prompt, typed=typed: typed)
        assert menu.confirm("Wipe?", danger=danger) is expected
        assert menu._USE_CURSES is False


def test_prompt_click_moves_the_insertion_point(monkeypatch):
    def edit(value, *steps):
        run = lambda: menu._tui_prompt_str("T", value)
        return _run_with_clicks(monkeypatch, run, [*steps, "\r"])[0]

    assert edit("abcdef", _click("cde"), "X") == "abXcdef"
    assert edit("abcdef", _click("abcdef", offset=6), "X") == "abcdefX"
    assert edit("abcdef", _click("abcdef", offset=20), "X") == "abcdefX"
    assert edit("abcdef", _click(" > "), "X") == "Xabcdef"
    # Both cells of a wide character are that character.
    assert edit("日本語", _click("本"), "X") == "日X本語"
    assert edit("日本語", _click("本", offset=1), "X") == "日X本語"
    # A cut-off value: clicks land on what is shown, ellipsis included.
    long = "".join(chr(0x100 + i) for i in range(80))
    assert edit(long, _click(long[60]), "X") == long[:60] + "X" + long[60:]
    shown = edit(long, _click("\u2026"), "X")
    assert shown.replace("X", "") == long and 35 < shown.index("X") < 45
    # Outside the field, nothing moves.
    assert edit("abcdef", (0, 0, "BUTTON1_CLICKED", 0), "X") == "abcdefX"


def test_prompt_hints_are_clickable(monkeypatch):
    def edit(*steps):
        run = lambda: menu._tui_prompt_str("T", "abcd")
        return _run_with_clicks(monkeypatch, run, list(steps))[0]

    accept = _click("⏎ Accept")
    assert edit(_click("←"), "X", accept) == "abcXd"
    assert edit(_click("Home"), _click("→"), "X", accept) == "aXbcd"
    assert edit(_click("Home"), _click("End"), "X", accept) == "abcdX"
    assert edit(_click("Ctrl-U Clear"), "z", accept) == "z"
    assert edit(_click("Esc Cancel")) is None
    assert edit((5, 5, "BUTTON5_PRESSED", 0), "X", "\r") == "abcdX"


def test_flash_waits_for_a_whole_click(monkeypatch):
    # Any mouse event used to dismiss it, the wheel included.
    steps = [
        (5, 5, "BUTTON4_PRESSED", 0),
        (5, 5, "BUTTON1_PRESSED", 0),
        (5, 5, "BUTTON1_RELEASED", 0),
    ]
    run = lambda: menu.flash("Saved")
    _result, frames = _run_with_clicks(monkeypatch, run, steps)
    assert len(frames) == 3
    _run_with_clicks(monkeypatch, run, ["x"])


def test_pause_is_acknowledged_by_clicking_its_box(monkeypatch):
    steps = [
        (0, 0, "BUTTON1_CLICKED", 0),
        _click("Press Enter", action="BUTTON5_PRESSED"),
        _click("Press Enter"),
    ]
    _result, frames = _run_with_clicks(monkeypatch, menu._tui_pause, steps)
    assert len(frames) == 3


def test_pty_yes_no_answers_and_clicks():
    if not menu.HAVE_CURSES:
        pytest.skip("curses unavailable")
    code = "import sys, vir_tui\nsys.stderr.write(repr(vir_tui.confirm('Go?', {})))"
    assert _click_child(code.format("default=True"), [], keys=b"n\r")[0] == "False"
    assert _click_child(code.format("danger=True"), [], keys=b"y\r")[0] == "True"
    with pytest.MonkeyPatch.context() as patch:
        _r, frames = _run_with_clicks(patch, _confirm(danger=True), ["\r"])
    spots = {t: (y, x) for y, x, t in frames[0]}
    yes = next(at for t, at in spots.items() if "Yes  " in t and "y Yes" not in t)
    y, x = next(at for t, at in spots.items() if "⏎" in t)
    hint = next(t for t in spots if "⏎" in t)
    accept = (y, x + menu._cell_width(hint[: hint.index("⏎")]))
    danger = code.format("danger=True")
    assert _click_child(danger, [(*yes, 2), (*accept, 1)])[0] == "True"
    assert _click_child(danger, [(*accept, 1)])[0] == "False"


@pytest.mark.parametrize("w, h", [(80, 24), (40, 12), (24, 24), (80, 8)])
def test_yes_no_box_shows_the_whole_question(monkeypatch, w, h):
    # The boxed prompt cut it at 42 columns, warning included.
    label = "\nPermanently delete 日本語 4821? This cannot be undone"
    run = lambda: menu.confirm(label, danger=True)
    result, frames = _run_with_clicks(monkeypatch, run, [_click("No")], h=h, w=w)
    assert result is False
    words = " ".join(t for _y, _x, t in frames[0]).split()
    assert " ".join(f"DANGER: {label}".split()) in " ".join(
        word for word in words if word not in "║╔╗╚╝╟╢" and "═" not in word
    )
    # With no room for all of it, the cut shows and the buttons stay.
    _result, frames = _run_with_clicks(monkeypatch, run, ["\r"], h=7, w=24)
    text = [t for _y, _x, t in frames[0]]
    assert any("\u2026" in t for t in text) and "[ No ]" in text
    assert max(y for y, _x, _t in frames[0]) < 7


def _queue_with_clicks(monkeypatch, steps, items=None, **size):
    """Run a review queue on scripted keys and clicks. Returns the decisions
    by id (None on cancel) and the frames."""
    if items is None:
        items = [
            review.ReviewItem(
                f"id{i}",
                f"Book {i:02d}",
                detail="\n".join(f"detail {i}.{n:02d}" for n in range(60)),
                diff=review.DiffView("old\n", "new\n"),
            )
            for i in range(30)
        ]
    run = lambda: review.review_queue("Queue", items)
    results, frames = _run_with_clicks(monkeypatch, run, steps, **size)
    decided = results and {
        r.id: r.decision.value for r in results if r.decision != "pending"
    }
    return decided, ["\n".join(t for _y, _x, t in frame) for frame in frames]


def test_queue_row_clicks_select_and_never_decide(monkeypatch):
    double = "BUTTON1_DOUBLE_CLICKED"
    steps = [
        _click("Book 04"),
        _click("Book 07", action=double),
        _click("Book 07", action="BUTTON3_CLICKED"),
        (0, 5, "BUTTON1_CLICKED", 0),
        _click("30 shown"),
        "c",
    ]
    decided, text = _queue_with_clicks(monkeypatch, steps)
    assert decided == {}
    assert ">[ ] Book 04" in text[1]
    assert all(">[ ] Book 07" in frame for frame in text[2:])


def test_queue_decision_buttons_follow_the_row(monkeypatch):
    steps = [
        _click("Book 02"),
        _click("a Accept"),
        _click("Book 05"),
        _click("r Reject"),
        menu.curses.KEY_END,
        _click("Book 27"),  # the list has scrolled
        _click("d Defer"),
        _click("Book 28"),
        _click("a Accept"),
        _click("p Clear"),
        _click("c Commit"),
    ]
    decided, _text = _queue_with_clicks(monkeypatch, steps)
    assert decided == {"id2": "accept", "id5": "reject", "id27": "defer"}


@pytest.mark.parametrize(
    "button, decision",
    [("A Accept", "accept"), ("R Reject", "reject"), ("D Defer", "defer")],
)
def test_queue_bulk_buttons_touch_only_shown_rows(monkeypatch, button, decision):
    monkeypatch.setattr(menu, "_tui_prompt_str", lambda label, default: "Book 1")
    steps = [_click("/ Filter"), _click(button), _click("c Commit")]
    decided, text = _queue_with_clicks(monkeypatch, steps)
    assert decided == {f"id{i}": decision for i in range(10, 20)}
    assert "30 shown:" in text[0] and "10 shown:" in text[1]


def test_queue_cancel_and_empty_filter_buttons(monkeypatch):
    assert _queue_with_clicks(monkeypatch, [_click("q Cancel")])[0] is None
    # With no rows shown the decision buttons are dead; commit still works.
    monkeypatch.setattr(menu, "_tui_prompt_str", lambda label, default: "zzz")
    steps = ["/", *[_click(t) for t in ("a Accept", "A Accept", "c Commit")]]
    decided, text = _queue_with_clicks(monkeypatch, steps)
    assert decided == {} and "0 shown:" in text[1]


def test_queue_filter_text_is_never_a_button(monkeypatch):
    monkeypatch.setattr(menu, "_tui_prompt_str", lambda label, default: "B  q x  c y")
    items = [review.ReviewItem("x", "B  q x  c y")]
    steps = ["/", _click("q x", nth=1), _click("c y", nth=1), "a", "c"]
    decided, text = _queue_with_clicks(monkeypatch, steps, items)
    assert decided == {"x": "accept"} and len(text) == 5


def test_queue_panes_open_scroll_and_close_by_mouse(monkeypatch):
    down, up = "BUTTON5_PRESSED", "BUTTON4_PRESSED"
    steps = [
        (5, 5, down, 0),
        _click("v Detail"),
        (5, 5, down, 0),
        (5, 5, down, 0),
        (5, 5, up, 0),
        _click("detail 1.05"),
        _click("a Accept"),
        _click("v List"),
        _click("Tab Diff"),
        _click("s Layout"),
        _click("Tab List"),
        (5, 5, up, 0),
        _click("c Commit"),
    ]
    decided, text = _queue_with_clicks(monkeypatch, steps)
    assert decided == {"id1": "accept"}  # the pane's wheel left the row alone
    assert ">[ ] Book 01" in text[1]
    first = [re.search(r"detail 1\.(\d\d)", frame) for frame in text]
    assert [m and int(m[1]) for m in first[2:8]] == [0, 3, 6, 3, 3, 3]
    assert ">[a] Book 01" in text[8]
    assert "[Diff: unified]" in text[9] and "[Diff: side-by-side]" in text[10]
    assert ">[ ] Book 00" in text[12]
    # A diff too narrow for two columns does not offer the layout button.
    _decided, text = _queue_with_clicks(monkeypatch, ["\t", "q"], w=40)
    assert "s Layout" not in text[1]


def test_queue_wheel_stops_at_both_ends(monkeypatch):
    up, down = (3, 3, "BUTTON4_PRESSED", 0), (3, 3, "BUTTON5_PRESSED", 0)
    _d, text = _queue_with_clicks(monkeypatch, [up, *[down] * 40, "q"], h=10)
    assert ">[ ] Book 00" in text[1] and ">[ ] Book 29" in text[-1]
    items = [review.ReviewItem("x", "only")]
    monkeypatch.setattr(menu, "_tui_prompt_str", lambda label, default: "zzz")
    assert _queue_with_clicks(monkeypatch, ["/", down, up, "c"], items)[0] == {}


def test_queue_clicks_after_a_resize_use_the_new_layout(monkeypatch):
    # The old position of a button means nothing once the screen changed.
    items = [review.ReviewItem(f"id{i}", f"Book {i:02d}") for i in range(30)]
    scr_h = {"h": 24}
    real = _FakeScr.getmaxyx
    monkeypatch.setattr(_FakeScr, "getmaxyx", lambda self: (scr_h["h"], real(self)[1]))
    frames = []

    def shrink(label, default):
        scr_h["h"] = 12
        return default

    monkeypatch.setattr(menu, "_tui_prompt_str", shrink)
    steps = [
        "/",
        (23, 2, "BUTTON1_CLICKED", 0),  # where "c Commit" was
        _click("a Accept"),
        _click("c Commit"),
    ]
    run = lambda: review.review_queue("Queue", items)
    results, frames = _run_with_clicks(monkeypatch, run, steps)
    assert [r.id for r in results if r.decision == "accept"] == ["id0"]
    assert max(y for y, _x, _t in frames[1]) == 11


def test_menu_ignores_hints_it_has_no_key_for(monkeypatch):
    # In a menu that filters, "n" would be typed into the filter.
    run = _pick([f"Item {i}" for i in range(20)], hints="⏎ Select  n New  / Find")
    steps = [_click("n New"), _click("/ Find"), "\r"]
    result, frames = _run_with_clicks(monkeypatch, run, steps)
    assert result == (0, 0)
    assert all("n New" in "".join(t for _y, _x, t in frame) for frame in frames)


_QUEUE_CHILD = (
    "import sys, vir_tui as v\n"
    "items = [v.ReviewItem(str(i), f'Book {i}') for i in range(30)]\n"
    "got = v.review_queue('Q', items)\n"
    "sys.stderr.write(repr([(r.id, r.decision.value) for r in got"
    " if r.decision != 'pending']))\n"
)


def test_pty_queue_by_mouse_alone():
    if not menu.HAVE_CURSES:
        pytest.skip("curses unavailable")
    # Row 4 is Book 3; the buttons sit on the last two rows.
    clicks = [(4, 6, 2), (22, 11, 1), (23, 0, 1)]
    assert _click_child(_QUEUE_CHILD, clicks)[0] == "[('3', 'reject')]"


def test_pty_resize_moves_the_buttons():
    if not menu.HAVE_CURSES:
        pytest.skip("curses unavailable")
    clicks = [(4, 6, 1), (22, 0, 1), (15, 80), (23, 0, 1), (14, 0, 1)]
    assert _click_child(_QUEUE_CHILD, clicks)[0] == "[('3', 'accept')]"


def test_pty_mouse_mode_is_reset_after_an_exception():
    if not menu.HAVE_CURSES:
        pytest.skip("curses unavailable")
    code = (
        "import vir_tui\n"
        "with vir_tui.interactive_session():\n"
        "    vir_tui.tui_select('T', [('', ['One'])])\n"
        "    raise SystemExit(3)\n"
    )
    _err, stream = _click_child(code, [], keys=b"q")
    modes = re.findall(rb"\x1b\[\?[0-9;]*1000([hl])", stream)
    assert b"h" in modes and modes[-1] == b"l"


def test_mouse_demo_runs():
    if not menu.HAVE_CURSES:
        pytest.skip("curses unavailable")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    demo = os.path.join(root, "examples", "mouse_demo.py")
    code = f"import runpy\nrunpy.run_path({demo!r}, run_name='__main__')"
    down = b"\x1bOB"
    # Open the host-drawn panel, leave it, and quit.
    err, stream = _click_child(code, [], keys=down * 6 + b"\r" + b"q" + b"q")
    assert err == "" and b"Picked: " in stream
