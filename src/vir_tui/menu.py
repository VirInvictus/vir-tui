"""Everything interactive in vir-tui: the curses session lifecycle, the
arrow-key menu with type-to-filter, boxed prompts, the pannable pager, the
progress box, theme overrides, and the stdout/stderr capture wrapper.

Sections, top to bottom: session lifecycle, cancellation and boxed prompts,
notices and text fallbacks, color pairs and theming, cell-width helpers, the
progress box, the interactive menu, the pager, and capture. Every widget
routes through _with_screen(), which draws into the persistent session
screen or boots a one-shot curses wrapper; every curses surface degrades to
plain text when curses or a TTY is missing. Stdlib only."""

import bisect
import io
import math
import os
import re
import subprocess
import sys
import time
import traceback
import warnings
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import chain
from typing import TYPE_CHECKING, Any, Self, TypedDict
from collections.abc import Callable, Iterator, Sequence

try:
    import curses

    HAVE_CURSES = True
except ImportError:
    curses: Any = None
    HAVE_CURSES = False

if TYPE_CHECKING:
    from curses import window as _CursesWindow
elif HAVE_CURSES:
    # Runtime binding so introspection (inspect.signature,
    # typing.get_type_hints) of the annotated names keeps working wherever
    # curses exists (#32). Import-time safety on a curses-less interpreter
    # comes from PEP 649 deferring annotation evaluation, not from quoting.
    from curses import window as _CursesWindow

from . import core, mouse
from .core import _caret_picture, _sanitize_controls, tqdm

# =====================================
# Session lifecycle
# =====================================


def _fd_is_tty(fd: int) -> bool:
    """Whether a process descriptor is a terminal. Checked on the raw fd
    rather than the sys.stdin/sys.stdout objects: curses draws on the
    descriptor, so a Python-level stdout swap (capture_output,
    contextlib.redirect_stdout) must not read as a piped terminal, and a
    closed descriptor (which makes CPython set sys.stdout to None) must
    degrade, never crash an import (#2/#3)."""
    try:
        return os.isatty(fd)
    except OSError:
        return False


# One-shot widget boot permission: curses may engage the terminal only when
# BOTH stdin and stdout descriptors are TTYs. stdout matters as much as
# stdin: booting a one-shot (or a session) into a piped stdout used to write
# screen-control bytes into the redirect. open_screen() enforces the same
# rule, and tui_active() deliberately does NOT read this flag (#2/#3).
_USE_CURSES = HAVE_CURSES and _fd_is_tty(0) and _fd_is_tty(1)

# One persistent curses screen per interactive session. interactive_session
# opens it once and every widget draws into it, so multi-prompt flows no
# longer flash to the shell between widgets (each widget used to be its own
# curses.wrapper init/teardown). None when no session owns a screen — widgets
# invoked directly then fall back to a one-shot wrapper session.
_SCREEN: _CursesWindow | None = None

# Set for good once anything opens a curses surface in this process (a
# session screen or a one-shot widget boot): reset_terminal only repairs
# terminals curses actually engaged.
_CURSES_TOUCHED = False


def _with_screen[T](fn: Callable[[_CursesWindow], T]) -> T:
    """Run a widget body against the session's persistent screen, or in a
    one-shot curses.wrapper session when no session owns one. Colors are
    initialized here (or in open_screen), not per widget."""
    if _SCREEN is not None:
        return fn(_SCREEN)

    def _boot(stdscr: _CursesWindow) -> T:
        global _SCREEN, _CURSES_TOUCHED
        _CURSES_TOUCHED = True
        _init_tui_colors()
        _enable_mouse()
        # Publish the one-shot screen for the wrapper's duration: a nested
        # widget call (e.g. the pager's "/" search prompt) must reuse this
        # screen instead of re-entering curses.wrapper, whose finally block
        # runs endwin() on the live outer session and leaves it in cooked
        # mode. session_screen() and ProgressBox also see it mid-run.
        _SCREEN = stdscr
        try:
            return fn(stdscr)
        finally:
            _SCREEN = None

    return curses.wrapper(_boot)


def open_screen() -> _CursesWindow | None:
    """Start the session screen (initscr + the modes curses.wrapper would
    set). Returns the screen, or None when curses can't start on this
    terminal; the caller degrades the whole session to the text menu."""
    global _SCREEN, _USE_CURSES, _CURSES_TOUCHED
    if not HAVE_CURSES or not (_fd_is_tty(0) and _fd_is_tty(1)):
        # Same degrade contract as close_screen: touch nothing curses-shaped,
        # so the documented "returns None" path cannot crash on the unbound
        # curses name (the except clause below never evaluates here). A
        # non-TTY stdout descriptor must never see initscr's escape bytes
        # (#2/#3), so text_mode() is flipped to agree with the None return.
        _USE_CURSES = False
        return None
    try:
        _CURSES_TOUCHED = True
        stdscr = curses.initscr()
        curses.noecho()
        curses.cbreak()
        stdscr.keypad(True)
        _init_tui_colors()
        _enable_mouse()
        _SCREEN = stdscr
        _USE_CURSES = True
        return stdscr
    except curses.error, ValueError:
        # initscr may have partially engaged the terminal; put it back, and
        # the mode flag flips: a None return means no curses session, and
        # leaving _USE_CURSES True made text_mode() lie to manual open_screen
        # callers after a failed boot (#21 — interactive_session used to
        # compensate, its callers had no way to). ValueError covers the
        # out-of-palette color id init_pair raises during color init (#34):
        # any boot failure cleans up and degrades, never strands
        # noecho/cbreak.
        _USE_CURSES = False
        try:
            if not curses.isendwin():
                curses.endwin()
        except curses.error:
            pass
        return None


def close_screen() -> None:
    """End the session screen. Idempotent and guarded, so it is safe after a
    mid-session degrade already ended the screen. Ending a real session also
    flips text_mode() back to True: after close_screen no TUI is active."""
    global _SCREEN, _USE_CURSES
    had_screen = _SCREEN is not None
    _SCREEN = None
    if had_screen:
        # Only a session that owned a screen resets the flag: a defensive
        # close with no session must not change one-shot widget routing.
        _USE_CURSES = False

    if not HAVE_CURSES:
        return
    try:
        if not curses.isendwin():
            try:
                curses.echo()
                curses.nocbreak()
            except curses.error:
                pass
            curses.endwin()
    except curses.error:
        pass


def session_screen() -> _CursesWindow | None:
    """The persistent curses screen owned by an open interactive session, or
    None. Host apps publish it to their own widgets (progress boxes) so those
    render into the session's screen instead of starting one of their own."""
    return _SCREEN


def text_mode() -> bool:
    """True when the session runs without curses (no TTY, no curses module,
    or a mid-session degrade). Hosts use it to pick text-only affordances
    (e.g. printing an error line at a text menu instead of redrawing)."""
    return not _USE_CURSES


def tui_active() -> bool:
    """True while a curses surface owns the terminal: a session screen is
    open, or a one-shot widget is mid-run. Capability alone does not count:
    curses being importable on a TTY is not an active TUI, and hosts gating
    their own ANSI printing on this used to strip their own color in plain
    interactive CLIs (#3). Hosts gate their ANSI printing and progress
    handling here instead of re-deriving the check (the IN_TUI-style flags
    consumers used to carry)."""
    return _SCREEN is not None


@contextmanager
def interactive_session() -> Iterator[_CursesWindow | None]:
    """Own the persistent session screen for a host's interactive menu loop.

    Opens the curses session (yielding None when the terminal can't support
    one, with the whole session degraded to the text fallback) and always
    closes it on exit. A nested interactive_session borrows the enclosing
    session's screen instead of opening its own: only the owning context
    closes the screen, so an inner exit can no longer clear the shared state
    and strand the outer session in text mode (#22). KeyboardInterrupt is
    re-raised after cleanup so hosts keep translating it into their own exit
    code (conventionally 130) without the terminal staying broken. Replaces
    the open_screen/try/finally/close_screen boilerplate CalibreQuarry and
    Lattice each carried.
    """
    if _SCREEN is not None:
        # Borrow: the owner's finally does the teardown, so nothing here may
        # endwin or clear the shared state mid-session.
        yield _SCREEN
        return
    stdscr = open_screen()
    try:
        try:
            yield stdscr
        except KeyboardInterrupt:
            if _SCREEN is None:
                print()
            raise
    finally:
        close_screen()


def _degrade_to_text() -> None:
    """A mid-session curses failure (terminal died, capability lost): suspend
    the screen and flip the whole session to the text fallback. endwin puts
    the terminal back in normal mode and nothing refreshes it afterwards, so
    plain print/input work from here on."""
    global _USE_CURSES
    _USE_CURSES = False

    close_screen()


# =====================================
# Cancellation and boxed prompts
# =====================================


class CancelledError(Exception):
    """Raised when the user cancels a prompt (Esc in the TUI, Ctrl-C/EOF at
    a text prompt); the active prompt chain unwinds back to the menu instead
    of launching a mode with defaults."""


# Deprecated private alias, kept so older imports of menu._Cancelled keep
# resolving; the public export warns and both go away in 3.0.
_Cancelled = CancelledError


def _prompt_str(label: str, default: str | None) -> str | None:
    """One prompt. Returns the entered value (the default on bare Enter), or
    None when the user cancelled."""
    if _USE_CURSES:
        return _tui_prompt_str(label, default)
    display = default if default else ""
    try:
        raw = input(f"  {_single_line(label)} [{_field_text(display)}]: ").strip()
    except EOFError, KeyboardInterrupt:
        print()
        return None
    return raw or (default or "")


def ask(label: str, default: str | None) -> str:
    """_prompt_str that raises CancelledError instead of returning None, so
    a multi-prompt handler aborts as one unit."""
    val = _prompt_str(label, default)
    if val is None:
        raise CancelledError
    return val


def ask_yn(label: str, default: str = "N") -> bool:
    """Yes/no prompt: a box with Yes and No buttons, or a typed answer in
    text mode, where anything starting with y is a yes. ``default`` picks
    the button Enter presses. Raises CancelledError on cancel, like ask()."""
    if _USE_CURSES:
        return _tui_yes_no(label, default.strip().lower().startswith("y"))
    return ask(label, default).lower().startswith("y")


def prompt_out(label: str, default: str) -> str:
    """Output-path prompt: expands ~ (no shell is there to do it) but is not
    made absolute, so relative paths keep their current meaning."""
    return os.path.expanduser(ask(label, default) or default)


def out_note(path: str | None) -> str:
    """Results-pager footer saying where a report landed, so 'where did my
    report go' answers itself."""
    return f"Report written to {os.path.abspath(path)}" if path else ""


def prompt_int(label: str, default: int) -> int:
    """Integer prompt that re-asks until the input parses. Raises
    CancelledError on cancel, like ask()."""
    prompt = label
    while True:
        s = ask(prompt, str(default)).strip()
        try:
            return int(s)
        except ValueError:
            prompt = f"{label} (not a number, try again)"


def prompt_float(
    label: str,
    default: float,
    lo: float | None = None,
    hi: float | None = None,
) -> float:
    """Float prompt with optional inclusive bounds; re-asks with a reason on
    non-numeric or out-of-range input. Esc still cancels (CancelledError)."""
    prompt = label
    while True:
        s = ask(prompt, f"{default:g}").strip()
        try:
            val = float(s)
        except ValueError:
            prompt = f"{label} (not a number, try again)"
            continue
        if not math.isfinite(val):
            # nan/inf/-inf parse as floats and slip past one-sided bounds
            # (every comparison with nan is False), so they must be
            # rejected before the range checks (#6).
            prompt = f"{label} (not a number, try again)"
            continue
        if lo is not None and hi is not None and not lo <= val <= hi:
            prompt = f"{label} (must be between {lo:g} and {hi:g})"
            continue
        if lo is not None and val < lo:
            prompt = f"{label} (must be >= {lo:g})"
            continue
        if hi is not None and val > hi:
            prompt = f"{label} (must be <= {hi:g})"
            continue
        return val


def prompt_path(label: str, default: str = "", *, must_exist: bool = True) -> str:
    """Path prompt: expands `~` and returns an absolute path. With
    ``must_exist`` it re-asks (with a notice) until the path exists, so
    hosts stop hand-rolling existence loops. Esc still cancels, and so does
    Ctrl-C anywhere in the cycle, notices included (#25)."""

    def _notice(msg: str) -> None:
        # flash no longer swallows KeyboardInterrupt (#25), so the notice
        # translates it into the prompt's own cancel contract (the same
        # CancelledError editing and Esc produce) instead of re-asking.
        try:
            flash(msg)
        except KeyboardInterrupt:
            raise CancelledError from None

    prompt = label
    while True:
        raw = ask(prompt, default)
        if not raw.strip():
            # abspath("") is os.getcwd(), which always exists, so a bare
            # Enter with no default used to silently return the working
            # directory (#6).
            _notice("Path cannot be empty")
            continue
        path = os.path.abspath(os.path.expanduser(raw))
        if not must_exist or os.path.exists(path):
            return path
        # A one-line flash, not notify()'s full-screen pager: a path typo
        # should not cost a second keypress beyond dismissing the notice.
        _notice(f"Not found: {path}")


def confirm(label: str, default: bool = False, *, danger: bool = False) -> bool:
    """Yes/no gate worded for destructive actions. ``danger`` prefixes the
    label and forces the safe No default regardless of ``default``. Yes then
    takes two deliberate steps: choosing it (y, an arrow, or a click), then
    accepting. In text mode it approves only an explicit y/yes: bare Enter
    and words that merely start with y ("yesterday") cannot authorize
    anything (#11). Ordinary prompts keep the caller's default."""
    text = f"DANGER: {label}" if danger else label
    if danger and _USE_CURSES:
        return _tui_yes_no(text, False, danger=True)
    if danger:
        return ask(text, "N").strip().lower() in ("y", "yes")
    return ask_yn(text, "y" if default else "N")


# =====================================
# Notices and text fallbacks
# =====================================


def notify(msg: str) -> None:
    """A notice the user must see before the next menu redraw."""
    if _USE_CURSES:
        tui_page("Notice", msg)
    else:
        print(f"  {_sanitize_controls(msg)}")


def flash(msg: str) -> None:
    """A one-line status notice on the hints row: any key or click dismisses
    it. For
    lightweight acknowledgements (a path typo, a setting flip) whose weight
    does not justify the full-screen pager notify() runs. Prints in text
    mode."""

    def _run(stdscr: _CursesWindow) -> None:
        _curs_set(0)
        text = f"  {_single_line(msg)}  "
        while True:
            stdscr.erase()
            h, w = stdscr.getmaxyx()
            # Narrow panes: truncate to fit row h-1 without touching the
            # bottom-right corner cell where curses raises on scroll-advance;
            # normal widths stay byte-identical (#36).
            if _cell_width(text) >= w:
                draw_text = _fit_cells(text, max(0, w - 1))
            else:
                draw_text = text
            _safe_addstr(
                stdscr,
                h - 1,
                max(0, (w - _cell_width(draw_text)) // 2),
                draw_text,
                curses.color_pair(_CP_HINT) | curses.A_REVERSE,
            )
            stdscr.refresh()
            # Keep waiting across terminal resizes so the notice redraws at
            # the new geometry instead of dismissing unread (#43).
            key = _next_key(stdscr)
            if key == curses.KEY_MOUSE:
                # A click acknowledges; the wheel or half a click does not.
                event = mouse.read_mouse()
                if event is not None and event.activates:
                    return
            elif key != curses.KEY_RESIZE:
                return

    if _USE_CURSES:
        # No KeyboardInterrupt handler: swallowing it made Ctrl-C during
        # prompt_path's "Not found" notice vanish and the prompt re-ask
        # (#25). The key propagates; callers translate it (the prompt chain
        # cancels, top-level CLIs exit 130).
        try:
            _with_screen(_run)
        except curses.error:
            _degrade_to_text()
            print(f"  {_single_line(msg)}")
    else:
        print(f"  {_single_line(msg)}")


def box_menu(
    title: str, sections: list[tuple[str, list[str]]], width: int = 44
) -> None:
    """Fallback text menu for environments without curses. Drawn through
    the shared cell helpers and the themed glyph table like the curses
    boxes: hardcoded glyphs ignored configure_theme, and code-point
    formatting let CJK and long labels break the right border (#8)."""
    hw = width - 2  # fill cells between the corners
    iw = width - 4  # inner cells between "║ " and " ║"
    print("\n  " + _glyph("tl") + _hfill(_glyph("hline"), hw) + _glyph("tr"))
    print(
        "  "
        + _glyph("vline")
        + " "
        + _center_cells(_single_line(title), iw)
        + " "
        + _glyph("vline")
    )
    print("  " + _glyph("join_l") + _hfill(_glyph("hline"), hw) + _glyph("join_r"))
    first = True
    for header, items in sections:
        if not first:
            print(
                "  "
                + _glyph("soft_l")
                + _hfill(_glyph("hline_light"), hw)
                + _glyph("soft_r")
            )
        first = False
        if header:
            print(
                "  "
                + _glyph("vline")
                + "  "
                + _pad_cells(_single_line(header), iw - 1)
                + " "
                + _glyph("vline")
            )
        for item in items:
            print(
                "  "
                + _glyph("vline")
                + "    "
                + _pad_cells(_single_line(item), iw - 3)
                + " "
                + _glyph("vline")
            )
    print("  " + _glyph("bl") + _hfill(_glyph("hline"), hw) + _glyph("br"))


def pause() -> None:
    """Wait for user acknowledgement before redrawing: the curses
    'Press Enter' box, or an input() line in text mode."""
    if _USE_CURSES:
        _tui_pause()
        return
    try:
        input("\n  Press Enter to continue...")
    except EOFError, KeyboardInterrupt:
        pass


# Private name the internal callers (and any older external ones) use.
_pause = pause


# =====================================
# Color pairs and theming
# =====================================


_CP_FRAME = 1
_CP_TITLE = 2
_CP_HEADER = 3
_CP_ITEM = 4
_CP_SELECTED = 5
_CP_HINT = 6

# Public aliases: hosts rendering their own widgets into the session screen
# (progress boxes, custom panels) use these instead of hand-mirroring the
# private numeric ids, which would break silently if vir-tui restyled.
CP_FRAME = _CP_FRAME
CP_TITLE = _CP_TITLE
CP_HEADER = _CP_HEADER
CP_ITEM = _CP_ITEM
CP_SELECTED = _CP_SELECTED
CP_HINT = _CP_HINT

# Theme overrides: hosts remap color pairs and box glyphs per app via
# configure_theme() instead of hand-mirroring ids or forking widgets.

_PAIR_NAMES = ("frame", "title", "header", "item", "selected", "hint")
_PAIR_OVERRIDES: dict[str, tuple[int, int]] = {}

# The built-in look, as a map so theme presets can key off it.
_BUILTIN_PAIRS: dict[str, tuple[int, int]] = {}


def _builtin_pairs() -> dict[str, tuple[int, int]]:
    if not _BUILTIN_PAIRS:
        # curses' color constants are fixed integers (black 0, yellow 3,
        # cyan 6, white 7); the literals keep the presets importable on
        # curses-less interpreters (#52).
        c = curses.COLOR_CYAN if HAVE_CURSES else 6
        k = curses.COLOR_BLACK if HAVE_CURSES else 0
        w = curses.COLOR_WHITE if HAVE_CURSES else 7
        _BUILTIN_PAIRS.update(
            {
                "frame": (c, -1),
                "title": (w, -1),
                "header": (curses.COLOR_YELLOW if HAVE_CURSES else 3, -1),
                "item": (w, -1),
                "selected": (k, c),
                "hint": (w, -1),
            }
        )
    return _BUILTIN_PAIRS


_GLYPH_DEFAULTS = {
    "tl": "╔",
    "tr": "╗",
    "bl": "╚",
    "br": "╝",
    "join_l": "╠",
    "join_r": "╣",
    "soft_l": "╟",
    "soft_r": "╢",
    "hline": "═",
    "hline_light": "─",
    "vline": "║",
    "pointer": "►",
    "block": "█",
    "block_light": "░",
}
_ASCII_GLYPHS = {
    "tl": "+",
    "tr": "+",
    "bl": "+",
    "br": "+",
    "join_l": "+",
    "join_r": "+",
    "soft_l": "+",
    "soft_r": "+",
    "hline": "-",
    "hline_light": "-",
    "vline": "|",
    "pointer": ">",
    "block": "#",
    "block_light": ".",
}
_GLYPHS: dict[str, str] = {}


class _ThemePreset(TypedDict):
    color_pairs: dict[str, tuple[int, int]]
    glyphs: dict[str, str]


# Named presets (issue #12): a host picks a whole look instead of
# hand-building pair/glyph maps. Pairs use the fixed curses integer ids
# so the map builds on curses-less interpreters too.
_THEME_PRESETS: dict[str, _ThemePreset] = {
    "default": {"color_pairs": {}, "glyphs": {}},
    "hacker": {
        "color_pairs": {
            "frame": (2, -1),
            "title": (2, -1),
            "header": (3, -1),
            "item": (2, -1),
            "selected": (0, 2),
            "hint": (2, -1),
        },
        "glyphs": {
            "tl": "┏",
            "tr": "┓",
            "bl": "┗",
            "br": "┛",
            "join_l": "┠",
            "join_r": "┨",
            "soft_l": "┝",
            "soft_r": "┥",
            "hline": "━",
            "hline_light": "┄",
            "vline": "┃",
            "pointer": "▸",
            "block": "▓",
            "block_light": "░",
        },
    },
}

# Set by configure_theme(preset=...): an explicit preset (including
# "default") overrides VIR_TUI_THEME for both the curses widgets and the
# core CLI styling.
_EXPLICIT_PRESET: str | None = None


def _env_theme() -> str:
    """The environment-selected preset: VIR_TUI_THEME names one of
    available_themes(); an unknown value falls back to "default" so a
    typo can never crash a CLI (#12)."""
    name = os.environ.get("VIR_TUI_THEME") or "default"
    return name if name in _THEME_PRESETS else "default"


def available_themes() -> tuple[str, ...]:
    """Theme preset names configure_theme(preset=...) and VIR_TUI_THEME
    accept, so a host can wire a --theme choice straight into argparse."""
    return tuple(_THEME_PRESETS)


def configure_theme(
    *,
    preset: str | None = None,
    color_pairs: dict[str, tuple[int, int]] | None = None,
    glyphs: dict[str, str] | None = None,
) -> None:
    """Host-level theme remapping; call once at startup, before the first
    widget runs.

    ``preset`` names a whole look from :func:`available_themes`
    ("default" or "hacker"): its color pairs and glyphs apply and the core
    CLI styling (``info``/``success``/... prefixes and banners) follows
    it. ``color_pairs`` and ``glyphs`` then override individual keys on
    top of the preset. Without a ``preset`` the maps update incrementally
    as before, and VIR_TUI_THEME selects a preset for hosts that never
    call this (an explicit preset, even "default", always wins). Unknown
    names raise ValueError: a silent typo would leave a host's widgets
    half-restyled. Everything is validated before anything is applied, so
    a wrong-shaped entry cannot leave half a theme behind.

    ``color_pairs`` maps semantic pair names ("frame", "title", "header",
    "item", "selected", "hint") to ``(fg, bg)`` curses color constants
    (e.g. ``(curses.COLOR_CYAN, -1)``), applied at the next color
    initialization (the next screen open). ``glyphs`` maps glyph names
    ("tl", "tr", "bl", "br", "join_l", "join_r", "soft_l", "soft_r",
    "hline", "hline_light", "vline", "pointer", "block", "block_light") to
    single characters, effective immediately.
    """
    if preset is not None and preset not in _THEME_PRESETS:
        raise ValueError(
            f"unknown theme preset {preset!r}; expected one of {sorted(_THEME_PRESETS)}"
        )
    pairs = dict(color_pairs or {})
    for name, pair in pairs.items():
        if name not in _PAIR_NAMES:
            raise ValueError(
                f"unknown color pair {name!r}; expected one of {_PAIR_NAMES}"
            )
        if (
            not isinstance(pair, tuple)
            or len(pair) != 2
            or not all(isinstance(c, int) and not isinstance(c, bool) for c in pair)
        ):
            # bool is an int subclass; True/False as color ids would render
            # nonsense pairs (#9).
            raise ValueError(
                f"color pair {name!r} must be an (fg, bg) tuple of curses "
                f"color ints, got {pair!r}"
            )
    glyph_overrides = dict(glyphs or {})
    frame_glyphs = set(_GLYPH_DEFAULTS) - {"pointer"}
    for name, ch in glyph_overrides.items():
        if name not in _GLYPH_DEFAULTS:
            raise ValueError(
                f"unknown glyph {name!r}; expected one of {sorted(_GLYPH_DEFAULTS)}"
            )
        if not isinstance(ch, str) or len(ch) != 1:
            raise ValueError(f"glyph {name!r} must be a single character, got {ch!r}")
        if not ch.isprintable():
            # A newline or escape as a box glyph corrupts the frame (#9).
            raise ValueError(f"glyph {name!r} must be printable, got {ch!r}")
        if name in frame_glyphs and _char_cells(ch) != 1:
            # Frame geometry assumes one-cell borders; the fill helper can
            # space a wide fill glyph out, corners and bars cannot (#9).
            raise ValueError(f"glyph {name!r} must be one display cell, got {ch!r}")
    # All inputs validated: apply. A preset replaces the override maps
    # (its own keys first, explicit keys on top); no preset updates
    # incrementally, exactly as before.
    if preset == "default":
        _PAIR_OVERRIDES.clear()
        _GLYPHS.clear()
    elif preset is not None:
        base = _THEME_PRESETS[preset]
        _PAIR_OVERRIDES.clear()
        _PAIR_OVERRIDES.update(base["color_pairs"])
        # Preset glyphs resolve lazily in _glyph() so ASCII-only locales still
        # degrade safely unless the caller passed explicit glyph overrides (#51).
        _GLYPHS.clear()
    _PAIR_OVERRIDES.update(pairs)
    _GLYPHS.update(glyph_overrides)
    # The CLI styling follows an explicit preset. A call without one is a
    # map tweak, so it must not silently unpin a preset a host chose
    # earlier; only passing a preset (including "default") re-pins.
    if preset is not None:
        global _EXPLICIT_PRESET
        _EXPLICIT_PRESET = preset
        core._set_cli_theme(preset)


def _glyph(name: str) -> str:
    """Resolve one glyph lazily through the same three layers _init_tui_colors
    uses: explicit configure_theme overrides, active preset (explicit preset
    or VIR_TUI_THEME), then built-in defaults (#52). Degrades to ASCII when
    stdout cannot encode Unicode box glyphs (#51)."""
    if name in _GLYPHS:
        return _GLYPHS[name]
    if not core._supports_unicode():
        return _ASCII_GLYPHS[name]
    theme = _EXPLICIT_PRESET or _env_theme()
    preset = _THEME_PRESETS.get(theme)
    if preset is not None and name in preset["glyphs"]:
        return preset["glyphs"][name]
    return _GLYPH_DEFAULTS[name]


def _init_tui_colors() -> None:
    """Set up curses color pairs for the TUI menus. Non-fatal: a terminal
    without color support gets a monochrome TUI instead of a dead one.
    Layered: built-in defaults, then the effective theme's preset pairs
    (an explicit configure_theme preset, else VIR_TUI_THEME), then
    configure_theme() overrides."""
    theme = _EXPLICIT_PRESET or _env_theme()
    preset = _THEME_PRESETS.get(theme)
    preset_pairs = preset["color_pairs"] if preset is not None else {}
    defaults = {**_builtin_pairs(), **preset_pairs, **_PAIR_OVERRIDES}
    try:
        curses.start_color()
        curses.use_default_colors()
        for cp, name in (
            (_CP_FRAME, "frame"),
            (_CP_TITLE, "title"),
            (_CP_HEADER, "header"),
            (_CP_ITEM, "item"),
            (_CP_SELECTED, "selected"),
            (_CP_HINT, "hint"),
        ):
            fg, bg = defaults[name]
            try:
                curses.init_pair(cp, fg, bg)
            except curses.error, ValueError:
                # curses.error: a pair the terminal cannot render. ValueError:
                # an out-of-palette color id — init_pair validates against the
                # live COLORS at runtime, which configure_theme cannot know
                # before curses boots (#34). Either way one bad pair must not
                # abort the rest: the pairs that did apply stay applied and
                # the rest stay default.
                pass
    except curses.error:
        pass


def _enable_mouse() -> None:
    """Best-effort mouse activation (click-to-select, wheel events). A
    terminal or curses build without mouse support degrades to keyboard-only.
    mousemask is a global (curses) setting, so there is nothing to point at
    a specific screen."""
    try:
        curses.mousemask(curses.ALL_MOUSE_EVENTS if mouse._mouse_wanted() else 0)
    except curses.error:
        pass


# What a click on a hint sends: the key it names, through the same dispatch
# the keyboard uses (#65). A name with two halves is two buttons.
_HINT_KEYS: dict[str, tuple[tuple[str, str], ...]] = {
    "↑↓": (("↑", "KEY_UP"), ("↓", "KEY_DOWN")),
    "←→": (("←", "KEY_LEFT"), ("→", "KEY_RIGHT")),
    "←→ Home End": (
        ("←", "KEY_LEFT"),
        ("→", "KEY_RIGHT"),
        (" Home", "KEY_HOME"),
        (" End", "KEY_END"),
    ),
    "PgUp/PgDn": (("PgUp/", "KEY_PPAGE"), ("PgDn", "KEY_NPAGE")),
    "n/N": (("n/", "n"), ("N", "N")),
    "g/G": (("g/", "g"), ("G", "G")),
    "/": (("/", "/"),),
    "⏎": (("⏎", "\n"),),
    "⌫": (("⌫", "KEY_BACKSPACE"),),
    "Esc": (("Esc", "\x1b"),),
    "q": (("q", "q"),),
    "y": (("y", "y"),),
    "n": (("n", "n"),),
    "q/Esc": (("q/Esc", "q"),),
    "Ctrl-U": (("Ctrl-U", "\x15"),),
}

# A filter would type the other letters, so a menu's hints stop here.
_MENU_HINT_KEYS = {
    name: _HINT_KEYS[name]
    for name in ("↑↓", "PgUp/PgDn", "⏎", "⌫", "Esc", "q", "q/Esc")
}

# One hint: words joined by single spaces.
_HINT_RE = re.compile(r"\S+(?: \S+)*")


@dataclass(frozen=True)
class _KeyPress:
    """A clickable region that stands for a key."""

    key: str | int


def _map_hints(
    hits: mouse.HitMap[Any],
    y: int,
    x: int,
    text: str,
    start: int = 0,
    keys: dict[str, tuple[tuple[str, str], ...]] = _HINT_KEYS,
) -> None:
    """Make the hints in ``text``, drawn at ``(y, x)``, clickable. A hint is
    a run of text between double spaces that starts with a key's name;
    anything else is inert, and so is everything before ``start``, where
    typed text may sit."""
    for match in _HINT_RE.finditer(text, start):
        hint = match.group()
        named = [key for key in keys if f"{hint} ".startswith(f"{key} ")]
        parts = keys[max(named, key=len)] if named else ()
        pos = match.start()
        for i, (part, name) in enumerate(parts):
            # The last half also carries the label.
            end = match.end() if i == len(parts) - 1 else pos + len(part)
            hits.add(
                y,
                x + _cell_width(text[:pos]),
                1,
                _cell_width(text[pos:end]),
                _KeyPress(getattr(curses, name) if name[:4] == "KEY_" else name),
            )
            pos = end


def _draw_hints(
    stdscr: _CursesWindow, y: int, w: int, text: str, hits: mouse.HitMap[Any]
) -> None:
    """Draw a box's hint row, centered and cut to the terminal's width
    (#26), and make its hints clickable."""
    text = _fit_cells(text, w)
    x = max(0, (w - _cell_width(text)) // 2)
    _safe_addstr(stdscr, y, x, text, curses.color_pair(_CP_HINT) | curses.A_DIM)
    _map_hints(hits, y, x, text)


def _next_key(stdscr: _CursesWindow) -> str | int:
    """The next key. Anything but the mouse cancels a half-finished click."""
    key = stdscr.get_wch()
    if key != curses.KEY_MOUSE:
        mouse._forget_press()
    return key


_FILTER_MIN_ITEMS = 15
"""Type-to-filter arms at this many items: below it every key keeps its
classic meaning (``q`` quits, arrows and ``j``/``k`` navigate, other
letters are inert) and a filter would be noise."""

# One definition: the select hints default used to be spelled out (with a
# mix of escapes and literals) at both the curses and the public entry.
_SELECT_HINTS = "\u2191\u2193 Navigate  \u23ce Select  q Quit"


def _filter_visible(
    flat: list[tuple[int, int, str]], query: str
) -> list[tuple[int, int, str]]:
    """The flat ``(si, ii, label)`` entries whose label casefold-contains
    ``query``. Pure so type-to-filter is testable without a curses session."""
    if not query:
        return list(flat)
    q = query.casefold()
    return [e for e in flat if q in e[2].casefold()]


def _curs_set(visibility: int) -> None:
    """curs_set raises on terminals without cursor-visibility support; the
    cursor is cosmetic, so never let it kill a widget."""
    try:
        curses.curs_set(visibility)
    except curses.error:
        pass


_TUI_BOX_W = 46
_TUI_INNER = _TUI_BOX_W - 2  # chars between the two ║ borders


# =====================================
# Cell-width helpers
# =====================================


_char_cells = core._char_cells
_cell_width = core._cell_width


def _single_line(text: str) -> str:
    """Flatten control whitespace/characters for single-line framed rows so
    embedded newlines or tabs in dynamic host labels cannot break box
    borders (#47), and drop ESC and the C1 range so untrusted labels cannot
    carry terminal controls into a frame (#58). Ordinary ASCII spaces are
    preserved intact."""
    if not any(ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F for ch in text):
        return text
    text = text.replace("\r\n", "\n")
    out: list[str] = []
    for ch in text:
        if ch in ("\r", "\n", "\t"):
            out.append(" ")
        elif ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F:
            continue
        else:
            out.append(ch)
    return "".join(out)


def _field_text(text: str) -> str:
    """``text`` for display in a one-line prompt field: every control,
    newline and tab included, becomes a caret picture. A prompt's default is
    returned unchanged on Enter, so the field shows what is in it instead of
    dropping characters the way ``_single_line`` does (#77)."""
    return "".join(
        _caret_picture(ch) if ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F else ch
        for ch in text
    )


def _fit_cells(text: str, width: int) -> str:
    """``text`` truncated to at most ``width`` display cells; a wide
    character that would straddle the edge is dropped rather than drawn
    over the border."""
    out = []
    used = 0
    for ch in text:
        used += _char_cells(ch)
        if used > width:
            break
        out.append(ch)
    return "".join(out)


def _slice_cells_with_start(text: str, start: int, width: int) -> tuple[str, int]:
    """Return ``(slice, actual_start)`` for the run of ``text`` starting at
    display column ``start`` and at most ``width`` cells wide. A wide
    character straddling ``start`` is skipped, so ``actual_start`` may be
    ``start + 1``; zero-width marks whose base character was skipped before
    ``start`` are dropped rather than emitted orphaned (#37)."""
    out: list[str] = []
    pos = 0
    actual_start = start
    for ch in text:
        w = _char_cells(ch)
        if pos < start:
            pos += w
            continue
        if not out and w == 0 and start > 0:
            continue
        if pos + w > start + width:
            break
        if not out:
            actual_start = pos
        out.append(ch)
        pos += w
    return "".join(out), actual_start


def _slice_cells(text: str, start: int, width: int) -> str:
    """The run of ``text`` starting ``start`` display cells in and at most
    ``width`` cells wide (the pager's panning). A wide character straddling
    either edge is dropped: half a glyph renders as garbage."""
    return _slice_cells_with_start(text, start, width)[0]


def _tail_cells(text: str, width: int) -> str:
    """The last ``width`` display cells of ``text`` (the input field shows
    the tail once the cursor passes it); wide characters never split, and
    orphaned leading zero-width marks whose base character did not fit are
    stripped (#37)."""
    if width <= 0:
        return ""
    out: list[str] = []
    used = 0
    for ch in reversed(text):
        w = _char_cells(ch)
        if used + w > width:
            break
        out.append(ch)
        used += w
    if len(out) < len(text):
        while out and _char_cells(out[-1]) == 0:
            out.pop()
    return "".join(reversed(out))


def _pad_cells(text: str, width: int) -> str:
    """``text`` right-padded with spaces to exactly ``width`` cells (or
    truncated to it), so box rows always meet the borders. Padding is
    computed from the truncated width: a wide character dropped at an odd
    boundary used to leave the row a cell short (#4)."""
    fitted = _fit_cells(text, width)
    return fitted + " " * max(0, width - _cell_width(fitted))


def _center_cells(text: str, width: int) -> str:
    """``text`` centered in ``width`` cells (truncated and padded to
    exactly ``width`` when too wide)."""
    w = _cell_width(text)
    if w >= width:
        return _pad_cells(text, width)
    left = (width - w) // 2
    return " " * left + text + " " * (width - w - left)


def _hfill(glyph: str, cells: int) -> str:
    """A horizontal fill of exactly ``cells`` display cells built from
    ``glyph``; a remainder a wider glyph cannot divide lands as spaces so a
    themed glyph can never overshoot the frame."""
    fill = _char_cells(glyph) or 1
    count = max(0, cells // fill)
    return glyph * count + " " * max(0, cells - count * fill)


def _hborder(
    stdscr: _CursesWindow,
    y: int,
    x: int,
    inner: int,
    left: str,
    mid: str,
    right: str,
    attr: int,
) -> None:
    """One horizontal border row: corner glyphs around a fill of exactly
    ``inner`` display cells. Callers pass the width between the corners,
    so the fill spans it whole (subtracting the corners here drew every
    box 2 columns short, #4). Single-site so every box measures its fill
    in cells; the fill glyph can never overshoot the frame (a corner
    glyph wider than one cell still can, until configure_theme validates
    glyph widths)."""
    _safe_addstr(stdscr, y, x, left + _hfill(mid, inner) + right, attr)


# =====================================
# Progress
# =====================================


class ProgressBox:
    """Curses progress box matching the TUI style, with a tqdm-like API.

    Draws into the persistent session screen when an interactive session owns
    one; without one it prints plain carriage-returned text lines instead of
    starting a screen of its own, so pipes and redirects stay clean. Redraws
    are throttled (a full-screen erase per item on a 100k-item scan is
    visible flicker and wasted work), and the final update always draws.
    Progress is
    cosmetic: every draw failure is swallowed, never fatal to the mode.
    """

    _MIN_REDRAW_S = 0.1

    def __init__(self, total: int, desc: str = "") -> None:
        self.total = max(0, int(total))
        self.desc = desc
        self.current = 0
        self._last_draw = 0.0
        self._closed = False
        self._dirty = False
        self._ended_line = False  # the text fallback's line is terminated
        self.draw()

    def set_description(self, desc: str) -> None:
        """tqdm-parity alias for changing the header text mid-run."""
        self.desc = desc
        self.draw()

    def update(self, n: int = 1) -> None:
        if self._closed:
            return
        prev = self.current
        self.current += n
        # Bypass the throttle only on the single crossing into completion for
        # a positive total; total == 0 and over-budget updates stay throttled
        # and close() flushes any dirty final count (#38).
        reached_total = self.total > 0 and prev < self.total <= self.current
        if reached_total or time.monotonic() - self._last_draw >= self._MIN_REDRAW_S:
            self.draw()
        else:
            # Throttled away: the new count is not on screen yet.
            self._dirty = True

    def close(self) -> None:
        """Release the display. The session screen is the session's to tear
        down (the next menu redraw erases the box); the text fallback ends
        its in-place line with exactly one newline (draw() used to emit one
        on completion AND close() another, #7). A run that ended short of
        total still gets its throttled final state drawn, so the box never
        closes on a stale count."""
        if self._closed:
            return
        self._closed = True
        if self._dirty:
            self.draw()
        out = sys.stdout
        if (
            _SCREEN is None
            and out is not None
            and out.isatty()
            and not self._ended_line
        ):
            try:
                out.write("\n")
                out.flush()
            except OSError:
                pass
            self._ended_line = True

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _text_line(self) -> str:
        # Clamped: an over-budget total (current > total) used to draw a bar
        # wider than bar_len (#7). total == 0 reads as 0% until close.
        percent = (
            min(1.0, max(0.0, self.current / self.total)) if self.total > 0 else 0.0
        )
        bar_len = 30
        filled = int(bar_len * percent)
        bar = _glyph("block") * filled + _glyph("block_light") * (bar_len - filled)
        desc = _single_line(self.desc)
        return f"{desc}: |{bar}| {self.current}/{self.total} ({percent * 100:.0f}%)"

    def draw(self) -> None:
        self._dirty = False
        self._last_draw = time.monotonic()
        scr = _SCREEN
        try:
            if scr is not None:
                self._draw_curses(scr)
            elif sys.stdout is not None and sys.stdout.isatty():
                # Erase to end-of-line so a shorter description cannot leave
                # residue; the single terminating newline belongs to close().
                sys.stdout.write("\r" + self._text_line() + "\033[K")
                sys.stdout.flush()
        except Exception:
            # curses.error, or curses missing entirely: progress is cosmetic.
            pass

    def _draw_curses(self, s: _CursesWindow) -> None:
        import curses

        _w = s.getmaxyx()[1]
        # Same narrow-pane rule as the menu and prompt (#26); the bar
        # keeps at least one cell even on an absurd width.
        box_w = min(_TUI_BOX_W, _w)
        inner = box_w - 2
        bar_len = max(1, inner - 10)
        bx = max(0, (_w - box_w) // 2)
        y = max(0, (s.getmaxyx()[0] - 6) // 2)
        fa = curses.color_pair(_CP_FRAME)

        s.erase()
        _hborder(s, y, bx, inner, _glyph("tl"), _glyph("hline"), _glyph("tr"), fa)
        _safe_addstr(s, y + 1, bx, _glyph("vline"), fa)
        _safe_addstr(
            s,
            y + 1,
            bx + 1,
            _pad_cells(f" {_single_line(self.desc)}", inner),
            curses.color_pair(_CP_HEADER) | curses.A_BOLD,
        )
        _safe_addstr(s, y + 1, bx + box_w - 1, _glyph("vline"), fa)
        _hborder(
            s, y + 2, bx, inner, _glyph("join_l"), _glyph("hline"), _glyph("join_r"), fa
        )

        # Same clamp as _text_line: an oversized bar pushed the percent
        # readout off the box's right border (#7).
        percent = (
            min(1.0, max(0.0, self.current / self.total)) if self.total > 0 else 0.0
        )
        filled = int(bar_len * percent)
        bar = _glyph("block") * filled + _glyph("block_light") * (bar_len - filled)
        pct_str = f"{int(percent * 100):3d}%"

        _safe_addstr(s, y + 3, bx, _glyph("vline"), fa)
        _safe_addstr(
            s,
            y + 3,
            bx + 1,
            _pad_cells(f" {bar} {pct_str} ", inner),
            curses.color_pair(_CP_ITEM),
        )
        _safe_addstr(s, y + 3, bx + box_w - 1, _glyph("vline"), fa)
        info = f" {self.current}/{self.total} · Ctrl-C cancels"
        _safe_addstr(s, y + 4, bx, _glyph("vline"), fa)
        _safe_addstr(
            s,
            y + 4,
            bx + 1,
            _pad_cells(info, inner),
            curses.color_pair(_CP_ITEM),
        )
        _safe_addstr(s, y + 4, bx + box_w - 1, _glyph("vline"), fa)
        _hborder(s, y + 5, bx, inner, _glyph("bl"), _glyph("hline"), _glyph("br"), fa)
        s.refresh()


def progress_box(total: int, desc: str = "") -> ProgressBox:
    """Factory matching tqdm's ``(total, desc)`` shape for drop-in use::

    with vir_tui.progress_box(len(items), "Scanning") as bar:
        for item in items:
            ...
            bar.update()
    """
    return ProgressBox(total, desc)


def progress(total: int, desc: str = "") -> Any:
    """Session-aware progress factory: a ProgressBox drawing into the
    session's screen while a TUI session is active, the sanctioned tqdm
    re-export (real tqdm when installed, the stub otherwise) in text mode.
    One call covers both halves of the IN_TUI-style dispatch hosts used to
    hand-roll. Gated on a live screen, not on curses capability: a plain
    CLI in a terminal is a text-mode caller (#3)."""
    if _SCREEN is not None:
        return progress_box(total, desc)
    return tqdm(total=total, desc=desc)


# =====================================
# Interactive menu
# =====================================


def _safe_addstr(stdscr: _CursesWindow, y: int, x: int, text: str, attr: int) -> None:
    """Write to curses screen, silently ignoring out-of-bounds errors."""
    try:
        stdscr.addstr(y, x, text, attr)
    except curses.error:
        pass


# Public alias: hosts drawing their own widgets into the session screen get
# the out-of-bounds-safe write every widget here uses.
safe_addstr = _safe_addstr


def _tui_select(
    title: str,
    sections: list[tuple[str, list[str]]],
    hints: str = _SELECT_HINTS,
    default: tuple[int, int] | None = None,
) -> tuple[int, int] | str | None:
    """Full-screen arrow-key menu using curses.

    On menus of ``_FILTER_MIN_ITEMS``+ entries, printable characters type a
    filter that narrows the view incrementally (Esc clears it, then Esc
    quits; Enter still selects from the narrowed view). With mouse support,
    a click moves the selection, a double-click selects, and the wheel
    scrolls. ``PageUp``/``PageDown``/``Home``/``End`` jump across tall menus,
    and optional ``default=(si, ii)`` positions the initial cursor (#50)."""
    BOX_W = _TUI_BOX_W
    hints = _single_line(hints)

    flat: list[tuple[int, int, str]] = []
    for si, (_, items) in enumerate(sections):
        for ii, label in enumerate(items):
            flat.append((si, ii, label))
    filter_on = len(flat) >= _FILTER_MIN_ITEMS

    def _build_plan(
        visible: list[tuple[int, int, str]],
    ) -> list[tuple[str, Any]]:
        """The content as one plan of rows: separators, headers, items.
        Depends only on the filtered view, so it rebuilds on filter edits
        instead of on every navigation keypress (#9)."""
        vis_by_si: dict[int, list[int]] = {}
        for vi, (si, _ii, _label) in enumerate(visible):
            vis_by_si.setdefault(si, []).append(vi)
        plan: list[tuple[str, Any]] = []
        for si, (hdr, _items) in enumerate(sections):
            vis = vis_by_si.get(si)
            if not vis:
                continue
            if plan:
                plan.append(("sep", None))
            if hdr:
                plan.append(("header", hdr))
            for vi in vis:
                plan.append(("item", vi))
        return plan

    def _draw(
        stdscr: _CursesWindow,
        cur: int,
        visible: list[tuple[int, int, str]],
        query: str,
        first_row: int,
        plan: list[tuple[str, Any]],
    ) -> tuple[mouse.HitMap[int | _KeyPress], int, int]:
        """Draw the (possibly narrowed, possibly windowed) menu; returns the
        regions a click can hit (visible indexes and keys), the first rendered
        plan row, and the visible viewport height ``shown`` so the caller keeps
        the viewport anchored and steps PageUp/PageDown cleanly (#50)."""
        stdscr.erase()
        h, w = stdscr.getmaxyx()
        hits: mouse.HitMap[int | _KeyPress] = mouse.HitMap(h, w)
        # Narrow panes: the frame fits the terminal instead of clipping
        # (#26); a normal terminal keeps the fixed 46-column layout byte
        # for byte.
        box_w = min(BOX_W, w)
        inner = box_w - 2
        bx = max(0, (w - box_w) // 2)
        fa = curses.color_pair(_CP_FRAME)

        # Budget: borders (2), title (1), join (1), hints row + gap (2).
        shown = min(len(plan), max(1, h - 6))
        sel_plan = 0
        for pi, (kind, payload) in enumerate(plan):
            if kind == "item" and payload == cur:
                sel_plan = pi
                break
        scrolled = shown < len(plan)
        if scrolled:
            first_row = max(0, min(first_row, len(plan) - shown))
            # Include the section header directly above a section's first item
            # when scrolling upward so the top header stays reachable after
            # scrolling past it or wrapping around (#39). Guard shown >= 2 so
            # a 1-row terminal never displaces the selected item.
            header_above = (
                sel_plan > 0 and plan[sel_plan - 1][0] == "header" and shown >= 2
            )
            target_top = sel_plan - 1 if header_above else sel_plan
            if target_top < first_row:
                first_row = target_top
            elif sel_plan >= first_row + shown:
                first_row = sel_plan - shown + 1
        else:
            first_row = 0
        window = plan[first_row : first_row + shown]

        y = max(0, (h - (3 + shown + 1) - 2) // 2)

        _hborder(stdscr, y, bx, inner, _glyph("tl"), _glyph("hline"), _glyph("tr"), fa)
        y += 1

        _safe_addstr(stdscr, y, bx, _glyph("vline"), fa)
        _safe_addstr(
            stdscr,
            y,
            bx + 1,
            _center_cells(f" {_single_line(title)} ", inner),
            curses.color_pair(_CP_TITLE) | curses.A_BOLD,
        )
        _safe_addstr(stdscr, y, bx + box_w - 1, _glyph("vline"), fa)
        y += 1

        _hborder(
            stdscr,
            y,
            bx,
            inner,
            _glyph("join_l"),
            _glyph("hline"),
            _glyph("join_r"),
            fa,
        )
        y += 1

        for kind, payload in window:
            if kind == "sep":
                _hborder(
                    stdscr,
                    y,
                    bx,
                    inner,
                    _glyph("soft_l"),
                    _glyph("hline_light"),
                    _glyph("soft_r"),
                    fa,
                )
            elif kind == "header":
                content = _pad_cells(f"  {_single_line(payload)}", inner)
                _safe_addstr(stdscr, y, bx, _glyph("vline"), fa)
                _safe_addstr(
                    stdscr,
                    y,
                    bx + 1,
                    content,
                    curses.color_pair(_CP_HEADER) | curses.A_BOLD,
                )
                _safe_addstr(stdscr, y, bx + box_w - 1, _glyph("vline"), fa)
            else:
                vi = payload
                _si, _ii, label = visible[vi]
                clean_label = _single_line(label)
                is_sel = vi == cur
                if is_sel:
                    gutter = f" {_glyph('pointer')} "
                    attr = curses.color_pair(_CP_SELECTED) | curses.A_BOLD
                else:
                    gutter = "   "
                    attr = curses.color_pair(_CP_ITEM)
                padded = _pad_cells(gutter + clean_label, inner)
                _safe_addstr(stdscr, y, bx, _glyph("vline"), fa)
                spans = _match_spans(clean_label, query) if query else None
                if spans:
                    # Underline why the row matched (#91): it composes with
                    # both the plain and the selected row in every theme.
                    cells = _span_cells(clean_label, spans, -_cell_width(gutter))
                    underlined = attr | curses.A_UNDERLINE
                    _draw_runs(stdscr, y, bx + 1, padded, cells, attr, underlined)
                else:
                    _safe_addstr(stdscr, y, bx + 1, padded, attr)
                _safe_addstr(stdscr, y, bx + box_w - 1, _glyph("vline"), fa)
                # The box, not the whole screen row: a click beside the
                # centered box is not a click on the item (#24).
                hits.add(y, bx, 1, box_w, vi)
            y += 1

        _hborder(stdscr, y, bx, inner, _glyph("bl"), _glyph("hline"), _glyph("br"), fa)
        y += 2

        typed = 0
        if filter_on and query:
            hints_line = f"/{query}  {len(visible)}/{len(flat)}  "
            typed = len(hints_line)
            hints_line += "⌫ Edit  Esc Clear  ⏎ Select"
        elif filter_on:
            hints_line = f"{hints}  type to filter"
        else:
            hints_line = hints
        if scrolled:
            # The viewport counter: a tall menu is a window, so say where
            # the selection sits in the full list.
            hints_line += f"  item {cur + 1}/{len(visible)}"
        # Narrow panes: the hints truncate to exactly one row's worth, so
        # the line cannot wrap onto the content or die on a last-row
        # overflow error instead of drawing (#26). Right-truncation drops
        # the tail keys; that beats an unreadable screen.
        hints_w = min(_cell_width(hints_line), w)
        hx = max(0, (w - hints_w) // 2)
        hints_line = _fit_cells(hints_line, hints_w)
        hint_attr = curses.color_pair(_CP_HINT) | curses.A_DIM
        _safe_addstr(stdscr, y, hx, hints_line, hint_attr)
        _map_hints(hits, y, hx, hints_line, typed, _MENU_HINT_KEYS)

        stdscr.refresh()
        return hits, first_row, shown

    def _run(stdscr: _CursesWindow) -> tuple[int, int] | None:
        _curs_set(0)
        cur = 0
        if default is not None:
            for idx, (si, ii, _label) in enumerate(flat):
                if (si, ii) == default:
                    cur = idx
                    break
        query = ""
        first_row = 0
        visible = _filter_visible(flat, query)
        plan = _build_plan(visible)
        while True:
            hits, first_row, shown = _draw(stdscr, cur, visible, query, first_row, plan)
            page = max(1, shown)
            key = _next_key(stdscr)
            if key == curses.KEY_MOUSE:
                event = mouse.read_mouse()
                if event is None:
                    continue
                hit = hits.at(event.y, event.x)
                if event.activates and isinstance(hit, _KeyPress):
                    key = hit.key  # dispatched below, like the key itself
                else:
                    # The wheel works anywhere on screen (the pager's does):
                    # only clicks need to land on an item (#8).
                    if event.action == "wheel_up" and visible:
                        cur = (cur - 1) % len(visible)
                    elif event.action == "wheel_down" and visible:
                        cur = (cur + 1) % len(visible)
                    elif event.activates and isinstance(hit, int):
                        if event.action == "double":
                            return visible[hit][:2]
                        cur = hit
                    continue
            # Guard discipline: on filter-capable menus the printable letters
            # j/k belong to the filter, because the documented contract is
            # "printable characters type a filter" and dispatching them to
            # navigation first is how typing "jazz" moved the cursor and
            # filtered "azz". The arrow keys carry navigation on every menu;
            # below the threshold j/k keep their classic meaning. q/Q stay
            # reserved for quit while no query is armed (their own guard).
            if key == curses.KEY_UP or (key == "k" and not filter_on):
                if visible:
                    cur = (cur - 1) % len(visible)
            elif key == curses.KEY_DOWN or (key == "j" and not filter_on):
                if visible:
                    cur = (cur + 1) % len(visible)
            elif key == curses.KEY_PPAGE:
                if visible:
                    cur = max(0, cur - page)
            elif key == curses.KEY_NPAGE:
                if visible:
                    cur = min(len(visible) - 1, cur + page)
            elif key == curses.KEY_HOME:
                if visible:
                    cur = 0
            elif key == curses.KEY_END:
                if visible:
                    cur = len(visible) - 1
            elif key in (curses.KEY_ENTER, 10, 13, "\n", "\r"):
                if visible:
                    return visible[cur][:2]
            elif key in (27, "\x1b"):
                if query:
                    query = ""
                    cur = 0
                    # Clearing the filter must widen the menu again, not
                    # leave the narrowed view on screen.
                    visible = _filter_visible(flat, query)
                    plan = _build_plan(visible)
                    first_row = 0
                else:
                    return None
            elif key in (curses.KEY_BACKSPACE, 127, 8, "\x7f", "\x08"):
                if query:
                    query = query[:-1]
                    cur = 0
                    visible = _filter_visible(flat, query)
                    plan = _build_plan(visible)
                    first_row = 0
            elif key in ("q", "Q") and not query:
                return None
            elif key == curses.KEY_RESIZE:
                pass
            elif filter_on and isinstance(key, str) and key.isprintable():
                if key.isspace() and not query:
                    continue  # a leading space filters nothing
                query += key
                cur = 0
                visible = _filter_visible(flat, query)
                plan = _build_plan(visible)
                first_row = 0
            if visible and cur >= len(visible):
                cur = len(visible) - 1

    try:
        return _with_screen(_run)
    except curses.error:
        # A real curses failure (dumb terminal, TERM=vt100), not a user Quit:
        # degrade the whole session to the text fallback and hand the menu
        # loop a sentinel it re-enters on, instead of silently exiting 0.
        _degrade_to_text()
        return _FALLBACK


def _tui_prompt_str(label: str, default: str | None) -> str | None:
    """Boxed single-line prompt with full cursor editing (#31): Left,
    Right, Home, End, and Ctrl-A/E move the insertion point; Backspace
    and Delete remove around it; printable input inserts at it (the old
    append-only model is gone). The viewport keeps the cursor visible,
    sliding under long values instead of pinning the tail. Enter accepts
    (bare Enter = the default); Esc cancels and returns None; Ctrl-U
    clears the field. A click moves the insertion point, and the hints are
    buttons (#65)."""
    BOX_W = _TUI_BOX_W

    def _run(stdscr: _CursesWindow) -> str | None:
        _curs_set(1)
        buf = list(default or "")
        pos = len(buf)

        while True:
            stdscr.erase()
            h, w = stdscr.getmaxyx()
            # Narrow panes: the frame fits the terminal, so the visible
            # tail (and with it the filename being edited) survives
            # instead of clipping at the screen edge (#26). A normal
            # terminal keeps the fixed 46-column layout.
            box_w = min(BOX_W, w)
            inner = box_w - 2
            bx = max(0, (w - box_w) // 2)
            fa = curses.color_pair(_CP_FRAME)

            y = max(0, (h - 8) // 2)

            _hborder(
                stdscr, y, bx, inner, _glyph("tl"), _glyph("hline"), _glyph("tr"), fa
            )
            y += 1

            padded_lbl = _pad_cells(f"  {_single_line(label)}", inner)
            _safe_addstr(stdscr, y, bx, _glyph("vline"), fa)
            _safe_addstr(
                stdscr,
                y,
                bx + 1,
                padded_lbl,
                curses.color_pair(_CP_HEADER) | curses.A_BOLD,
            )
            _safe_addstr(stdscr, y, bx + box_w - 1, _glyph("vline"), fa)
            y += 1

            _hborder(
                stdscr,
                y,
                bx,
                inner,
                _glyph("soft_l"),
                _glyph("hline_light"),
                _glyph("soft_r"),
                fa,
            )
            y += 1

            max_input = max(1, inner - 4)
            # The viewport keeps the insertion point visible (#31). It fills
            # leftward from the cursor first, so a cursor at the end sees the
            # tail, then rightward with what remains. The ellipses that mark a
            # truncated side are part of max_input, and so is the character
            # under the cursor: unbudgeted, they pushed the text past the
            # frame and the cursor onto the wrong character (#80). A wide
            # character that would straddle an edge is dropped, never split.
            glyphs = [_field_text(ch) for ch in buf]
            widths = [_cell_width(g) for g in glyphs]
            start, end = 0, len(buf)
            if sum(widths) > max_input:
                under = widths[pos] + (pos + 1 < len(buf)) if pos < len(buf) else 0
                room = max_input - sum(widths[:pos])
                if room < under:
                    start = pos
                    room = max_input - 1
                    while start > 0 and room - under >= widths[start - 1]:
                        start -= 1
                        room -= widths[start]
                if sum(widths[pos:]) > room:
                    room -= 1
                    end = pos
                    while end < len(buf) and room >= widths[end]:
                        room -= widths[end]
                        end += 1
            prefix = "\u2026" if start > 0 else ""
            suffix = "\u2026" if end < len(buf) else ""
            visible = prefix + "".join(glyphs[start:end]) + suffix
            input_text = _pad_cells(f" > {visible}", inner)
            _safe_addstr(stdscr, y, bx, _glyph("vline"), fa)
            _safe_addstr(stdscr, y, bx + 1, input_text, curses.color_pair(_CP_ITEM))
            _safe_addstr(stdscr, y, bx + box_w - 1, _glyph("vline"), fa)
            input_y = y
            # A click moves the insertion point: onto the character under
            # it, or to the end of the visible text past it.
            hits: mouse.HitMap[int | _KeyPress] = mouse.HitMap(h, w)
            hits.add(y, bx + 1, 1, inner, end)
            cell = bx + 4 + _cell_width(prefix)
            hits.add(y, bx + 1, 1, cell - bx - 1, start)
            for i in range(start, end):
                hits.add(y, cell, 1, widths[i], i)
                cell += widths[i]
            y += 1

            _hborder(
                stdscr, y, bx, inner, _glyph("bl"), _glyph("hline"), _glyph("br"), fa
            )
            y += 2

            hints = (
                "\u2190\u2192 Home End Edit  \u23ce Accept  Esc Cancel  Ctrl-U Clear"
            )
            # Narrow panes: truncate to the terminal, same rule as the
            # menu's hints (#26).
            _draw_hints(stdscr, y, w, hints, hits)

            # The cursor sits at the insertion point inside the viewport
            # (#31): the " > " gutter, the leading ellipsis if shown, then
            # the cells of the visible text before pos (#6's wide-character
            # rule carries over: cells of what is actually drawn).
            cursor_x = bx + 4 + _cell_width(prefix) + sum(widths[start:pos])
            try:
                stdscr.move(input_y, min(cursor_x, bx + box_w - 2))
            except curses.error:
                pass
            stdscr.refresh()

            key = _next_key(stdscr)
            if key == curses.KEY_MOUSE:
                event = mouse.read_mouse()
                if event is None or not event.activates:
                    continue
                hit = hits.at(event.y, event.x)
                if isinstance(hit, _KeyPress):
                    key = hit.key  # dispatched below, like the key itself
                else:
                    pos = pos if hit is None else hit
                    continue
            if key in (curses.KEY_ENTER, 10, 13, "\n", "\r"):
                # buf starts pre-filled with the default, so bare Enter
                # still returns it; an explicit clear (Ctrl-U, backspace)
                # really clears instead of resurrecting the default (#6).
                return "".join(buf).strip()
            elif key in (27, "\x1b"):
                return None  # Esc cancels; it must never launch with defaults
            elif key in (curses.KEY_BACKSPACE, 127, 8, "\x7f", "\x08"):
                if pos > 0:
                    del buf[pos - 1]
                    pos -= 1
            elif key in (curses.KEY_DC, 4, "\x04"):  # Delete / Ctrl-D
                if pos < len(buf):
                    del buf[pos]
            elif key in (curses.KEY_LEFT, 2, "\x02"):  # Left / Ctrl-B
                pos = max(pos - 1, 0)
            elif key in (curses.KEY_RIGHT, 6, "\x06"):  # Right / Ctrl-F
                pos = min(pos + 1, len(buf))
            elif key in (curses.KEY_HOME, 1, "\x01"):  # Home / Ctrl-A
                pos = 0
            elif key in (curses.KEY_END, 5, "\x05"):  # End / Ctrl-E
                pos = len(buf)
            elif key in (21, "\x15"):  # Ctrl-U: clear the field (pre-filled defaults)
                buf.clear()
                pos = 0
            elif key == curses.KEY_RESIZE:
                pass
            elif isinstance(key, str) and key.isprintable():
                buf.insert(pos, key)
                pos += 1

    try:
        return _with_screen(_run)
    except KeyboardInterrupt:
        return None  # Ctrl-C at a prompt cancels, exactly like Esc
    except curses.error:
        # _USE_CURSES is now False, so this re-asks via the text prompt.
        _degrade_to_text()
        return _prompt_str(label, default)


def _tui_yes_no(label: str, default: bool, *, danger: bool = False) -> bool:
    """Boxed Yes/No question. y, n, the arrows and Tab choose, Enter
    accepts, Esc and Ctrl-C raise CancelledError. A choice never answers by
    itself on the keyboard, so typing "y" and Enter leaves no stray Enter
    for the next widget. A click on a button answers, except that ``danger``
    makes a click on Yes only choose it: a second click meant for the screen
    before must not approve anything (#65). The question wraps: what is
    being approved has to be readable in full."""
    from .richtext import Style, _wrap_runs

    question = [(_single_line(label).strip(), Style())]

    def _run(stdscr: _CursesWindow) -> bool | None:
        _curs_set(0)
        yes = default
        while True:
            stdscr.erase()
            h, w = stdscr.getmaxyx()
            box_w = min(_TUI_BOX_W, w)
            inner = box_w - 2
            bx = max(0, (w - box_w) // 2)
            fa = curses.color_pair(_CP_FRAME)
            hits: mouse.HitMap[bool | _KeyPress] = mouse.HitMap(h, w)

            wrapped = _wrap_runs(question, max(1, inner - 4))
            lines = ["".join(text for text, _style in line) for line in wrapped]
            room = max(1, h - 6)  # the buttons and hints stay on screen
            if len(lines) > room:
                lines = [*lines[: room - 1], f"{lines[room - 1]} \u2026"]
            y = max(0, (h - 7 - len(lines)) // 2)

            top = (_glyph("tl"), _glyph("hline"), _glyph("tr"))
            rule = (_glyph("soft_l"), _glyph("hline_light"), _glyph("soft_r"))
            bottom = (_glyph("bl"), _glyph("hline"), _glyph("br"))
            header_attr = curses.color_pair(_CP_HEADER) | curses.A_BOLD
            _hborder(stdscr, y, bx, inner, *top, fa)
            for line in lines:
                y += 1
                _safe_addstr(stdscr, y, bx, _glyph("vline"), fa)
                text = _pad_cells(f"  {line}", inner)
                _safe_addstr(stdscr, y, bx + 1, text, header_attr)
                _safe_addstr(stdscr, y, bx + box_w - 1, _glyph("vline"), fa)
            _hborder(stdscr, y + 1, bx, inner, *rule, fa)
            y += 2
            _safe_addstr(stdscr, y, bx, _glyph("vline"), fa)
            _safe_addstr(stdscr, y, bx + box_w - 1, _glyph("vline"), fa)
            _hborder(stdscr, y + 1, bx, inner, *bottom, fa)

            item_attr = curses.color_pair(_CP_ITEM)
            _safe_addstr(stdscr, y, bx + 1, " " * inner, item_attr)
            x = bx + 3
            for value, name in ((True, "Yes"), (False, "No")):
                attr = item_attr
                text = f"  {name}  "
                if value == yes:
                    # The brackets keep the choice visible without color.
                    attr = curses.color_pair(_CP_SELECTED) | curses.A_BOLD
                    text = f"[ {name} ]"
                text = _fit_cells(text, max(0, bx + box_w - 1 - x))
                _safe_addstr(stdscr, y, x, text, attr)
                hits.add(y, x, 1, len(text), value)
                x += len(text) + 2

            hints = "←→ Choose  y Yes  n No  ⏎ Accept  Esc Cancel"
            _draw_hints(stdscr, y + 3, w, hints, hits)
            stdscr.refresh()

            key = _next_key(stdscr)
            if key == curses.KEY_MOUSE:
                event = mouse.read_mouse()
                if event is None or not event.activates:
                    continue
                hit = hits.at(event.y, event.x)
                if isinstance(hit, _KeyPress):
                    key = hit.key  # dispatched below, like the key itself
                elif hit is None:
                    continue
                elif hit and danger:
                    yes = True
                    continue
                else:
                    return hit
            if key in (curses.KEY_ENTER, 10, 13, "\n", "\r"):
                return yes
            if key in (27, "\x1b"):
                return None
            if key in ("y", "Y"):
                yes = True
            elif key in ("n", "N"):
                yes = False
            elif key in (curses.KEY_LEFT, curses.KEY_RIGHT, "\t", 9):
                yes = not yes

    try:
        answer = _with_screen(_run)
    except KeyboardInterrupt:
        answer = None  # Ctrl-C at a prompt cancels, exactly like Esc
    except curses.error:
        # _USE_CURSES is now False, so this re-asks via the text prompt.
        _degrade_to_text()
        typed = ask(label, "Y" if default else "N").strip().lower()
        return typed in ("y", "yes") if danger else typed.startswith("y")
    if answer is None:
        raise CancelledError
    return answer


def _tui_pause() -> None:
    BOX_W = _TUI_BOX_W

    def _run(stdscr: _CursesWindow) -> None:
        _curs_set(0)

        while True:
            stdscr.erase()
            h, w = stdscr.getmaxyx()
            # Same narrow-pane rule as the menu and prompt (#26).
            box_w = min(BOX_W, w)
            inner = box_w - 2
            bx = max(0, (w - box_w) // 2)
            fa = curses.color_pair(_CP_FRAME)

            y = max(0, (h - 5) // 2)

            _hborder(
                stdscr, y, bx, inner, _glyph("tl"), _glyph("hline"), _glyph("tr"), fa
            )
            y += 1

            msg = "Press Enter to continue\u2026"
            padded = _center_cells(f" {msg} ", inner)
            _safe_addstr(stdscr, y, bx, _glyph("vline"), fa)
            _safe_addstr(
                stdscr,
                y,
                bx + 1,
                padded,
                curses.color_pair(_CP_TITLE) | curses.A_BOLD,
            )
            _safe_addstr(stdscr, y, bx + box_w - 1, _glyph("vline"), fa)
            y += 1

            _hborder(
                stdscr, y, bx, inner, _glyph("bl"), _glyph("hline"), _glyph("br"), fa
            )
            stdscr.refresh()

            # Redraw on KEY_RESIZE so the centered box follows terminal
            # resizes instead of staying clipped at the old size (#43).
            key = _next_key(stdscr)
            if key == curses.KEY_MOUSE:
                event = mouse.read_mouse()
                if event is not None and event.activates:
                    hits: mouse.HitMap[bool] = mouse.HitMap(h, w)
                    hits.add(y - 2, bx, 3, box_w, True)
                    if hits.at(event.y, event.x):
                        return
                continue
            if key in (curses.KEY_ENTER, 10, 13, "\n", "\r", "q", "Q", 27, "\x1b"):
                return

    try:
        _with_screen(_run)
    except KeyboardInterrupt:
        pass
    except curses.error:
        # _USE_CURSES is now False, so this re-runs as the text pause.
        _degrade_to_text()
        _pause()


def fallback_input(prompt: str, mapping: dict[str, Any]) -> Any:
    """One text-menu prompt: the mapping's value for the typed key, None
    on EOF (treated as quit), or INVALID when nothing matches."""
    # KeyboardInterrupt propagates on purpose: Ctrl-C at the menu must exit
    # 130 like the curses menu does, not read as a clean Quit.
    try:
        ch = input(prompt).strip().lower()
    except EOFError:
        print()
        return None  # input exhausted: treat as Quit
    return mapping.get(ch, INVALID)


def build_fallback(
    sections: list[tuple[str, list[str]]],
    aliases: dict[str, tuple[int, int] | None] | None = None,
    letter_keys: dict[str, tuple[str, tuple[int, int] | str | None]] | None = None,
) -> tuple[list[tuple[str, list[str]]], dict[str, Any], int]:
    """Build the text-fallback menu. Shortcut keys are normalized
    (stripped, lowercased) at registration, matching the lowercasing the
    text input applies: a literal-uppercase registration used to display a
    shortcut it could never match, and two actions sharing a key silently
    shadowed the first (#10). Conflicting targets raise ValueError before
    anything is displayed; repeats mapping to the same target are aliases,
    not collisions, and an empty key stays registered as the bare-Enter
    answer (lattice's submenu "" alias uses it)."""
    aliases = aliases or {}
    letter_keys = letter_keys or {}
    mapping: dict[str, Any] = {}

    def _claim(raw_key: str, target: Any, label: str) -> None:
        key = raw_key.strip().lower()
        if key in mapping and mapping[key] != target:
            raise ValueError(
                f"shortcut {raw_key!r} for {label!r} collides with another "
                f"action already mapped to {key!r}"
            )
        mapping[key] = target

    for raw_key, target in aliases.items():
        _claim(raw_key, target, f"alias {raw_key!r}")
    display = []
    n = 0
    for si, (hdr, items) in enumerate(sections):
        rows = []
        for ii, label in enumerate(items):
            clean = " ".join(label.split())
            letter = letter_keys.get(clean)
            if letter is not None:
                key, target = letter
                if key.strip().isdigit():
                    raise ValueError(
                        f"letter key {key!r} for {clean!r} collides with the "
                        "auto-generated numbers; pick a non-digit key"
                    )
                rows.append(f"{key}) {clean}")
                _claim(key, (si, ii) if target == "self" else target, clean)
            else:
                n += 1
                rows.append(f"{n}) {clean}")
                _claim(str(n), (si, ii), clean)
        display.append((hdr, rows))
    return display, mapping, n


# Text-fallback sentinels. tui_select() handles mid-menu curses failures inline
# using private _FALLBACK and never returns it; vir_tui.FALLBACK / menu.FALLBACK
# resolve via __getattr__ with a DeprecationWarning for removal in 3.0 (#55).
# INVALID is real: the typed text-menu choice matched nothing and re-asks.
_FALLBACK = "fallback"
INVALID = "invalid"


def tui_select(
    title: str,
    sections: list[tuple[str, list[str]]],
    hints: str = _SELECT_HINTS,
    aliases: dict[str, tuple[int, int] | None] | None = None,
    letter_keys: dict[str, tuple[str, tuple[int, int] | str | None]] | None = None,
    default: tuple[int, int] | None = None,
) -> tuple[int, int] | str | None:
    """Show a menu and return the chosen ``(section_index, item_index)``,
    or None on quit. ``sections`` is a list of ``(header, items)`` and
    ``default`` picks the starting row. Without curses it becomes a
    numbered text menu, which can also return INVALID for an unmatched
    choice; ``aliases`` and ``letter_keys`` (see build_fallback) apply
    only there."""
    if _USE_CURSES:
        res = _tui_select(title, sections, hints=hints, default=default)
        if res != _FALLBACK:
            return res
    # Fallback
    display, mapping, max_n = build_fallback(sections, aliases, letter_keys)
    # The menu advertises q as Quit (the hint below, and the curses menu
    # quits on q/Q): default an unclaimed q to Quit so the advertised key
    # actually works (#19). Explicit host assignments keep theirs, and
    # fallback_input lowercases input, so one registration covers Q too.
    mapping.setdefault("q", None)
    box_menu(title, display)
    if max_n > 0:
        prompt = f"  Select [1-{max_n}/q]: "
    elif len(mapping) > 1:
        prompt = "  Select [key/q]: "
    else:
        prompt = "  Select [q]: "
    return fallback_input(prompt, mapping)


# =====================================
# Pager
# =====================================


def _draw_runs(
    stdscr: _CursesWindow,
    y: int,
    cx: int,
    seg: str,
    spans: Sequence[tuple[int, int]],
    attr: int,
    match_attr: int,
) -> None:
    """Draw ``seg`` in plain/matched runs split at the bounds of ``spans``,
    the sorted, non-overlapping ``(start, end)`` matches in viewport columns
    relative to the content start (#86, see ``_span_cells``); matches
    reaching in from off-screen left or running past the right edge clip
    naturally, and a wide character straddling an edge renders whole in
    the run it starts. Runs accumulate in a list with a running cell
    width: per-character concatenation plus a width rescan per flush
    showed on long highlighted lines (#9). Module-level so the pager's
    per-line hot path allocates nothing."""
    pos = 0
    si = 0
    run_chars: list[str] = []
    run_w = 0
    run_match = False
    for ch in seg:
        wch = _char_cells(ch)
        while si < len(spans) and spans[si][1] <= pos:
            si += 1
        is_match = si < len(spans) and pos + wch > spans[si][0]
        if run_chars and is_match != run_match:
            _safe_addstr(
                stdscr, y, cx, "".join(run_chars), match_attr if run_match else attr
            )
            cx += run_w
            run_chars = []
            run_w = 0
        run_match = is_match
        run_chars.append(ch)
        run_w += wch
        pos += wch
    if run_chars:
        _safe_addstr(
            stdscr, y, cx, "".join(run_chars), match_attr if run_match else attr
        )


def _match_lines(
    lines: list[str],
    query: str,
    start: int = 0,
    reverse: bool = False,
    folded: list[str] | None = None,
) -> int | None:
    """Index of the first line containing ``query`` (case-insensitive),
    searching forward from ``start`` (backward when ``reverse``) and
    wrapping around once. None when there is no match. ``folded`` passes
    pre-casefolded lines (the pager caches them per search) so a jump
    skips the per-line casefold. A pure helper so pager search is testable
    without a curses session."""
    q = query.casefold()
    if not q or not lines:
        return None
    n = len(lines)
    start = max(0, min(start, n - 1))
    source = lines if folded is None else folded
    # Lazy index chains: materializing two O(len(lines)) lists per jump
    # was pure garbage on 50k-line reports (#9).
    if reverse:
        order = chain(range(start, -1, -1), range(n - 1, start, -1))
    else:
        order = chain(range(start, n), range(start))
    for i in order:
        line = source[i]
        # Pre-folded sources compare directly; raw lines still casefold.
        if q in (line if folded is not None else line.casefold()):
            return i
    return None


def _match_spans(line: str, query: str) -> list[tuple[int, int]]:
    """(start, end) code-point indexes of every non-overlapping casefold
    occurrence of ``query`` in ``line``, for match highlighting (#86).
    Casefold can change a line's length (ß folds to "ss"), so when it does
    the folded hits map back through per-character folds: highlighting
    either bailed or landed one short (#23). A query spanning part of one
    character's multi-character fold highlights that character whole, which
    is the honest span, and only once."""
    if not query:
        return []
    q = query.casefold()
    folded = line.casefold()
    hits: list[int] = []
    idx = folded.find(q)
    while idx >= 0:
        hits.append(idx)
        idx = folded.find(q, idx + len(q))
    if not hits or len(folded) == len(line):
        # Every character folded to exactly one character, so folded
        # indexes are line indexes.
        return [(i, i + len(q)) for i in hits]
    origin = [i for i, ch in enumerate(line) for _ in ch.casefold()]
    spans: list[tuple[int, int]] = []
    for i in hits:
        start, end = origin[i], origin[i + len(q) - 1] + 1
        if spans and start < spans[-1][1]:
            # Two hits inside one character's fold share that character.
            spans[-1] = (spans[-1][0], max(end, spans[-1][1]))
        else:
            spans.append((start, end))
    return spans


def _match_span(line: str, query: str) -> tuple[int, int] | None:
    """The first of ``_match_spans``, or None when there is no match."""
    spans = _match_spans(line, query)
    return spans[0] if spans else None


def _span_cells(
    line: str, spans: Sequence[tuple[int, int]], origin: int
) -> list[tuple[int, int]]:
    """Code-point ``spans`` of ``line`` as display columns counted from
    ``origin``, the column drawn first, for ``_draw_runs``."""
    out: list[tuple[int, int]] = []
    col, prev = -origin, 0
    for start, end in spans:
        a = col + _cell_width(line[prev:start])
        col = a + _cell_width(line[start:end])
        prev = end
        out.append((a, col))
    return out


def _page_text(content: str) -> None:
    """The pager's plain-text path (no curses): print and pause. Shared by
    the no-curses branch and the mid-pager degrade so the two stay in step.
    Strips tqdm's \\r frames and NUL bytes and renders every remaining
    control as a caret picture, in parity with the curses path (#58)."""
    print(_sanitize_controls(content.replace("\x00", "").replace("\r", "")))
    _pause()


def tui_page(title: str, content: str) -> None:
    """Show long text in a scrollable, searchable pager; without curses,
    print it and pause. Controls in ``content`` render as caret pictures."""
    if not _USE_CURSES:
        _page_text(content)
        return

    # \r goes the way of \x00: captured stderr routinely carries tqdm's
    # carriage-return progress frames, which scramble addstr rendering.
    # Every remaining control renders as a caret picture, so paged content
    # can style or steer the terminal only by appearing to (#58).
    clean = content.replace("\x00", "").replace("\r", "").expandtabs(4)
    lines = _sanitize_controls(clean).split("\n")
    # Computed once, not per keypress: the content never changes while
    # paging. Widths are display cells, so CJK lines pan and truncate
    # correctly.
    line_cells = [_cell_width(ln) for ln in lines]
    max_line_len = max(line_cells, default=0)

    def _run(stdscr: _CursesWindow) -> None:
        _curs_set(0)
        top = 0
        left = 0
        query = ""
        match_count = 0
        # The search cursor is its own variable, not the viewport offset:
        # the paint clamp rewrites `top` to the last valid viewport start,
        # and a match deep in the final viewport used to be unreachable
        # because `n` restarted the search from that clamped offset (#1).
        # A new search resets the cursor; manual scrolling leaves it alone.
        match_cur: int | None = None
        # Matched line indexes (sorted), built once per search so the hints
        # indicator can report the 1-based active match ordinal in O(log M)
        # even when top is clamped in the final viewport (#46).
        matched_lines: list[int] = []
        # Casefolded lines, built lazily on the first search: paging
        # without a search never pays for them, and with one the per-jump
        # casefold disappears (#9).
        folded: list[str] | None = None
        while True:
            stdscr.erase()
            h, w = stdscr.getmaxyx()
            fa = curses.color_pair(_CP_FRAME)
            item_attr = curses.color_pair(_CP_ITEM)

            # Width follows the longest line (up to the terminal width) so wide
            # reports — long duplicate paths, say — are not chopped at 80 columns.
            content_w = min(w, max(_TUI_BOX_W, max_line_len + 4))
            bx = max(0, (w - content_w) // 2)
            max_lines = max(1, h - 3)
            last_top = max(0, len(lines) - max_lines)
            top = min(top, last_top)  # keep the view valid across resizes
            visible_w = max(1, content_w - 4)
            max_left = max(0, max_line_len - visible_w)
            left = min(left, max_left)

            # Title on the top border, hints on the last row; content fills the
            # full height between them.
            _hborder(
                stdscr,
                0,
                bx,
                content_w - 2,
                _glyph("tl"),
                _glyph("hline"),
                _glyph("tr"),
                fa,
            )
            _safe_addstr(
                stdscr,
                0,
                bx + 2,
                _fit_cells(f" {_single_line(title)} ", max(0, content_w - 4)),
                curses.color_pair(_CP_TITLE) | curses.A_BOLD,
            )
            _hborder(
                stdscr,
                h - 2,
                bx,
                content_w - 2,
                _glyph("bl"),
                _glyph("hline"),
                _glyph("br"),
                fa,
            )

            hints = (
                "↑↓ Scroll  PgUp/PgDn  ←→ Pan  / Search  n/N Match  "
                "g/G Top/Bottom  q/Esc Close"
            )
            typed = 0
            if query:
                match_word = "match" if match_count == 1 else "matches"
                if match_cur is not None and matched_lines:
                    ord_idx = bisect.bisect_left(matched_lines, match_cur) + 1
                    position = (
                        f"line {top + 1}/{len(lines)} · "
                        f"{ord_idx}/{match_count} {match_word}"
                    )
                else:
                    position = (
                        f"line {top + 1}/{len(lines)} · {match_count} {match_word}"
                    )
                # The search keys and the way out come first, or the position
                # pushes them off an 80-column terminal.
                hints = (
                    f"{position}  n/N Match  / Search  q/Esc Close  ↑↓ Scroll  "
                    "PgUp/PgDn  ←→ Pan  g/G Top/Bottom"
                )
                typed = len(position)
            # Narrow panes: truncate deterministically before the bottom-right
            # corner cell (h-1, w-1) so hints never overflow or drop on
            # curses.error; normal widths stay byte-identical (#36).
            if _cell_width(hints) >= w:
                hints_draw = _fit_cells(hints, max(0, w - 1))
            else:
                hints_draw = hints
            hints_x = max(0, (w - _cell_width(hints_draw)) // 2)
            hint_attr = curses.color_pair(_CP_HINT) | curses.A_DIM
            _safe_addstr(stdscr, h - 1, hints_x, hints_draw, hint_attr)
            hits: mouse.HitMap[_KeyPress] = mouse.HitMap(h, w)
            _map_hints(hits, h - 1, hints_x, hints_draw, typed)

            for i in range(max_lines):
                _safe_addstr(stdscr, i + 1, bx, _glyph("vline"), fa)
                if top + i < len(lines):
                    ln = lines[top + i]
                    cells = line_cells[top + i]
                    # Ellipsis markers show that a line continues off-screen.
                    # The panned view reserves column 0 for the left one and
                    # reads document cells from left+1, so every viewport
                    # column maps to exactly one document cell and highlight
                    # spans stay aligned; the indicators are drawn plain and
                    # never count as match cells (#5).
                    doc_start = left + 1 if left else 0
                    avail = visible_w - 1 if left else visible_w
                    # Clip is known from the line's cell count before any
                    # slicing: each visible line is sliced exactly once per
                    # frame (the first cut sliced it twice, #9).
                    clipped_right = cells - doc_start > avail
                    seg, actual_start = _slice_cells_with_start(
                        ln, doc_start, avail - 1 if clipped_right else avail
                    )
                    prefix = "…" if left and seg else ""
                    suffix = "…" if clipped_right and seg else ""
                    spans = _match_spans(ln, query) if query else None
                    # When a wide character straddles doc_start, actual_start
                    # is doc_start + 1; offset the draw column and match bounds
                    # by that cell so highlights and cross-line columns stay
                    # aligned (#37).
                    lead = actual_start - doc_start if seg else 0
                    cx = bx + 2 + _cell_width(prefix) + lead
                    # The suffix column is measured, never inherited from the
                    # draw cursor: the highlight loop's cx stops at the last
                    # run's start, and the plain path never advances it, so
                    # reusing it put the ellipsis on top of a real cell
                    # (review finding on the first 2.5.2 cut).
                    suffix_x = cx + _cell_width(seg)
                    if prefix:
                        _safe_addstr(stdscr, i + 1, bx + 2, prefix, item_attr)
                    if not spans:
                        _safe_addstr(stdscr, i + 1, cx, seg, item_attr)
                    else:
                        # Draw in runs so the matched cells render reversed;
                        # a wide character straddling the match edge renders
                        # whole in the run it starts. Match bounds are
                        # viewport columns relative to actual_start;
                        # matches reaching in from off-screen left or running
                        # past the right edge clip naturally. Runs accumulate
                        # in a list with a running cell width: per-character
                        # concatenation plus a width rescan per flush showed on
                        # long highlighted lines (#9).
                        # Distinguish the active search match line with A_BOLD
                        # so pressing n/N inside a clamped final viewport gives
                        # immediate visual feedback (#46).
                        hl_attr = item_attr | curses.A_REVERSE
                        if top + i == match_cur:
                            hl_attr |= curses.A_BOLD
                        _draw_runs(
                            stdscr,
                            i + 1,
                            cx,
                            seg,
                            _span_cells(ln, spans, actual_start),
                            item_attr,
                            hl_attr,
                        )
                    if suffix:
                        _safe_addstr(stdscr, i + 1, suffix_x, suffix, item_attr)
                _safe_addstr(stdscr, i + 1, bx + content_w - 1, _glyph("vline"), fa)

            stdscr.refresh()

            key = _next_key(stdscr)
            if key == curses.KEY_MOUSE:
                event = mouse.read_mouse()
                if event is None:
                    continue
                hit = hits.at(event.y, event.x)
                if event.activates and hit is not None:
                    key = hit.key  # dispatched below, like the key itself
                elif event.action == "wheel_up":
                    top = max(0, top - 3)
                elif event.action == "wheel_down":
                    top = min(last_top, top + 3)
            if key in (curses.KEY_UP, "k"):
                top = max(0, top - 1)
            elif key in (curses.KEY_DOWN, "j"):
                top = min(last_top, top + 1)
            elif key in (curses.KEY_LEFT, "h"):
                left = max(0, left - 8)
            elif key in (curses.KEY_RIGHT, "l"):
                left = min(max_left, left + 8)
            elif key == curses.KEY_PPAGE:
                top = max(0, top - max_lines)
            elif key == curses.KEY_NPAGE:
                top = min(last_top, top + max_lines)
            elif key in (curses.KEY_HOME, "g"):
                top = 0
                left = 0
            elif key in (curses.KEY_END, "G"):
                top = last_top
            elif key == "/":
                got = _tui_prompt_str("Search", query)
                if got is None:
                    pass  # Esc keeps the current query
                elif got.strip():
                    query = got.strip()
                    # Casefolded once per search, not once per line per
                    # jump: the content is constant while paging (#9).
                    folded = [ln.casefold() for ln in lines]
                    needle = query.casefold()
                    matched_lines = [idx for idx, f in enumerate(folded) if needle in f]
                    match_count = len(matched_lines)
                    hit = _match_lines(lines, query, top, folded=folded)
                    match_cur = hit
                    if hit is not None:
                        top = hit
                else:
                    # An explicitly emptied prompt clears the search (#6):
                    # Ctrl-U + Enter used to silently keep the old query.
                    query = ""
                    matched_lines = []
                    match_count = 0
                    match_cur = None
            elif key == "n" and query and lines:
                # Wrap modulo the line count so the last line's matches are
                # reachable and the first line's are re-reachable (#1).
                origin = 0 if match_cur is None else (match_cur + 1) % len(lines)
                hit = _match_lines(lines, query, origin, folded=folded)
                if hit is not None:
                    match_cur = hit
                    top = hit
            elif key == "N" and query and lines:
                origin = 0 if match_cur is None else (match_cur - 1) % len(lines)
                hit = _match_lines(lines, query, origin, reverse=True, folded=folded)
                if hit is not None:
                    match_cur = hit
                    top = hit
            elif key in ("q", "Q", 27, "\x1b", curses.KEY_ENTER, 10, 13, "\n", "\r"):
                break
            elif key == curses.KEY_RESIZE:
                pass

    try:
        _with_screen(_run)
    except KeyboardInterrupt:
        pass  # Ctrl-C just closes the pager
    except curses.error:
        _degrade_to_text()
        _page_text(content)


# =====================================
# Capture
# =====================================


@contextmanager
def capture_output() -> Iterator[tuple[io.StringIO, io.StringIO]]:
    """Redirect stdout and stderr into in-memory buffers, yielded as
    ``(out, err)``, and restore both on exit."""
    old_out, old_err = sys.stdout, sys.stderr
    out, err = io.StringIO(), io.StringIO()
    sys.stdout, sys.stderr = out, err
    try:
        yield out, err
    finally:
        sys.stdout, sys.stderr = old_out, old_err


def run_with_capture(
    title: str, func: Callable[..., Any], *args: Any, footer: str = "", **kwargs: Any
) -> None:
    """Run ``func(*args, **kwargs)`` with its output captured, then page
    the result. A returned string is shown above the captured output, an
    exception becomes a paged traceback, and ``footer`` is added only when
    the run succeeded. With nothing to show, it pauses instead."""
    result = None
    note = ""
    with capture_output() as (out, err):
        try:
            result = func(*args, **kwargs)
        except KeyboardInterrupt:
            note = "[Cancelled]"
        except Exception:
            # A mode error must not escape as a raw traceback with the screen
            # stuck in curses mode; page it (plus whatever was captured).
            note = "[Error]\n" + traceback.format_exc().rstrip()
    # Teardown is defensive: the mode ran under capture, so a live session
    # screen is the session's business and needs nothing here. If a one-shot
    # wrapper session ran (no persistent session), endwin it before paging,
    # even (especially) when the mode died mid-run. The implicit `stty sane`
    # is gone (#33, the approved cut): a cleanly closed session already
    # leaves a healthy terminal, and resetting it anyway clobbered PTY
    # settings (a custom VERASE) whenever curses had ever engaged this
    # process. The public reset_terminal() stays as the host recovery
    # escape hatch.
    if _SCREEN is None and _USE_CURSES:
        try:
            if not curses.isendwin():
                curses.endwin()
        except curses.error:
            pass

    text = ""
    if note:
        text += note + "\n"
    if isinstance(result, str) and result:
        text += result + "\n"

    raw_out = out.getvalue()
    out_text = raw_out.strip("\r\n") if raw_out.strip() else ""
    if out_text:
        text += out_text + "\n"

    raw_err = err.getvalue()
    err_text = raw_err.strip("\r\n") if raw_err.strip() else ""
    if err_text:
        text += "\n[Errors/Warnings]:\n" + err_text + "\n"

    if footer and not note:
        # The "Report written to ..." footer must not assert a file exists
        # when the mode died or was cancelled before finishing.
        text += "\n" + footer + "\n"

    # Trim vertical line breaks only so line 1 keeps horizontal indentation
    # while whitespace-only output still routes to _pause() (#42).
    text = text.strip("\r\n") if text.strip() else ""
    if text:
        tui_page(title, text)
    else:
        _pause()


def reset_terminal() -> None:
    """Best-effort `stty sane` for a terminal curses engaged, for hosts
    cleaning up after a mode died inside a one-shot widget session. A
    terminal curses never touched (a pure-text run) is left alone: `stty
    sane` there is pointless churn, and this used to run unconditionally."""
    if _SCREEN is not None:
        return
    if not _CURSES_TOUCHED or sys.stdin is None or not sys.stdin.isatty():
        # A None stdin is the closed-fd-0 twin of #20's closed stdout: the
        # recovery call degrades, never crashes on a missing isatty.
        return
    try:
        subprocess.run(["stty", "sane"], stdin=sys.stdin, check=False)
    except Exception:
        pass


def __getattr__(name: str) -> Any:
    if name == "FALLBACK":
        warnings.warn(
            "vir_tui.menu.FALLBACK is deprecated (tui_select handles curses "
            "fallback inline and never returns it); it will be removed in 3.0.",
            DeprecationWarning,
            stacklevel=2,
        )
        return _FALLBACK
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
