import warnings
from typing import Any

from .core import (
    info,
    success,
    warn,
    error,
    dry_run,
    print_header,
    print_summary,
    color,
    tqdm,
)
from .menu import (
    CP_FRAME,
    CP_HEADER,
    CP_HINT,
    CP_ITEM,
    CP_SELECTED,
    CP_TITLE,
    INVALID,
    ProgressBox,
    available_themes,
    configure_theme,
    confirm,
    interactive_session,
    out_note,
    pause,
    progress,
    progress_box,
    prompt_float,
    prompt_path,
    safe_addstr,
    tui_select,
    tui_active,
    build_fallback,
    reset_terminal,
    open_screen,
    close_screen,
    session_screen,
    text_mode,
    ask,
    ask_yn,
    prompt_int,
    prompt_out,
    run_with_capture,
    CancelledError,
    notify,
    flash,
    tui_page,
    box_menu,
    fallback_input,
    capture_output,
)

__all__ = [
    "CP_FRAME",
    "CP_HEADER",
    "CP_HINT",
    "CP_ITEM",
    "CP_SELECTED",
    "CP_TITLE",
    "INVALID",
    "CancelledError",
    "ProgressBox",
    "ask",
    "ask_yn",
    "available_themes",
    "box_menu",
    "build_fallback",
    "capture_output",
    "close_screen",
    "color",
    "configure_theme",
    "confirm",
    "dry_run",
    "error",
    "fallback_input",
    "flash",
    "info",
    "interactive_session",
    "notify",
    "open_screen",
    "out_note",
    "pause",
    "print_header",
    "print_summary",
    "progress",
    "progress_box",
    "prompt_float",
    "prompt_int",
    "prompt_out",
    "prompt_path",
    "reset_terminal",
    "run_with_capture",
    "safe_addstr",
    "session_screen",
    "success",
    "text_mode",
    "tqdm",
    "tui_active",
    "tui_page",
    "tui_select",
    "warn",
]


def __getattr__(name: str) -> Any:
    # PEP 562 module hook: fires only for names the imports above do not
    # define. _Cancelled is the retired private alias of CancelledError;
    # FALLBACK is the permanently unreachable tui_select sentinel (#9, #55).
    # Both stay resolvable with a DeprecationWarning and are removed in 3.0.
    if name == "_Cancelled":
        warnings.warn(
            "vir_tui._Cancelled is the deprecated private alias of "
            "CancelledError; it will be removed in 3.0.",
            DeprecationWarning,
            stacklevel=2,
        )
        return CancelledError
    if name == "FALLBACK":
        from . import menu

        warnings.warn(
            "vir_tui.FALLBACK is deprecated (tui_select handles curses "
            "fallback inline and never returns it); it will be removed in 3.0.",
            DeprecationWarning,
            stacklevel=2,
        )
        return menu._FALLBACK
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
