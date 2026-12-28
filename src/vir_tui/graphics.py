"""Optional terminal-image placement (#59): one conservative backend, the
Kitty graphics protocol (Ghostty and Kitty exercise it; other
Kitty-compatible terminals make no promise this module tests).

The trust boundary is the host's: vir-tui places and deletes image
payloads it is HANDED, and never fetches, reads files, or decodes
(ordinary Calibre JPEG conversion is a host adapter concern; stdlib-only
stands). Placement is opt-in twice over: the environment must explicitly
enable it (``VIR_TUI_IMAGES=1``), and stdout must be an interactive
terminal that no curses session currently owns (graphics bytes would
corrupt a curses-owned screen). SSH/tmux/multiplexer capability is never
guessed: without the explicit enable, everything degrades to the text
path, and ``VIR_TUI_IMAGES=0`` overrides even the explicit enable.
Placement pairs with deletion (by id or all), payloads are bounded, and
every unavailable state is a quiet ``None``/no-op fallback, never a hang:
nothing here queries the terminal and waits for an answer.
"""

from __future__ import annotations

import base64
import os
import sys

from . import menu

MAX_PAYLOAD_BYTES = 8 * 1024 * 1024
_CHUNK = 4096  # source bytes per APC chunk (the protocol's line limit)
_FORMATS = (100, 32)  # 100 carries PNG bytes; 32 carries raw RGBA bytes

_next_id = 0


def _explicit_env() -> str | None:
    """The raw VIR_TUI_IMAGES value, or None when unset."""
    return os.environ.get("VIR_TUI_IMAGES")


def _stdout_is_tty() -> bool:
    try:
        return os.isatty(sys.stdout.fileno())
    except OSError, ValueError:
        return False


def images_enabled() -> bool:
    """Whether image placement may write to stdout: the explicit
    ``VIR_TUI_IMAGES=1`` enable (``0`` overrides even that), an
    interactive stdout that no curses session owns. Anything else --
    unset, pipes, redirects, CI, dumb terminals, a live TUI session --
    is a graceful no."""
    raw = _explicit_env()
    if raw is None:
        return False
    if raw.strip().lower() in ("0", "false", "no", "off"):
        return False
    if raw.strip().lower() not in ("1", "true", "yes", "on"):
        return False
    if not _stdout_is_tty():
        return False
    return not menu.tui_active()


def _pixel_fields(format: int, pixel_size: tuple[int, int] | None) -> str:
    """The protocol's pixel-dimension control fields for the wire format,
    or "" when none are sent (PNG). Raises the host-bug errors.
    pixel_fields carries its own trailing comma when non-empty."""
    if format == 32:
        if (
            not isinstance(pixel_size, tuple)
            or len(pixel_size) != 2
            or not all(isinstance(v, int) and v >= 1 for v in pixel_size)
        ):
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
    if not (isinstance(columns, int) and columns >= 1):
        raise ValueError("columns must be a positive integer")
    if not (isinstance(rows, int) and rows >= 1):
        raise ValueError("rows must be a positive integer")
    if format not in _FORMATS:
        raise ValueError(
            f"format must be one of {_FORMATS} (100 PNG, 32 raw RGBA); "
            "other encodings need a host-side conversion"
        )
    return _pixel_fields(format, pixel_size)


def _transmit(
    payload: bytes,
    columns: int,
    rows: int,
    format: int,
    pixel_fields: str,
    pin: bool = False,
) -> int | None:
    """The single wire-format author: every placement entry point funnels
    here, so the APC shape exists in exactly one place."""
    global _next_id
    _next_id += 1
    image_id = _next_id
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
    pin_field = "C=1," if pin else ""
    head = (
        f"\x1b_Ga=T,i={image_id},f={format},{pin_field}{pixel_fields}"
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
    except OSError, ValueError:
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


def mark_cursor() -> None:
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


def reserve_rows(rows: int) -> None:
    """Scroll ``rows`` blank lines into place and DECSC the cursor at
    the block's start -- the reservation half of the beside layout: the
    host then prints its text (which lands below the block without
    scrolling, because the room was made first), and finishes with
    ``place_image_beside``. A no-op when images are unavailable, so the
    reserve/beside pairing stays balanced on every terminal."""
    if not images_enabled():
        return
    try:
        sys.stdout.write("\n" * rows)
        sys.stdout.write("\x1b7")  # DECSC: the block's start
        sys.stdout.flush()
    except OSError, ValueError:
        pass


def place_image_beside(
    payload: bytes,
    *,
    columns: int,
    rows: int,
    col_offset: int,
    format: int = 100,
    pixel_size: tuple[int, int] | None = None,
) -> int | None:
    """Restore to the ``mark_cursor()`` point, move right ``col_offset``
    cells, and place the image there without moving the cursor (``C=1``)
    -- the beside-the-card layout: the host prints its text in the left
    columns, the image floats in the right margin at the same rows. The
    cursor the host sees never leaves its own text. Same gates,
    validation, and returns as ``place_image``. Pair it with
    ``mark_cursor`` called before the text prints; a no-op when images
    are unavailable."""
    pixel_fields = _validated(payload, columns, rows, format, pixel_size)
    if not images_enabled():
        return None
    if col_offset < 1:
        raise ValueError("col_offset must be a positive integer")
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


# The Kitty Unicode-placeholder region: U+10EEEE is the placeholder glyph,
# and the first cell of each row carries one of the row diacritics
# (U+10EEEE + combining char) so the terminal knows where each row starts.
_PLACEHOLDER = "\U0010eeee"
_ROW_DIACRITICS = (
    "\u0305",
    "\u0312",
    "\u0313",
    "\u0314",
    "\u0315",
    "\u0317",
    "\u0318",
)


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
    if not images_enabled():
        return None
    global _next_id
    _next_id += 1
    image_id = _next_id
    encoded = base64.b64encode(payload).decode("ascii")
    chunks = [encoded[i : i + _CHUNK] for i in range(0, len(encoded), _CHUNK)]
    head = (
        f"\x1b_Ga=T,U=1,i={image_id},f={format},{pixel_fields}"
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
    except OSError, ValueError:
        return None
    return image_id


def placeholder_lines(columns: int, rows: int, image_id: int) -> list[str]:
    """The placeholder grid for an image transmitted with
    ``transmit_image_placeholders``: ``rows`` lines of ``columns``
    placeholder cells, the image id carried in each cell's 24-bit SGR
    foreground color per the protocol. Each line is one terminal row --
    the host appends it to its own layout line (after padding), so the
    image occupies cells inside the text flow. Empty list when images
    are unavailable."""
    if not images_enabled():
        return []
    fg = f"\x1b[38;2;{image_id >> 16 & 255};{image_id >> 8 & 255};{image_id & 255}m"
    lines: list[str] = []
    for row in range(rows):
        first = _PLACEHOLDER + _ROW_DIACRITICS[row % len(_ROW_DIACRITICS)]
        rest = _PLACEHOLDER * (columns - 1)
        lines.append(f"{fg}{first}{rest}\x1b[39m")
    return lines
