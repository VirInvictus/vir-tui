"""Optional terminal-image placement (#59): one conservative backend, the
Kitty graphics protocol (Ghostty and Kitty exercise it; other
Kitty-compatible terminals make no promise this module tests).

The trust boundary is the host's: vir-tui places and deletes image
payloads it is HANDED, and never fetches, reads files, or decodes
(ordinary Calibre JPEG conversion is a host adapter concern; stdlib-only
stands). Placement needs a yes and a place to draw. The yes is
``VIR_TUI_IMAGES=1``, or a host that called ``configure_images(auto=True)``
in a terminal known by name to draw images. The place is an interactive
stdout that no curses session currently owns (graphics bytes would
corrupt a curses-owned screen). SSH/tmux/multiplexer capability is never
guessed: there only ``VIR_TUI_IMAGES=1`` counts, everything else degrades
to the text path, and ``VIR_TUI_IMAGES=0`` overrides every yes.
Placement pairs with deletion (by id or all), payloads are bounded, and
every unavailable state is a quiet ``None``/no-op fallback, never a hang:
nothing here queries the terminal and waits for an answer.
"""

from __future__ import annotations

import base64
import os
import sys
import warnings
from typing import Any

from . import menu

MAX_PAYLOAD_BYTES = 8 * 1024 * 1024
_CHUNK = 4096  # base64 characters per APC chunk (the protocol's line limit)
_FORMATS = (100, 32)  # 100 carries PNG bytes; 32 carries raw RGBA bytes
_MAX_IMAGE_ID = 0xFFFFFF

# The terminals that draw both plain placements and the placeholder grid,
# by the TERM they set themselves.
_KNOWN_TERMS = frozenset({"xterm-ghostty", "xterm-kitty"})
# Something between this process and that terminal, which may drop or garble
# graphics while TERM still names it.
_BETWEEN = ("TMUX", "STY", "ZELLIJ", "SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY", "CI")

_next_id = 0
_auto = False


def _mint_image_id() -> int:
    """The next image id, seeded from os.urandom on first mint. Kitty
    keys on-screen images by id, so a fresh process re-sending id 1
    replaced the previous run's image (live smoke 2026-12-28: two
    ``--show-card`` runs in a row and the second overwrote the first
    cover). Ids stay within 24 bits: the placeholder grid carries the
    id as a 3-byte SGR foreground color."""
    global _next_id
    if _next_id == 0:
        _next_id = int.from_bytes(os.urandom(3), "big") % _MAX_IMAGE_ID + 1
    else:
        _next_id = _next_id % _MAX_IMAGE_ID + 1
    return _next_id


def _explicit_env() -> str | None:
    """The raw VIR_TUI_IMAGES value, or None when unset."""
    return os.environ.get("VIR_TUI_IMAGES")


def _stdout_is_tty() -> bool:
    try:
        return os.isatty(sys.stdout.fileno())
    except AttributeError, OSError, OverflowError, TypeError, ValueError:
        return False


def configure_images(*, auto: bool) -> None:
    """Choose what an unset ``VIR_TUI_IMAGES`` means for this process.
    ``False``, the default, is off. ``True`` turns images on where the
    terminal is Ghostty or Kitty by its own ``TERM`` and nothing known
    stands between (tmux, screen, Zellij, SSH, CI). The terminal is never
    asked. A set variable always wins, and the other gates still apply."""
    if not isinstance(auto, bool):
        raise TypeError(f"auto must be a bool, not {type(auto).__name__}")
    global _auto
    _auto = auto


def _known_terminal() -> bool:
    return os.environ.get("TERM") in _KNOWN_TERMS and not any(
        os.environ.get(name) for name in _BETWEEN
    )


def images_enabled() -> bool:
    """Whether image placement may write to stdout: the explicit
    ``VIR_TUI_IMAGES=1`` enable, or a known terminal when the host chose
    ``configure_images(auto=True)`` and the variable is unset, on an
    interactive stdout that no curses session owns. Anything else --
    ``VIR_TUI_IMAGES=0``, pipes, redirects, dumb terminals, a live TUI
    session -- is a graceful no."""
    raw = _explicit_env()
    if raw is None:
        if not (_auto and _known_terminal()):
            return False
    elif raw.strip().lower() not in ("1", "true", "yes", "on"):
        return False
    if not _stdout_is_tty():
        return False
    return not menu.tui_active()


def _is_positive_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _validate_image_id(image_id: int) -> None:
    if not _is_positive_int(image_id) or image_id > _MAX_IMAGE_ID:
        raise ValueError("image_id must be a positive 24-bit integer")


def _pixel_fields(format: int, pixel_size: tuple[int, int] | None) -> str:
    """The protocol's pixel-dimension control fields for the wire format,
    or "" when none are sent (PNG). Raises the host-bug errors.
    pixel_fields carries its own trailing comma when non-empty."""
    if pixel_size is not None and (
        not isinstance(pixel_size, tuple)
        or len(pixel_size) != 2
        or not all(_is_positive_int(v) for v in pixel_size)
    ):
        raise ValueError("pixel_size must be a pair of positive integers")
    if format == 32:
        if pixel_size is None:
            raise ValueError(
                "format=32 carries raw RGBA bytes and needs "
                "pixel_size=(width, height) in pixels"
            )
        # The protocol's pixel-dimension keys are s (width) and v (height);
        # h is the source-rectangle crop height, not a size.
        return f"s={pixel_size[0]},v={pixel_size[1]},"
    return ""


def _validated(
    payload: bytes,
    columns: int,
    rows: int,
    format: int,
    pixel_size: tuple[int, int] | None,
) -> str:
    """The shared placement validation: every entry point funnels here so
    a forged call faces exactly the same refusals. Returns the pixel
    control fields for ``_transmit``."""
    if not isinstance(payload, (bytes, bytearray)):
        raise TypeError(
            f"payload must be bytes, not {type(payload).__name__} (a host bug)"
        )
    payload = bytes(payload)
    if not payload:
        raise ValueError("payload is empty")
    if len(payload) > MAX_PAYLOAD_BYTES:
        raise ValueError(
            f"payload of {len(payload)} bytes exceeds the {MAX_PAYLOAD_BYTES}-byte bound"
        )
    if not _is_positive_int(columns):
        raise ValueError("columns must be a positive integer")
    if not _is_positive_int(rows):
        raise ValueError("rows must be a positive integer")
    if not _is_positive_int(format) or format not in _FORMATS:
        raise ValueError(
            f"format must be one of {_FORMATS} (100 PNG, 32 raw RGBA); "
            "other encodings need a host-side conversion"
        )
    pixel_fields = _pixel_fields(format, pixel_size)
    if format == 32 and pixel_size is not None:
        # q=2 hides the terminal's own complaint, so a mismatch would
        # otherwise draw nothing and say nothing (#87).
        width, height = pixel_size
        expected = width * height * 4
        if len(payload) != expected:
            raise ValueError(
                f"format=32 with pixel_size={pixel_size} needs {expected} bytes "
                f"(4 per RGBA pixel), got {len(payload)}"
            )
    return pixel_fields


# Closes whatever an interrupted transmission left open: ST ends the escape
# sequence, and an empty final chunk (m=0) ends the chunked upload.
_ABORT_TRANSMISSION = "\x1b\\\x1b_Gq=2,m=0;\x1b\\"


def _abort_transmission() -> None:
    try:
        sys.stdout.write(_ABORT_TRANSMISSION)
        sys.stdout.flush()
    except OSError, ValueError:
        pass


def _transmit(
    payload: bytes,
    columns: int,
    rows: int,
    format: int,
    pixel_fields: str,
    pin: bool = False,
    unicode_placeholder: bool = False,
) -> int | None:
    """The single wire-format author: every entry point that sends an image
    funnels here, so the APC shape exists in exactly one place. A write cut
    short by Ctrl-C or an error is closed off, or the terminal would swallow
    whatever is printed next (#90)."""
    assert not (pin and unicode_placeholder)
    image_id = _mint_image_id()
    encoded = base64.b64encode(payload).decode("ascii")
    chunks = [encoded[i : i + _CHUNK] for i in range(0, len(encoded), _CHUNK)]
    # q=2 suppresses every terminal response: nothing here reads them,
    # and an unanswered ACK would land in the shell's input once this
    # process exits (observed live 2026-12-28: `^[_Gi=1;OK^[\` echoed at
    # the prompt after every placement). No s/v for PNG: the terminal
    # decodes the payload's own dimensions, and a wrong s scales the
    # image to absurdity (observed the same night: the payload's byte
    # length in `s` blew a 24-column cover up to the full screen).
    # pixel_fields carries its own trailing comma (empty for PNG); the
    # comma after f= is load-bearing: an earlier edit dropped it, the
    # head read `f=100c=26`, and Ghostty rejected the whole transmission
    # silently under q=2. And a=T is load-bearing too: without it the
    # action defaults to transmit-only, which stores the image but never
    # displays it (the live smoke's "took up space but didn't show").
    # pin (C=1) keeps the cursor parked: the beside layout restores to a
    # mark inside the host's text and the cursor must stay there. C=0 is
    # the default and is omitted, per kitty's own emitter convention.
    # unicode_placeholder (U=1) makes the placement virtual: the image shows
    # only where the host prints the placeholder grid.
    pin_field = "C=1," if pin else ""
    virtual_field = "U=1," if unicode_placeholder else ""
    head = (
        f"\x1b_Ga=T,{virtual_field}i={image_id},f={format},{pin_field}{pixel_fields}"
        f"c={columns},r={rows},q=2,m={1 if len(chunks) > 1 else 0};"
    )
    pieces = []
    for index, chunk in enumerate(chunks):
        more = 1 if index + 1 < len(chunks) else 0
        pieces.append(f"\x1b_Gm={more};{chunk}\x1b\\")
    body = head + chunks[0] + "\x1b\\" + "".join(pieces[1:])
    try:
        sys.stdout.write(body)
        sys.stdout.flush()
    except KeyboardInterrupt:
        _abort_transmission()
        raise
    except OSError, ValueError:
        _abort_transmission()
        return None
    return image_id


def place_image(
    payload: bytes,
    *,
    columns: int,
    rows: int,
    format: int = 100,
    pixel_size: tuple[int, int] | None = None,
) -> int | None:
    """Place one image (the host's trusted bytes) sized to ``columns`` x
    ``rows`` terminal cells at the cursor, and return the Kitty image id
    for a later ``delete_image``. ``format`` declares the payload's wire
    format: 100 is PNG bytes (the default; the terminal decodes its own
    pixel dimensions, so no pixel fields are sent) and 32 is raw RGBA
    bytes, which REQUIRES ``pixel_size=(width, height)`` -- the protocol's
    ``s``/``v`` fields are the pixel dimensions (``h`` is the crop
    height), and sending anything wrong there makes a terminal scale the
    image to an absurd size (observed live 2026-12-28: a payload byte
    count in ``s`` blew a 24-column cover up to the full screen in
    Ghostty). Converting other encodings (a cover JPEG to PNG,
    say) is the host adapter's responsibility. ``None`` means images are
    unavailable (disabled, noninteractive, or a curses session owns
    stdout): nothing was written. Raises ``ValueError`` on an
    out-of-bounds payload or dimensions and ``TypeError`` on a
    non-bytes payload -- host bugs, not degrade-to-text states."""
    pixel_fields = _validated(payload, columns, rows, format, pixel_size)
    if not images_enabled():
        return None
    return _transmit(payload, columns, rows, format, pixel_fields)


def place_image_block(
    payload: bytes,
    *,
    columns: int,
    rows: int,
    format: int = 100,
    pixel_size: tuple[int, int] | None = None,
) -> int | None:
    """Place an image into a block it reserves ITSELF: rows of newlines
    scroll the terminal first, a DECSC mark parks the cursor at the
    block's end, the cursor moves up, the image lands in the block, and
    DECRC returns the cursor to the block's end -- where the host prints
    whatever follows (a card, say). The dance exists because graphics
    anchor to the grid at the cursor: content printed after a plain
    placement scrolls the image away before it is ever seen (observed
    live 2026-12-28: a reserved block that stayed empty). Same gates,
    validation, and returns as ``place_image``."""
    pixel_fields = _validated(payload, columns, rows, format, pixel_size)
    if not images_enabled():
        return None
    try:
        sys.stdout.write("\n" * rows)
        sys.stdout.write("\x1b7")  # DECSC: the block's end
        sys.stdout.write(f"\x1b[{rows}A")  # CUU into the block's top
        sys.stdout.flush()
    except OSError, ValueError:
        return None
    image_id = _transmit(payload, columns, rows, format, pixel_fields)
    if image_id is None:
        return None
    try:
        sys.stdout.write("\x1b8")  # DECRC: back to the block's end
        sys.stdout.flush()
    except OSError, ValueError:
        return None
    return image_id


def _mark_cursor() -> None:
    """DECSC: park a restore point at the current cursor, for a later
    ``place_image_beside``. A no-op when images are unavailable, so the
    mark/beside pairing stays balanced on every terminal."""
    if not images_enabled():
        return
    try:
        sys.stdout.write("\x1b7")  # DECSC
        sys.stdout.flush()
    except OSError, ValueError:
        pass


def _reserve_rows(rows: int) -> None:
    """Print ``rows`` blank lines, then save the cursor position (DECSC)
    for ``place_image_beside``: an alternative to ``mark_cursor`` in the
    beside layout. The saved position is the line after the blank rows.
    A no-op when images are unavailable, so the
    reserve/beside pairing stays balanced on every terminal."""
    if not _is_positive_int(rows):
        raise ValueError("rows must be a positive integer")
    if not images_enabled():
        return
    try:
        sys.stdout.write("\n" * rows)
        sys.stdout.write("\x1b7")  # DECSC: after the blank rows
        sys.stdout.flush()
    except OSError, ValueError:
        pass


def _place_image_beside(
    payload: bytes,
    *,
    columns: int,
    rows: int,
    col_offset: int,
    format: int = 100,
    pixel_size: tuple[int, int] | None = None,
) -> int | None:
    """Restore to the ``mark_cursor()`` point, move right ``col_offset``
    cells, and place the image there: the host prints its text in the left
    columns and the image sits in the right margin at the same rows. The
    placement does not advance the cursor (``C=1``), so it stays at the
    image's top-left cell and the host must move below the block before
    printing more. Same gates, validation, and returns as ``place_image``.
    Pair it with ``mark_cursor`` called before the text prints."""
    pixel_fields = _validated(payload, columns, rows, format, pixel_size)
    if not _is_positive_int(col_offset):
        raise ValueError("col_offset must be a positive integer")
    if not images_enabled():
        return None
    try:
        sys.stdout.write("\x1b8")  # DECRC: back to the mark
        sys.stdout.write(f"\x1b[{col_offset}C")  # CUF into the margin
        sys.stdout.flush()
    except OSError, ValueError:
        return None
    return _transmit(payload, columns, rows, format, pixel_fields, pin=True)


def delete_image(image_id: int) -> None:
    """Delete one placed image by id (the placement pairing rule: a host
    that placed must delete). A no-op when images are unavailable."""
    _validate_image_id(image_id)
    if not images_enabled():
        return
    try:
        sys.stdout.write(f"\x1b_Ga=d,d=i,i={image_id},q=2\x1b\\")
        sys.stdout.flush()
    except OSError, ValueError:
        pass


def delete_all_images() -> None:
    """Delete every image the terminal holds (panel teardown). A no-op
    when images are unavailable."""
    if not images_enabled():
        return
    try:
        sys.stdout.write("\x1b_Ga=d,d=A,q=2\x1b\\")
        sys.stdout.flush()
    except OSError, ValueError:
        pass


# The Kitty Unicode-placeholder region: U+10EEEE is the placeholder
# glyph. The first cell of each row carries one of kitty's row/column
# diacritics (below) whose INDEX encodes the placeholder row number;
# a 7-char cycling list made rows 8+ render the wrong image rows
# (live smoke 2026-12-28: the --show-card cover came out a corrupted
# strip). This is kitty's own UnicodeData-derived table, the same
# list kittytgp ships, verified entry-for-entry against
# rowcolumn_diacritics.txt at patch time.
_PLACEHOLDER = "\U0010eeee"
_ROW_DIACRITIC_CODEPOINTS: tuple[int, ...] = (
    0x0305,
    0x030D,
    0x030E,
    0x0310,
    0x0312,
    0x033D,
    0x033E,
    0x033F,
    0x0346,
    0x034A,
    0x034B,
    0x034C,
    0x0350,
    0x0351,
    0x0352,
    0x0357,
    0x035B,
    0x0363,
    0x0364,
    0x0365,
    0x0366,
    0x0367,
    0x0368,
    0x0369,
    0x036A,
    0x036B,
    0x036C,
    0x036D,
    0x036E,
    0x036F,
    0x0483,
    0x0484,
    0x0485,
    0x0486,
    0x0487,
    0x0592,
    0x0593,
    0x0594,
    0x0595,
    0x0597,
    0x0598,
    0x0599,
    0x059C,
    0x059D,
    0x059E,
    0x059F,
    0x05A0,
    0x05A1,
    0x05A8,
    0x05A9,
    0x05AB,
    0x05AC,
    0x05AF,
    0x05C4,
    0x0610,
    0x0611,
    0x0612,
    0x0613,
    0x0614,
    0x0615,
    0x0616,
    0x0617,
    0x0657,
    0x0658,
    0x0659,
    0x065A,
    0x065B,
    0x065D,
    0x065E,
    0x06D6,
    0x06D7,
    0x06D8,
    0x06D9,
    0x06DA,
    0x06DB,
    0x06DC,
    0x06DF,
    0x06E0,
    0x06E1,
    0x06E2,
    0x06E4,
    0x06E7,
    0x06E8,
    0x06EB,
    0x06EC,
    0x0730,
    0x0732,
    0x0733,
    0x0735,
    0x0736,
    0x073A,
    0x073D,
    0x073F,
    0x0740,
    0x0741,
    0x0743,
    0x0745,
    0x0747,
    0x0749,
    0x074A,
    0x07EB,
    0x07EC,
    0x07ED,
    0x07EE,
    0x07EF,
    0x07F0,
    0x07F1,
    0x07F3,
    0x0816,
    0x0817,
    0x0818,
    0x0819,
    0x081B,
    0x081C,
    0x081D,
    0x081E,
    0x081F,
    0x0820,
    0x0821,
    0x0822,
    0x0823,
    0x0825,
    0x0826,
    0x0827,
    0x0829,
    0x082A,
    0x082B,
    0x082C,
    0x082D,
    0x0951,
    0x0953,
    0x0954,
    0x0F82,
    0x0F83,
    0x0F86,
    0x0F87,
    0x135D,
    0x135E,
    0x135F,
    0x17DD,
    0x193A,
    0x1A17,
    0x1A75,
    0x1A76,
    0x1A77,
    0x1A78,
    0x1A79,
    0x1A7A,
    0x1A7B,
    0x1A7C,
    0x1B6B,
    0x1B6D,
    0x1B6E,
    0x1B6F,
    0x1B70,
    0x1B71,
    0x1B72,
    0x1B73,
    0x1CD0,
    0x1CD1,
    0x1CD2,
    0x1CDA,
    0x1CDB,
    0x1CE0,
    0x1DC0,
    0x1DC1,
    0x1DC3,
    0x1DC4,
    0x1DC5,
    0x1DC6,
    0x1DC7,
    0x1DC8,
    0x1DC9,
    0x1DCB,
    0x1DCC,
    0x1DD1,
    0x1DD2,
    0x1DD3,
    0x1DD4,
    0x1DD5,
    0x1DD6,
    0x1DD7,
    0x1DD8,
    0x1DD9,
    0x1DDA,
    0x1DDB,
    0x1DDC,
    0x1DDD,
    0x1DDE,
    0x1DDF,
    0x1DE0,
    0x1DE1,
    0x1DE2,
    0x1DE3,
    0x1DE4,
    0x1DE5,
    0x1DE6,
    0x1DFE,
    0x20D0,
    0x20D1,
    0x20D4,
    0x20D5,
    0x20D6,
    0x20D7,
    0x20DB,
    0x20DC,
    0x20E1,
    0x20E7,
    0x20E9,
    0x20F0,
    0x2CEF,
    0x2CF0,
    0x2CF1,
    0x2DE0,
    0x2DE1,
    0x2DE2,
    0x2DE3,
    0x2DE4,
    0x2DE5,
    0x2DE6,
    0x2DE7,
    0x2DE8,
    0x2DE9,
    0x2DEA,
    0x2DEB,
    0x2DEC,
    0x2DED,
    0x2DEE,
    0x2DEF,
    0x2DF0,
    0x2DF1,
    0x2DF2,
    0x2DF3,
    0x2DF4,
    0x2DF5,
    0x2DF6,
    0x2DF7,
    0x2DF8,
    0x2DF9,
    0x2DFA,
    0x2DFB,
    0x2DFC,
    0x2DFD,
    0x2DFE,
    0x2DFF,
    0xA66F,
    0xA67C,
    0xA67D,
    0xA6F0,
    0xA6F1,
    0xA8E0,
    0xA8E1,
    0xA8E2,
    0xA8E3,
    0xA8E4,
    0xA8E5,
    0xA8E6,
    0xA8E7,
    0xA8E8,
    0xA8E9,
    0xA8EA,
    0xA8EB,
    0xA8EC,
    0xA8ED,
    0xA8EE,
    0xA8EF,
    0xA8F0,
    0xA8F1,
    0xAAB0,
    0xAAB2,
    0xAAB3,
    0xAAB7,
    0xAAB8,
    0xAABE,
    0xAABF,
    0xAAC1,
    0xFE20,
    0xFE21,
    0xFE22,
    0xFE23,
    0xFE24,
    0xFE25,
    0xFE26,
    0x10A0F,
    0x10A38,
    0x1D185,
    0x1D186,
    0x1D187,
    0x1D188,
    0x1D189,
    0x1D1AA,
    0x1D1AB,
    0x1D1AC,
    0x1D1AD,
    0x1D242,
    0x1D243,
    0x1D244,
)
_ROW_DIACRITICS: tuple[str, ...] = tuple(chr(cp) for cp in _ROW_DIACRITIC_CODEPOINTS)


def transmit_image_placeholders(
    payload: bytes,
    *,
    columns: int,
    rows: int,
    format: int = 100,
    pixel_size: tuple[int, int] | None = None,
) -> int | None:
    """Transmit the image for Unicode-placeholder display (``U=1``) and
    return the image id that ``placeholder_lines`` renders. The image is
    transmitted only -- display happens when the host emits the
    placeholder grid, so the image becomes part of the text flow: it
    scrolls with content, needs no cursor dances, and cannot cover text
    (the failure modes that ended the cursor-anchored approach, live
    smoke 2026-12-28). Same gates, validation, bounds, and quiet head as
    the other entry points."""
    pixel_fields = _validated(payload, columns, rows, format, pixel_size)
    if rows > len(_ROW_DIACRITICS):
        raise ValueError(
            f"rows {rows} exceeds the {len(_ROW_DIACRITICS)} placeholder rows "
            "the diacritic table addresses"
        )
    if not images_enabled():
        return None
    return _transmit(
        payload, columns, rows, format, pixel_fields, unicode_placeholder=True
    )


def placeholder_lines(columns: int, rows: int, image_id: int) -> list[str]:
    """The placeholder grid for an image transmitted with
    ``transmit_image_placeholders``: ``rows`` lines of ``columns``
    placeholder cells, the image id carried in each cell's 24-bit SGR
    foreground color per the protocol. Each line is one terminal row --
    the host appends it to its own layout line (after padding), so the
    image occupies cells inside the text flow. Empty list when images
    are unavailable."""
    if (
        not _is_positive_int(columns)
        or not _is_positive_int(rows)
        or rows > len(_ROW_DIACRITICS)
    ):
        raise ValueError(
            f"columns must be >= 1 and rows must be 1..{len(_ROW_DIACRITICS)} "
            "(the diacritic table's reach); a host bug if raised"
        )
    _validate_image_id(image_id)
    if not images_enabled():
        return []
    fg = f"\x1b[38;2;{image_id >> 16 & 255};{image_id >> 8 & 255};{image_id & 255}m"
    lines: list[str] = []
    for row in range(rows):
        first = _PLACEHOLDER + _ROW_DIACRITICS[row]
        rest = _PLACEHOLDER * (columns - 1)
        lines.append(f"{fg}{first}{rest}\x1b[39m")
    return lines


# The cursor-anchored beside layout lost to the placeholder grid: it breaks as
# soon as the screen scrolls (#94). The names still resolve, with a warning.
_DEPRECATED = {
    "mark_cursor": _mark_cursor,
    "place_image_beside": _place_image_beside,
    "reserve_rows": _reserve_rows,
}


def _deprecated(name: str, module: str, stacklevel: int) -> Any:
    warnings.warn(
        f"{module}.{name} is deprecated; use transmit_image_placeholders and "
        "placeholder_lines instead. It will be removed in 3.0.",
        DeprecationWarning,
        stacklevel=stacklevel + 1,
    )
    return _DEPRECATED[name]


def __getattr__(name: str) -> Any:
    if name in _DEPRECATED:
        return _deprecated(name, __name__, stacklevel=2)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
