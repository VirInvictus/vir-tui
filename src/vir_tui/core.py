"""ANSI styling and the tqdm re-export: color gating (NO_COLOR and TTY
detection), the success/info/warn/error formatters, and tqdm imported from
the consumer's environment when available or a minimal stdlib stub when it
is not."""

import os
import sys
import unicodedata
from collections.abc import Iterable, Iterator
from typing import Any, Self, TextIO

try:
    from tqdm import tqdm as _real_tqdm  # type: ignore[import-untyped]

    tqdm: Any = _real_tqdm
except ImportError:
    # Minimal fallback if tqdm is missing
    class _TqdmStub:
        """Minimal stand-in for the real tqdm: iteration counting, an
        optional description line, update()/close()/set_description(), the
        write() classmethod, and the real tqdm's context-manager shape
        (`with` closes; progress() returns either class, so both must work
        as context managers, #7). Unknown kwargs are absorbed, which covers
        every surface the consumers exercise."""

        def __init__(
            self,
            iterable: Iterable[Any] | None = None,
            desc: str | None = None,
            disable: bool = False,
            total: int | None = None,
            unit: str = "it",
            leave: bool = True,
            **kwargs: Any,
        ) -> None:
            self.iterable = iterable
            self.desc = desc
            self.disable = disable
            self.total = total
            self.unit = unit
            self.leave = leave
            self.n = 0
            if not self.disable and self.desc:
                print(f"{self.desc}...", file=sys.stderr)

        def __iter__(self) -> Iterator[Any]:
            if self.iterable is None:
                return  # a bare `return self` inside a generator body is a bug
            for item in self.iterable:
                yield item
                self.update(1)

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *exc: object) -> None:
            self.close()

        def update(self, n: int = 1) -> None:
            self.n += n

        def close(self) -> None:
            if not self.disable and self.leave and self.total is not None:
                print(f"Finished {self.n}/{self.total} {self.unit}", file=sys.stderr)

        def set_description(self, desc: str | None) -> None:
            self.desc = desc

        def set_postfix(self, **kwargs: Any) -> None:
            pass

        @staticmethod
        def write(s: str, file: TextIO | None = None, end: str = "\n") -> None:
            print(s, file=file or sys.stdout, end=end)

    _TqdmStub.__name__ = "tqdm"
    _TqdmStub.__qualname__ = "tqdm"
    tqdm = _TqdmStub


def _char_cells(ch: str) -> int:
    """Display cells one character occupies: East Asian wide/fullwidth
    characters take 2, zero-width marks and format characters take 0
    (some of them, like the variation selectors, carry combining class 0
    and a combining check alone would count them as a full cell), and
    everything else 1."""
    if unicodedata.combining(ch) or unicodedata.category(ch) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def _cell_width(text: str) -> int:
    """Display cells ``text`` occupies. Every width computation in the
    widgets goes through this so CJK labels pad, center, pan, and truncate
    by what the terminal actually shows instead of by code points."""
    return sum(_char_cells(ch) for ch in text)


# ANSI Colors
RED = "\033[31m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
CYAN = "\033[36m"
BOLD = "\033[1m"
RESET = "\033[0m"

# Bright variants the hacker preset's readout uses.
GREEN_BRIGHT = "\033[92m"
YELLOW_BRIGHT = "\033[93m"
RED_BRIGHT = "\033[91m"
GREEN_DIM = "\033[2;32m"

# CLI theme state: menu.configure_theme pins an explicit preset (including
# "default", which overrides the environment); without a pin, VIR_TUI_THEME
# selects per call. Anything but "hacker" renders the default shapes (#12).
_EXPLICIT_THEME: str | None = None


def _set_cli_theme(name: str | None) -> None:
    """Pinned by menu.configure_theme: an explicit preset wins over
    VIR_TUI_THEME; None hands control back to the environment."""
    global _EXPLICIT_THEME
    _EXPLICIT_THEME = name


def _active_theme() -> str:
    """The CLI theme in effect. An unknown VIR_TUI_THEME value falls back
    to "default" so a typo can never crash a CLI (#12)."""
    name = _EXPLICIT_THEME or os.environ.get("VIR_TUI_THEME") or "default"
    return name if name == "hacker" else "default"


def _supports_unicode() -> bool:
    """Whether sys.stdout can encode default Unicode box glyphs and status
    prefixes without raising UnicodeEncodeError (#51). Streams without an
    encoding attribute (StringIO, test doubles, closed stdout) default to
    True so UTF-8 terminals and existing in-memory callers stay identical."""
    out = sys.stdout
    enc = getattr(out, "encoding", None) if out is not None else None
    if not enc:
        return True
    try:
        "╔═║►█░ℹ✓⚠✗".encode(enc)
        return True
    except LookupError, UnicodeEncodeError:
        return False


def _use_color() -> bool:
    # NO_COLOR per no-color.org: any non-empty value disables color, an
    # empty NO_COLOR="" does not (#3). A closed stdout (a closed fd 1 makes
    # CPython set sys.stdout to None) has no isatty to ask: plain text,
    # never an AttributeError (#20).
    if os.environ.get("NO_COLOR") or sys.stdout is None or not sys.stdout.isatty():
        return False
    # A live curses session owns the terminal: raw ANSI into stdout would
    # garble the screen, so styling drops to plain text. The import is
    # deferred: menu imports this module's tqdm, so importing it eagerly
    # here would be circular.
    from . import menu

    return not menu.tui_active()


def color(text: str, code: str) -> str:
    return f"{code}{text}{RESET}" if _use_color() else text


def info(msg: str) -> str:
    if _active_theme() == "hacker":
        return color(f"[>>] {msg}", GREEN_BRIGHT)
    prefix = "ℹ" if _supports_unicode() else "[i]"
    return color(f"{prefix} {msg}", CYAN)


def success(msg: str) -> str:
    if _active_theme() == "hacker":
        return color(f"[OK] {msg}", BOLD + GREEN_BRIGHT)
    prefix = "✓" if _supports_unicode() else "[OK]"
    return color(f"{prefix} {msg}", GREEN)


def warn(msg: str) -> str:
    if _active_theme() == "hacker":
        return color(f"[!!] {msg}", BOLD + YELLOW_BRIGHT)
    prefix = "⚠" if _supports_unicode() else "[!]"
    return color(f"{prefix} {msg}", YELLOW)


def error(msg: str) -> str:
    if _active_theme() == "hacker":
        return color(f"[ERR] {msg}", BOLD + RED_BRIGHT)
    prefix = "✗" if _supports_unicode() else "[ERR]"
    return color(f"{prefix} {msg}", RED)


def dry_run(msg: str) -> str:
    if _active_theme() == "hacker":
        return f"{color('[SIM]', YELLOW_BRIGHT)} {msg}"
    return f"{color('[DRY]', YELLOW)} {msg}"


def print_header(title: str) -> None:
    if _active_theme() == "hacker":
        # A dim-green scanline frame around a bright-green readout label;
        # measured in display cells so CJK and long titles keep the top
        # rail, centered title, and bottom rail aligned (#44). Degrades to
        # ASCII frame characters when stdout cannot encode box glyphs (#51).
        inner = f"[ {title} ]"
        inner_cells = _cell_width(inner)
        fill = max(2, 60 - inner_cells - 2)
        left = fill // 2
        right = fill - left
        width = inner_cells + fill + 2
        pad = max(0, width - _cell_width(title))
        t_left = pad // 2
        t_right = pad - t_left
        if _supports_unicode():
            tl, tr, bl, br, hl = "╔", "╗", "╚", "╝", "═"
        else:
            tl, tr, bl, br, hl = "+", "+", "+", "+", "="
        tqdm.write(color(f"\n{tl}{hl * left}{inner}{hl * right}{tr}", GREEN_DIM))
        tqdm.write(color(f"{' ' * t_left}{title}{' ' * t_right}", BOLD + GREEN_BRIGHT))
        tqdm.write(color(f"{bl}{hl * (width - 2)}{br}", GREEN_DIM))
        return
    tqdm.write(color(f"\n{'=' * 60}", BOLD))
    tqdm.write(color(f"{title}", BOLD + CYAN))
    tqdm.write(color(f"{'=' * 60}", BOLD))


def print_summary(stats: dict[str, object]) -> None:
    if _active_theme() == "hacker":
        tqdm.write(color("\n[ READOUT ]", GREEN_DIM))
        for k, v in stats.items():
            # bool subclasses int: True must not highlight as a positive count (#44).
            if isinstance(v, int) and not isinstance(v, bool) and v > 0:
                tqdm.write(f"  {k}: {color(str(v), GREEN_BRIGHT)}")
            else:
                tqdm.write(f"  {k}: {v}")
        tqdm.write(color("[ /READOUT ]\n", GREEN_DIM))
        return
    tqdm.write(color("\n--- SUMMARY ---", BOLD))
    for k, v in stats.items():
        if isinstance(v, int) and not isinstance(v, bool) and v > 0:
            tqdm.write(f"  {k}: {color(str(v), GREEN)}")
        else:
            tqdm.write(f"  {k}: {v}")
    tqdm.write(color("===============\n", BOLD))
