# Testing

`tests/` and `.artifacts/` are local and git-ignored. Never add them to the index or restore test CI. Public CI (`.github/workflows/checks.yml`) runs ruff and mypy once, the static gate in `tools/verify.py --static` with source compilation and packaging-recipe parsing on the OS/Python matrix, and the tracked UI suite (`python -m verification.ui --suite all`) on Ubuntu under Xvfb with Mesa software OpenGL. The CI UI job gates on scenario outcomes and widget coverage only; its screenshots are uploaded as evidence and are not comparable with GPU references. CI does not run the local `tests/` suite.

`release.yml` reuses `checks.yml` as a required first job, installs from `requirements.txt` with the frozen pins in `packaging/constraints.txt`, builds with PyInstaller and then runs the packaged `Strata --self-check REPORT` (windowless: imports every bundled `strata` module and confirms the Blender scripts and fonts the build ships). It builds without releasing on `workflow_dispatch` and on pull requests that touch packaging or dependencies, and releases only on `v*` tags; do not tag. Files that run inside external Blender (`import bpy`) must be listed in both specs and in `strata/app/selfcheck.py`; `verify.py` enforces this.

## Environment

- Use `.venv/Scripts/python.exe` (the local venv is CPython 3.12 from python.org with ModernGL 5.13; CI covers 3.12 and 3.13). A launch failure under a sandbox is an access problem, not missing dependencies.
- GPU/UI checks need an OpenGL 3.3 context. Never report a GPU check as passed if it did not run.
- Write outputs to a fresh task-local folder under `.artifacts/`. Do not touch the user's asset shelf, settings or source assets. Do not install dependencies to run tests.

## Running checks

The local UI lane runs [the tracked UI suite](../verification/ui/__main__.py) even without `tests/qualify.py`. Run `python -m verification.ui --suite conditional` for conditional controls, or select `catalog` or `workspace` for focused work. Run `python tools/verify.py --lanes gpu ui` for the full gate including scale and interaction checks. The runner uses a hidden OpenGL window and disposable preferences. Provider, picker and optional managed-color UI checks use simulated inputs. For compositor or edit-invalidation changes run `python -m verification.compositor` (incremental composites against fresh ones, bit for bit; `--res 2048 --budget S` also times a top-layer drag). For save/open changes run `python -m verification.archive` (CPU archive codec contracts); add `--project P.strata --budget 1.0` to time a real project's open/save/reopen on the GPU without writing P.

When behavior changes, update the relevant scenarios and every dependent verification script. Use `site_cases` in the run's `report.json` to locate existing coverage. The full run fails for unvisited ImGui call sites and supported commands that never execute. A visit only records execution of a widget call. Assert outcomes separately and review `not_interacted` and `unselected_options` for remaining gaps. Use `python -m verification.ui.compare REFERENCE_DIRECTORY RUN_DIRECTORY` for reviewed screenshot sets.

Start with the one-command gate: `python tools/verify.py` runs the static checks (syntax, import boundaries, doc links, format version, AI doc names, code map, dependency consistency including constraint pins, and Blender data files) and then the local cpu lane when `tests/` is present. `--static` skips the local suite (CI runs this plus ruff and mypy, configured in `pyproject.toml`, with tool versions pinned in `requirements-dev.txt`); `--lanes gpu ui` adds those lanes. Nothing is done while verify is red, apart from the known baseline failure below inside the local suite.

Runtime dependencies in `requirements.txt` carry upper bounds; dev tools are pinned exactly. Release builds install the frozen versions in `packaging/constraints.txt` (taken from the qualified `.venv`; every runtime requirement must be pinned there) and attach each platform's `pip freeze` to the release. Bump bounds or pins only in their own change after local qualification. The mypy gate is incremental: `pyproject.toml` lists the modules it checks, and that list only grows as modules are annotated.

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
