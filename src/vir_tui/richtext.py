"""Rich text for terminal panels: a small typed document model (semantic
spans and blocks), a strict-allowlist HTML adapter for untrusted markup such
as Calibre comments, a display-cell renderer, and a framed panel/card
printer (#56).

Everything here is additive and opt-in; no existing contract changes. Text
from hosts and from HTML is untrusted data: every chunk passes through the
#58 control policy before it becomes a span, so book strings and filenames
can style a terminal only by appearing to. The renderer wraps by display
cells (CJK characters, combining marks, and long words stay intact), and in
ANSI mode emits per-run SGR sequences with a hard reset after every styled
run so no attribute leaks across spans or wrapped-line boundaries. Panel
rows pad by visible cells before any styling is emitted, so escape codes
never distort the frame geometry.
"""

import re
from collections.abc import Sequence
from html.parser import HTMLParser
from typing import TYPE_CHECKING

from .core import _cell_width, _sanitize_controls, _use_color
from .menu import (
    CP_ITEM,
    _center_cells,
    _fit_cells,
    _glyph,
    _hfill,
    _single_line,
    safe_addstr,
)

if TYPE_CHECKING:
    from curses import window as _CursesWindow

# =====================================
# Document model
# =====================================

_STYLE_FLAGS = ("bold", "italic", "underline", "strike", "dim", "code")


class Style:
    """Semantic emphasis flags for one text run. Rendering maps bold to
    SGR 1 / curses A_BOLD, italic to SGR 3 (ANSI only), underline to SGR 4
    / A_UNDERLINE, strike to SGR 9 (ANSI only), and dim and code to SGR 2
    (code renders as dim: no portable curses strike or italic exists)."""

    __slots__ = _STYLE_FLAGS

    def __init__(
        self,
        bold: bool = False,
        italic: bool = False,
        underline: bool = False,
        strike: bool = False,
        dim: bool = False,
        code: bool = False,
    ) -> None:
        self.bold = bold
        self.italic = italic
        self.underline = underline
        self.strike = strike
        self.dim = dim
        self.code = code

    def merged(self, **flags: bool) -> Style:
        """A copy with ``flags`` forced on top of this style."""
        kwargs = {name: getattr(self, name) for name in _STYLE_FLAGS}
        kwargs.update(flags)
        return Style(**kwargs)

    def _codes(self) -> list[str]:
        out: list[str] = []
        if self.bold:
            out.append("1")
        if self.italic:
            out.append("3")
        if self.underline:
            out.append("4")
        if self.strike:
            out.append("9")
        if self.dim or self.code:
            out.append("2")
        return out

    def is_plain(self) -> bool:
        return not any(getattr(self, name) for name in _STYLE_FLAGS)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Style) and all(
            getattr(self, name) == getattr(other, name) for name in _STYLE_FLAGS
        )

    def __hash__(self) -> int:
        return hash(tuple(getattr(self, name) for name in _STYLE_FLAGS))

    def __repr__(self) -> str:
        on = [name for name in _STYLE_FLAGS if getattr(self, name)]
        return f"Style({', '.join(f'{n}=True' for n in on)})"


class Span:
    """One run of literal text with one style. The text is display data:
    controls are neutralized at construction time (#58)."""

    __slots__ = ("style", "text")

    def __init__(self, text: str, style: Style | None = None) -> None:
        self.text = _sanitize_controls(text)
        self.style = style or Style()

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, Span)
            and self.text == other.text
            and self.style == other.style
        )

    def __hash__(self) -> int:
        return hash((self.text, self.style))

    def __repr__(self) -> str:
        return f"Span({self.text!r}, {self.style!r})"


def _spans(spans: Sequence[Span]) -> tuple[Span, ...]:
    return tuple(spans)


class Paragraph:
    """A wrapped block of spans. ``preformatted`` keeps embedded newlines
    and interior whitespace (the ``<pre>`` shape) instead of collapsing."""

    __slots__ = ("preformatted", "spans")

    def __init__(
        self,
        spans: Sequence[Span] = (),
        preformatted: bool = False,
    ) -> None:
        self.spans = _spans(spans)
        self.preformatted = preformatted

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, Paragraph)
            and self.spans == other.spans
            and self.preformatted == other.preformatted
        )

    def __repr__(self) -> str:
        return f"Paragraph({self.spans!r}, preformatted={self.preformatted!r})"


class Heading:
    """A section heading (level clamped to 1-6), rendered bold."""

    __slots__ = ("level", "spans")

    def __init__(self, level: int, spans: Sequence[Span] = ()) -> None:
        self.level = min(max(level, 1), 6)
        self.spans = _spans(spans)

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, Heading)
            and self.level == other.level
            and self.spans == other.spans
        )

    def __repr__(self) -> str:
        return f"Heading({self.level!r}, {self.spans!r})"


class ListItem:
    """One list row: the caller-supplied ``marker`` (``-`` for bullets, the
    adapter's ``1.``/``2.`` for ordered lists) printed before the wrapped
    spans, indented ``depth`` levels."""

    __slots__ = ("depth", "marker", "spans")

    def __init__(
        self,
        marker: str,
        depth: int = 0,
        spans: Sequence[Span] = (),
    ) -> None:
        self.marker = _single_line(marker)
        self.depth = max(depth, 0)
        self.spans = _spans(spans)

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, ListItem)
            and self.marker == other.marker
            and self.depth == other.depth
            and self.spans == other.spans
        )

    def __repr__(self) -> str:
        return f"ListItem({self.marker!r}, {self.depth!r}, {self.spans!r})"


class Quote:
    """A quoted block; every wrapped line carries a ``> `` prefix."""

    __slots__ = ("spans",)

    def __init__(self, spans: Sequence[Span] = ()) -> None:
        self.spans = _spans(spans)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Quote) and self.spans == other.spans

    def __repr__(self) -> str:
        return f"Quote({self.spans!r})"


Block = Paragraph | Heading | ListItem | Quote


class Document:
    """An ordered sequence of blocks; the unit hosts hand to the renderer."""

    __slots__ = ("blocks",)

    def __init__(self, blocks: Sequence[Block] = ()) -> None:
        self.blocks = tuple(blocks)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Document) and self.blocks == other.blocks

    def __repr__(self) -> str:
        return f"Document({self.blocks!r})"


# =====================================
# Strict-allowlist HTML adapter
# =====================================

_INLINE_STYLES: dict[str, str] = {
    "b": "bold",
    "strong": "bold",
    "i": "italic",
    "em": "italic",
    "u": "underline",
    "s": "strike",
    "strike": "strike",
    "del": "strike",
    "code": "code",
}

_HEADINGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})


class _HTMLCollector(HTMLParser):
    """Builds a Document from untrusted HTML: only the semantic allowlist
    maps to style or structure; unknown tags are transparent containers;
    script and style content drops; attributes never render (links degrade
    to their text, images to their alt text)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[Block] = []
        self._styles: list[Style] = [Style()]
        # Pending block kind: "p" | "h" | "li" | "quote" | "pre", with the
        # heading level, list (marker, depth), or quote depth as meta.
        self._kind: str = "p"
        self._meta: int | tuple[str, int] = 0
        self._runs: list[Span] = []
        self._inline: list[str] = []
        self._lists: list[tuple[str, int]] = []
        self._quotes = 0
        self._drop: str | None = None

    def _style(self) -> Style:
        return self._styles[-1]

    def _flush(self) -> None:
        if not self._runs:
            return
        spans = tuple(self._runs)
        self._runs = []
        if self._kind == "h" and isinstance(self._meta, int):
            self.blocks.append(Heading(self._meta, spans))
        elif self._kind == "li" and isinstance(self._meta, tuple):
            marker, depth = self._meta
            self.blocks.append(ListItem(marker, depth, spans))
        elif self._kind == "quote":
            self.blocks.append(Quote(spans))
        else:
            self.blocks.append(Paragraph(spans, preformatted=self._kind == "pre"))

    def _start_block(self, kind: str, meta: int | tuple[str, int]) -> None:
        self._flush()
        self._kind = kind
        self._meta = meta

    def _push_inline(self, tag: str) -> None:
        self._styles.append(self._style().merged(**{_INLINE_STYLES[tag]: True}))
        self._inline.append(tag)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._drop:
            return
        if tag in ("script", "style"):
            self._drop = tag
            return
        if tag in _INLINE_STYLES:
            self._push_inline(tag)
            return
        if tag == "br":
            self._flush()
            return
        if tag in ("ul", "ol"):
            self._flush()
            self._lists.append((tag, 0))
            return
        if tag == "li":
            depth = max(len(self._lists) - 1, 0)
            if self._lists:
                kind, n = self._lists[-1]
                self._lists[-1] = (kind, n + 1)
                marker = "-" if kind == "ul" else f"{n + 1}."
            else:
                marker = "-"
            self._start_block("li", (marker, depth))
            return
        if tag in _HEADINGS:
            self._start_block("h", int(tag[1]))
            return
        if tag == "blockquote":
            self._quotes += 1
            self._start_block("quote", self._quotes)
            return
        if tag == "pre":
            self._start_block("pre", 0)
            return
        if tag == "p":
            self._start_block("p", 0)
            return
        if tag == "img":
            alt = next((v for k, v in attrs if k == "alt" and v), "")
            if alt:
                self._runs.append(Span(alt, self._style()))
            return
        # Unknown tags are transparent: their children still render.

    def handle_endtag(self, tag: str) -> None:
        if self._drop:
            if tag == self._drop:
                self._drop = None
            return
        if tag in _INLINE_STYLES and tag in self._inline:
            # Tolerate mis-nesting: pop inline tags up to and including the
            # matching one.
            while self._inline:
                open_tag = self._inline.pop()
                self._styles.pop()
                if open_tag == tag:
                    break
            return
        if tag in ("ul", "ol", "blockquote"):
            if tag == "blockquote":
                self._quotes = max(self._quotes - 1, 0)
            elif self._lists:
                self._lists.pop()
            self._start_block("quote" if self._quotes else "p", self._quotes)
            return
        if tag in _HEADINGS or tag in ("p", "li", "pre"):
            self._flush()
            self._kind = "p"
            self._meta = 0

    def handle_data(self, data: str) -> None:
        if self._drop or not data:
            return
        if self._kind == "pre":
            text = _sanitize_controls(data).expandtabs(4)
            if text:
                self._runs.append(Span(text, self._style()))
            return
        # Collapse whitespace runs but keep single leading/trailing spaces:
        # the boundary space between "...with " and "<u>underline</u>" lives
        # in the chunk text, and dropping it would glue words together.
        text = re.sub(r"\s+", " ", data)
        # A space between inline tags arrives as its own data chunk.
        # Ignore indentation before a block's first run.
        if text.strip() or self._runs:
            self._runs.append(Span(text, self._style()))

    def close(self) -> None:
        super().close()
        self._flush()


def html_to_document(html: str) -> Document:
    """Parse untrusted HTML into a Document through the strict allowlist:
    ``b``/``strong``, ``i``/``em``, ``u``, ``s``/``strike``/``del``, and
    ``code`` map to styles; ``p``, ``h1``-``h6``, ``ul``/``ol``/``li``,
    ``blockquote``, ``pre``, and ``br`` map to blocks; anything unknown is
    a transparent container whose text still renders; ``script``/``style``
    content drops; attributes never render (links degrade to their text,
    images to their alt text); entities decode; every text chunk passes
    the #58 control policy before becoming a span."""
    parser = _HTMLCollector()
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        # Malformed input degrades to whatever parsed cleanly; the parser
        # keeps its own state consistent across errors.
        parser.close()
    return Document(tuple(parser.blocks))


# =====================================
# Cell-width renderer
# =====================================


def _hard_break(word: str, width: int) -> list[str]:
    """Split one over-long word into chunks of at most ``width`` cells
    without splitting a wide character or stranding a combining mark off
    its base."""
    chunks: list[str] = []
    cur: list[str] = []
    cur_cells = 0
    for ch in word:
        cells = _cell_width(ch)
        if cur and cur_cells + cells > width:
            chunks.append("".join(cur))
            cur = []
            cur_cells = 0
        cur.append(ch)
        cur_cells += cells
    if cur:
        chunks.append("".join(cur))
    return chunks or [""]


def _wrap_runs(
    runs: Sequence[tuple[str, Style]], width: int, *, preformatted: bool = False
) -> list[list[tuple[str, Style]]]:
    """Greedy word wrap measured in display cells; style travels with every
    word so wrapped boundaries can re-emit it. A word whose source had no
    whitespace before it (``</u>.`` boundaries) glues directly onto the
    previous word; separated words join with one space. Preformatted text
    keeps interior spaces and hard line breaks intact."""
    if width <= 0:
        return [[]]
    lines: list[list[tuple[str, Style]]] = []
    line: list[tuple[str, Style]] = []
    line_cells = 0

    def _break() -> None:
        nonlocal line, line_cells
        lines.append(line)
        line = []
        line_cells = 0

    def _place(word: str, style: Style, glue: bool) -> None:
        nonlocal line_cells
        cells = _cell_width(word)
        sep = 0 if glue else 1
        if line and line_cells + sep + cells > width:
            _break()
        if not line:
            if cells > width:
                for chunk in _hard_break(word, width):
                    if line and line_cells + _cell_width(chunk) > width:
                        _break()
                    line.append((chunk, style))
                    line_cells += _cell_width(chunk)
                return
            line.append((word, style))
            line_cells += cells
            return
        if not glue:
            # The joining space is styled only when both neighbors share
            # one style (the space lives inside that tag); across a tag
            # boundary it stays plain so underlines never bridge words.
            joiner_style = style if style == line[-1][1] else Style()
            line.append((" ", joiner_style))
            line_cells += 1
        line.append((word, style))
        line_cells += cells

    prev_char = ""
    for text, style in runs:
        # Literal tabs are terminal cursor moves, not one-cell glyphs.
        # Match the HTML adapter's four-column preformatted tab stops.
        text = text.expandtabs(4) if preformatted else text.replace("\t", " ")
        for seg_i, segment in enumerate(text.split("\n")):
            if seg_i:
                _break()
                prev_char = ""
            if preformatted:
                # Every separator is its own one-cell word, so runs of
                # interior spaces survive a wrap intact.
                seg_glue = bool(prev_char) and not prev_char.isspace()
                for i, tok in enumerate(segment.split(" ")):
                    if i == 0:
                        if tok:
                            _place(tok, style, seg_glue)
                    else:
                        _place(" ", style, True)
                        if tok:
                            _place(tok, style, True)
            else:
                seg_leads = segment[:1] == " "
                for i, tok in enumerate(segment.split(" ")):
                    if not tok:
                        continue
                    if i == 0:
                        glue = (
                            bool(prev_char)
                            and not prev_char.isspace()
                            and not seg_leads
                        )
                        _place(tok, style, glue)
                    else:
                        _place(tok, style, False)
            if segment:
                prev_char = segment[-1]
    if line or not lines:
        lines.append(line)
    return lines


def _emit_ansi(runs: Sequence[tuple[str, Style]]) -> str:
    """One rendered line: styled runs wrapped in their SGR codes with a
    hard reset after each, plain runs raw."""
    out: list[str] = []
    for text, style in runs:
        codes = style._codes()
        if codes:
            out.append("\x1b[" + ";".join(codes) + "m")
            out.append(text)
            out.append("\x1b[0m")
        else:
            out.append(text)
    return "".join(out)


def _runs_width(runs: Sequence[tuple[str, Style]]) -> int:
    return sum(_cell_width(text) for text, _style in runs)


def _prefix_budget(spans: Sequence[Span], width: int) -> int:
    """Leave room for the widest glyph that can fit, before adding a prefix."""
    wide = width >= 2 and any(_cell_width(ch) > 1 for span in spans for ch in span.text)
    return max(0, width - (2 if wide else 1))


def _block_lines(block: Block, width: int) -> list[list[tuple[str, Style]]]:
    """One block to wrapped run-lines at ``width`` cells."""
    if isinstance(block, Heading):
        return _wrap_runs(
            [(s.text, s.style.merged(bold=True)) for s in block.spans], width
        )
    if isinstance(block, ListItem):
        budget = _prefix_budget(block.spans, width)
        # Reduce indentation before clipping the marker. A too-wide prefix
        # must never consume the whole row and hide the item's actual text.
        marker = _fit_cells(block.marker + " ", budget)
        indent = "  " * min(block.depth, max(0, (budget - _cell_width(marker)) // 2))
        prefix = indent + marker
        prefix_w = _cell_width(prefix)
        inner = _wrap_runs(
            [(s.text, s.style) for s in block.spans], max(width - prefix_w, 1)
        )
        return [
            [(prefix if i == 0 else " " * prefix_w, Style())] + ln
            for i, ln in enumerate(inner)
        ]
    if isinstance(block, Quote):
        prefix = _fit_cells("> ", _prefix_budget(block.spans, width))
        inner = _wrap_runs(
            [(s.text, s.style) for s in block.spans],
            max(width - _cell_width(prefix), 1),
        )
        return [[(prefix, Style())] + ln for ln in inner]
    return _wrap_runs(
        [(s.text, s.style) for s in block.spans],
        width,
        preformatted=block.preformatted,
    )


def _document_rows(document: Document, width: int) -> list[list[tuple[str, Style]]]:
    """Every block to wrapped run-lines at ``width`` cells. The single wrap
    math behind ``render_document`` and ``draw_document`` (#60): both paths
    break lines identically for the same width."""
    rows: list[list[tuple[str, Style]]] = []
    for block in document.blocks:
        rows.extend(_block_lines(block, width))
    return rows


def render_document(
    document: Document, width: int = 78, *, ansi: bool | None = None
) -> list[str]:
    """Render a Document to lines at ``width`` display cells. ``ansi=None``
    follows the standard color gate (``NO_COLOR``, a piped stdout, and a
    live curses session all take plain text); ``ansi=True`` forces SGR
    styling with a reset after every styled run. Headings render bold,
    list items carry their marker and depth indent, quotes carry ``> ``."""
    if ansi is None:
        ansi = _use_color()
    rows = _document_rows(document, width)
    return [_emit_ansi(ln) if ansi else "".join(t for t, _s in ln) for ln in rows]


# =====================================
# Session-screen drawing (#60)
# =====================================


def _run_attr(style: Style, pair: int) -> int:
    """One run's curses attribute: the caller's ``CP_*`` color pair with
    the documented flag map (bold to ``A_BOLD``, underline to
    ``A_UNDERLINE``, dim and code to ``A_DIM``). Italic and strike
    degrade: no portable curses attribute exists for either."""
    import curses

    attr = curses.color_pair(pair)
    if style.bold:
        attr |= curses.A_BOLD
    if style.underline:
        attr |= curses.A_UNDERLINE
    if style.dim or style.code:
        attr |= curses.A_DIM
    return attr


def draw_document(
    stdscr: _CursesWindow,
    document: Document,
    y: int,
    x: int,
    width: int,
    *,
    pair: int = CP_ITEM,
) -> int:
    """Draw a Document into the session screen at ``(y, x)`` through the
    public ``safe_addstr``, sharing ``render_document``'s wrap math so the
    curses path breaks lines identically to the string renderer at the
    same width. Styling rides the caller's ``CP_*`` color pair (default
    ``CP_ITEM``) plus the attribute map in ``_run_attr``; every write is
    out-of-bounds-safe. Returns the row count so hosts can stack or
    scroll past the drawn document."""
    rows = _document_rows(document, width)
    for i, runs in enumerate(rows):
        run_x = x
        for text, style in runs:
            safe_addstr(stdscr, y + i, run_x, text, _run_attr(style, pair))
            run_x += _cell_width(text)
    return len(rows)


# =====================================
# Framed panel/card
# =====================================


def _frame_row(runs: Sequence[tuple[str, Style]], iw: int, *, ansi: bool) -> str:
    """One inner row: padded to ``iw`` visible cells before styling, then
    framed. Escape codes never distort the geometry."""
    padded = []
    pad = iw
    for text, style in runs:
        # Clip a list prefix or wide glyph that cannot fit even on its own.
        cells = _cell_width(text)
        if cells > pad:
            clipped = _fit_cells(text, pad)
            if clipped:
                padded.append((clipped, style))
                pad -= _cell_width(clipped)
            break
        padded.append((text, style))
        pad -= cells
    if pad > 0:
        padded.append((" " * pad, Style()))
    rendered = _emit_ansi(padded) if ansi else "".join(t for t, _s in padded)
    return "  " + _glyph("vline") + " " + rendered + " " + _glyph("vline")


def panel_lines(
    title: str,
    *,
    subtitle: str | None = None,
    body: Document | None = None,
    metadata: Sequence[tuple[str, str]] = (),
    width: int = 46,
    ansi: bool | None = None,
) -> list[str]:
    """A framed panel/card: caller-supplied title, optional subtitle, an
    optional rich-text body Document, and optional ``(key, value)``
    metadata rows. ``width`` is the outer frame in display cells; body
    text, subtitle and metadata wrap inside it. The minimum width is five
    cells. Styling follows the standard color gate unless
    ``ansi`` forces it; frame glyphs follow ``configure_theme``. Domain
    fields stay out of this library: the host owns every string."""
    if ansi is None:
        ansi = _use_color()
    width = max(5, width)
    title = _single_line(title)
    hw = width - 2
    iw = width - 4

    # The title rides the top rail inline when it fits; otherwise the top
    # rail stays plain and the title drops to its own centered row.
    tag = f"[ {title} ]"
    tag_cells = _cell_width(tag)
    inline = tag_cells + 4 <= hw
    if inline:
        left = 2
        right = hw - tag_cells - 2
        rows = [
            "  "
            + _glyph("tl")
            + _hfill(_glyph("hline"), left)
            + tag
            + _hfill(_glyph("hline"), right)
            + _glyph("tr")
        ]
    else:
        rows = ["  " + _glyph("tl") + _hfill(_glyph("hline"), hw) + _glyph("tr")]
        rows.append(
            "  "
            + _glyph("vline")
            + " "
            + _center_cells(title, iw)
            + " "
            + _glyph("vline")
        )
    if subtitle:
        sub = _single_line(subtitle)
        rows.extend(_field_rows([(sub, Style(dim=True))], iw, ansi=ansi))
    if body is not None and subtitle:
        rows.append(_frame_row([], iw, ansi=ansi))
    if body is not None:
        for runs in _document_rows(body, iw):
            rows.append(_frame_row(runs, iw, ansi=ansi))
    if metadata and (body is not None or subtitle):
        rows.append(_frame_row([], iw, ansi=ansi))
    for key, value in metadata:
        k = _single_line(key)
        v = _single_line(value)
        rows.extend(
            _field_rows([(k, Style(dim=True)), (f": {v}", Style())], iw, ansi=ansi)
        )
    rows.append("  " + _glyph("bl") + _hfill(_glyph("hline"), hw) + _glyph("br"))
    return rows


def _field_rows(runs: list[tuple[str, Style]], iw: int, *, ansi: bool) -> list[str]:
    lines = [runs] if _runs_width(runs) <= iw else _wrap_runs(runs, iw)
    return [_frame_row(line, iw, ansi=ansi) for line in lines]


def print_panel(
    title: str,
    *,
    subtitle: str | None = None,
    body: Document | None = None,
    metadata: Sequence[tuple[str, str]] = (),
    width: int = 46,
    ansi: bool | None = None,
) -> None:
    """Print ``panel_lines`` to stdout, like ``box_menu`` does for menus."""
    print(
        "\n".join(
            panel_lines(
                title,
                subtitle=subtitle,
                body=body,
                metadata=metadata,
                width=width,
                ansi=ansi,
            )
        )
    )
