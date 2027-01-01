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

- **`tui_select(title, sections, hints=..., aliases=None, letter_keys=None, default=None)`**: full-screen arrow-key menu. `sections` is a list of `(header, items)`; returns the chosen `(section_index, item_index)`, or `None` on quit/Esc. Menus taller than the terminal scroll in a viewport that follows the selection, with an `item i/N` counter in the hints (scrolling upward onto a section's first item keeps its header visible when the viewport can fit both, #39). `PageUp`, `PageDown`, `Home`, and `End` jump across tall menus without wrapping, and optional `default=(si, ii)` starts the cursor on that item (invalid or out-of-range defaults safely fall back to item 0, #50). Type-to-filter arms at 15+ entries: printable characters narrow the view and the matched text is underlined in each row, #91 (backspace edits, Esc clears then quits, Enter selects). `aliases` and `letter_keys` apply to the numbered text fallback only; inside curses, navigation is arrows (plus `j`/`k` on menus too short for the filter), page/home/end, mouse, and the filter. The fallback advertises `q` as Quit, and an unclaimed `q` quits (an explicit host mapping for q keeps theirs, #19); menus with zero auto-numbered items omit the `1-N` range from the prompt (#41). Single-line titles, headers, and labels flatten embedded control whitespace (`\r`, `\n`, `\t`, `\x00`) so box frames stay intact (#47). On interpreters without curses the call degrades to the text menu and returns the same shapes. A curses death mid-menu is handled inline (the text fallback takes over), so `tui_select` itself never returns `FALLBACK`: **`INVALID`** (`"invalid"`: unmatched text choice, re-ask) is the active sentinel, while `FALLBACK` is deprecated (`DeprecationWarning` via `__getattr__`, removed in 3.0, #55).
- **`box_menu(title, sections, width=44)`**: the plain double-line text menu the fallback renders, drawn through the shared cell helpers and the themed glyph table like the curses widgets: `configure_theme(glyphs=...)` restyles it, control whitespace in labels flattens cleanly and ESC/C1 controls drop so framed rows stay intact (#47, #58), non-UTF-8 stdout degrades automatically to ASCII box glyphs (#51), and CJK or long labels truncate and pad to the frame instead of breaking the right border.
- **`build_fallback(sections, aliases=None, letter_keys=None)`**: the fallback's `(display, mapping, max_n)`. `aliases` maps a typed key to a `(section_index, item_index)` target, or to `None` for quit. `letter_keys` maps an item's label to `(key, target)`, where the target `"self"` means that item. Items without a letter key are auto-numbered. Keys are stripped and lowercased; a digit letter key, or two different actions claiming the same key, raises `ValueError`.
- **`fallback_input(prompt, mapping)`**: one text-menu prompt; returns the mapping value, `None` on EOF (treated as quit), or `INVALID`. `KeyboardInterrupt` propagates so Ctrl-C exits 130 like the curses menu.

## Pager

- **`tui_page(title, content)`**: scrollable, pannable pager for long text: arrows scroll, `←→` pan (8 columns), `h`/`j`/`k`/`l` do the same, `/` search with `n`/`N` match jumping (wrap-around; navigation continues from the last matched line, so manual scrolling never makes a hit unreachable and the final viewport's matches wrap; an emptied prompt clears the search), every match on a line highlighted (#86) with the active match line distinguished in bold (#46) (panned lines, including straddling CJK characters, keep highlight and indicator cells aligned, #5/#37), and a `line i/N · k/M matches` indicator in the hints (truncated cleanly on narrow panes, #36); `g`/`G` top/bottom, mouse wheel pages, `q`/Esc/Enter closes. Long titles truncate to the frame. Tab stops expand; `\r` and `\x00` frames are stripped, and every other control character (ESC, C1, C0, DEL) renders as a caret picture, so paged content cannot execute terminal instructions (#58); widths are measured after sanitizing, so panning and truncation stay correct. Without curses: prints and pauses under the same control policy.

## Progress

- **`progress(total, desc="")`**: the session-aware factory: a `ProgressBox` drawing into the session screen while a TUI session is active, the sanctioned `tqdm` re-export (real tqdm when installed, the stub otherwise) in text mode. Replaces the IN_TUI-style dispatch hosts used to hand-roll.
- **`progress_box(total, desc="")`**: `ProgressBox` factory matching tqdm's `(total, desc)` shape. Draws into the session screen when one exists; without one it prints carriage-returned text on a TTY and stays silent when piped. Throttled redraws (including for `total == 0` and over-budget updates, #38); the final state always lands (including on short runs via `close()`).
- **`ProgressBox`**: the widget itself: `update(n=1)`, `set_description(desc)`, `close()`, context-manager support. Progress is cosmetic: draw failures never kill the mode.

## Prompts

The prompts (`ask` through `prompt_path`) raise **`CancelledError`** when the user cancels (Esc in the TUI, Ctrl-C/EOF at a text prompt), so a multi-prompt handler aborts as one unit. The helpers after them (`out_note`, `notify`, `flash`, `pause`) never raise it.

- **`ask(label, default)`**: one string prompt; returns the entered value (default on bare Enter). The curses prompt starts pre-filled with the default, carries full cursor editing (#31: Left/Right/Home/End and Ctrl-A/B/E/F move, Backspace and Delete/Ctrl-D remove around the insertion point, typing inserts at it, and the viewport slides to keep the cursor visible under long CJK values), and explicitly clearing it (Ctrl-U, backspace) returns `""` rather than resurrecting the default. Control characters in the label or default never reach the terminal; an accepted default is returned unchanged.
- **`ask_yn(label, default="N")`**: yes/no. In the TUI, a box with Yes and No buttons (#65): `y`, `n`, `←→` and Tab choose, Enter accepts, and a click on a button answers. `default` picks the button Enter presses. At a text prompt, any answer starting with `y` is a yes.
- **`confirm(label, default=False, *, danger=False)`**: yes/no gate for destructive actions; `danger` prefixes the label, and forces the safe No default regardless of `default`. Approval then takes two steps in the TUI: choose Yes, then accept. A click on Yes only chooses it, so a stray double-click cannot approve. At a text prompt it takes an explicit `y`/`yes`, so neither bare Enter nor a word that merely starts with y can authorize anything. The question wraps, so a long one is readable in full.
- **`prompt_int(label, default)`**: re-asks until numeric.
- **`prompt_float(label, default, lo=None, hi=None)`**: re-asks with a reason on non-numeric (including NaN/Inf) or out-of-range input.
- **`prompt_out(label, default)`**: output path: expands `~`, stays relative otherwise.
- **`prompt_path(label, default="", *, must_exist=True)`**: absolute path prompt with a built-in existence loop; blank input re-prompts instead of silently resolving to the working directory, and Ctrl-C anywhere in the cycle (editing or at a notice) cancels with `CancelledError` (#25).
- **`out_note(path)`**: "Report written to ..." footer text, or `""`.
- **`notify(msg)`**: a notice the user must see before the next menu redraw (paged in curses, printed in text).
- **`flash(msg)`**: a one-line status notice on the hints row; any key or click dismisses it, and the wheel does not (terminal resizes redraw it without dismissing, #43, and narrow panes truncate cleanly, #36). For acknowledgements whose weight does not justify `notify()`'s full-screen pager. Prints in text mode. Ctrl-C during a notice propagates instead of being swallowed (#25): the prompt chain translates it into its cancel contract (`prompt_path` raises `CancelledError`), and top-level CLIs see their usual exit-130 path.
- **`pause()`**: wait for user acknowledgement before redrawing (the curses "Press Enter" box, which a click on it also answers, redrawing on terminal resize, #43, or an input() line in text mode).

## Capture

- **`run_with_capture(title, func, *args, footer="", **kwargs) -> None`**: run `func` synchronously with stdout/stderr captured in memory, then page the result (the wrapper itself returns nothing). If `func` returns a non-empty string, it is paged above the captured output. Horizontal indentation on line 1 is preserved while whitespace-only output routes to `pause()` (#42). Exceptions become a paged `[Error]` traceback (never a raw crash with the screen stuck); `KeyboardInterrupt` becomes `[Cancelled]`; the footer is suppressed when the run died. Teardown endwins a screen stranded mid-run and does nothing else to the terminal: the implicit `stty sane` is gone (#33), and `reset_terminal()` stays the host recovery call.
- **`capture_output()`**: the raw stdout/stderr redirect context manager yielding `(out, err)` string buffers.

## Rich text panels

Opt-in additive surface for formatted cards (#56); everything builds on the untrusted-text policy (controls render as caret pictures, never execute, #58).

- **`Style`, `Span`, `Paragraph`, `Heading`, `ListItem`, `Quote`, `Document`**: the typed model. `Style` carries semantic flags (`bold`, `italic`, `underline`, `strike`, `dim`, `code`; `code` renders as dim), `Span(text, style)` neutralizes controls at construction, blocks compose into a `Document`.
- **`html_to_document(html)`**: untrusted HTML in, Document out, through a strict allowlist: `b`/`strong`, `i`/`em`, `u`, `s`/`strike`/`del`, and `code` map to styles; `p`, `h1`-`h6`, `ul`/`ol`/`li` (counting ordered markers, depth indents), `blockquote`, `pre`, and `br` map to blocks; unknown tags are transparent containers whose text still renders; `script`/`style` content drops; attributes never render (links degrade to their text, images to their `alt`); entities decode; inter-tag whitespace separates adjacent inline runs without inserting whitespace where none exists, and closing a list or quote restores paragraph or enclosing quote context; malformed input degrades to whatever parsed cleanly.
- **`render_document(document, width=78, *, ansi=None)`**: lines wrapped by display cells (CJK never splits, combining marks stay with their base, over-long words hard-break, preformatted blocks keep interior spaces, glued tag boundaries stay glued). Headings render bold, list items carry marker and depth indent, quotes carry `> `. When space is tight, indentation and prefixes shorten before text wraps. Tabs become spaces before measuring; preformatted tabs use four-column stops. `ansi=None` follows the standard color gate; `ansi=True` forces SGR with a hard reset after every styled run so nothing leaks across spans or wrapped boundaries.
- **`draw_document(stdscr, document, y, x, width, *, pair=CP_ITEM)`**: draws the same wrap math into the session screen through the public `safe_addstr`, one `addstr` per styled run, x advancing by display cells. Attributes ride the caller's `CP_*` color pair (theme-aware like every widget) with the flag map bold → `A_BOLD`, underline → `A_UNDERLINE`, dim/code → `A_DIM`; italic and strike degrade (no portable curses attribute). Out-of-bounds writes are swallowed; returns the row count so hosts can stack or scroll past the document. Shares `_document_rows` with `render_document`, so both paths break lines identically at the same width.
- **`panel_lines(title, *, subtitle=None, body=None, metadata=(), width=46, ansi=None)`**: the framed card: caller-supplied title (inline on the top rail when it fits, centered row otherwise), optional subtitle, optional body Document, and optional `(key, value)` metadata rows; frame glyphs follow `configure_theme`; body, subtitles and metadata wrap inside the frame (minimum width 5), and rows pad by visible cells before styling so styling never distorts geometry. Narrow list and quote prefixes yield space to their text; an individual glyph wider than the available body cells is clipped.
- **`print_panel(...)`**: prints `panel_lines` to stdout, like `box_menu` does for menus.

## Mouse (`vir_tui.mouse`, #65)

In every widget, a click on a hint such as `q Quit` does what the key does. This includes the `hints` a host passes to `tui_select`, when a hint starts with a key's name (`↑↓`, `PgUp/PgDn`, `⏎`, `⌫`, `Esc`, `q`, `q/Esc`) and is set apart by two spaces: `"↑↓ Navigate  ⏎ Select  Esc Back"`. In a prompt's field, a click moves the cursor. While the mouse is on, most terminals select text with Shift held.

- **`configure_mouse(*, enabled)`**: turns mouse input on (the default) or off for this process, at once if a session is open. `VIR_TUI_MOUSE=0` or `1` overrides the host. Raises `TypeError` for anything but a bool.
- **`read_mouse()`**: the `MouseEvent` behind a `curses.KEY_MOUSE` key, or `None`. Call it once for each `KEY_MOUSE`.
- **`MouseEvent`**: `y`, `x`, `action` (`"press"`, `"release"`, `"click"`, `"double"`, `"wheel_up"`, `"wheel_down"`), `button` (1 to 3, or 0 for the wheel), `shift`, `ctrl`, `alt`, and `activates`, which is true for a click or double-click of button 1. A third quick click also reports `"double"`.
- **`HitMap(height, width)`**: `add(y, x, height, width, action)` maps a rectangle to any value, and `at(y, x)` returns the value under a cell or `None`. Regions clip to the screen and the last one added wins. Make a new map on every draw.

```python
hits = vir_tui.HitMap(*screen.getmaxyx())
for row, book in enumerate(books):
    vir_tui.safe_addstr(screen, row, 0, book, 0)
    hits.add(row, 0, 1, len(book), row)
screen.refresh()
key = screen.get_wch()
if key == curses.KEY_MOUSE and (event := vir_tui.read_mouse()):
    if event.activates and (row := hits.at(event.y, event.x)) is not None:
        chosen = row
```

`examples/mouse_demo.py` shows every control, including a host-drawn panel, on made-up data.

| Where | What to expect |
| --- | --- |
| Ghostty, Kitty, xterm | Clicks, double-clicks and the wheel, as their terminfo entries describe them. Tested with injected events, not by every release of each terminal. |
| tmux | Works with tmux's own `mouse` option on or off. |
| SSH | The mouse travels with the other input. The remote machine needs a terminfo entry for your `TERM`; without one, widgets fall back to text. |
| No mouse support, or `VIR_TUI_MOUSE=0` | The keyboard does everything. |

## Image placement (`vir_tui.graphics`, #59)

Optional, opt-in, and conservative: one backend (the Kitty graphics protocol), host-provided trusted payloads, and every unavailable state a quiet fallback. vir-tui never fetches, reads files, decodes, or converts: the host supplies ready bytes.

- **`images_enabled()`**: whether placement may write. It needs an explicit `VIR_TUI_IMAGES=1` (`true`, `yes`, and `on` also work; anything else is off), an interactive stdout, and no live curses session (graphics bytes would corrupt its screen). An unset variable is off unless the host called `configure_images(auto=True)`. Pipes, redirects, and CI are off by default; SSH/tmux capability is never guessed.
- **`configure_images(*, auto)`**: what an unset `VIR_TUI_IMAGES` means in this process; call it once at startup. `False` is the default: images stay off. With `True` they are on when `TERM` is exactly `xterm-ghostty` or `xterm-kitty` and none of `TMUX`, `STY`, `ZELLIJ`, `SSH_CONNECTION`, `SSH_CLIENT`, `SSH_TTY` or `CI` is set. The terminal is never queried, so a Kitty older than 0.28 can show stray characters for `placeholder_lines`; `VIR_TUI_IMAGES=0` turns images off there. A set variable always wins, and the interactive and curses rules still apply. Raises `TypeError` for anything but a bool.

The functions that send an image share these keyword-only parameters:

- `columns`, `rows`: the display size in terminal cells.
- `format=100`: PNG bytes (the default; the terminal reads the image's own dimensions). `format=32` is raw RGBA bytes, four per pixel, and requires `pixel_size`. Convert anything else, such as a JPEG cover, before calling.
- `pixel_size=None`: `(width, height)` in pixels, used only with `format=32`.

Each returns the Kitty image id, or `None` when images are unavailable or the write fails. If Ctrl-C or an error cuts a write short, the open sequence is closed first, so the terminal does not swallow the output that follows; Ctrl-C then propagates.

**In the text flow.** Prefer this for an image next to text: it occupies ordinary cells, so it scrolls with the content and cannot cover it.

- **`transmit_image_placeholders(payload, *, columns, rows, format=100, pixel_size=None)`**: sends the image without showing it and returns the id for `placeholder_lines`. `rows` is limited to 297, the number of rows the protocol's marker table can address.
- **`placeholder_lines(columns, rows, image_id)`**: the grid that displays it: `rows` strings, each `columns` cells wide, to append to the host's own padded lines. Use the same `columns` and `rows` as the transmit call. Returns `[]` when images are unavailable.

```python
image_id = vir_tui.transmit_image_placeholders(png, columns=20, rows=len(card))
grid = vir_tui.placeholder_lines(20, len(card), image_id) if image_id else []
for i, line in enumerate(card):  # lines already padded to one width
    print(line + ("  " + grid[i] if grid else ""))
```

**At the cursor.**

- **`place_image(payload, *, columns, rows, format=100, pixel_size=None)`**: draws the image at the cursor. Output that scrolls the screen afterwards moves the image with it.
- **`place_image_block(payload, *, columns, rows, format=100, pixel_size=None)`**: reserves `rows` blank lines, draws the image in them, and leaves the cursor below, ready for more output.

**Deprecated.** `mark_cursor()`, `reserve_rows(rows)`, and `place_image_beside(payload, *, columns, rows, col_offset, format=100, pixel_size=None)` are the older cursor-based layout, which breaks when the screen scrolls between the mark and the placement. They still work, emit `DeprecationWarning`, and will be removed in 3.0. Use the placeholder functions instead.

**Cleanup.**

- **`delete_image(image_id)` / `delete_all_images()`**: remove one image, or every image the terminal holds. No-ops when unavailable.

Arguments are validated before capability checks, even if images are disabled,
because a bad argument is a host bug. A payload that is not bytes raises
`TypeError`. These raise `ValueError`: an empty payload or one over 8 MiB;
dimensions or offsets that are not positive integers (booleans are rejected);
a format other than 100 or 32; a `pixel_size` that is not a pair of positive
integers; a `format=32` payload whose length is not width x height x 4; and an
image ID outside `1..0xFFFFFF`. A missing, closed, or invalid
stdout file descriptor is an unavailable terminal, not a host error.

## Decision queue

Opt-in generic review surface (#57); domain-neutral and write-free: the host owns every mutation and reads committed decisions out of the results. All row text passes the untrusted-text policy (#58).

Give each row a unique `ReviewItem.id`. Duplicate IDs raise `ValueError` before
the first prompt. Sorting affects the display only. If curses fails during
review, the text prompt keeps the decisions already made, the active filter,
selected row, and diff layout.

- **`Decision`, `ReviewItem`, `ReviewResult`, `DiffView`**: the model. `Decision` is `pending`/`accept`/`reject`/`defer`; `ReviewItem(id, label, detail=..., diff=..., data=...)` carries a stable caller `id`, the one-line label, an optional detail pane (`Document` or plain string), an optional `DiffView(old, new, filename=...)`, and opaque host `data`; `ReviewResult(id, decision)` is one committed row.
- **`review_queue(title, items, *, sort_key=None, default_id=None)`**: the interactive loop; returns one `ReviewResult` per input item in input order, or `None` on cancel. Keys: arrows (or `j`/`k`)/PageUp/PageDown/Home/End navigate the scrollable list or scroll an open detail/diff pane without changing the selected row, `a`/`r`/`d` decide the selected row, `p` clears it, capital `A`/`R`/`D` bulk-decide **only the rows the filter currently shows** (hidden filtered entries are never touched), `/` edits the substring filter on labels, `v` toggles the detail pane, `Tab` toggles the diff pane (unified by default, `s` flips to side-by-side columns on terminals wide enough for two 20-cell columns), `c` commits, `q`/Esc cancels. With a mouse (#65), a click on a row selects it and never decides, the wheel moves the list or scrolls the open pane, and the two hint rows are buttons. The bulk buttons are separate and name how many rows they affect (`10 shown:  A Accept  R Reject  D Defer`). The top row shows the title, or the open pane and its row, with the position among the visible rows and the decision counts over all rows (`row 4/30 · a:1 r:1 d:1 p:27`); colors follow `configure_theme`, and a `Document` detail keeps its bold, underline and dim (#85). `sort_key` orders rows at construction; `default_id` starts the cursor on that row. The curses loop draws into the session's persistent screen when one is open (a one-shot wrapper only when no session owns one) and leaves the session active as it found it. Without curses the same semantics run as a command loop over stdin (`a 2`, `f text`, `A`, `diff 2`, `s`, `c`, `q`); EOF cancels and Ctrl-C propagates like the other text prompts.

## Theming and host-drawn widgets

- **`configure_theme(*, preset=None, color_pairs=None, glyphs=None)`**: host-level remapping, call once at startup. `preset` names a whole look from `available_themes()` ("default" or "hacker"): its pairs and glyphs apply and the core CLI styling (`info`/`success`/`warn`/`error`/`dry_run` prefixes, `print_header`/`print_summary` banners) follows it; `color_pairs` and `glyphs` then override individual keys on top. Without a `preset`, `color_pairs` maps the six semantic pair names to `(fg, bg)` curses color ints (applied at the next screen open) and `glyphs` maps the fourteen glyph names to single printable characters (immediate), where the thirteen frame and bar glyphs must be one display cell wide (the pointer draws inside padded rows and is exempt). Unknown names and wrong-shaped values (bools are not color ints, control characters are not glyphs) raise `ValueError` before anything is applied. `VIR_TUI_THEME` selects a preset lazily for hosts that never call this (#52); an unknown value falls back to "default", and an explicit preset always wins.
- **`available_themes()`**: the theme preset names `configure_theme(preset=...)` and `VIR_TUI_THEME` accept, so a host can wire a `--theme` choice straight into argparse.
- **`CP_FRAME`, `CP_TITLE`, `CP_HEADER`, `CP_ITEM`, `CP_SELECTED`, `CP_HINT`**: public color-pair ids for hosts drawing their own widgets into the session screen. Ids 1-6 are re-initialized at every screen open and are reserved: use these constants as-is or pick ids 7+ for private pairs.
- **`safe_addstr(stdscr, y, x, text, attr)`**: the out-of-bounds-safe write every widget here uses, published for host-drawn widgets.

## Formatters (`vir_tui.core`, re-exported)

- **`color(text, code)`** (`code` is an ANSI escape such as `vir_tui.core.GREEN`), **`info(msg)`**, **`success(msg)`**, **`warn(msg)`**, **`error(msg)`**, **`dry_run(msg)`**: ANSI styling gated on `NO_COLOR` (per no-color.org: any non-empty value disables, an empty one keeps color), TTY detection, and `not tui_active()` (styling drops to plain text while a curses surface owns the terminal). On non-UTF-8 stdout encodings, default Unicode prefixes degrade automatically to ASCII (`[i]`, `[OK]`, `[!]`, `[ERR]`, #51). Payloads are untrusted data: embedded ESC, C1, DEL, and C0 controls (other than `\n`/`\t`) render as caret pictures instead of executing on the terminal, on both the color and plain branches (#58); `print_header`/`print_summary` sanitize their titles, keys, and values the same way.
- **`print_header(title)`**, **`print_summary(stats)`**: report framing (hacker headers align rails by display cells for CJK and long titles and degrade to ASCII rails on non-UTF-8 stdout; summary counters highlight positive integers only, never booleans, #44/#51).
- **`tqdm`**: the real tqdm when the environment has it, a minimal stdlib stub otherwise (iteration counting, `update`/`close`/`set_description`, `write`, and the context-manager protocol: `with` closes, matching `ProgressBox`, so `progress()` returns a workable bar either way).
