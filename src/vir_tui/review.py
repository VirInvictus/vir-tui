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
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import Enum
from itertools import zip_longest
from typing import TYPE_CHECKING, Any

from . import menu, mouse
from .core import _sanitize_controls
from .menu import _single_line
from .richtext import Document, Style, _document_rows, _run_attr, render_document

if TYPE_CHECKING:
    from curses import window as _CursesWindow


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

# The queue's hints, as buttons (#65). Every bulk action is its own button:
# none of them may be what a click on a shared label happens to mean.
_HINT_KEYS = {name: ((name, name),) for name in "ardpARDcq/vs"}
_HINT_KEYS["Tab"] = (("Tab", "\t"),)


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
    header = _single_line(
        f"--- {view.filename or 'old'} / +++ {view.filename or 'new'}"
    )
    if side_by_side and width >= 46:
        col = max((width - 5) // 2, 8)
        matcher = difflib.SequenceMatcher(a=old, b=new, autojunk=False)
        rows: list[str] = [menu._fit_cells(header, width)]
        marks = {"equal": " ", "replace": "|", "delete": "<", "insert": ">"}
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            for a, b in zip_longest(old[i1:i2], new[j1:j2], fillvalue=""):
                left = menu._pad_cells(_single_line(a), col)
                right = menu._fit_cells(_single_line(b), col)
                rows.append(f"{left} {marks[tag]} {right}")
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


def _pane_rows(lines: list[str]) -> list[list[tuple[str, Style]]]:
    """Plain pane lines in the run shape rich-text rows use."""
    return [[(_single_line(ln), Style())] for ln in lines]


def _status_row(left: str, status: str, width: int) -> str:
    """The queue's top row: ``left`` clipped to make room for ``status`` at
    the right edge, exactly ``width`` cells."""
    room = max(0, width - menu._cell_width(status) - 3)
    return menu._pad_cells(f" {menu._pad_cells(left, room)} {status}", width)


def _visible(items: Sequence[ReviewItem], query: str) -> list[ReviewItem]:
    """The rows the filter currently shows; bulk operations stop here."""
    if not query:
        return list(items)
    needle = query.casefold()
    return [it for it in items if needle in it.label.casefold()]


def _initial_selection(items: Sequence[ReviewItem], default_id: str | None) -> int:
    return next((i for i, it in enumerate(items) if it.id == default_id), 0)


def _results(decisions: dict[str, Decision]) -> list[ReviewResult]:
    return [ReviewResult(row_id, decision) for row_id, decision in decisions.items()]


def review_queue(
    title: str,
    items: Sequence[ReviewItem],
    *,
    sort_key: Callable[[ReviewItem], Any] | None = None,
    default_id: str | None = None,
) -> list[ReviewResult] | None:
    """Run the decision queue and return one ``ReviewResult`` per input
    item (in input order), or ``None`` on cancel. Row IDs must be unique
    or a ``ValueError`` is raised. ``sort_key`` orders the
    rows at construction (the library does not invent sort semantics);
    ``default_id`` starts the cursor on that row. Decisions: ``a`` accept,
    ``r`` reject, ``d`` defer, ``p`` clear; capital ``A``/``R``/``D`` apply
    to every row the filter currently shows and never to hidden rows.
    ``/`` edits the filter, ``v`` toggles the detail pane, ``Tab`` toggles
    the diff pane, ``s`` flips a wide diff between unified and side-by-side
    columns, ``c`` commits, ``q``/Esc cancels. With a mouse, a click on a
    row selects it and never decides, the wheel moves the list or the open
    pane, and the hints are buttons (#65). Without curses the same
    semantics run as a command loop over stdin."""
    items = list(items)
    # Updating a decision keeps its insertion order, independent of display order.
    decisions: dict[str, Decision] = {it.id: Decision.PENDING for it in items}
    if len(decisions) != len(items):
        raise ValueError("ReviewItem IDs must be unique")
    if sort_key is not None:
        items.sort(key=sort_key)
    if not items:
        return []
    if menu._USE_CURSES:
        return _queue_curses(title, items, decisions, default_id)
    return _queue_fallback(title, items, decisions, default_id)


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
    sel = _initial_selection(items, default_id)
    query = ""
    side_by_side = False

    def _run(stdscr: _CursesWindow) -> list[ReviewResult] | None:
        nonlocal sel, query, side_by_side
        menu._curs_set(0)
        pane: str | None = None  # None | "detail" | "diff"
        top = pane_top = 0
        while True:
            shown = _visible(items, query)
            if sel >= len(shown):
                sel = max(len(shown) - 1, 0)
            stdscr.erase()
            h, w = stdscr.getmaxyx()
            hits: mouse.HitMap[int | menu._KeyPress] = mouse.HitMap(h, w)
            item_attr = curses.color_pair(menu.CP_ITEM)
            it = shown[sel] if shown else None
            left = title
            max_rows = max(1, h - 3)
            diff_width = max(w - 1, 1)
            if pane == "diff" and side_by_side and diff_width < 46:
                side_by_side = False
                pane_top = 0
            if pane is None:
                top = min(top, sel, max(0, len(shown) - max_rows))
                top = max(top, sel - max_rows + 1)
                last = max(0, len(shown) - 1)
                window = shown[top : top + max_rows]
                for i, row in enumerate(window):
                    badge = _BADGE[decisions[row.id]]
                    mark, attr = " ", item_attr
                    if top + i == sel:
                        mark = ">"
                        attr = curses.color_pair(menu.CP_SELECTED) | curses.A_BOLD
                    line = f"{mark}{badge} {_single_line(row.label)}"
                    menu.safe_addstr(stdscr, 1 + i, 0, menu._pad_cells(line, w), attr)
                    hits.add(1 + i, 0, 1, w, top + i)
            else:
                if pane == "detail":
                    mode = "Detail"
                else:
                    layout = "side-by-side" if side_by_side else "unified"
                    mode = f"Diff: {layout}"
                left = f"[{mode}] {_single_line(it.label)}" if it else f"[{mode}]"
                rows: list[list[tuple[str, Style]]] = []
                if it is None:
                    pass
                elif pane == "detail" and isinstance(it.detail, Document):
                    # The styled runs, not the flattened text (#85).
                    rows = _document_rows(it.detail, max(w - 2, 1))
                elif pane == "detail":
                    rows = _pane_rows(_detail_lines(it, max(w - 2, 1)))
                elif it.diff is None:
                    rows = _pane_rows(["(no diff for this row)"])
                else:
                    rows = _pane_rows(
                        _diff_lines(
                            it.diff, side_by_side=side_by_side, width=diff_width
                        )
                    )
                last = max(0, len(rows) - max_rows)
                pane_top = min(pane_top, last)
                for i, runs in enumerate(rows[pane_top : pane_top + max_rows]):
                    x = 1
                    for text, style in runs:
                        text = menu._fit_cells(_single_line(text), max(0, w - x))
                        attr = _run_attr(style, menu.CP_ITEM)
                        menu.safe_addstr(stdscr, 1 + i, x, text, attr)
                        x += menu._cell_width(text)
            tally = Counter(decisions.values())
            status = (
                f"row {sel + 1 if shown else 0}/{len(shown)} · "
                f"a:{tally[Decision.ACCEPT]} r:{tally[Decision.REJECT]} "
                f"d:{tally[Decision.DEFER]} p:{tally[Decision.PENDING]}"
            )
            menu.safe_addstr(
                stdscr,
                0,
                0,
                _status_row(left, status, w),
                curses.color_pair(menu.CP_TITLE) | curses.A_BOLD,
            )
            hint_attr = curses.color_pair(menu.CP_HINT) | curses.A_DIM
            decide = menu._fit_cells(
                "a Accept  r Reject  d Defer  p Clear  "
                f"{len(shown)} shown:  A Accept  R Reject  D Defer",
                max(0, w - 1),
            )
            menu.safe_addstr(stdscr, h - 2, 0, decide, hint_attr)
            menu._map_hints(hits, h - 2, 0, decide, keys=_HINT_KEYS)
            # The filter's own text is never a button, whatever it says.
            fixed = "c Commit  q Cancel  / Filter"
            typed = f": {menu._fit_cells(_single_line(query), 24)}" if query else ""
            panes = "  v List" if pane == "detail" else "  v Detail"
            panes += "  Tab List" if pane == "diff" else "  Tab Diff"
            if pane == "diff" and diff_width >= 46:
                panes += "  s Layout"
            actions = menu._fit_cells(fixed + typed + panes, max(0, w - 1))
            menu.safe_addstr(stdscr, h - 1, 0, actions, hint_attr)
            menu._map_hints(hits, h - 1, 0, actions[: len(fixed)], keys=_HINT_KEYS)
            menu._map_hints(
                hits, h - 1, 0, actions, len(fixed + typed), keys=_HINT_KEYS
            )
            stdscr.refresh()

            key = menu._next_key(stdscr)
            if key == curses.KEY_MOUSE:
                event = mouse.read_mouse()
                if event is None:
                    continue
                hit = hits.at(event.y, event.x)
                if event.activates and isinstance(hit, menu._KeyPress):
                    key = hit.key  # dispatched below, like the key itself
                elif event.activates and isinstance(hit, int):
                    sel = hit  # a row click only ever selects
                elif event.action in ("wheel_up", "wheel_down"):
                    step = -1 if event.action == "wheel_up" else 1
                    if pane is None:
                        sel = max(0, min(sel + step, last))
                    else:
                        pane_top = max(0, min(pane_top + 3 * step, last))
                if key == curses.KEY_MOUSE:
                    continue
            if key in ("q", "Q", "\x1b", 27):
                return None
            if key == "c":
                return _results(decisions)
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
                    top = pane_top = 0
                continue
            if key == "v":
                pane = None if pane == "detail" else "detail"
                pane_top = 0
                continue
            if key in ("\t", 9):
                pane = None if pane == "diff" else "diff"
                pane_top = 0
                continue
            if key == "s":
                side_by_side = not side_by_side
                pane_top = 0
                continue

            pos = sel if pane is None else pane_top
            if key in (curses.KEY_UP, "k"):
                pos = max(pos - 1, 0)
            elif key in (curses.KEY_DOWN, "j"):
                pos = min(pos + 1, last)
            elif key == curses.KEY_PPAGE:
                pos = max(pos - max_rows, 0)
            elif key == curses.KEY_NPAGE:
                pos = min(pos + max_rows, last)
            elif key == curses.KEY_HOME:
                pos = 0
            elif key == curses.KEY_END:
                pos = last
            else:
                continue
            if pane is None:
                sel = pos
            else:
                pane_top = pos

    try:
        return menu._with_screen(_run)
    except curses.error:
        menu._degrade_to_text()
        shown = _visible(items, query)
        selected_id = shown[min(sel, len(shown) - 1)].id if shown else None
        return _queue_fallback(
            title, items, decisions, selected_id, query=query, side_by_side=side_by_side
        )


# =====================================
# Text fallback
# =====================================


def _print_fallback_list(
    title: str, shown: list[ReviewItem], decisions: dict[str, Decision], sel: int
) -> None:
    print(f"\n  == {_single_line(title)} ==")
    if not shown:
        print("  (no rows match the filter)")
    for i, it in enumerate(shown):
        mark = ">" if i == sel else " "
        print(f"  {mark}{i + 1}. {_BADGE[decisions[it.id]]} {_single_line(it.label)}")


def _queue_fallback(
    title: str,
    items: list[ReviewItem],
    decisions: dict[str, Decision],
    default_id: str | None,
    *,
    query: str = "",
    side_by_side: bool = False,
) -> list[ReviewResult] | None:
    """The command loop: same semantics as the curses loop, driven by
    stdin. EOF cancels; KeyboardInterrupt propagates like the other text
    prompts."""
    sel = _initial_selection(_visible(items, query), default_id)
    while True:
        shown = _visible(items, query)
        if sel >= len(shown):
            sel = max(len(shown) - 1, 0)
        _print_fallback_list(title, shown, decisions, sel)
        if query:
            print(f"  filter: {_single_line(query)}")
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
            return _results(decisions)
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
