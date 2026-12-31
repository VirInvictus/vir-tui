"""Mouse input for curses widgets (#65): one event type, one map from screen
regions to actions, and one switch.

Domain-neutral and built on plain curses mouse events: no motion reporting,
no terminal queries, no escape codes of its own. A widget rebuilds its
``HitMap`` on every draw, so a click is always resolved against what is on
the screen. Without mouse support nothing arrives and the keyboard does
everything it did before.
"""

import os
from dataclasses import dataclass
from typing import Any, Literal

try:
    import curses
except ImportError:
    curses: Any = None

MouseAction = Literal["press", "release", "click", "double", "wheel_up", "wheel_down"]

_enabled = True
# Where button 1 went down, while no other input has arrived since.
_pressed: tuple[int, int] | None = None


@dataclass(frozen=True)
class MouseEvent:
    """One mouse event at screen cell ``(y, x)``. ``button`` is 1 to 3, or 0
    for the wheel. Terminals keep some modified clicks for themselves
    (Shift usually selects text), so treat the modifiers as a bonus."""

    y: int
    x: int
    action: MouseAction
    button: int = 1
    shift: bool = False
    ctrl: bool = False
    alt: bool = False

    @property
    def activates(self) -> bool:
        """Whether this is a primary-button click or double-click."""
        return self.button == 1 and self.action in ("click", "double")


class HitMap[A]:
    """Screen rectangles and the action each one stands for. Make a new one
    on every draw, sized to the screen: regions clip to it, and where two
    overlap the one added last wins, like the text drawn there."""

    def __init__(self, height: int, width: int) -> None:
        self._height = height
        self._width = width
        self._regions: list[tuple[int, int, int, int, A]] = []

    def add(self, y: int, x: int, height: int, width: int, action: A) -> None:
        """Map ``height`` x ``width`` cells from ``(y, x)`` to ``action``."""
        top, left = max(y, 0), max(x, 0)
        bottom, right = min(y + height, self._height), min(x + width, self._width)
        if top < bottom and left < right:
            self._regions.append((top, left, bottom, right, action))

    def at(self, y: int, x: int) -> A | None:
        """The action at cell ``(y, x)``, or None outside every region."""
        for top, left, bottom, right, action in reversed(self._regions):
            if top <= y < bottom and left <= x < right:
                return action
        return None


def configure_mouse(*, enabled: bool) -> None:
    """Turn mouse input on (the default) or off for this process, at once if
    a session is open. Off leaves the terminal's own text selection alone. A
    ``VIR_TUI_MOUSE`` of 0 or 1 in the environment overrides the host."""
    if not isinstance(enabled, bool):
        raise TypeError(f"enabled must be a bool, not {type(enabled).__name__}")
    global _enabled
    _enabled = enabled
    from . import menu

    if menu._SCREEN is not None:
        menu._enable_mouse()


def _mouse_wanted() -> bool:
    raw = os.environ.get("VIR_TUI_MOUSE", "").strip().lower()
    if raw in ("0", "false", "no", "off"):
        return False
    if raw in ("1", "true", "yes", "on"):
        return True
    return _enabled


def _forget_press() -> None:
    """Drop a half-finished click: other input may have redrawn the screen
    under the pointer."""
    global _pressed
    _pressed = None


def read_mouse() -> MouseEvent | None:
    """The event behind a ``curses.KEY_MOUSE`` key, or None when there is
    none or it is not one this module describes. Call it once per
    ``KEY_MOUSE``. curses only reports a click when the button comes up
    quickly; a slower press and release on one cell counts as one too."""
    global _pressed
    try:
        _id, x, y, _z, state = curses.getmouse()
    except curses.error:
        _pressed = None
        return None

    def on(name: str) -> bool:
        # Older curses builds have no fifth button.
        return bool(state & getattr(curses, name, 0))

    down, _pressed = _pressed, None
    action: MouseAction
    button = 0
    if on("BUTTON4_PRESSED"):
        action = "wheel_up"
    elif on("BUTTON5_PRESSED"):
        action = "wheel_down"
    else:
        for button in (1, 2, 3):
            name = f"BUTTON{button}_"
            if on(name + "DOUBLE_CLICKED") or on(name + "TRIPLE_CLICKED"):
                action = "double"
            elif on(name + "CLICKED"):
                action = "click"
            elif on(name + "PRESSED"):
                action = "press"
                if button == 1:
                    _pressed = (y, x)
            elif on(name + "RELEASED"):
                action = "click" if button == 1 and down == (y, x) else "release"
            else:
                continue
            break
        else:
            return None
    return MouseEvent(
        y=y,
        x=x,
        action=action,
        button=button,
        shift=on("BUTTON_SHIFT"),
        ctrl=on("BUTTON_CTRL"),
        alt=on("BUTTON_ALT"),
    )
