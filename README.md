# vir-tui

> **Status: stable and maintained.** Bug reports welcome. Feature development is closed except for items explicitly reopened on the [roadmap](https://github.com/VirInvictus/vir-tui/blob/main/roadmap.md).

vir-tui is a dependency-free Python library for adding interactive terminal interfaces to POSIX command-line applications. Build filterable menus, searchable pagers, editable prompts, progress displays, rich-text panels and review queues with keyboard and mouse navigation. Render optional Kitty graphics, customize themes and draw your own widgets. Interactive components degrade to plain text when curses or a suitable terminal is unavailable, making the same application usable interactively or through scripts.

Used by [CalibreQuarry](https://github.com/VirInvictus/CalibreQuarry) and [lattice-music](https://github.com/VirInvictus/lattice-music) for their full interactive sessions, and by [bindery-cli](https://github.com/VirInvictus/bindery-cli) for its formatters, theme presets, and the `tqdm` re-export.

`Python · stdlib`

## Install

```
pip install vir-tui
```

Requires **Python 3.14+**: the package uses PEP 758 unparenthesized `except` clauses, which are a `SyntaxError` on older interpreters. POSIX terminals only; Windows is not supported. There are no dependencies; when `tqdm` is installed it is re-exported, otherwise a minimal stub is provided. The package is fully type-annotated and ships a `py.typed` marker.

## Usage

```python
import vir_tui

with vir_tui.interactive_session():  # owns the curses screen, or degrades to text
    while (choice := vir_tui.tui_select(
        "Library",
        [("Books", ["By title", "By author"]), ("Tools", ["Scan library", "Quit"])],
    )) not in ((1, 1), None):  # Quit, or q / Esc
        if choice == (1, 0):  # Tools > Scan library
            with vir_tui.progress_box(100, "Scanning") as bar:
                for _ in range(100):
                    bar.update()
        elif choice != vir_tui.INVALID:  # a mistyped text choice just re-asks
            print(vir_tui.info(f"Picked {choice}"))  # the formatters return strings
```

Every widget degrades to plain text without curses or a TTY: menus become numbered typed lists, the pager prints, prompts read from stdin, and `progress_box` stays silent when piped (`progress()` follows tqdm, which reports on stderr, in text mode). On non-UTF-8 locales where stdout cannot encode box-drawing characters or status icons, default glyphs and prefixes fall back automatically to ASCII. Untrusted text is safe to render: ESC, C1, DEL, and stray C0 controls never reach the terminal raw (formatter payloads and pager content show caret pictures, framed labels drop them), while legitimate Unicode passes through untouched.

## Features

- **Menus**: full-screen arrow-key `tui_select` (sections, aliases, letter keys, optional `default=(si, ii)` initial selection, `PageUp`/`PageDown`/`Home`/`End` navigation) with an automatic numbered text fallback when curses is unavailable; tall menus scroll in a viewport that follows the selection, with an i/N counter; a scrollable, pannable results pager (`tui_page`) with `/` search, `n`/`N` match jumping, bold active-match highlighting, and a `line i/N · k/M matches` position indicator. `aliases` and `letter_keys` steer the numbered text fallback; inside curses, navigation is arrows, page/home/end, mouse, and the filter.
- **Filtering**: on menus of 15+ entries, typing narrows the view incrementally and underlines the match (case-insensitive; backspace edits, Esc clears); small menus keep the classic single-key semantics.
- **Mouse**: click moves the selection, double-click selects, the wheel scrolls menus and pages, the key hints on the bottom row are buttons, Yes/No questions have buttons too, a click in a prompt moves the cursor, and the review queue works by mouse alone; best-effort, degrading silently to keyboard-only. `VIR_TUI_MOUSE=0` turns it off. Hosts that draw their own widgets can use the same `HitMap` and `read_mouse()`. Try it with `PYTHONPATH=src python examples/mouse_demo.py`.
- **Theming**: `configure_theme(preset=..., color_pairs=..., glyphs=...)` lets a host pick a whole look (`available_themes()`: "default", "hacker"; the CLI formatters follow, as does `VIR_TUI_THEME` for hosts that never call it) or remap the six semantic color pairs and the box glyphs per app, instead of mirroring ids or forking widgets. Color pairs 1-6 are reserved: hosts drawing their own widgets use the public `CP_*` constants or ids 7+ (with the published `safe_addstr` for out-of-bounds-safe writes).
- **Progress**: `progress(total, desc)` is session-aware (a curses progress box during a session, the tqdm re-export in text mode); `progress_box()` is the curses box by itself, with a tqdm-like API and a pipe-safe text fallback (silent whenever stdout is not a TTY).
- **Sessions**: `interactive_session()` context manager owning the curses screen lifecycle (open, degrade, close, KeyboardInterrupt cleanup); `tui_active()` and `text_mode()` report the state, and the formatters drop ANSI while a session owns the terminal.
- **Formatters**: consistent `success`, `info`, `warn`, `error` styling across apps.
- **Rich text panels**: an opt-in typed document model (`Style`/`Span`/`Document`), a strict-allowlist HTML adapter for untrusted markup, a display-cell renderer with per-run ANSI resets, `draw_document` for drawing the same document into a live curses session, and framed `panel_lines`/`print_panel` cards reusing the theme glyphs; every chunk passes the control-safety policy.
- **Decision queue**: a generic, write-free review surface (`review_queue`) for per-row accept/reject/defer decisions with detail and diff panes, a filter whose bulk actions only ever touch visible rows, and a text command-loop fallback; the caller owns every mutation.
- **Images**: optional Kitty-graphics output for PNG or raw RGBA bytes the host supplies, either in the text flow (`transmit_image_placeholders` with `placeholder_lines`) or at the cursor (`place_image`, `place_image_block`). Off unless `VIR_TUI_IMAGES=1` is set on an interactive terminal, or the host calls `configure_images(auto=True)` and the terminal is Ghostty or Kitty; otherwise nothing is written.
- **Prompts**: `ask`, `ask_yn`, `confirm`, `prompt_int`, `prompt_float`, `prompt_out`, `prompt_path`, with cursor editing anywhere in the field, plus `out_note` for "where did my report go" footers and `flash()` for one-line notices.
- **Capture**: `run_with_capture` runs a callable synchronously while buffering its stdout and stderr in memory, then opens `tui_page` on the captured output (appending `footer` on success, or pausing when empty).

See [API.md](https://github.com/VirInvictus/vir-tui/blob/main/API.md) for the full exported surface and [spec.md](https://github.com/VirInvictus/vir-tui/blob/main/spec.md) for the contract.

## Support

If vir-tui's useful to you and you'd like to chip in:

- liberapay · [liberapay.com/bdkl](https://liberapay.com/bdkl/)
- bitcoin
  ```
  bc1qkge6zr45tzqfwfmvma2ylumt6mg7wlwmhr05yv
  ```

## On the site

The [vir-tui entry](https://virinvictus.github.io/codex/vir-tui/) in the Vir Invictus software catalogue.

## License

GPL-3.0-or-later.
