# Feature map

Start here when a request names a user-facing feature. Find the row, read only
that row's doc, open the entry modules, and run the focused check before and
after the change. Finish with `python tools/verify.py` (add `--lanes gpu ui`
when the row says GPU/UI evidence). Check scripts live in the local, ignored
`tests/`; if one is missing, build a small fixture and note the gap
(see [TESTING.md](TESTING.md)).

| Feature | Start here (`strata/`) | Doc | Focused check | Evidence to show |
| --- | --- | --- | --- | --- |
| Paint / erase / smudge / clone, brush settings, tablet pressure | `painter.py`, `alphas.py`, `tablet.py`, `ui/brushpreview.py` | [BRUSHES.md](BRUSHES.md) | `tests/brush_check.py` | Stroke screenshot; known low-flow baseline unchanged |
| Layers, folders, masks, generators, effects, anchors | `layers.py`, `compositor.py`, `graphs.py`, `ui/effects.py` | [EFFECTS.md](EFFECTS.md) | `tests/effects_check.py` | Layer-stack screenshot; undo/redo of the edit |
| Fill layers and fill materials, projection mapping | `materials.py`, `presets.py`, `library.py`, `ui/material.py` | [FILL_MATERIALS.md](FILL_MATERIALS.md) | `tests/material_check.py` | Viewport screenshot at two projection settings |
| Baking mesh maps (AO, curvature, normal, position) | `baker.py`, `bakecontrol.py`, `meshmap.py`, `ui/bake.py` | [BAKE_DISPLAY_LIBRARY.md](BAKE_DISPLAY_LIBRARY.md), [ADVANCED_BAKING.md](ADVANCED_BAKING.md) | `tests/bake_controls_check.py`, `tests/advanced_bake_check.py`, `tests/bake_ui_check.py` | Baked-map channel screenshots |
| 2D UV view painting | `ui/uvview.py`, `viewinput.py`, `painter.py` | [UV_PAINTING.md](UV_PAINTING.md) | `tests/uv_check.py` | 3D+2D split screenshot showing the same stroke |
| Paths, ribbons, text labels, warp/decal objects | `authored.py`, `ui/authored.py` | [AUTHORED_OBJECTS.md](AUTHORED_OBJECTS.md) | `tests/authored_check.py` | Screenshot plus save/reopen of the object |
| Channels, user scalar channels, shader workflows | `channels.py`, `userchannels.py`, `ui/channels.py` | [CHANNELS.md](CHANNELS.md), [SHADER_WORKFLOWS.md](SHADER_WORKFLOWS.md) | `tests/channel_check.py`, `tests/user_channels_check.py` | Channel-display screenshot; export containing the channel |
| UDIM tiles, material tiles | `tiles.py`, `tilestore.py`, `tilecache.py`, `materialtiles.py`, `ui/tiles.py` | [architecture/TILES.md](architecture/TILES.md) | `tests/tiles_check.py`, `tests/material_tiles_check.py` | Per-tile export filenames |
| Save / open / autosave recovery / portable project | `projectio.py`, `resources.py`, `bundleio.py`, `ui/project.py` | [PERSISTENCE.md](PERSISTENCE.md) | `tests/persistence_check.py`, `tests/project_ui_check.py` | Save, reopen, screenshot matches; old-version file still opens |
| Undo / redo, edit transactions | `transactions.py`, `deltas.py`, `journal.py` | [TRANSACTIONS.md](TRANSACTIONS.md) | `tests/transactions_check.py`, `tests/transaction_ui_check.py` | One drag = one history entry |
| Export textures (templates, packing, manifest) | `exporter.py`, `exportsettings.py`, `ui/export.py` | [EXPORT.md](EXPORT.md) | `tests/export_check.py` | Manifest preview equals written files |
| Deliver mesh/materials, batch, extensions | `delivery.py`, `offline.py`, `cli.py`, `extensions.py`, `ui/delivery.py` | [DELIVERY.md](DELIVERY.md), [EXTENSIONS.md](EXTENSIONS.md) | `tests/delivery_check.py` | Bundle/GLB opens in the target tool |
| Import Substance Painter files and assets | `substance/convert.py`, `substance/replay.py`, `ui/imports.py` | [PROCEDURAL_IMPORTS.md](PROCEDURAL_IMPORTS.md) | `tests/procedural_import_check.py`, `tests/substance_check.py` | Import report; approximated items listed, not hidden |
| Mesh import, reimport, UV preparation | `mesh.py`, `reimport.py`, `uvprep.py`, `ui/reimport.py` | [MESH_REVISIONS.md](MESH_REVISIONS.md), [UV_PREPARATION_SCALE.md](UV_PREPARATION_SCALE.md) | `tests/identity_check.py` | Reimport keeps paint; identity report |
| In-app AI assistant (Codex / Claude Code, MCP) | `ai_tools.py`, `ai_bridge.py`, `ai_mcp.py`, `ui/assistant.py` | [AI_ASSISTANT.md](AI_ASSISTANT.md) | `tests/ui_smoke.py` | Viewport image the agent checked |
| Window, panels, menus, shortcuts, command search | `app.py`, `ui/commands.py`, `ui/theme.py` | [PAINTER_UX_IMPLEMENTATION.md](PAINTER_UX_IMPLEMENTATION.md) | `tests/ui_smoke.py`, `tests/ui_logic_check.py` | Screenshot of the changed panel |
| Memory budgets, paint history limits | `memory.py`, `paintstore.py`, `evaluation.py`, `ui/memory.py` | [MEMORY.md](MEMORY.md), [PAINT_OPERATIONS.md](PAINT_OPERATIONS.md) | `tests/memory_check.py` | Budget numbers before/after |
| Anything cross-cutting | `engine.py` (grep, do not read whole) | [ENGINE_API.md](ENGINE_API.md) | `tests/feature_check.py`, `tests/headless_check.py` | Broad suite summary; baseline failure unchanged |

New editable feature? Follow [GOLDEN_FEATURE.md](GOLDEN_FEATURE.md) instead of
inventing a layout. Open work and known limits stay in [STATUS.md](STATUS.md);
this map only routes to code, docs and checks.
