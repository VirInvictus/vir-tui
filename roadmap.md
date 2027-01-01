# Roadmap

Status: stable and maintained. Bug fixes continue; feature development is
closed except for items explicitly reopened below. Shipped eras are
collapsed to one-line records (full prose lives in patchnotes.md and git
history); the living part is Open / parked below.

## Shipped

- **Core generalization**: `GridMenu`, pagers, and prompts extracted from the
  CLI apps into the standalone library; Windows raw-TTY support investigated
  and declined (the library ships POSIX-only; the classifier and README
  record the verdict).
- **Phase 2/3 (2.0-2.3)**: domain decoupling, dynamic text fallback, public
  API cleanup, ProgressBox, `interactive_session()`, prompt primitives, pager
  search, mouse support, type-to-filter, and theme overrides.
- **2.4.0/2.5.0 (2026-09 audits)**: terminal-safety and honesty fixes, the
  cell-based width engine, comment-truth batch, `progress()` factory with
  session-aware `color()`/`tui_active()`, pager highlight and the tall-menu
  viewport, public `safe_addstr`, full type hints + `py.typed`, and the
  PyPI/GitHub presentation wave.
- **2.5.1-2.6.0 (2026-12-01 issue sweep, 12 issues)**: terminal gating,
  rendering geometry, pager search wrapping, input safety, contract-doc truth
  and hot-path work, and the hacker theme preset; consumer floor-bump issues
  filed and since closed (CalibreQuarry #106, lattice-music #25, bindery-cli
  #72), with all three manifests then at `vir-tui>=2.6.0`.
- **2.6.1 (2026-12-20 issue sweep, batch 1)**: #19-#25 and #34: the q quit
  key, closed-stdout formatters, failed-boot flag truth, the nested session
  borrow, Unicode pager-search spans, box-constrained clicks, notice Ctrl-C,
  and the out-of-palette theme abort; AGENTS.md floors refreshed and this
  roadmap collapsed (#27-#30).
- **2.7.0 (2026-12-20 issue sweep, batch 2)**: #26 narrow-pane geometry
  (every box fits the terminal), #32 public session/capture typing matching
  the runtime contracts, #33 the capture implicit-reset cut, and #35 direct
  capture test coverage.
- **2.7.1 (2026-12-22 issue sweep, batch 1)**: #36-#45, #47-#49, #52-#54:
  panned CJK highlight alignment and combining-mark slicing, ProgressBox
  throttling at zero/over-budget, scrolled menu top-header restoration,
  package `__all__` and complete internal typing, fallback prompt range on
  zero-numbered menus, capture line-1 indentation, `KEY_RESIZE` redraws and
  narrow-pane hints on `flash`/`pause`/`tui_page`, hacker header cell-width
  alignment and summary bool guard, control-whitespace flattening, lazy
  `VIR_TUI_THEME` glyph resolution, curses ProgressBox/helper tests, and
  docs/repo cleanup (`project.done` and `uv.lock` removed).
- **2.8.0 (2026-12-22 issue sweep, batch 2)**: #46 active pager search match
  highlight and ordinal in the final viewport, #50 `PageUp`/`PageDown`/`Home`/
  `End` navigation and optional `default=(si, ii)` initial selection on
  `tui_select`, #51 automatic ASCII glyph and prefix fallback on non-UTF-8
  stdout, and #55 removal of dead `menu._out_note` plus `DeprecationWarning`
  on `FALLBACK` for 3.0.
- **2.8.1 (2026-12-27 issue sweep)**: #58 untrusted terminal controls never
  execute: caret-picture neutralization across the core formatters, parity
  filtering on the pager's plain path, and C1 drops in framed single-line
  rows, with the trusted/untrusted rendering policy documented in spec.md.
- **2.9.0 (2026-12-27 issue sweep)**: #56 the rich text surface: typed
  document model, strict-allowlist HTML adapter for untrusted Calibre-style
  markup, display-cell renderer with per-run ANSI resets, and framed
  panel/card printers on the theme glyph and cell helpers.
- **2.10.0 (2026-12-27 issue sweep)**: #57 the generic decision queue:
  typed per-row decisions over stable caller ids, substring filter with
  visible-only bulk actions, detail and diff panes (unified, side-by-side
  on wide terminals), curses loop and text command-loop fallback, and the
  write-free result contract.
- **2.11.0-2.14.1 (2026-12-27/28, the screen-and-graphics line)**: rich
  text drawn into the session screen (#60), boxed-prompt mid-string
  editing (#31, explicitly un-parked), and the Kitty graphics surface
  (#59): `place_image`/block/beside placements, the
  `a=T` display action and wire-format fixes, `reserve_rows`, and the
  U=1 Unicode-placeholder architecture (`transmit_image_placeholders` +
  `placeholder_lines`) with kitty's real 297-entry row-diacritic table
  (a 7-char stub corrupted rows 8+) and urandom-seeded image ids (a
  fresh process re-sending id 1 overwrote the previous run's image).
- **2.14.2-2.14.4 (2026-12-29, outside contributions)**: rich-text panels
  stay inside their frame (#78, @iyuzhang), the review queue keeps input
  order and survives a curses failure (#83, @bbckfy), and graphics
  arguments are validated before terminal checks (#82, @crick137).
- **2.14.5 (2026-12-30, docs only)**: every doc reconciled with the shipped
  code (#88, #89) and every public function given a docstring.
- **2.15.0 (2026-12-31)**: `configure_images(auto=True)`, reopened for
  CalibreQuarry #554: a host can show images in Ghostty and Kitty without
  `VIR_TUI_IMAGES`.

- **2.15.1 (2026-12-31)**: HTML inline spacing and closed list/quote
  block boundaries (#79, @cheyener).

- **2.15.2 (2026-12-31)**: review queue selection-following viewport and
  independent detail/diff scrolling (#76, @0xDemigod).

- **2.15.3 (2026-12-31 issue sweep, batch 1)**: #77 the last raw-control paths
  in notices, prompts and menu hints, #80 prompt Ctrl keys and ellipsis
  overflow, and #84 the flaky pager PTY test.

- **2.16.0 (2026-12-31 issue sweep, batch 2)**: #92 one image wire path, #90
  recovery after an interrupted image write, #87 raw RGBA length check, #94
  cursor-anchored image helpers deprecated for 3.0, #81 complete `__all__`,
  and #93 pyright and annotation rules in CI.

- **2.17.0 (2026-12-31 issue sweep, batch 3)**: #85 the review queue follows
  the theme and shows position, tally and open pane, #86 every pager match
  highlighted, and #91 filter matches underlined in menus.

- **2.18.0 (2026-12-31)**: #65 slice 1, the `mouse` module, its off switch, and
  clickable hints in menus and the pager.
- **2.19.0 (2026-12-31)**: #65 slice 2, Yes/No buttons, click-to-place prompt
  cursor, and clickable notices.
- **2.20.0 (2026-12-31)**: #65 slice 3, the review queue by mouse, and
  `examples/mouse_demo.py`.

## Open / parked

Open bugs live in the GitHub issue tracker. Reopened feature work:

- [ ] **#65** mouse control for every interactive widget. Shipped: hit
      testing, menus and the pager (2.18.0), prompts and notices (2.19.0),
      the review queue and a demo (2.20.0). Open until tried by hand in
      Ghostty and Kitty. Dragging, hover and scrollbars are out.

### Consumer Updates

When a roadmap item is completed, ensure the following dependent applications are bumped or verified:
- [x] `CalibreQuarry`
- [x] `Lattice`
- [x] `Bindery` (holds a PyPI floor like the other consumers; the exact-commit-pin era is retired, so bumps are additive at Bindery's own releases)
