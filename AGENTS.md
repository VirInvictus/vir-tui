# vir-tui

- **Domain**: Terminal UI rendering for VirInvictus CLI apps.
- **Dependencies**: `stdlib` only. No dependencies are allowed in `pyproject.toml`.
- **Formatting**: ANSI codes.

Read `spec.md` before making changes.

### Consumers
Any breaking changes to `vir-tui` MUST be cascaded to the following applications that depend on it (manifest floors, verified 2026-12-31):
1. `CalibreQuarry` (PyPI floor `vir-tui>=2.15.0`)
2. `lattice-music` (PyPI floor `vir-tui>=2.8.0`)
3. `bindery-cli` (PyPI floor `vir-tui>=2.8.0`, gated `python_version >= '3.14'`)

- This is a generalized library. Do NOT hardcode domain menus. Pass them via `tui_select`.
- **Module invariants**: `review.py` writes nothing; the host owns every mutation. `graphics.py` never fetches, reads files, decodes, or waits on a terminal reply; the host hands it finished PNG or RGBA bytes. Images are off by default; only the host turns on `configure_images(auto=True)`.
- **Theme overrides**: hosts pick a preset (`preset=...` or `VIR_TUI_THEME`) or remap color pairs and box glyphs through `configure_theme(preset=..., color_pairs=..., glyphs=...)` (semantic names, validated); never edit the `_CP_*` ids or glyph defaults for one host's sake.
- **Test story**: run the suite as `PYTHONPATH=src python -m pytest tests/`, plus `ruff check src/ tests/`, `ruff format --check src/ tests/`, and `pyright src/vir_tui/` (matching CI). A bare pytest from the repo root silently imports the stale ambient site-packages install and tests nothing that changed.
- **Version carriers**: `VERSION` and `pyproject.toml` are the only version files (`uv.lock` is not tracked in this zero-dependency repo).

## Release flow

Commit and push verified work (the standing push grant in the global file; force-pushes still need approval), wait for CI to go green, then tag: annotated `vX.Y.Z` at the release commit, message = that release's patchnotes entry verbatim in the repo's `# N.N.N` heading style (`--cleanup=verbatim`; the full tag procedure lives in `~/.zcode/AGENTS.md`). Pushing the tag publishes to PyPI and creates the GitHub Release (`publish.yml`), so released patchnotes entries stay as tagged; do not restyle them later.
