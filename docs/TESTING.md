# Testing

`tests/` and `.artifacts/` are local and git-ignored. Never add them to the index or restore test CI. Public CI (`.github/workflows/checks.yml`) runs ruff, the static gate in `tools/verify.py --static`, source compilation and packaging-recipe parsing; it does not run the local suite. `release.yml` builds on `v*` tags; do not tag.

## Environment

- Use `.venv/Scripts/python.exe` (CPython 3.13, ModernGL). It is based on Windows Store Python and may need approved unsandboxed execution; a launch failure there is an access problem, not missing dependencies.
- GPU/UI checks need an OpenGL 3.3 context. Never report a GPU check as passed if it did not run.
- Write outputs to a fresh task-local folder under `.artifacts/`. Do not touch the user's asset shelf, settings or source assets. Do not install dependencies to run tests.

## Running checks

Start with the one-command gate: `python tools/verify.py` runs the static checks (syntax, import boundaries, doc links, format-version and code-map consistency) and then the local cpu lane when `tests/` is present. `--static` skips the local suite (CI runs this plus ruff, configured in `pyproject.toml`); `--lanes gpu ui` adds those lanes. Nothing is done while verify is red, apart from the known baseline failure below inside the local suite.

The local suite may be partly or wholly absent. Check with `ls tests` first; if a script is missing, build a small fixture and note the missing coverage.

```powershell
.venv/Scripts/python.exe tests/qualify.py --list
.venv/Scripts/python.exe tests/qualify.py --out .artifacts/<new-dir> --lanes cpu --development
.venv/Scripts/python.exe tests/qualify.py --out .artifacts/<new-dir> --only <name> ...
```

Lanes are `cpu gpu ui asset performance` (matrix: `tests/qualification_matrix.json`). Without `--development` the runner uses release semantics and exits nonzero while gates are open.

Per-area scripts follow `tests/<area>_check.py [--gpu OUT]` (engine) and `tests/<area>_ui_check.py OUT` (real desktop window). Areas: export, persistence, project_ui, identity, transactions, transaction_ui, channel, material, effects, brush, uv, bake_controls, bake_ui, advanced_bake, memory, authored, procedural_import, user_channels, delivery, tiles, material_tiles. Broad suites: `feature_check.py OUT --res 256`, `headless_check.py OUT`, `ui_smoke.py OUT`, `ui_logic_check.py`, `substance_check.py [folder]`.

Workflow: one focused check per change, then one final relevant regression pass. Inspect screenshots for changed UI.

## Known baseline failure

`feature_check.py` fails exactly one assertion, `low flow builds up gradually` (summary `101/102 checks passed`, no traceback). Do not weaken assertions or change reference images to hide it. Any other failure, changed summary, crash or timeout is new and must be reported or fixed. The old `ui_logic_check.py` splitter-cursor failure is historical and now passes.
