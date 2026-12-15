# Golden feature: how a new feature is built here

Copy the shape of texture export; do not invent a new layout. Export is the
reference because every layer is separate and checkable:

| Layer | Export example | Rule it demonstrates |
| --- | --- | --- |
| Data + validation | `strata/output/exportsettings.py` (`validate`) | Saved data is bounded and inert: loading validates and never writes files or touches the GPU. |
| Engine operation | `strata/output/exporter/` (`build_export_manifest`, `write_export_manifest`) | Preview and execution share one manifest, so what the user sees is exactly what happens. No ImGui below the UI. |
| UI | `strata/ui/export.py` (`ExportUI`) | Panels live in `strata/ui/`; `strata/app/` only wires them in. Cancel commits nothing. |
| Persistence | Project format v14 in `strata/project/projectio.py` | A format version is spent only when a feature needs it; saves use the lowest version that fits, readers accept v1 to current. |
| Contract doc | [EXPORT.md](EXPORT.md) | One doc states behavior, limits and what is approximated. No silent approximations. |
| Check | `tests/export_check.py` | One focused local check proves the feature; `python tools/verify.py` is the final gate. |

## Checklist for a new editable feature

1. Route first: add a row to [FEATURE_MAP.md](FEATURE_MAP.md) (entry modules,
   doc, focused check, evidence) in the same change that adds the feature.
2. Data before UI: a bounded, validated data shape with persistent `pid`
   references, never names or list positions.
3. Engine operation with no ImGui import; interactive preview and export use
   the same evaluator/manifest. No second pipeline in the UI.
4. Every edit goes through an undoable transaction (`begin_edit`/`commit_edit`)
   with dirty-state and cache invalidation; one slider drag is one history entry.
5. UI in `strata/ui/<panel>.py`. When touching a panel still inside a
   `strata/app/` mixin, extract it if the move is bounded; do not grow those mixins.
6. Actions go in the command registry (`strata/ui/commands.py`; entries are
   added in `strata/app/command_table.py`) so menus,
   shortcuts and Ctrl+K search share them.
7. Cover serialization, undo, texture-set resize, portable save/reopen and
   export. A data field or a reserved shortcut is not a feature.
8. Per-frame paths stay cheap: no layer serialisation, shader-source generation
   or full-texture CPU work per frame or per dab. GPU objects live on the
   owning GL thread; background jobs prepare CPU data and enqueue GPU work.
9. Write or extend the one area doc (contract and limits), then prove it:
   focused check, screenshot for UI, save/reopen for data, and a green
   `python tools/verify.py` before claiming done.

If a step cannot be met, say so in the area doc and in [STATUS.md](STATUS.md)
as an explicit limit instead of shipping a silent approximation.
