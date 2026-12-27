"""Generic multi-item decision queue (#57): review a list of caller-supplied
rows, set typed accept/reject/defer/pending decisions per row, inspect a
detail or diff pane per row, and commit or cancel as one unit.

Domain-neutral and write-free by contract: the host owns every row's
identity and payload (``ReviewItem.data`` stays opaque) and performs any
mutation after reading the committed ``ReviewResult`` list. Bulk decisions
target only the rows the filter currently shows, never hidden entries. All
caller text passes the #58 control policy; the detail pane renders #56
rich-text Documents. Curses drives the interactive loop; the text fallback
runs a command loop with the same semantics.
"""

import difflib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Any

from . import menu
from .core import _cell_width, _sanitize_controls
from .menu import _single_line
from .richtext import Document, render_document


class Decision(str, Enum):
    """The four queue states a row can carry. ``PENDING`` is the start
    state; ``c`` commits whatever each row carries."""

    PENDING = "pending"
    ACCEPT = "accept"
    REJECT = "reject"
    DEFER = "defer"


_DECISION_KEYS = {"a": Decision.ACCEPT, "r": Decision.REJECT, "d": Decision.DEFER}
_BULK_KEYS = {"A": Decision.ACCEPT, "R": Decision.REJECT, "D": Decision.DEFER}
_BADGE = {
    Decision.PENDING: "[ ]",
    Decision.ACCEPT: "[a]",
    Decision.REJECT: "[r]",
    Decision.DEFER: "[d]",
}


@dataclass
class DiffView:
    """Old/new text for the diff pane. ``filename`` labels the header when
    the host has one; the library diffs lines, never files."""

    old: str
    new: str
    filename: str | None = None


@dataclass
class ReviewItem:
    """One queue row. ``id`` is the caller's stable identity (it appears
    verbatim in the committed results); ``label`` is the one-line row text;
    ``detail`` is a rich-text Document or plain string for the detail pane;
    ``diff`` is the optional old/new pair for the diff pane; ``data`` stays
    opaque for the host."""

    id: str
    label: str
    detail: Document | str | None = None
    diff: DiffView | None = None
    data: Any = None


@dataclass
class ReviewResult:
    """One committed decision, in the input order of ``review_queue``."""

    id: str
    decision: Decision


def _diff_lines(view: DiffView, *, side_by_side: bool, width: int) -> list[str]:
    """The diff pane's lines: unified by default, side-by-side columns when
    asked and the terminal can carry two 20-cell columns; old/new text is
    sanitized line by line (#58)."""
    old = [_sanitize_controls(ln) for ln in view.old.replace("\r\n", "\n").split("\n")]
    new = [_sanitize_controls(ln) for ln in view.new.replace("\r\n", "\n").split("\n")]
    header = f"--- {view.filename or 'old'} / +++ {view.filename or 'new'}"
    if side_by_side and width >= 46:
        col = max((width - 5) // 2, 8)
        matcher = difflib.SequenceMatcher(a=old, b=new, autojunk=False)
        rows: list[str] = [header]
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                for k in range(i2 - i1):
                    rows.append(
                        "  " + old[i1 + k][:col].ljust(col) + "  " + new[j1 + k][:col]
                    )
            else:
                a_rows = old[i1:i2]
                b_rows = new[j1:j2]
                for k in range(max(len(a_rows), len(b_rows))):
                    left = a_rows[k][:col].ljust(col) if k < len(a_rows) else " " * col
                    right = b_rows[k][:col] if k < len(b_rows) else ""
                    mark = (
                        " "
                        if tag == "equal"
                        else (
                            "|"
                            if tag == "replace"
                            else ("<" if tag == "delete" else ">")
                        )
                    )
                    rows.append(left + " " + mark + " " + right)
        return rows
    rows = [header]
    rows.extend(list(difflib.unified_diff(old, new, lineterm="", n=1))[2:])
    return rows


def _detail_lines(item: ReviewItem, width: int) -> list[str]:
    """The detail pane's lines: a rich-text Document renders through #56,
    a plain string splits on newlines; both pass the control policy."""
    if isinstance(item.detail, Document):
        return render_document(item.detail, max(width, 1), ansi=False)
    if isinstance(item.detail, str):
        return [_sanitize_controls(ln) for ln in item.detail.split("\n")]
    return []


def _visible(items: Sequence[ReviewItem], query: str) -> list[ReviewItem]:
    """The rows the filter currently shows; bulk operations stop here."""
    if not query:
        return list(items)
    needle = query.casefold()
    return [it for it in items if needle in it.label.casefold()]


def _results(
    items: Sequence[ReviewItem], decisions: dict[str, Decision]
) -> list[ReviewResult]:
    return [ReviewResult(it.id, decisions[it.id]) for it in items]


def review_queue(
    title: str,
    items: Sequence[ReviewItem],
    *,
    sort_key: Callable[[ReviewItem], Any] | None = None,
    default_id: str | None = None,
) -> list[ReviewResult] | None:
    """Run the decision queue and return one ``ReviewResult`` per input
    item (in input order), or ``None`` on cancel. ``sort_key`` orders the
    rows at construction (the library does not invent sort semantics);
    ``default_id`` starts the cursor on that row. Decisions: ``a`` accept,
    ``r`` reject, ``d`` defer, ``p`` clear; capital ``A``/``R``/``D`` apply
    to every row the filter currently shows and never to hidden rows.
    ``/`` edits the filter, ``v`` toggles the detail pane, ``Tab`` toggles
    the diff pane, ``s`` flips a wide diff between unified and side-by-side
    columns, ``c`` commits, ``q``/Esc cancels. Without curses the same
    semantics run as a command loop over stdin."""
    items = list(items)
    if sort_key is not None:
        items.sort(key=sort_key)
    decisions: dict[str, Decision] = {it.id: Decision.PENDING for it in items}
    if not items:
        return []
    if menu._USE_CURSES:
        return _queue_curses(title, items, decisions, default_id)
    return _queue_fallback(title, items, decisions)


# =====================================
# Curses loop
# =====================================


def _queue_curses(
    title: str,
    items: list[ReviewItem],
    decisions: dict[str, Decision],
    default_id: str | None,
) -> list[ReviewResult] | None:
    import curses

    title = _single_line(title)

    def _run(stdscr):
        menu._curs_set(0)
        sel = 0
        if default_id is not None:
            for i, it in enumerate(items):
                if it.id == default_id:
                    sel = i
                    break
        query = ""
        pane: str | None = None  # None | "detail" | "diff"
        side_by_side = False
        top = 0
        while True:
            shown = _visible(items, query)
            if sel >= len(shown):
                sel = max(len(shown) - 1, 0)
            stdscr.erase()
            h, w = stdscr.getmaxyx()
            menu.safe_addstr(stdscr, 0, 0, f" {title} ", curses.A_REVERSE)
            status = f" filter:{query}" if query else ""
            if pane == "diff" and side_by_side and w < 46:
                side_by_side = False
            if pane is None:
                max_rows = max(1, h - 3)
                top = min(top, max(0, len(shown) - max_rows))
                window = shown[top : top + max_rows]
                for i, it in enumerate(window):
                    badge = _BADGE[decisions[it.id]]
                    mark = ">" if top + i == sel else " "
                    attr = curses.A_REVERSE if top + i == sel else curses.A_NORMAL
                    line = f"{mark}{badge} {_single_line(it.label)}"
                    menu.safe_addstr(stdscr, 1 + i, 0, line[:w], attr)
            else:
                it = shown[sel] if shown else None
                if it is None:
                    lines: list[str] = []
                elif pane == "detail":
                    lines = _detail_lines(it, max(w - 2, 1))
                else:
                    if it.diff is None:
                        lines = ["(no diff for this row)"]
                    else:
                        lines = _diff_lines(
                            it.diff,
                            side_by_side=side_by_side,
                            width=max(w - 1, 1),
                        )
                max_rows = max(1, h - 3)
                top = min(top, max(0, len(lines) - max_rows))
                for i, ln in enumerate(lines[top : top + max_rows]):
                    menu.safe_addstr(stdscr, 1 + i, 0, f" {ln}"[:w], curses.A_NORMAL)
            hints = "a/r/d decide · p clear · A/R/D visible · / filter · v detail · Tab diff · s layout · c commit · q cancel"
            menu.safe_addstr(stdscr, h - 2, 0, (hints + status)[:w], curses.A_DIM)
            stdscr.refresh()

            key = stdscr.get_wch()
            if key in ("q", "Q", "\x1b", 27):
                return None
            if key == "c":
                return _results(items, decisions)
            if key == "p":
                if shown:
                    decisions[shown[sel].id] = Decision.PENDING
                continue
            if key in _DECISION_KEYS:
                if shown:
                    decisions[shown[sel].id] = _DECISION_KEYS[key]
                continue
            if key in _BULK_KEYS:
                # Capital keys bulk-decide the VISIBLE rows only: a filter
                # is explicit review intent, hidden rows are never touched.
                for it in shown:
                    decisions[it.id] = _BULK_KEYS[key]
                continue
            if key == "/":
                new = menu._tui_prompt_str("Filter", query)
                if new is not None:
                    query = new
                    top = 0
                continue
            if key in (curses.KEY_UP, "k"):
                sel = max(sel - 1, 0)
                continue
            if key in (curses.KEY_DOWN, "j"):
                sel = min(sel + 1, max(len(shown) - 1, 0))
                continue
            if key in (curses.KEY_PPAGE,):
                sel = max(sel - max(1, h - 3), 0)
                continue
            if key in (curses.KEY_NPAGE,):
                sel = min(sel + max(1, h - 3), max(len(shown) - 1, 0))
                continue
            if key in (curses.KEY_HOME,):
                sel = 0
                continue
            if key in (curses.KEY_END,):
                sel = max(len(shown) - 1, 0)
                continue
            if key == "v":
                pane = None if pane == "detail" else "detail"
                top = 0
                continue
            if key in ("\t", 9):
                pane = None if pane == "diff" else "diff"
                top = 0
                continue
            if key == "s":
                side_by_side = not side_by_side
                continue
            if key in (curses.KEY_RESIZE,):
                continue

    return menu._with_screen(_run)


# =====================================
# Text fallback
# =====================================


def _print_fallback_list(
    title: str, shown: list[ReviewItem], decisions: dict[str, Decision], sel: int
) -> None:
    print(f"\n  == {title} ==")
    if not shown:
        print("  (no rows match the filter)")
    for i, it in enumerate(shown):
        mark = ">" if i == sel else " "
        print(f"  {mark}{i + 1}. {_BADGE[decisions[it.id]]} {_single_line(it.label)}")


def _queue_fallback(
    title: str, items: list[ReviewItem], decisions: dict[str, Decision]
) -> list[ReviewResult] | None:
    """The command loop: same semantics as the curses loop, driven by
    stdin. EOF cancels; KeyboardInterrupt propagates like the other text
    prompts."""
    query = ""
    sel = 0
    side_by_side = False
    while True:
        shown = _visible(items, query)
        if sel >= len(shown):
            sel = max(len(shown) - 1, 0)
        _print_fallback_list(title, shown, decisions, sel)
        try:
            raw = input(
                "  command [a/r/d N · p N · A/R/D · f text · v N · diff N · s · c · q]: "
            )
        except EOFError:
            return None
        parts = raw.split()
        if not parts:
            continue
        cmd = parts[0]
        arg = int(parts[1]) - 1 if len(parts) > 1 and parts[1].isdigit() else None
        if cmd == "q":
            return None
        if cmd == "c":
            return _results(items, decisions)
        if cmd in _DECISION_KEYS or cmd in ("p",):
            dec = Decision.PENDING if cmd == "p" else _DECISION_KEYS[cmd]
            if arg is None or arg < 0 or arg >= len(shown):
                print("  ? row number required")
                continue
            decisions[shown[arg].id] = dec
            sel = arg
            continue
        if cmd in _BULK_KEYS:
            for it in shown:
                decisions[it.id] = _BULK_KEYS[cmd]
            continue
        if cmd == "f":
            query = " ".join(parts[1:])
            sel = 0
            continue
        if cmd == "v":
            if arg is None or arg < 0 or arg >= len(shown):
                print("  ? row number required")
                continue
            it = shown[arg]
            for ln in _detail_lines(it, 72):
                print(f"  | {ln}")
            continue
        if cmd == "diff":
            if arg is None or arg < 0 or arg >= len(shown):
                print("  ? row number required")
                continue
            it = shown[arg]
            if it.diff is None:
                print("  (no diff for this row)")
                continue
            for ln in _diff_lines(
                it.diff, side_by_side=side_by_side, width=78 if side_by_side else 72
            ):
                print(f"  {ln}")
            continue
        if cmd == "s":
            side_by_side = not side_by_side
            print(f"  diff layout: {'side-by-side' if side_by_side else 'unified'}")
            continue
        print(f"  ? unknown command: {cmd}")
