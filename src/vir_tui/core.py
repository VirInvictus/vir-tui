"""ANSI styling and the tqdm re-export: color gating (NO_COLOR and TTY
detection), the success/info/warn/error formatters, and tqdm imported from
the consumer's environment when available or a minimal stdlib stub when it
is not."""

import os
import sys

try:
    from tqdm import tqdm
except ImportError:
    # Minimal fallback if tqdm is missing
    class tqdm:
        """Minimal stand-in for the real tqdm: iteration counting, an
        optional description line, update()/close()/set_description(), the
        write() classmethod, and the real tqdm's context-manager shape
        (`with` closes; progress() returns either class, so both must work
        as context managers, #7). Unknown kwargs are absorbed, which covers
        every surface the consumers exercise."""

        def __init__(
            self,
            iterable=None,
            desc=None,
            disable=False,
            total=None,
            unit="it",
            leave=True,
            **kwargs,
        ):
            self.iterable = iterable
            self.desc = desc
            self.disable = disable
            self.total = total
            self.unit = unit
            self.leave = leave
            self.n = 0
            if not self.disable and self.desc:
                print(f"{self.desc}...", file=sys.stderr)

        def __iter__(self):
            if self.iterable is None:
                return  # a bare `return self` inside a generator body is a bug
            for item in self.iterable:
                yield item
                self.update(1)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.close()

        def update(self, n=1):
            self.n += n

        def close(self):
            if not self.disable and self.leave and self.total is not None:
                print(f"Finished {self.n}/{self.total} {self.unit}", file=sys.stderr)

        def set_description(self, desc):
            self.desc = desc

        def set_postfix(self, **kwargs):
            pass

        @staticmethod
        def write(s, file=None, end="\n"):
            print(s, file=file or sys.stdout, end=end)


# ANSI Colors
RED = "\033[31m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
CYAN = "\033[36m"
BOLD = "\033[1m"
RESET = "\033[0m"


def _use_color() -> bool:
    # NO_COLOR per no-color.org: any non-empty value disables color, an
    # empty NO_COLOR="" does not (#3).
    if os.environ.get("NO_COLOR") or not sys.stdout.isatty():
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
    return color(f"ℹ {msg}", CYAN)


def success(msg: str) -> str:
    return color(f"✓ {msg}", GREEN)


def warn(msg: str) -> str:
    return color(f"⚠ {msg}", YELLOW)


def error(msg: str) -> str:
    return color(f"✗ {msg}", RED)


def dry_run(msg: str) -> str:
    return f"{color('[DRY]', YELLOW)} {msg}"


def print_header(title: str) -> None:
    tqdm.write(color(f"\n{'=' * 60}", BOLD))
    tqdm.write(color(f"{title}", BOLD + CYAN))
    tqdm.write(color(f"{'=' * 60}", BOLD))


def print_summary(stats: dict[str, object]) -> None:
    tqdm.write(color("\n--- SUMMARY ---", BOLD))
    for k, v in stats.items():
        if isinstance(v, int) and v > 0:
            tqdm.write(f"  {k}: {color(str(v), GREEN)}")
        else:
            tqdm.write(f"  {k}: {v}")
    tqdm.write(color("===============\n", BOLD))
