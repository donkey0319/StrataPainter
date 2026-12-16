# Feature map

Start here when a request names a user-facing feature. Find the row, read only
that row's doc, open the entry modules, and run the focused check before and
after the change. Finish with `python tools/verify.py` (add `--lanes gpu ui`
when the row says GPU/UI evidence). Check scripts live in the local, ignored
`tests/`; if one is missing, build a small fixture and note the gap
(see [TESTING.md](TESTING.md)).

| Feature | Start here (`strata/`) | Doc | Focused check | Evidence to show |
| --- | --- | --- | --- | --- |
| Paint / erase / smudge / clone, brush settings, tablet pressure | `paint/painter/`, `paint/alphas.py`, `paint/tablet.py`, `ui/brushpreview.py` | [BRUSHES.md](BRUSHES.md) | `tests/brush_check.py` | Stroke screenshot; known low-flow baseline unchanged |
| Layers, folders, masks, generators, effects, anchors | `stack/layers.py`, `stack/compositor/`, `stack/graphs.py`, `ui/effects.py` | [EFFECTS.md](EFFECTS.md) | `tests/effects_check.py`, `python -m verification.compositor` | Layer-stack screenshot; undo/redo of the edit |
| Fill layers and fill materials, projection mapping | `material/materials.py`, `material/presets.py`, `material/library.py`, `ui/material.py` | [FILL_MATERIALS.md](FILL_MATERIALS.md) | `tests/material_check.py` | Viewport screenshot at two projection settings |
| Baking mesh maps (AO, curvature, normal, position) | `bake/baker.py`, `bake/bakecontrol.py`, `geometry/meshmap.py`, `ui/bake.py` | [BAKE_DISPLAY_LIBRARY.md](BAKE_DISPLAY_LIBRARY.md), [ADVANCED_BAKING.md](ADVANCED_BAKING.md) | `tests/bake_controls_check.py`, `tests/advanced_bake_check.py`, `tests/bake_ui_check.py` | Baked-map channel screenshots |
| 2D UV view painting | `ui/uvview.py`, `paint/viewinput.py`, `paint/painter/` | [UV_PAINTING.md](UV_PAINTING.md) | `tests/uv_check.py` | 3D+2D split screenshot showing the same stroke |
| Paths, ribbons, text labels, warp/decal objects | `stack/authored.py`, `ui/authored.py` | [AUTHORED_OBJECTS.md](AUTHORED_OBJECTS.md) | `tests/authored_check.py` | Screenshot plus save/reopen of the object |
| Channels, user scalar channels, shader workflows | `stack/channels.py`, `stack/userchannels.py`, `ui/channels.py` | [CHANNELS.md](CHANNELS.md), [SHADER_WORKFLOWS.md](SHADER_WORKFLOWS.md) | `tests/channel_check.py`, `tests/user_channels_check.py` | Channel-display screenshot; export containing the channel |
| UDIM tiles, material tiles | `udim/tiles.py`, `udim/tilestore.py`, `udim/tilecache.py`, `udim/materialtiles/`, `ui/tiles.py` | [architecture/TILES.md](architecture/TILES.md) | `tests/tiles_check.py`, `tests/material_tiles_check.py` | Per-tile export filenames |
| Save / open / autosave recovery / portable project | `project/projectio.py`, `project/archivecodec.py`, `project/resources.py`, `output/bundleio.py`, `ui/project.py` | [PERSISTENCE.md](PERSISTENCE.md) | `python -m verification.archive [--project P --budget 1.0]`, `tests/persistence_check.py`, `tests/project_ui_check.py` | Save, reopen, screenshot matches; old-version file still opens |
| Undo / redo, edit transactions | `project/transactions.py`, `project/deltas.py`, `project/journal.py` | [TRANSACTIONS.md](TRANSACTIONS.md) | `tests/transactions_check.py`, `tests/transaction_ui_check.py` | One drag = one history entry |
| Export textures (templates, packing, manifest) | `output/exporter/`, `output/exportsettings.py`, `ui/export.py` | [EXPORT.md](EXPORT.md) | `tests/export_check.py` | Manifest preview equals written files |
| Deliver mesh/materials, batch, extensions | `output/delivery.py`, `output/offline.py`, `cli.py`, `output/extensions.py`, `ui/delivery.py` | [DELIVERY.md](DELIVERY.md), [EXTENSIONS.md](EXTENSIONS.md) | `tests/delivery_check.py` | Bundle/GLB opens in the target tool |
| Import Substance Painter files and assets | `substance/convert/`, `substance/replay.py`, `ui/imports.py` | [PROCEDURAL_IMPORTS.md](PROCEDURAL_IMPORTS.md) | `tests/procedural_import_check.py`, `tests/substance_check.py` | Import report; approximated items listed, not hidden |
| Mesh import, reimport, UV preparation | `geometry/mesh.py`, `geometry/reimport.py`, `geometry/uvprep.py`, `ui/reimport.py` | [MESH_REVISIONS.md](MESH_REVISIONS.md), [UV_PREPARATION_SCALE.md](UV_PREPARATION_SCALE.md) | `tests/identity_check.py` | Reimport keeps paint; identity report |
| Desktop CLI and app control | `cli.py`, `ai/control.py`, `ai/desktop.py`, `ai/operations.py`, `ai/painting.py`, `ui/desktop_control.py` | [AI_ASSISTANT.md](AI_ASSISTANT.md#desktop-cli) | `python -m verification.control` | Shell round trip and full UI command coverage |
| AI assistant and live CLI (Codex / Claude Code, MCP) | `cli.py`, `ai/live.py`, `ai/tools.py`, `ai/bridge.py`, `ai/mcp.py`, `ai/connect.py`, `ai/auth.py`, `ai/providers.py`, `ui/assistant.py`, `ui/chat_text.py` | [AI_ASSISTANT.md](AI_ASSISTANT.md) | `python -m verification.agent_budget`, `python -m strata live list`, `tests/ui_smoke.py` | Viewport image the agent checked |
| Window, panels, menus, shortcuts, command search | `app/` (shortcuts in `app/command_table.py`), `ui/commands.py`, `ui/theme.py` | [PAINTER_UX_IMPLEMENTATION.md](PAINTER_UX_IMPLEMENTATION.md) | `python -m verification.ui --suite workspace`, `--suite conditional` or `--suite catalog` | Screenshot of the changed panel and full UI coverage report |
| Memory budgets, paint history limits | `project/memory.py`, `paint/paintstore.py`, `stack/evaluation.py`, `ui/memory.py` | [MEMORY.md](MEMORY.md), [PAINT_OPERATIONS.md](PAINT_OPERATIONS.md) | `tests/memory_check.py` | Budget numbers before/after |
| Anything cross-cutting | `engine/` (one mixin module per concern; grep for the method) | [ENGINE_API.md](ENGINE_API.md) | `tests/feature_check.py`, `tests/headless_check.py` | Broad suite summary; baseline failure unchanged |

New editable feature? Follow [GOLDEN_FEATURE.md](GOLDEN_FEATURE.md) instead of
inventing a layout. Open work and known limits stay in [STATUS.md](STATUS.md);
this map only routes to code, docs and checks.
