# vir-tui API

The full exported surface of `vir_tui`, with the contract each name carries. Every curses-backed name degrades to plain text without a TTY or the `curses` module; nothing here writes outside the terminal. Version sync: this file documents the surface as of the version in `VERSION`.

## Sessions

- **`interactive_session()`**: context manager owning the curses screen lifecycle. It opens the session (yielding the screen, or `None` when the terminal cannot support one and the whole session degrades to text), always closes on exit, and re-raises `KeyboardInterrupt` after cleanup so hosts keep mapping it to exit code 130. A nested call borrows the enclosing session's screen; only the owning context closes it (#22).
- **`tui_active()`**: `True` while a curses surface owns the terminal (an open session, or a one-shot widget mid-run). Capability alone does not count: curses being importable on a TTY is not an active TUI, so a plain interactive CLI reads `False`. Gate host-side ANSI printing and progress handling on it.
- **`open_screen()`**: start the session screen manually. Returns the screen, or `None` when curses cannot start (including on interpreters built without curses, and when stdin or stdout is not a TTY: curses never writes screen-control bytes into a redirect); on a failed boot the session flips to text mode, so `text_mode()` is `True` after a `None` return (#21). Calling `interactive_session()` instead is almost always right.
- **`close_screen()`**: end the session screen. Idempotent and safe after a mid-session degrade; a real session ending also flips `text_mode()` back to `True`.
- **`session_screen()`**: the persistent curses screen an open session owns, else `None`. Publish it to host-drawn widgets.
- **`text_mode()`**: `True` when the session runs without curses (no TTY, no curses module, or a mid-session degrade). Pick text-only affordances with it.
- **`reset_terminal()`**: best-effort `stty sane` for a terminal curses engaged; the host's explicit recovery call (capture no longer resets implicitly, #33). A terminal curses never touched is left alone.

## Menu

- **`tui_select(title, sections, hints=..., aliases=None, letter_keys=None, default=None)`**: full-screen arrow-key menu. `sections` is a list of `(header, items)`; returns the chosen `(section_index, item_index)`, or `None` on quit/Esc. Menus taller than the terminal scroll in a viewport that follows the selection, with an `item i/N` counter in the hints (scrolling upward onto a section's first item keeps its header visible when the viewport can fit both, #39). `PageUp`, `PageDown`, `Home`, and `End` jump across tall menus without wrapping, and optional `default=(si, ii)` starts the cursor on that item (invalid or out-of-range defaults safely fall back to item 0, #50). Type-to-filter arms at 15+ entries: printable characters narrow the view (backspace edits, Esc clears then quits, Enter selects). `aliases` and `letter_keys` apply to the numbered text fallback only; inside curses, navigation is arrows, page/home/end, mouse, and the filter. The fallback advertises `q` as Quit, and an unclaimed `q` quits (an explicit host mapping for q keeps theirs, #19); menus with zero auto-numbered items omit the `1-N` range from the prompt (#41). Single-line titles, headers, and labels flatten embedded control whitespace (`\r`, `\n`, `\t`, `\x00`) so box frames stay intact (#47). On interpreters without curses the call degrades to the text menu and returns the same shapes. A curses death mid-menu is handled inline (the text fallback takes over), so `tui_select` itself never returns `FALLBACK`: **`INVALID`** (`"invalid"`: unmatched text choice, re-ask) is the active sentinel, while `FALLBACK` is deprecated (`DeprecationWarning` via `__getattr__`, removed in 3.0, #55).
- **`box_menu(title, sections, width=44)`**: the plain double-line text menu the fallback renders, drawn through the shared cell helpers and the themed glyph table like the curses widgets: `configure_theme(glyphs=...)` restyles it, control whitespace in labels flattens cleanly (#47), non-UTF-8 stdout degrades automatically to ASCII box glyphs (#51), and CJK or long labels truncate and pad to the frame instead of breaking the right border.
- **`build_fallback(sections, aliases=None, letter_keys=None)`**: the fallback's `(display, mapping, max_n)`. Letter keys become fixed choices (a digit letter key raises `ValueError`; they collide with the auto numbers), and everything else is auto-numbered.
- **`fallback_input(prompt, mapping)`**: one text-menu prompt; returns the mapping value, `None` on EOF (treated as quit), or `INVALID`. `KeyboardInterrupt` propagates so Ctrl-C exits 130 like the curses menu.

## Pager

- **`tui_page(title, content)`**: scrollable, pannable pager for long text: arrows scroll, `←→` pan (8 columns), `/` search with `n`/`N` match jumping (wrap-around; navigation continues from the last matched line, so manual scrolling never makes a hit unreachable and the final viewport's matches wrap; an emptied prompt clears the search), matched spans highlighted with the active match line distinguished in bold (#46) (panned lines, including straddling CJK characters, keep highlight and indicator cells aligned, #5/#37), and a `line i/N · k/M matches` indicator in the hints (truncated cleanly on narrow panes, #36); `g`/`G` top/bottom, mouse wheel pages, `q`/Esc/Enter closes. Long titles truncate to the frame. Tab stops expand; `\r` and `\x00` frames are stripped. Without curses: prints and pauses.

## Progress

- **`progress(total, desc="")`**: the session-aware factory: a `ProgressBox` drawing into the session screen while a TUI session is active, the sanctioned `tqdm` re-export (real tqdm when installed, the stub otherwise) in text mode. Replaces the IN_TUI-style dispatch hosts used to hand-roll.
- **`progress_box(total, desc="")`**: `ProgressBox` factory matching tqdm's `(total, desc)` shape. Draws into the session screen when one exists; without one it prints carriage-returned text on a TTY and stays silent when piped. Throttled redraws (including for `total == 0` and over-budget updates, #38); the final state always lands (including on short runs via `close()`).
- **`ProgressBox`**: the widget itself: `update(n=1)`, `set_description(desc)`, `close()`, context-manager support. Progress is cosmetic: draw failures never kill the mode.

## Prompts

All raise **`CancelledError`** when the user cancels (Esc in the TUI, Ctrl-C/EOF at a text prompt), except `_prompt_str`-shaped internals. A multi-prompt handler aborts as one unit.

- **`ask(label, default)`**: one string prompt; returns the entered value (default on bare Enter). The curses prompt starts pre-filled with the default, and explicitly clearing it (Ctrl-U, backspace) returns `""` rather than resurrecting the default.
- **`ask_yn(label, default="N")`**: yes/no.
- **`confirm(label, default=False, *, danger=False)`**: yes/no gate for destructive actions; `danger` prefixes the label, forces the safe No default regardless of `default`, and approves only an explicit `y`/`yes`, so neither bare Enter nor a word that merely starts with y can authorize anything. Ordinary prompts keep the caller's default and the lenient starts-with-y reading.
- **`prompt_int(label, default)`**: re-asks until numeric.
- **`prompt_float(label, default, lo=None, hi=None)`**: re-asks with a reason on non-numeric (including NaN/Inf) or out-of-range input.
- **`prompt_out(label, default)`**: output path: expands `~`, stays relative otherwise.
- **`prompt_path(label, default="", *, must_exist=True)`**: absolute path prompt with a built-in existence loop; blank input re-prompts instead of silently resolving to the working directory, and Ctrl-C anywhere in the cycle (editing or at a notice) cancels with `CancelledError` (#25).
- **`out_note(path)`**: "Report written to ..." footer text, or `""`.
- **`notify(msg)`**: a notice the user must see before the next menu redraw (paged in curses, printed in text).
- **`flash(msg)`**: a one-line status notice on the hints row; any key dismisses it (terminal resizes redraw it without dismissing, #43, and narrow panes truncate cleanly, #36). For acknowledgements whose weight does not justify `notify()`'s full-screen pager. Prints in text mode. Ctrl-C during a notice propagates instead of being swallowed (#25): the prompt chain translates it into its cancel contract (`prompt_path` raises `CancelledError`), and top-level CLIs see their usual exit-130 path.
- **`pause()`**: wait for user acknowledgement before redrawing (the curses "Press Enter" box, redrawing on terminal resize, #43, or an input() line in text mode).

## Capture

- **`run_with_capture(title, func, *args, footer="", **kwargs) -> None`**: run `func` synchronously with stdout/stderr captured in memory, then page the result (the wrapper itself returns nothing). Horizontal indentation on line 1 is preserved while whitespace-only output routes to `pause()` (#42). Exceptions become a paged `[Error]` traceback (never a raw crash with the screen stuck); `KeyboardInterrupt` becomes `[Cancelled]`; the footer is suppressed when the run died. Teardown endwins a screen stranded mid-run and does nothing else to the terminal: the implicit `stty sane` is gone (#33), and `reset_terminal()` stays the host recovery call.
- **`capture_output()`**: the raw stdout/stderr redirect context manager yielding `(out, err)` string buffers.

## Theming and host-drawn widgets

- **`configure_theme(*, preset=None, color_pairs=None, glyphs=None)`**: host-level remapping, call once at startup. `preset` names a whole look from `available_themes()` ("default" or "hacker"): its pairs and glyphs apply and the core CLI styling (`info`/`success`/`warn`/`error`/`dry_run` prefixes, `print_header`/`print_summary` banners) follows it; `color_pairs` and `glyphs` then override individual keys on top. Without a `preset`, `color_pairs` maps the six semantic pair names to `(fg, bg)` curses color ints (applied at the next screen open) and `glyphs` maps the fourteen glyph names to single printable characters (immediate), where the thirteen frame and bar glyphs must be one display cell wide (the pointer draws inside padded rows and is exempt). Unknown names and wrong-shaped values (bools are not color ints, control characters are not glyphs) raise `ValueError` before anything is applied. `VIR_TUI_THEME` selects a preset lazily for hosts that never call this (#52); an unknown value falls back to "default", and an explicit preset always wins.
- **`available_themes()`**: the theme preset names `configure_theme(preset=...)` and `VIR_TUI_THEME` accept, so a host can wire a `--theme` choice straight into argparse.
- **`CP_FRAME`, `CP_TITLE`, `CP_HEADER`, `CP_ITEM`, `CP_SELECTED`, `CP_HINT`**: public color-pair ids for hosts drawing their own widgets into the session screen. Ids 1-6 are re-initialized at every screen open and are reserved: use these constants as-is or pick ids 7+ for private pairs.
- **`safe_addstr(stdscr, y, x, text, attr)`**: the out-of-bounds-safe write every widget here uses, published for host-drawn widgets.

## Formatters (`vir_tui.core`, re-exported)

- **`color(text, code)`**, **`info(msg)`**, **`success(msg)`**, **`warn(msg)`**, **`error(msg)`**, **`dry_run(msg)`**: ANSI styling gated on `NO_COLOR` (per no-color.org: any non-empty value disables, an empty one keeps color), TTY detection, and `not tui_active()` (styling drops to plain text while a curses surface owns the terminal). On non-UTF-8 stdout encodings, default Unicode prefixes degrade automatically to ASCII (`[i]`, `[OK]`, `[!]`, `[ERR]`, #51).
- **`print_header(title)`**, **`print_summary(stats)`**: report framing (hacker headers align rails by display cells for CJK and long titles and degrade to ASCII rails on non-UTF-8 stdout; summary counters highlight positive integers only, never booleans, #44/#51).
- **`tqdm`**: the real tqdm when the environment has it, a minimal stdlib stub otherwise (iteration counting, `update`/`close`/`set_description`, `write`, and the context-manager protocol: `with` closes, matching `ProgressBox`, so `progress()` returns a workable bar either way).
