# Roadmap

Status: complete and stable. Bug fixes and maintenance continue; feature
development is closed. Shipped eras are collapsed to one-line records (full
prose lives in patchnotes.md and git history); the living part is Open /
parked below.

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
  #72), with all three manifests now at `vir-tui>=2.6.0`.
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

## Open / parked

- [ ] **Parked: #31** boxed-prompt cursor editing (Left/Right/Home/End/
      Delete/insert). Feature development stays closed; revisit only by
      explicit reopening, like the hacker theme was.

### Consumer Updates

When a roadmap item is completed, ensure the following dependent applications are bumped or verified:
- [x] `CalibreQuarry`
- [x] `Lattice`
- [x] `Bindery` (holds a PyPI floor like the other consumers; the exact-commit-pin era is retired, so bumps are additive at Bindery's own releases)
