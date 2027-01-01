# 2.20.0 (2026-12-31): Make the review queue work with the mouse

Third part of full mouse control (#65).

- **Review queue**: click a row to select it, use the wheel on the list or the
  open pane, and click the hints to decide, filter, open a pane, commit or
  cancel. Clicking or double-clicking a row never decides anything.
- **Bulk buttons** are separate and say how many rows they affect, such as `10
  shown:  A Accept  R Reject  D Defer`.
- **Hints use two rows**, so `c Commit` and `q Cancel` are visible on an
  80-column screen. They used to run off the end. No list rows are lost.
- **Fixed, menu hints**: in a menu with a filter, clicking a host's hint such as
  `n New` typed the letter into the filter. Menus now only act on hints for keys
  they handle.
- **Demo**: `examples/mouse_demo.py` has every control on made-up data.
- **Docs**: `API.md` says what to expect in Ghostty, Kitty, tmux and over SSH.
- **Tests**: 384 pass on Linux. They include a real terminal resize and a queue
  driven only by mouse.

# 2.19.0 (2026-12-31): Give Yes/No questions real buttons and prompts a clickable cursor

Second part of full mouse control (#65). The review queue follows.

- **Yes/No questions**: `ask_yn` and `confirm` now show a box with Yes and No
  buttons. `y`, `n`, the arrows or Tab choose, Enter accepts, and a click on a
  button answers.
- **Fixed, typed answers were ignored**: the old box started with the default
  already in the field, so `y` became `Ny` and counted as a no, and `n` after a
  Yes default became `Yn` and counted as a yes.
- **Dangerous questions** still start on No. Clicking Yes only chooses it, and a
  separate accept is needed, so a stray double-click cannot approve anything.
- **Long questions wrap**: the old box cut them off, warnings included.
- **Prompts**: a click in the field moves the cursor, and the hints are buttons.
- **Notices**: a click dismisses them. The wheel no longer does.
- **Tests**: 369 pass on Linux, including real mouse input through a terminal.

# 2.18.0 (2026-12-31): Make the hints in menus and the pager clickable

First part of full mouse control (#65). Prompts and the review queue follow.

- **Clickable hints**: the key hints on the bottom row of a menu or the pager
  are buttons. Clicking `q Quit` or `/ Search` does what the key does. A host's
  own hints work too when they start with a key's name.
- **Pager hints**: they now include `PgUp/PgDn`. During a search the match,
  search and close hints come first, because the position used to push `q/Esc
  Close` off an 80-column screen.
- **Slow clicks**: holding the button a little longer used to do nothing. A
  press and release on the same spot now always counts as a click.
- **`VIR_TUI_MOUSE=0`** or `configure_mouse(enabled=False)` turns the mouse off
  and leaves text selection to the terminal.
- **For hosts that draw their own widgets**: `HitMap`, `MouseEvent` and
  `read_mouse()` are public.
- **Tests**: 341 pass on Linux, including real mouse input through a terminal.

# 2.17.0 (2026-12-31): Theme the review queue and highlight every match

- **Review queue colors (#85)**: `review_queue` now follows the theme, so
  `preset="hacker"` and custom `color_pairs` apply to it like every other
  widget.
- **Review queue status (#85)**: the top row shows the position among the
  visible rows and how many rows are accepted, rejected, deferred and pending
  (`row 4/30 · a:1 r:1 d:1 p:27`). With a pane open it names the pane and its
  row. An active filter now leads the hint line, which used to cut it off at 80
  columns.
- **Styled details (#85)**: a `Document` in the detail pane keeps its bold,
  underlined and dim text.
- **Pager search (#86)**: every match on a line is highlighted, not only the
  first. `n` and `N` still move line by line.
- **Menu filter (#91)**: typing to filter a long menu underlines the matched
  text in each row. Unfiltered menus look the same as before.
- **Tests**: 316 pass on Linux. The widgets were also checked in a real
  terminal in both themes, at 80 and 34 columns.

# 2.16.0 (2026-12-31): One image wire path and checked public exports

- **Interrupted images (#90)**: pressing Ctrl-C while an image was being sent
  could leave Ghostty or Kitty swallowing the output that followed. The
  open sequence is now closed first. Ctrl-C still propagates, and a failed
  write still returns `None`.
- **Raw RGBA images (#87)**: a `format=32` payload whose length does not match
  `pixel_size` now raises `ValueError` with the expected size. It used to draw
  nothing without an error.
- **Deprecated (#94)**: `mark_cursor`, `reserve_rows` and `place_image_beside`
  still work but emit `DeprecationWarning`, and will be removed in 3.0. Their
  layout breaks when the screen scrolls. Use `transmit_image_placeholders` with
  `placeholder_lines`.
- **Exports (#81)**: `place_image_block`, `placeholder_lines` and
  `transmit_image_placeholders` were missing from `__all__`, so strict type
  checkers rejected importing them from `vir_tui`.
- **Internals (#92, #93)**: one function now writes every image, and the bytes
  sent are unchanged. CI also runs pyright and checks for unused imports and
  missing annotations.
- **Tests**: 307 pass on Linux, including a real Ctrl-C during an image write.

# 2.15.3 (2026-12-31): Keep notices and prompts safe and fix prompt editing keys

- **Terminal safety (#77)**: control characters in a `flash` or `notify`
  message, a prompt's label or default, or a menu's `hints` could still reach
  the terminal. A crafted file name in `prompt_path`'s "Not found" notice was
  enough. They are now dropped from one-line rows and shown as caret pictures
  (`^[`) elsewhere. Pressing Enter still returns a prompt's default unchanged.
- **Prompt editing keys (#80)**: Ctrl-A, Ctrl-B, Ctrl-D, Ctrl-E and Ctrl-F
  were documented but did nothing in a real terminal. They work now.
- **Long prompt values (#80)**: the ellipsis on each cut-off side now fits
  inside the box, and the cursor sits on the character it will insert before.
- **Tests (#84)**: the pager's real-terminal test no longer fails when the
  pager exits normally but slowly. 298 tests pass on Linux, 17 of which fail on
  2.15.2.

# 2.15.2 (2026-12-31): Keep the review queue selection and panes scrollable

- **Review queue (#76)**: the list viewport follows the selected row,
  including an initial selection below the first screen, after filtering
  and after terminal resizes. Details and diffs scroll independently
  with arrows, j/k, PageUp/PageDown, Home and End; closing a pane returns
  to the same selected row. Switching pane or diff layout resets its scroll.
- **Tests**: seven regression cases fail on the previous version and
  pass now; 279 tests passed on Linux with Ruff lint and formatting clean.
  Independent resize, narrowing, empty-filter and visible-only bulk
  decision checks also passed.

Thanks to @0xDemigod for the viewport fixes and regression tests (PR #102).

# 2.15.1 (2026-12-31): Preserve HTML inline spacing and block boundaries

- **Rich-text HTML (#79)**: preserve whitespace between inline runs so
  styled words and links no longer run together, without adding spaces
  where punctuation or adjacent tags have none. Closing a list or quote
  returns subsequent text to a paragraph or an enclosing quote.
- **Tests**: cover inline separators, punctuation, closing containers,
  nested quotes, and the previously fixed narrow-prefix width guarantee.
  All 272 tests passed on Linux; Ruff lint and formatting passed.

Thanks to @cheyener for the HTML adapter fixes and regression tests (PR #101).

# 2.15.0 (2026-12-31): Let a host show images in known terminals

- **`configure_images(auto=True)`**: a host can now show images without the
  user setting `VIR_TUI_IMAGES`. It applies only when the terminal calls
  itself Ghostty or Kitty (`TERM` is `xterm-ghostty` or `xterm-kitty`) and no
  tmux, screen, Zellij, SSH or CI variable is set. The terminal is never
  queried. Requested by CalibreQuarry for its book cards.
- **Nothing changes for other hosts**: images stay off unless the host calls
  it. `VIR_TUI_IMAGES=0` still turns them off and `1` still turns them on,
  and pipes, redirects and full-screen sessions still get none.
- **Limit**: a Kitty older than 0.28 has no placeholder support and can show
  stray characters. `VIR_TUI_IMAGES=0` turns images off there.

# 2.14.5 (2026-12-30): Bring the documentation up to date

Documentation only: no behavior changes since 2.14.4.

- **Image functions (#88)**: API.md now covers all ten, including the six
  added in 2.12.5 to 2.14.0, with their `format` and `pixel_size` options,
  limits, errors and a working example. spec.md states the same contract.
- **API.md corrections**: keyword-only arguments are marked for
  `render_document`, `draw_document`, `panel_lines` and `review_queue`.
  The prompt section says which helpers raise `CancelledError`, and the
  `aliases` and `letter_keys` formats are described. `run_with_capture`
  is documented as also paging a string the function returns.
- **README and roadmap**: list images, `draw_document` and prompt cursor
  editing, state that Windows is not supported, and record that feature
  development is closed except for reopened items (#65).
- **Docstrings**: every public function now has one, so `help()` is
  useful throughout. `reserve_rows` and `place_image_beside` now say
  where they really leave the cursor.
- **Dashes (#89)**: removed from API.md and spec.md. Released patchnotes
  stay as they were tagged.
- **Tests**: the existing 241 pass; none were added.

# 2.14.4 (2026-12-29): Validate graphics arguments before terminal checks

- **Terminal fallback (#82)**: a closed stdout or a stream without a usable
  file descriptor disables optional image output quietly.
- **Graphics validation**: reject booleans and invalid dimensions, pixel
  sizes, offsets, format codes and explicit 24-bit image IDs before any
  cursor mark, reservation or Kitty write, even when images are disabled.
  Valid image placements, deletions and placeholder RGB/diacritics stay
  unchanged. Payload byte-count validation for raw RGBA remains separate.
- **Tests**: 241 passing tests, including disabled-mode validation and
  invalid descriptors. Real closed-fd and PTY placement/deletion checks
  passed locally; visual terminal rendering was not retested.

Thanks to @crick137 for the graphics validation fixes and regression tests (#99).

# 2.14.3 (2026-12-29): Preserve review queue order and fallback scope

- **Review decisions (#83)**: sort only the display, preserve input order
  on commit, reject duplicate row IDs before prompting, and honor the
  default selection in both interfaces.
- **Terminal geometry**: fit labels, details, hints and side-by-side diffs
  to display cells; wide characters no longer displace the divider.
- **Fallback safety**: keep decisions, active filter, selected row and
  diff layout if curses fails, and sanitize fallback titles and diff
  filenames. Viewport navigation and the remaining control-policy work
  are tracked separately (#76, #77).
- **Tests**: 210 passing tests, including filtered bulk decisions after
  screen loss, empty matches, preserved layout, and filename controls.

Thanks to @bbckfy for the review-queue fixes and regression tests (PR #97).

# 2.14.2 (2026-12-29): Keep rich-text panels within their frame

- **Panel geometry (#78)**: calculate padding from unstyled runs, then
  emit SGR, so styled and plain rows have the same display-cell width.
  Long subtitles and metadata wrap inside the frame; widths below five
  cells clamp to five. Already-fitting field spacing is unchanged.
- **Narrow rich text (#79, width portion)**: shorten list indentation and
  quote prefixes before wrapping so usable text is not clipped away by
  an oversized prefix. Literal tabs become spaces before measurement;
  preformatted tabs use four-column stops. A glyph too wide to fit in
  the panel's body is clipped rather than crossing the border.
- **Tests**: exercise styled and plain geometry, CJK and long fields,
  narrow and deeply nested prefixes, and tab whitespace.

Thanks to @iyuzhang for the panel-width fix and regression tests.

# 2.14.1 (2026-12-28): The real diacritic table and per-process image ids

Two live-smoke failures of the placeholder grid, both fixed:

- **Row diacritics**: the grid shipped with a 7-character cycling
  diacritic list. Kitty decodes each row's number from the diacritic on
  its first cell, so rows 8+ re-decoded as rows 1-7 and a card cover
  rendered as a corrupted strip (the first rows repeated down the
  image). The table is now kitty's own UnicodeData-derived list, the
  same 297 entries kittytgp ships, verified entry-for-entry against
  `rowcolumn_diacritics.txt`; grids taller than the table's reach are a
  strict `ValueError` instead of a wrong image.
- **Image ids**: the id counter restarted at 1 in every process, and
  Kitty keys on-screen images by id, so a second `--show-card` run
  replaced the first run's cover. Ids now seed from `os.urandom` (24
  bits, matching the SGR foreground carrier), so separate runs mint
  separate images; a same-process counter still walks upward.

# 2.14.0 (2026-12-28): Unicode-placeholder display: images inside the text flow

The architecture fix for the #59/#362 beside-layout work, after the cursor-anchored approach failed its live smoke (the image anchored at a stale grid row and covered the host's text — graphics draw over text at z>=0, cursor dances fight scrolling, and every fix fought the last one).

- **`transmit_image_placeholders(payload, columns=..., rows=..., format=..., pixel_size=...)`**: transmits with the protocol's `U=1` Unicode-placeholder mode (`a=T`, `q=2`, `c/r`, chunked like every other entry point). Nothing displays at transmit time; the terminal holds the image.
- **`placeholder_lines(columns, rows, image_id)`**: the placeholder grid — `rows` lines of `columns` U+10EEEE cells, the image id carried in each cell's 24-bit SGR foreground, the row diacritic on each row's first cell. The host appends these lines to its own layout (after padding its text), so the image occupies cells IN the text flow: it scrolls with content, cannot cover text, and needs no cursor dances.
- The exact grid shape is what kitty's spec, kittytgp, and chafa all emit; the id-in-fg-color is the protocol's display selector.
- **Tests:** suite grew to 184: the `U=1` transmission shape, the grid's diacritic and id-color, and the balanced no-ops when images are disabled.

# 2.13.1 (2026-12-28): Reserve the beside block before the host's text

From the first beside-layout smoke test (2026-12-28): the host printed its card, then called the beside placement -- but at the bottom of the screen the card's own printing had scrolled the grid, so the image anchored ~20 rows above the text (the reserved space showed empty). `reserve_rows(rows)` is the reservation half as a first-class call: it scrolls the blank block into place first and DECSCs the cursor at the block's start; the host prints its text below (no scrolling, the room exists), then `place_image_beside` restores to the mark and places. Suite 182.

# 2.13.0 (2026-12-28): Place an image beside the host's text

The layout half of the #59/#362 cover work, from Brandon's mock-up: the card text in the left columns, the cover floating in the right margin at the same rows.

- **`mark_cursor()` / `place_image_beside(payload, columns=..., rows=..., col_offset=..., format=..., pixel_size=...)`**: the paired beside-layout API. The host marks before its text prints, prints its text in the left columns, then calls beside; the sequence is DECRC back to the mark, CUF by `col_offset`, and a `C=1`-pinned placement so the host's cursor never leaves its own text. Both calls are gated and balanced no-ops when images are unavailable.
- `_transmit` gained the internal `pin` flag (emits `C=1`; the default `C=0` is omitted per kitty's own emitter convention). The wire-format author stays single.
- **Tests:** suite grew to 182: the mark/beside stream shape (DECSC, DECRC + CUF, `a=T` + `C=1` head, cell sizing) and the balanced no-op pair when images are disabled.

# 2.12.5 (2026-12-28): Transmit AND display: the a=T action key

The root cause of Brandon's live smoke finding ("took up space but didn't show"), surfaced by a four-agent wave (protocol spec, Ghostty/kitty/chafa implementation survey, wire troubleshooting, and live probes): the placement head never sent the protocol's `a` action key, which defaults to transmit-only -- the image was stored but never displayed, exactly matching the symptom.

- **`a=T` on every placement head** (transmit + display, the form every surveyed implementation sends: kitty's icat, chafa, kittytgp, term-image). Continuations stay bare `m=...` per the spec's chunked example.
- **`place_image_block(payload, columns=..., rows=..., format=..., pixel_size=...)`**: the reserve-scroll-place dance (newlines, DECSC, CUU, placement, DECRC) as a single call, so hosts never touch cursor codes -- the shape CalibreQuarry's book card needs, and the reason raw ANSI literals stay out of host packages.
- The 2.12.4 comma fix and the s/v pixel keys stand; the survey confirmed PNG placements carry no pixel fields in kitty's own Go emitter, kittytgp, and term-image, and that `q=2` suppresses even errors (so capability detection needs a separate `a=q` probe -- future work if a host ever needs it).
- **Tests:** suite grew to 181: the block dance (newlines, DECSC/CUU/DECRC, the head with `a=T`), and head assertions updated for the action key.

# 2.12.4 (2026-12-28): Restore the placement head's f= comma

Follow-up to 2.12.3, from Brandon's live smoke: the dimension fix dropped the comma after the protocol's `f=` key, so the PNG head read `f=100c=26` -- one malformed token -- and Ghostty rejected the whole transmission silently under `q=2` (a card with an empty reserved block and no cover). The comma is restored, the RGBA height key corrected to `v` (`h` is the crop height per the protocol), and a byte-exact head assertion plus a no-double-comma regression pin the wire format. Suite 178 to 179.

# 2.12.3 (2026-12-28): Send pixel dimensions only where the protocol wants them

From Brandon's first full-screen cover render (the live #362 smoke): `place_image` put the payload's BYTE LENGTH into the protocol's `s` field, which is the image's WIDTH IN PIXELS -- Ghostty scaled a 24-column cover to a full-screen giant. PNG placements (`format=100`, now the default) send no pixel fields at all (the terminal decodes the payload's own dimensions); raw RGBA (`format=32`) requires `pixel_size=(width, height)` and refuses without it. Suite 178 to 179.

# 2.12.2 (2026-12-28): Quiet the graphics placement responses

Follow-up to 2.12.0 (#59), from the first live smoke test: `place_image`'s control head did not set the protocol's `q` flag, so the terminal's ACK (`Gi=1;OK`) landed on the tty after the placing process exited and the shell echoed it as garbage. The head now carries `q=2` (all responses suppressed, matching this module's never-reads-responses design; the continuation chunks ride the head's settings). Suite grew by one assertion.

# 2.12.1 (2026-12-28): Declare the Kitty wire format on placed images

Follow-up to 2.12.0 (#59), found while scoping CalibreQuarry #362's cover rendering: `place_image` hardcoded Kitty's `f=32` (raw RGBA), which no real cover payload matches. The new `format=` parameter carries the wire format honestly -- 32 for raw RGBA bytes, 100 for PNG bytes, anything else refused with the conversion note -- because a JPEG cover cannot travel as either: converting it is the host adapter's job, not this module's. Suite 177 to 178.

# 2.12.0 (2026-12-28): Edit the middle of a boxed prompt and place images through Kitty graphics

Two features with one unlock behind them (issues #31 and #59, maintainer approval recorded 2026-12-28: the wave was explicitly un-parked to unblock CalibreQuarry's optional covers, its #362). Additive minor: no existing contract changes; `render_document`, `panel_lines`, and the prompt defaults are untouched.

- **Feature: cursor editing in boxed prompts (#31).** The string prompt's field is no longer append-only: Left/Right and Ctrl-B/F move the insertion point, Home/End and Ctrl-A/E jump, Backspace removes before the cursor (not the buffer's tail), Delete/Ctrl-D removes at it, and printable input inserts at it. The viewport slides to keep the insertion point visible under long values instead of pinning the visible tail, filling cells leftward from the cursor first and marking each truncated side with an ellipsis that never splits a wide character (#26's rule carries over). Enter defaults, Esc cancel, Ctrl-U clear, and Ctrl-C cancel are all preserved; the text fallback stays on the existing Python input path.
- **Feature: `vir_tui.graphics`, the optional Kitty graphics backend (#59).** `place_image(payload, columns=..., rows=...)` places host-provided trusted bytes through the Kitty APC (id-bound, 4096-char base64 continuation chunking, 8 MiB payload bound) and returns the id; `delete_image`/`delete_all_images` carry the placement pairing rule. Conservative by construction: placement is opt-in twice over (`VIR_TUI_IMAGES=1` explicitly enables, `0` overrides even that, and stdout must be interactive with no curses session owning it), SSH/tmux/multiplexer capability is never guessed, and every unavailable state is a quiet `None`/no-op fallback that cannot hang (nothing queries the terminal and waits). vir-tui never fetches, reads files, or decodes: the payload is the host's, and ordinary Calibre JPEG conversion stays a host adapter concern (stdlib-only stands).
- **Hardening: the publish workflow's release-mint step tolerates a release the dispatcher minted first** (the 2026-12-28 v2.11.0 race: the workflow's mint failed on an existing release after PyPI had already uploaded; an existing release with the tag is success now).
- **Tests:** suite grew from 170 to 181: the #31 repro (Left then X inserts before the tail instead of appending), Home/Delete/End/insert and backspace-at-cursor, the 30-CJK-char viewport slide with in-bounds cursor moves, the graphics chunking and delete pairing, the payload and dimension bounds, and the four unavailable shapes (default off, explicit disable, non-tty, live curses session) proving nothing writes.
- **Capability matrix (#59):** tested here: chunking, sizing bounds, explicit disable, default-off, noninteractive and curses-session fallback, delete pairing. Requires manual smoke (maintainer's Ghostty and Kitty, a non-sensitive fixture image, recorded protocol behavior): actual pixel rendering and terminal-native deletion. Downstream: CalibreQuarry's optional covers (#362) consume a released 2.12.0 floor.

# 2.11.0 (2026-12-27): Draw rich text into the session screen

Enhancement (#60): the curses draw path for #56's document model, the additive piece bindery's repair console (its #317) needs to render rich detail panes inside a live session instead of printing ANSI to stdout.

- **Feature: `draw_document(stdscr, document, y, x, width, pair=CP_ITEM)`.** Draws a Document into the session screen through the public `safe_addstr`, one `addstr` per styled run with x advancing by display cells. Attributes ride the caller's `CP_*` color pair (theme-aware like every widget) with the documented flag map: bold to `A_BOLD`, underline to `A_UNDERLINE`, dim and code to `A_DIM`; italic and strike degrade (no portable curses attribute exists). Out-of-bounds writes are swallowed; the return value is the row count so hosts can stack or scroll past the drawn document.
- **Shared wrap math.** The block-to-lines logic moved into `_document_rows`, used by both `render_document` and `draw_document`, so the curses and string paths break lines identically at the same width (a test pins the join-back parity). `render_document`'s contract is unchanged; the refactor is internal.
- **Tests:** suite grew from 166 to 170: the attribute map and per-run x offsets on a fake screen recording attributes, the render parity join-back across headings, paragraphs, lists, and quotes at a narrow width, out-of-bounds safety (rows past the screen bottom and runs past the right edge raise curses.error into `safe_addstr` and draw nothing), and the empty document.
- **Docs:** the package root exports `draw_document`; spec.md's architecture bullet and API.md's rich-text section state the draw path.

# 2.10.1 (2026-12-27): Route the decision queue through the session screen

Bug fix (#61): `review_queue` ended in `curses.wrapper`, whose finally block runs `endwin()` on the LIVE session — every other widget routes through `_with_screen()`, which reuses the session's screen. Opening a session, showing a menu, calling the queue, and returning to the menu left the terminal in cooked mode with a wrongly drawn screen until the session was reopened (CalibreQuarry 5.12.0 carried a reopen-after-each-queue workaround for exactly this).

- **Fix:** `review_queue` now runs through `menu._with_screen()`: it draws into the session's persistent screen when one is open (the one-shot wrapper only when no session owns one) and leaves the session active as it found it. No contract change: the returned results, keys, and the text fallback are untouched.
- **Tests:** suite grew from 165 to 166: the queue runs over a live fake session without re-entering `curses.wrapper`, draws into that session's screen, and leaves it active; the one-shot boot tests stub the color/mouse setup their new `_with_screen` path now runs.
- **Docs:** spec.md and API.md state the screen lifecycle; hosts carrying the reopen workaround (CalibreQuarry) can drop it on their own cadence.

# 2.10.0 (2026-12-27): Add generic multi-item decision queue component
Batch 3 of the 2026-12-27 issue sweep (#57): the write-free review surface the acquisition cockpit and repair console work needs. Additive minor: no existing contract changes; the caller owns every mutation and the library only reports decisions. Built on 2.9.0's rich text and 2.8.1's control policy; parked #31 (boxed-prompt editing) is not required.

- **Feature: typed queue model.** `Decision` (`pending`/`accept`/`reject`/`defer`), `ReviewItem` (stable caller `id`, one-line `label`, optional `detail` as a #56 Document or plain string, optional `DiffView(old, new, filename=...)`, opaque host `data`), `ReviewResult` (one committed row), all exported from the package root.
- **Feature: `review_queue(title, items, sort_key=None, default_id=None)`.** The curses loop returns one `ReviewResult` per input item in input order, or `None` on cancel. Arrows/PageUp/PageDown/Home/End navigate; `a`/`r`/`d` decide the selected row and `p` clears it; capital `A`/`R`/`D` bulk-decide only the rows the filter currently shows (hidden filtered entries are never touched); `/` edits the case-insensitive substring filter on labels; `v` toggles the detail pane; `Tab` toggles the diff pane; `s` flips a wide diff between unified and side-by-side columns; `c` commits; `q`/Esc cancels. `sort_key` orders rows at construction; `default_id` starts the cursor on a specific row.
- **Feature: detail and diff panes.** Detail renders a rich-text Document or plain string through the control policy; diff renders unified by default (difflib) and side-by-side `old | new` columns when the terminal fits two 20-cell columns, with old/new text sanitized line by line. The narrow terminal falls back to unified even when side-by-side is requested.
- **Feature: text command-loop fallback.** Without curses the same semantics run over stdin (`a 2`, `r 3`, `f text`, `A`/`R`/`D`, `v 2`, `diff 3`, `s`, `c`, `q`); EOF cancels and Ctrl-C propagates like the other text prompts. Bulk and filter semantics are identical to the curses loop.
- **Tests:** suite grew from 157 to 165: decide/commit with input-order results including pending rows, bulk targeting visible rows only under an active filter, cancel and the empty-queue shape, `default_id` cursor placement and `sort_key` ordering, detail pane rendering (rich and plain), unified and side-by-side diff panes with the no-diff placeholder, the narrow-terminal unified fallback, control exclusion across labels/details/diffs (labels drop, diff content shows caret pictures), and the fallback command loop (decide, filter, bulk, commit, cancel).
- **Docs:** README gains the feature bullet; spec.md's architecture records the module; API.md gains the Decision queue section; roadmap marks 2.10.0 shipped.

# 2.9.0 (2026-12-27): Add reusable rich-text spans, panels, and a strict HTML adapter
Batch 2 of the 2026-12-27 issue sweep (#56): the opt-in rich text surface CalibreQuarry's book card needs, text-only as staged (terminal graphics stay out of this release). Additive minor: no existing contract changes, and every text chunk passes the 2.8.1 control policy.

- **Feature: typed document model.** `Style` (bold/italic/underline/strike/dim/code flags; code renders as dim since curses has no portable strike or italic), `Span` (control-neutralized at construction), `Paragraph` (with a preformatted shape), `Heading`, `ListItem`, `Quote`, and `Document` compose by tuple; all exported from the package root.
- **Feature: strict-allowlist HTML adapter (`html_to_document`).** Untrusted Calibre-comment-style HTML maps to the model: inline tags (`b`/`strong`, `i`/`em`, `u`, `s`/`strike`/`del`, `code`) stack into combined styles with tolerant un-nesting, and block tags (`p`, `h1`-`h6`, `ul`/`ol`/`li` with counting ordered markers and depth indents, `blockquote`, `pre`, `br`) shape the document; unknown tags are transparent containers whose text still renders, `script`/`style` content drops entirely, attributes never render (links degrade to their text, images to their `alt`), entities decode, and malformed input degrades to whatever parsed cleanly.
- **Feature: display-cell renderer (`render_document`).** Greedy wrap by display cells: CJK characters never split, combining marks stay with their base, over-long words hard-break, preformatted blocks keep interior spaces; words glued across tag boundaries (a period directly after `</u>`) stay glued while separated words join with one space that only carries styling when both neighbors share it. ANSI mode emits per-run SGR with a hard reset after every styled run, so nothing leaks across spans or wrapped-line boundaries; `ansi=None` follows the standard color gate (NO_COLOR, piped stdout, live session).
- **Feature: framed panels (`panel_lines`/`print_panel`).** The caller-supplied title rides the top rail inline when it fits and drops to its own centered row when it does not; optional subtitle, body Document, and `(key, value)` metadata rows separate with blank lines; frame glyphs follow `configure_theme`; rows pad by visible cells before styling, so SGR codes never distort the geometry.
- **Tests:** suite grew from 147 to 157: allowlist mapping and degradation (unknown tags, script/style drops, attribute stripping, alt text, entities), nested styles and control neutralization at span construction, cell wrapping (CJK, combining marks, hard breaks, glued boundaries), ANSI resets and both plain gates, block shapes, the golden tiny panel and frame geometry (uniform visible widths with and without styling), themed glyph restyling, overflow titles at narrow widths, and a panel-wide control-exclusion pass.
- **Docs:** README gains the feature bullet; spec.md's architecture records the module; API.md gains the Rich text panels section; roadmap marks 2.9.0 shipped.

# 2.8.1 (2026-12-27): Neutralize untrusted terminal control sequences in display paths
Fix for #58, the sweep's one open bug: three confirmed leaks let untrusted text (book metadata, filenames, captured output) carry raw terminal controls onto the screen. Controls now render as caret pictures or drop out entirely; no new public API.

- **Fix: core formatters neutralize their payloads (#58).** `color()` sanitizes its text argument on both the color and plain branches (a piped or `NO_COLOR` terminal still executes escapes, so the gate decides styling, not safety), `dry_run()` sanitizes its message, `print_header()` sanitizes its title before the rail width math, and `print_summary()` sanitizes keys and non-highlighted values. ESC (0x1B), the whole C1 range (0x80-0x9F), DEL, and C0 controls other than `\n` and `\t` render as the classic caret pictures (`^@`..`^_`, with ESC and the C1 CSI both `^[` and DEL `^?`), so an escape sequence inside a filename or book string can style or steer a terminal only by appearing to.
- **Fix: the pager's plain path filters in parity with the curses path (#58).** `_page_text` `print()`ed captured content raw while the curses path one branch over dropped `\x00` and `\r`. Both paths now drop tqdm's carriage-return frames and NUL bytes and render every remaining control as a caret picture before display, and line widths are measured after sanitizing, so panning and truncation see the cells the terminal will actually show.
- **Fix: framed single-line rows drop the C1 range (extends #47).** `_single_line` filtered C0 and DEL but passed U+0080-U+009F (including the C1 CSI, U+009B) straight into framed rows; the range now drops like the rest, keeping every rendered row one uniform cell width.
- **Trust policy documented.** spec.md's guarantees now state the rule (host data renders but never executes; legitimate Unicode including RTL and combining text passes through untouched), and the API.md entries for the formatters, pager, and framed widgets carry it.
- **Tests:** suite grew from 140 to 147: caret-picture mapping (ESC, C1 CSI, DEL, CR; whitespace kept; clean strings byte-identical), formatter and payload sanitizing with and without the color gate, `print_header` rail alignment, `print_summary` key/value coverage, framed-row C1 drops with frame-width integrity, and both pager paths asserting no raw control reaches the terminal.

# 2.8.0 (2026-12-22): Add active match highlights, menu page/default navigation, ASCII fallback, and FALLBACK deprecation
Batch 2 of the 2026-12-22 issue sweep (#46, #50, #51, #55): additive minor UX enhancements approved under the reopened scope, automatic ASCII fallback for non-UTF-8 locales, removal of the dead private `menu._out_note` alias, and formal 3.0 deprecation of the unreachable `FALLBACK` sentinel.

- **Feature: active pager search match highlight and match ordinal (#46).** In `tui_page`, the active search match line now renders with `A_REVERSE | A_BOLD` (distinguished from non-active matches' `A_REVERSE`), and the hints indicator reports the 1-based active match ordinal (`line i/N · k/M matches`). Pressing `n`/`N` across matches inside a clamped final viewport now gives immediate visual feedback on every keypress.
- **Feature: `PageUp`/`PageDown`/`Home`/`End` navigation and optional `default` selection in `tui_select` (#50).** Tall curses menus now step by viewport height on `KEY_PPAGE`/`KEY_NPAGE` and jump to the first/last item on `KEY_HOME`/`KEY_END` without wrapping or crashing on empty filtered views. `tui_select(..., default=(si, ii))` starts the cursor on the specified section/item tuple (invalid or out-of-range defaults fall back safely to item 0), letting host menu loops preserve cursor position across re-entries.
- **Feature: automatic ASCII glyph and prefix fallback on non-UTF-8 stdout (#51).** When `sys.stdout.encoding` cannot encode default Unicode box glyphs or status icons (such as `LC_ALL=C` with `PYTHONUTF8=0` or `PYTHONIOENCODING=ascii`), `_glyph()` degrades automatically to ASCII (`+`, `-`, `|`, `>`, `#`, `.`), `core.info`/`success`/`warn`/`error` degrade to `[i]`/`[OK]`/`[!]`/`[ERR]`, and hacker `print_header` uses `+`/`=` rails instead of raising `UnicodeEncodeError`. UTF-8 terminals remain byte-for-byte identical.
- **Deprecation and cleanup: remove dead `menu._out_note` and deprecate `FALLBACK` for 3.0 (#55).** Removed the unreferenced, unexported `menu._out_note` alias (zero internal or consumer callers). `FALLBACK` is removed from `vir_tui.__all__` and resolved via PEP 562 `__getattr__` on both `vir_tui` and `vir_tui.menu` with a `DeprecationWarning` matching `_Cancelled` (still returning `"fallback"` until 3.0), while `_tui_select` and `tui_select` use private `_FALLBACK` internally.
- **Tests:** Suite grew from 136 to 140: active-match highlight and ordinal stepping inside a clamped final viewport, `PageUp`/`PageDown`/`Home`/`End` + empty filter + `default=(si, ii)` (valid and out-of-range), subprocess `LC_ALL=C`/`PYTHONIOENCODING=ascii` verification across `box_menu`/formatters/hacker headers, and `_out_note` removal plus `FALLBACK` deprecation warnings.
- **Docs:** Updated `README.md`, `API.md`, `spec.md`, and `roadmap.md` to match the v2.8.0 surface.

# 2.7.1 (2026-12-22): Fix CJK slicing, throttling, menu scroll, resize, typing, and docs drift
Batch 1 of the 2026-12-22 issue sweep (#36-#45, #47-#49, #52-#54): correctness fixes across cell slicing, progress throttling, scrolled menu headers, resize handling, capture formatting, and hacker banners, plus PEP 561 `__all__` / complete internal typing, lazy `VIR_TUI_THEME` glyph resolution, expanded curses/helper tests, and docs/repo cleanup. Zero breaking changes.

- **Fix: panned CJK search highlights stay aligned and slicing drops orphaned combining marks (#37).** `_slice_cells_with_start` now reports the actual starting column when a wide character straddles `doc_start`, so `tui_page` offsets both the draw column and match highlight bounds cleanly instead of shifting highlights onto the wrong characters. Both `_slice_cells` and `_tail_cells` drop orphaned leading zero-width marks whose base character was skipped or truncated, while preserving intact clusters inside the slice.
- **Fix: `ProgressBox.update()` stays throttled at `total == 0` and past `total` (#38).** Bypassing `_MIN_REDRAW_S` now triggers only on the single crossing into completion for a positive total (`prev < total <= current`), eliminating tight-loop redraw storms while `close()` still flushes any throttled final count.
- **Fix: scrolled menus restore the section header on upward scroll and wrap-around (#39).** When scrolling upward onto a section's first item in a tall viewport (`shown >= 2`), `_tui_select` now pulls `first_row` back to include the immediately preceding section header so the top header never disappears permanently after scrolling past it or wrapping.
- **Fix: PEP 561 `__all__` and complete package typing (#40, #53).** `vir_tui.__init__` now defines `__all__` over all 49 public symbols (fixing strict typechecker re-export checks and stopping `from vir_tui import *` from leaking `warnings`, `core`, and `menu`) and types `__getattr__`. Internal annotations on the `tqdm` fallback stub, `_tui_select`, `box_menu`, `ProgressBox`, `_with_screen`, `_THEME_PRESETS`, `_hborder`, and `_draw_runs` now pass `pyright src/vir_tui/` with zero errors while keeping curses-less imports working on Python 3.14+.
- **Fix: fallback prompt, capture indentation, resize redraws, narrow hints, and hacker banners (#36, #41, #42, #43, #44, #47).** `tui_select` omits the invalid `1-0` range when no auto-numbered items exist (#41); `run_with_capture` trims vertical line breaks only so line 1 keeps horizontal indentation while whitespace-only output still pauses (#42); `_tui_pause` and `flash` redraw on `KEY_RESIZE` instead of staying stale or dismissing unread (#43); `flash` and `tui_page` hints truncate deterministically before the bottom-right cell on narrow panes while keeping normal widths byte-identical (#36); hacker `print_header` aligns top, middle, and bottom rails in display cells and `print_summary` excludes booleans from positive-integer highlighting (#44); and single-line framed widgets flatten embedded control whitespace (`\r`, `\n`, `\t`, `\x00`) without collapsing ordinary spaces (#47).
- **Refactor: lazy `VIR_TUI_THEME` glyph resolution (#52).** Removed `_seed_env_theme()`'s import- and boot-time mutation of `_GLYPHS`; `_glyph()` now resolves explicit overrides, active preset/env theme, and built-in defaults lazily like `_init_tui_colors()`, and `_builtin_pairs()` uses the true `COLOR_CYAN` integer `6` when curses is absent.
- **Tests (#45):** Suite grew from 118 to 136: direct coverage of `ProgressBox._draw_curses` (normal, narrow 18-col, over-budget clamp, themed block glyphs), `prompt_int`, `prompt_out`, `notify`, `safe_addstr`, `_clean_overrides` preset isolation, and regression tests for every Batch 1 fix.
- **Docs and repo hygiene (#48, #49, #54):** Rewrote `README.md`'s Capture bullet, switched PyPI-facing `API.md`/`spec.md` links to absolute GitHub URLs, corrected the PEP 758 wording, added the `tui_active()` gate and stripped all em-dashes in `API.md`, refreshed `AGENTS.md` with theme presets and CI ruff checks, deleted stale `project.done`, and dropped the redundant `uv.lock` from version control (added to `.gitignore`).

# 2.7.0 (2026-12-20)
Batch 2 of the 2026-12-20 issue sweep (#26, #32, #33, #35): narrow panes keep their content, the public session and capture types tell the truth, and the capture wrapper stops resetting a healthy terminal. The one behavior cut (#33) was approved at plan time; `reset_terminal()` stays public as the host escape hatch.

- **Narrow panes: boxes fit the terminal (#26).** The menu, boxed prompt, pause box, and progress box drew a fixed 46-column frame, so a pane narrower than that clipped the box from the right: an 18-column prompt hid the filename being edited, and the key hints ran off the edge. Every box now derives its width from the terminal (`min(46, width)`), padding, truncation, and the cursor follow the real inner width, and the hints truncate to the screen. A typical terminal keeps the fixed layout byte for byte, and the menu's mouse hit-test uses the effective frame.
- **Typing: public session and capture types match the runtime contracts (#32).** `open_screen()` and `session_screen()` are annotated `curses.window | None`, `interactive_session()` an `Iterator[curses.window | None]`, and `safe_addstr`'s screen argument typed (a TYPE_CHECKING-only import keeps curses-less imports working on the 3.14 deferred-annotation floor). `run_with_capture` was annotated `-> Any` but always returns None: it is `-> None` now, with its callback arguments fully parameterized.
- **Feature cut: the capture wrapper no longer resets a healthy terminal (#33).** Once curses had ever engaged a process, `run_with_capture` ran an implicit `stty sane` afterwards and clobbered PTY settings (a custom VERASE became DEL) even when the capture opened no screen. The implicit reset is gone: teardown keeps only the defensive endwin for a screen stranded mid-run, and the public `reset_terminal()` remains the host recovery escape hatch (CalibreQuarry's and lattice-music's existing explicit calls are unaffected). A real-PTY regression pins a custom erase key surviving a session plus capture.
- **Tests: direct capture coverage (#35).** The capture wrapper had no direct public-API tests; the suite now covers the success/cancel/failure pages (the footer rides success only), stream restoration through nesting and an unwinding exception, the no-implicit-reset policy, the stranded-screen endwin, and the PTY erase-key regression. Suite grew from 107 to 118.
- **Docs:** API.md's capture entry states the None return and the new teardown policy; spec.md's width guarantee notes the narrow-pane fit; the roadmap's v2.7.0 candidate moved to the shipped record.

# 2.6.1 (2026-12-20)
Correctness fixes from the 2026-12-20 issue sweep (#19-#25, #34), with Brandon's policy calls applied (an unclaimed q quits; nested sessions borrow the enclosing screen), plus the docs refreshes (#27-#30). Eight behavior corrections in shipped code; the only contract changes are two honest ones (flash no longer swallows Ctrl-C, and prompt_path cancels on it like Esc does).

- **Fix: an unclaimed q quits the text fallback (#19).** The menu printed `Select [1-N/q]` and the README advertised q as Quit, but `build_fallback` registered only aliases and auto numbers, so a piped q returned `INVALID` while the curses menu quit on it. `tui_select` now defaults an unclaimed q to Quit at the fallback boundary; an explicit host mapping for q keeps theirs, and one registration covers Q too (the text input lowercases).
- **Fix: the formatters survive a closed stdout (#20).** A closed fd 1 makes CPython set `sys.stdout` to `None`, and `_use_color()` called `isatty()` straight on it: every `info`/`success`/`warn`/`error` call raised AttributeError instead of degrading. The gate reads plain text now, and `reset_terminal()` gained the same guard for a `None` stdin.
- **Fix: a failed screen boot reports text mode (#21).** `open_screen` returned `None` after a curses boot failure but left `_USE_CURSES` true, so manual callers saw `text_mode()` keep claiming curses after the failure (`interactive_session` compensated; its callers had no way to). The failure path flips the flag itself, and interactive_session's now-dead compensation is gone.
- **Fix: a nested `interactive_session` borrows the enclosing screen (#22).** An inner session always opened and closed its own screen, so its exit cleared the shared state and left the outer session in text mode mid-run. A nested session now borrows: only the owning context opens and closes, a nested exception the caller handles leaves the outer session alive, and the owner's exit still restores the terminal (pinned by a real-PTY test).
- **Fix: pager search highlights Unicode matches correctly (#23).** Casefold can change a line's length (ß folds to "ss"): highlights either vanished (the old length guard returned None) or stopped one character short in the swapped direction. The span now maps the folded hit back through per-character folds, and a query spanning one character's multi-character fold highlights that character whole.
- **Fix: menu clicks count only inside the box (#24).** The mouse handler kept the row but discarded the column, so a same-row double-click beside the centered 46-column box selected the item, and a click moved the selection to it. Clicks and double-clicks must now land inside the frame; the wheel still works anywhere on screen.
- **Fix: Ctrl-C during a path-validation notice cancels (#25).** `flash` swallowed KeyboardInterrupt, so Ctrl-C during `prompt_path`'s "Not found" notice was consumed and the prompt re-asked. `flash` propagates the key now, and `prompt_path` translates it into the same `CancelledError` editing and Esc produce. Direct `flash` callers see the honest KeyboardInterrupt (top-level CLIs map it to exit 130 as before).
- **Fix: a theme color outside the terminal palette can no longer abort startup with echo disabled (#34).** `init_pair` raises ValueError (not curses.error) for a color id past the live palette, and every handler in the boot path caught curses.error only, so the exception escaped `open_screen` before `interactive_session`'s cleanup could run, stranding the terminal in noecho/cbreak. The pair loop now degrades an out-of-palette pair (the rest stay themed; configure-time validation cannot know the live palette), and open_screen's guard catches ValueError so any boot failure cleans up and degrades.
- **Docs (#27-#30).** AGENTS.md's three consumer floors refreshed to the real `vir-tui>=2.6.0` (verified against the consumers' manifests), README and spec now say precisely which progress API stays silent when piped (`progress_box` does; `progress()` follows tqdm's stderr output in text mode), the README example prints its `info()` line and skips the `INVALID` sentinel, and the roadmap collapsed to one-line shipped records with the dead audit-file pointers retired. API.md's contract entries for the touched surfaces updated to match.
- **Tests:** suite grew from 93 to 107: the q policy matrix, closed-stdout formatters, closed-stdin reset, failed-boot flag truth, the nested borrow (state-level and a real-PTY run), the fold-mapped spans (unit and pager-rendered), outside-the-box clicks, notice Ctrl-C (the prompt contract and flash propagation), the out-of-palette pair loop, and the ValueError boot guard.

# 2.6.0 (2026-12-01)
The hacker theme preset from the 2026-12-01 issue sweep (#12), Brandon's call to build it despite the feature-development-closed status (the consumer adoption issues keep their theme clause). Additive: `configure_theme` without a `preset` behaves exactly as before, and the default look is byte-for-byte unchanged.

- **Feature: named theme presets.** `configure_theme(preset="hacker")` applies a whole look at once: the phosphor-green curses palette (green frames and items, an inverted green selection bar) with sharp one-cell tech glyphs (`┏ ┓ ┗ ┛ ┃ ━` corners and rails, `▸` pointer, `▓░` bars), and the core CLI formatters follow: `[>>]`/`[OK]`/`[!!]`/`[ERR]`/`[SIM]` readout prefixes in bright green/yellow/red, a `╔══[ TITLE ]══╗` scanline header, and an `[ READOUT ]` summary with bright-green nonzero counters. `configure_theme(preset="default")` restores the built-in look cleanly, and explicit `color_pairs`/`glyphs` override individual keys on top of a preset. Without a preset the maps update incrementally exactly as before.
- **Feature: `available_themes()`.** The preset names as a tuple ("default", "hacker"), so a consumer CLI can wire a `--theme {choice}` straight into argparse without hardcoding names. Exported from the package root.
- **Feature: `VIR_TUI_THEME`.** Setting it in the environment themes a host that never calls `configure_theme`: the CLI formatters follow per call, the curses glyph map seeds at import and at every screen boot, and the color pairs layer at the next color init. An unknown value falls back safely to "default" (a typo can never crash a CLI), and an explicit preset (even "default") always wins over the environment.
- **Gates:** the themed shapes run through the same `_use_color()` gate as the default ones, so `NO_COLOR` (any non-empty value), piped stdout, and a live curses session all get clean plain text (the themed prefixes stay, keeping machine-readable output), and `configure_theme(preset="nope")` raises `ValueError` atomically.
- **Tests:** suite grew from 84 to 93: preset application and reset across pairs/glyphs/CLI state, preset-plus-override combination, themed styling gates (TTY/piped/NO_COLOR/live-screen), byte-identical default output, env selection with safe fallback, explicit-pin precedence, and the header/summary shapes.

# 2.5.4 (2026-12-01)
Maintenance from the 2026-12-01 issue sweep (#9): contract-doc truth, tighter theme validation, and hot-path work for the large-report pagers CalibreQuarry drives. No API changes; the two validation tightenings only reject inputs that never rendered correctly.

- **Docs: the FALLBACK return contract now tells the truth (#9).** `API.md`, `spec.md`, and the constant's comment all documented `tui_select()` as able to return `FALLBACK`, but it handles a mid-menu curses death itself by running the text fallback inline, so a host branch on `FALLBACK` was dead code. The constant stays exported (string value unchanged) for backwards compatibility; `INVALID` remains the one sentinel real callers see. Pinned by a test that mocks a curses death and asserts the text selection comes back.
- **Fix: `configure_theme` validates what it used to accept (#9).** `isinstance(True, int)` is `True`, so bool color pairs slipped through to curses as color ids; `len(ch) == 1` accepted `"\n"`/`"\x1b"` as box glyphs, which corrupt the frame; and a wide border glyph overshoots the frame (the fill helper spaces a wide fill glyph out, corners have no guard). Bools and non-printables are rejected outright, and the thirteen frame/bar glyphs must be one display cell (the pointer draws inside padded rows and stays exempt). Validation stays atomic: nothing applies unless everything validates.
- **Perf: the pager's hot paths stop allocating per keypress (#9).** `_match_lines` walks lazy index chains instead of materializing two `O(len(lines))` lists per `n`/`N` press; `tui_page` casefolds the content once per search (lazily, so paging without a search never pays) instead of per line per jump, and passes the cache through; each visible line is sliced exactly once per frame (the clip is known from the line's cell count before slicing); and highlight runs accumulate in a list with a running cell width instead of per-character string concatenation plus a width rescan per flush. `_tui_select` builds its row plan only when the filtered view changes, not on every arrow press.
- **Cleanup:** `import subprocess` sits with the top-level stdlib imports instead of below the curses try block, and the `_out_note`/`out_note` pair is the same direct-alias pattern `safe_addstr` and `pause` use. `spec.md`'s width guarantee now names what actually measures zero cells (nonspacing and enclosing marks and zero-width format characters) instead of just "combining marks".
- **Tests:** suite grew from 79 to 84: bool/control/wide-glyph rejection (with atomicity), the never-returns-FALLBACK pin, and folded-vs-plain `_match_lines` equivalence in both directions.

# 2.5.3 (2026-12-01)
Input-safety fixes from the 2026-12-01 issue sweep (#6, #7, #10, #11). Behavior corrections to prompts, the danger gate, the progress widgets, and the text fallback; consumers verified safe (lattice's and CalibreQuarry's real menus build clean through the new shortcut validation).

- **Fix: `confirm(danger=True)` needs an explicit yes (#11).** `danger` used to only reword the label: `default=True` still approved a bare Enter, and any input starting with y ("yesterday") approved with the safe default. Danger prompts now force the No default regardless of the caller's `default` and approve only `y`/`yes`; ordinary prompts keep the caller's default and the lenient reading.
- **Fix: Ctrl-U really clears a pre-filled prompt default (#6).** The curses prompt's edit buffer starts pre-filled and its Enter handler fell back to the default on an empty buffer, so clearing (Ctrl-U, backspace) silently resurrected the default: `/` search in the pager could never be emptied. An explicitly emptied prompt now returns `""`, the pager's emptied `/` prompt clears the search, and the prompt cursor tracks the visible tail (it sat one cell off whenever a wide character straddled the edge).
- **Fix: `prompt_float` rejects NaN/Inf (#6).** They parsed as floats and slipped past one-sided bounds (every comparison with NaN is False); they now re-ask like non-numeric input.
- **Fix: blank Enter at `prompt_path` re-prompts (#6).** `abspath("")` is the working directory, which always exists, so a bare Enter with no default silently returned `os.getcwd()`; it now flashes and re-asks.
- **Fix: ProgressBox clamps over-budget totals and emits one trailing newline (#7).** `current > total` drew a bar wider than the bar (160%) and pushed the curses percent readout off the box; the ratio is clamped now. The text fallback wrote a newline on completion AND another on `close()` (and `total=0` emitted one in `__init__`); the single terminating newline belongs to `close()`, and in-place redraws erase to end-of-line so a shorter description cannot leave residue.
- **Fix: the stdlib `tqdm` stub is a context manager (#7).** `progress()` returns the stub when tqdm is not installed, but the stub lacked `__enter__`/`__exit__`, so the documented `with vir_tui.progress(...) as bar:` crashed with TypeError on stdlib-only installs. The stub's `__iter__` also dropped its stray `return self` (dead inside a generator body).
- **Fix: text-fallback shortcuts normalize and conflict-check (#10).** Registration stored the literal key while input lowercases, so an uppercase shortcut displayed but could never match, and two actions sharing a key silently shadowed the first. Keys now normalize (strip + lowercase) at registration; conflicting targets raise `ValueError` before anything is displayed, same-target repeats stay aliases, and an empty key keeps registering as the bare-Enter answer (lattice's `""` alias uses it). Verified against the consumers' real menus: lattice main (89 keys) and lib submenu (22 keys) and CalibreQuarry's 31-item main menu all build clean.
- **Tests:** suite grew from 67 to 79: danger-confirm tokens and ordinary leniency, non-finite floats, blank path prompts, Ctrl-U clearing, pager query clearing, bar clamping, single-trailing-newline (completion, short run, `total=0`), the stub as a context manager in a tqdm-less child, uppercase/duplicate/conflicting shortcuts, and same-target repeats.

# 2.5.2 (2026-12-01)
Rendering-geometry and pager-search fixes from the 2026-12-01 issue sweep (#4, #8, #1, #5). Pure correctness fixes: the frames get wider where they were wrong (2 columns), text rows get padded where truncation left gaps, and pager search becomes fully wrapping. No API changes.

- **Fix: every curses box border is now as wide as its box (HIGH, #4).** `_hborder()` subtracted the corner glyphs' width from the fill parameter every caller already passes corner-free, so all five widgets (`tui_select`, prompts, pause, `ProgressBox`, `tui_page`) drew their horizontal borders 2 columns short and the right corners floated inside the side walls. The fill math moved into a shared `_hfill()` helper that also spaces out a themed glyph a frame width cannot divide evenly.
- **Fix: truncation-aware padding (#4).** `_pad_cells()` and `_center_cells()` computed padding from the pre-truncation width, so a wide CJK character dropped at an odd boundary left the row a full cell short of the border (visible as an unstyled gap on the highlighted menu row). Both now pad exactly to the requested width.
- **Fix: zero-width characters measure as zero cells (#4).** ZWSP/ZWNJ/ZWJ, variation selectors, and other format/combining characters with combining class 0 counted as a full cell and drifted every width downstream. `_char_cells()` now checks the Unicode category (Mn/Me/Cf), not just the combining class.
- **Fix: the text fallback menu honors theming and cell widths (#8).** `box_menu()` hardcoded double-line glyphs (ignoring `configure_theme(glyphs=...)`) and formatted by code points, so themed frames were ignored and CJK or long labels pushed the right border outward. It now draws through the same glyph table and cell helpers as the curses widgets, with every row exactly as wide as the frame.
- **Fix: the menu's mouse wheel works anywhere on screen (#8).** The wheel branches ran after the hit-row check, so scrolling with the pointer over the title, a header, or a margin did nothing. Only clicks need to land on an item row now.
- **Fix: pager search fully wraps (#1, #5).** The viewport offset doubled as the search cursor, and the paint clamp rewrote it, so matches deep in the last viewport were unreachable and `n`/`N` stuck on the boundary lines. Search now carries its own cursor: `n` from the last line wraps to the first match, `N` from the first wraps to the last, and manual scrolling never makes a hit unreachable. A new search resets the cursor.
- **Fix: panned highlight alignment and title overflow (#5).** The panned view now reserves column 0 for the left ellipsis and reads document cells from `left+1`, so highlight runs land exactly on the matched cells, the indicator is drawn plain outside them, and the right-edge ellipsis sits at a measured column after the content. Long pager titles truncate to the frame instead of overwriting the right border corner.
- **Tests:** suite grew from 58 to 67: border span, truncation-aware padding, zero-width measurement, themed `box_menu` with single-width rows, wheel-outside-rows, wrap-across-the-last-viewport, panned highlight alignment, clipped-line ellipsis columns, and title truncation. The pty matrix's quit path now sends `q` only after the pager renders, so a cold runner cannot strand it.

# 2.5.1 (2026-12-01)
Terminal-safety and color-gating fixes from the 2026-12-01 issue sweep (#2, #3). Behavior corrections that make the code honor the 2.5.0 contracts, not API changes; every consumer's plain interactive CLI is affected.

- **Fix: `tui_active()` no longer counts import-time capability as an active TUI (HIGH, #3).** It read `_USE_CURSES or _SCREEN is not None`, and `_USE_CURSES` is true in every interactive terminal, so `color()` and the formatters (`info`/`success`/`warn`/`error`/`print_header`/`print_summary`) stripped all ANSI color from every plain interactive CLI, and `progress()` handed out a `ProgressBox` instead of the tqdm re-export. `tui_active()` now reports exactly what the docs promised: a curses surface owns the terminal right now (a session screen, or a one-shot widget mid-run).
- **Fix: curses never engages a non-TTY stdout (#2, #3).** The one-shot boot flag and `open_screen()` now require both the stdin and stdout descriptors to be TTYs, checked on the raw fds (`os.isatty`) rather than the `sys.stdout`/`sys.stdin` objects: a pager or session run with terminal stdin and redirected stdout used to write screen-control bytes into the pipe before falling back to text. The redirect now sees plain text only, `open_screen()` returns `None` without touching the terminal, and `text_mode()` agrees with the `None` return. Checking descriptors also means a closed stdout (`app 1>&-`, where CPython sets `sys.stdout` to `None`) degrades at import instead of crashing it, and a Python-level stdout swap (`capture_output()`, `contextlib.redirect_stdout`) no longer reads as a piped terminal, since curses draws on the descriptor, not the object.
- **Fix: `NO_COLOR=""` keeps color (#3).** Presence of the variable alone disabled styling; the no-color.org spec says any non-empty value disables, so an empty `NO_COLOR` now behaves as unset.
- **Tests:** suite grew from 50 to 58. The gating fixes drive real descriptor combinations through a pty child (a plain CLI keeps color and tqdm; a pager into piped stdout emits zero escape bytes; `open_screen()` refuses a piped stdout and a piped stdin, tolerates a closed stdout fd at import, and ignores a Python-level stdout swap; the both-TTY curses path still renders), plus unit coverage for the screen-only `tui_active()` contract, the `_SCREEN`-gated `progress()` dispatch, and the `NO_COLOR=""` case.

# 2.5.0 (2026-09-14)
The session-awareness release: the feature queue from THE FINAL AUDIT, executed per Brandon's gate answers. Additive to consumers; no breaks.

- **Feature: session awareness.** `progress(total, desc)` picks the right bar for the moment: a `ProgressBox` drawing into the session's screen during a TUI session, the sanctioned tqdm re-export (real tqdm when installed, the stub otherwise) in text mode. `tui_active()` reports whether any curses surface owns the terminal (sessions and mid-run one-shots), and `color()`/the formatters drop styling while it is true, so hosts can no longer inject raw ANSI under a live screen. This is the library half of the IN_TUI-style flags the consumers hand-roll.
- **Feature: tall menus scroll.** `tui_select` renders from a row plan through a viewport that follows the selection, so a menu taller than the terminal stays navigable instead of silently cutting rows, with an `item i/N` counter in the hints. Replaces the old shift-up clamp (which could still hide rows on short terminals).
- **Feature: pager match highlighting and position indicator.** With a search armed, matched spans render reversed (the line is drawn in per-run passes, cell-aware so wide characters never split), and the hints line shows `line i/N · M matches`. Finishes the 2.2.0 search feature.
- **Feature: `flash()`.** A one-line status notice on the hints row; any key dismisses it, instead of `notify()`'s full-screen pager. `prompt_path` flashes a missing path now, so a typo costs one keypress instead of two. Public `pause()` completes the acknowledgement pair.
- **Feature: the additive sentinel contract.** `FALLBACK` and `INVALID` export the strings `tui_select` can return besides a `(section, item)` tuple or `None`, so hosts stop comparing magic strings; the string values keep working for existing comparisons (Brandon's call: additive, no redesign).
- **Feature: `safe_addstr` published** for hosts drawing their own widgets, and the whole package is type-annotated with a `py.typed` marker.
- **Tests:** suite grew from 38 to 50 (session gating and factory dispatch, sentinel values, pause routing, flash draw/dismiss, prompt_path flashing, match spans, highlight runs and the indicator, viewport scrolling and the counter, small-menu no-scroll). Test-story reminder: `PYTHONPATH=src python -m pytest tests/` from the repo root.
- **Consumers:** additive release; CalibreQuarry, lattice-music, and bindery-cli hold `>=2.3.0` floors and adopt at their own releases. `lattice-music`'s IN_TUI machinery and CalibreQuarry's text-mode guards can retire onto `progress()`/`tui_active()` whenever each ships its next release.

# 2.4.0 (2026-09-14)
Terminal-safety release from THE FINAL AUDIT: the three HIGHs (a nested-curses corruption, the j/k filter hijack, the curses-less NameError), the terminal-safety fixes, the honesty batch, and the PyPI storefront. Additive to consumers; no API breaks (the retired `_Cancelled` export now warns instead of vanishing, removal at 3.0).

- **Fix: nested curses calls no longer tear down the live session (HIGH).** Any nested widget call while a one-shot `_with_screen` boot was active (the pager's `/` search prompt, a notice inside `prompt_path`) re-entered `curses.wrapper`, whose teardown ran `endwin()` on the live outer widget and left the terminal in cooked/echo mode. The one-shot boot now publishes its screen into `_SCREEN` for the wrapper's duration, so nested widgets reuse it and `session_screen()`/`ProgressBox` see it mid-run.
- **Fix: j/k type the filter on 15+ menus (HIGH).** The documented contract is "printable characters type a filter", but j/k hit the navigation branches first: typing "jazz" moved the cursor on the j and narrowed to "azz". On filter-capable menus j/k are filter text and the arrows carry navigation; below the threshold j/k keep their classic meaning, and q/Q keep their quit guard.
- **Fix: `open_screen` degrades on curses-less interpreters (HIGH).** The documented "returns None" path used to crash first: its `except` clause evaluated the unbound `curses` name. It now mirrors `close_screen`'s guard.
- **Fix: `configure_theme` validates values before applying anything.** A wrong-shaped pair value used to raise `TypeError` past `open_screen`'s catch (terminal left initscr'd in cbreak/noecho), and a typed-but-wrong value aborted the apply loop half-way. Pairs must be `(fg, bg)` int tuples and glyphs single characters; one pair a terminal cannot render no longer aborts the rest at color init.
- **Fixes: the small filter/terminal batch.** Esc clearing the filter widens the menu again; the pager strips `\r` (tqdm frames) alongside `\x00`; terminals shorter than the menu clamp the box at the top edge instead of going negative and blanking; `text_mode()` is `True` again after `close_screen` (prompts were being steered at a dead screen); `ProgressBox.close()` forces the final draw on runs that ended short of total.
- **Fix: widths are measured in display cells, not code points.** New `unicodedata`-backed helpers back every width site, so CJK labels pad, center, pan, and truncate to what the terminal actually shows, and the prompt cursor no longer desyncs. Border rows moved to a single shared helper (they were hand-rolled in four widgets).
- **Honesty.** The `block`/`block_light` glyphs are wired into both progress-bar renders, so the documented fourteen-glyph contract is real (Brandon's call: wire, not drop); `vir_tui._Cancelled` still resolves but emits `DeprecationWarning` (removal at 3.0); the unexported, unreferenced `MAGENTA`/`DIM` ANSI constants are gone; `reset_terminal` gained its docstring and a curses-engagement gate (pure-text sessions no longer get an unconditional `stty sane`); `build_fallback` rejects digit letter keys with `ValueError` instead of colliding silently with the auto numbers; `confirm(danger=True)` renders "DANGER: "; `letter_keys`/`aliases` are documented as text-fallback-only; color pairs 1-6 are documented as reserved.
- **Packaging/presentation.** README rebuilt as the real PyPI storefront (Install section with the load-bearing Python 3.14+ floor, a usage example, an accurate consumer line); pyproject gained keywords, non-license classifiers, and `[project.urls]` (decision 62's republish rides this release); publish.yml SHA-pins all three actions (the mutable `release/v1` branch was pinning the `id-token: write` job), adds `twine check --strict`, a wheel smoke-install, and a create-release job minting GitHub Releases from the tag's verbatim message; GitHub description/topics/homepage set; the v2.3.0 Release backfilled; API.md added (the full exported surface, including the seven exports previously documented nowhere).
- **Tests:** suite grew from 18 to 38 (one-shot screen publish/restore and pager-search reuse, j/k dispatch plus small-menu and q/Q guards, curses-less degrade, theme value validation and per-pair color init, Esc recompute, `\r` strip, short-terminal clamp, text_mode reset, close force-draw, cell-width helpers and CJK rendering, the deprecation warning, digit-key rejection, block-glyph wiring, the reset_terminal gate). Test-story reminder: `PYTHONPATH=src python -m pytest tests/` from the repo root.
- **Consumers:** additive release; CalibreQuarry, lattice-music, and bindery-cli hold `>=2.3.0` floors and adopt at their own releases. The only removed names (`MAGENTA`, `DIM`) were unexported and referenced by no consumer (verified); no other surface changed shape.

# 2.3.0 (2026-09-04)
Phase 3 tail: the three consumer-driven affordances, plus a test-story trap documented.

- **Feature: mouse support.** The session screen (and the one-shot boot) activates the curses mouse mask best-effort; a terminal without mouse support degrades silently to keyboard-only. In `tui_select` a click moves the selection, a double-click selects, and the wheel navigates; in `tui_page` the wheel scrolls three lines per notch. KEY_MOUSE events reaching prompts/pauses are inert by shape, so no per-widget fallback code was needed.
- **Feature: type-to-filter in `tui_select`.** On menus of `_FILTER_MIN_ITEMS` (15)+ entries, printable characters type a casefold containment filter that narrows the view incrementally; the hints line shows the query and a visible/total count. Backspace edits, Esc clears the filter (then quits), Enter selects from the narrowed view, and the wheel navigates it. Below the threshold every key keeps its simple meaning: small menus are unchanged. Matching is the pure `_filter_visible()` helper (unit-tested).
- **Feature: theme overrides.** `configure_theme(color_pairs=..., glyphs=...)` lets hosts remap the six semantic color pairs (frame/title/header/item/selected/hint, applied at the next color init) and the fourteen box/pointer glyphs (effective immediately) instead of mirroring private ids or forking widgets. Unknown names raise ValueError: a silent typo would leave widgets half-restyled. All five widgets draw through the new `_glyph()` lookup.
- **Tests:** suite grew from 13 to 18 (override application + validation, glyph-default coverage, filter narrowing, threshold guarantee). Test-story note: run the suite as `PYTHONPATH=src python -m pytest tests/`: a bare pytest from the repo root silently imports the stale ambient site-packages install and tests nothing that changed (the lattice-music trap, now documented here too).

# 2.2.0 (2026-08-27)
Phase 3, consumer-driven primitives, from the cross-app TUI survey (CalibreQuarry, Lattice, Bindery).
- **Feature**: `text_mode()`, a public curses-status accessor (True when running without curses), so hosts stop poking the private `_USE_CURSES` global.
- **Feature**: `progress_box()` / `ProgressBox`, a curses progress widget: session-screen-aware, throttled redraws, tqdm-like `update`/`set_description`/`close`, context-manager support, and a plain-text fallback (carriage-returned line on a tty; silent when piped) instead of starting a screen of its own. Replaces Lattice's hand-mirrored `_TUIPbar`. The `CP_*` color-pair constants are now public for hosts drawing their own widgets.
- **Feature**: `interactive_session()` context manager owning the open-screen / degrade-to-text / close-screen boilerplate; KeyboardInterrupt is re-raised after cleanup so hosts keep translating it into their own exit code (conventionally 130). Adopts the duplicated `interactive_menu()` scaffolding from CalibreQuarry and Lattice.
- **Feature**: Prompt primitives: `prompt_float(label, default, lo, hi)` with bounded re-asking, `prompt_path(label, default, must_exist)` with existence loops built in, `confirm(label, default, danger=True)` for destructive gates, and public `out_note(path)` (both consumers had copied the private `_out_note` verbatim).
- **Feature**: Results-pager search: `/` opens a query prompt, `n`/`N` jump to the next/previous case-insensitive match with wrap-around; hints line updated. Matching logic is the pure `_match_lines()` helper (unit-tested).
- **Tests**: Suite grew from 3 to 13 tests covering the new primitives (degrade path, KI re-raise, prompt validation loops, match wrap semantics, ProgressBox fallback safety).
- **Consumers**: `Lattice` 4.17.0 (drops its mirrored progress box), `CalibreQuarry` 3.22.0 (adopts the session CM + prompt primitives), `Bindery` 0.19.1 (vir-tui pin bumped deliberately per its policy).

# 2.1.0 (2026-08-25)
- **Feature**: Added `session_screen()` accessor exposing the persistent curses screen, so host apps can route their own progress widgets into the session screen instead of starting their own.

# 2.0.1 (2026-08-25)
- **Chore**: packaging-only bump (VERSION + pyproject), no behavior change. Recorded late so the version chain here is complete: the bump shipped without an entry, which is the drift this note repairs.

# 2.0.0 (2026-08-24)
- **Breaking**: Gutted hardcoded Lattice/CalibreQuarry domains (`_MAIN_SECTIONS`, `_LIB_SECTIONS`). Consumers must now provide their own tuples to `tui_select`.
- **Breaking**: Exported public API clean without underscores (e.g. `tui_select`, `ask`, `notify`, `reset_terminal`).
- **Feature**: `tui_select` now automatically builds text-mode fallback menus dynamically using `aliases` and `letter_keys` kwargs.
- **Fix**: Reverted `getch()` to `get_wch()` to fix a multibyte character search crash.
- **Fix**: Enforced `visible_w = max(1, content_w - 4)` in `_tui_page` to prevent slicing crashes on narrow terminals.
- **Maintenance**: Added `tests/` directory with `pytest` suite for core formatters.

# Patch Notes

## v1.0.0 (2026-08-23)

- **Feature:** Initial extraction from `CalibreQuarry` and `Lattice`.
- **Feature:** Standalone `GridMenu`, prompt wrappers, and ANSI formatters.
