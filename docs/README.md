# Developer and agent docs

Read this page, then open **only** the doc for the area you are changing. Open work is in [STATUS.md](STATUS.md). History of past milestones (T00–T22), research and tutorial audits lives in Git history before commit `e135718`; do not restore it to the tree.

## Code map

Python 3.12 or 3.13, ModernGL (OpenGL 3.3), GLFW, imgui-bundle, numpy. `python run.py` launches the app; `python -m strata` is the CLI.

| Area | Modules (`strata/`) | Doc |
| --- | --- | --- |
| Engine facade (no UI) | `engine.py`, `layers.py`, `transactions.py`, `deltas.py` | [ENGINE_API](ENGINE_API.md), [TRANSACTIONS](TRANSACTIONS.md) |
| App window, panels, commands | `app.py` (large; grep, don't read whole), `ui/*`, `viewinput.py` | [PAINTER_UX_IMPLEMENTATION](PAINTER_UX_IMPLEMENTATION.md) |
| GLSL | `shaders.py` | — |
| Compositing, channels | `compositor.py`, `channels.py`, `userchannels.py` | [CHANNELS](CHANNELS.md), [SHADER_WORKFLOWS](SHADER_WORKFLOWS.md) |
| Fill materials, presets, library | `materials.py`, `presets.py`, `library.py`, `materialpreview.py` | [FILL_MATERIALS](FILL_MATERIALS.md), [BAKE_DISPLAY_LIBRARY](BAKE_DISPLAY_LIBRARY.md) |
| Effects, masks, anchors, graphs | `layers.py`, `compositor.py`, `graphs.py`, `ui/effects.py` | [EFFECTS](EFFECTS.md), [PROCEDURAL_IMPORTS](PROCEDURAL_IMPORTS.md) |
| Brushes, painting, tablet | `painter.py`, `alphas.py`, `tablet.py` | [BRUSHES](BRUSHES.md) |
| UV-space painting | `ui/uvview.py`, `viewinput.py`, `painter.py` | [UV_PAINTING](UV_PAINTING.md) |
| Paths, ribbons, text, warp | `authored.py`, `ui/authored.py` | [AUTHORED_OBJECTS](AUTHORED_OBJECTS.md) |
| Baking | `baker.py`, `bakecontrol.py`, `meshmap.py`, `raycast.py` | [BAKE_DISPLAY_LIBRARY](BAKE_DISPLAY_LIBRARY.md), [ADVANCED_BAKING](ADVANCED_BAKING.md) |
| Memory, history, journal | `memory.py`, `paintstore.py`, `journal.py`, `evaluation.py` | [MEMORY](MEMORY.md), [PAINT_OPERATIONS](PAINT_OPERATIONS.md) |
| UDIM tiles | `tiles.py`, `tilestore.py`, `tilecache.py`, `tilepreview.py`, `tilestroke.py`, `materialtiles.py` | [architecture/TILES](architecture/TILES.md) |
| Color, tangents | `color.py`, `tangents.py`, `imageio.py` | [architecture/COLOR](architecture/COLOR.md) |
| Mesh, reimport, UV prep | `mesh.py`, `reimport.py`, `uvprep.py`, `unwrap_worker.py` | [MESH_REVISIONS](MESH_REVISIONS.md), [UV_PREPARATION_SCALE](UV_PREPARATION_SCALE.md) |
| Save/load, recovery | `projectio.py`, `resources.py`, `bundleio.py` | [PERSISTENCE](PERSISTENCE.md) |
| Export | `exporter.py`, `exportsettings.py`, `ui/export.py` | [EXPORT](EXPORT.md) |
| Delivery, batch, extensions | `delivery.py`, `blender_*.py`, `offline.py`, `cli.py`, `extensions.py` | [DELIVERY](DELIVERY.md), [EXTENSIONS](EXTENSIONS.md) |
| Substance import | `substance/` (`convert.py` is the converter) | [PROCEDURAL_IMPORTS](PROCEDURAL_IMPORTS.md) |
| In-app AI assistant | `ai_*.py`, `ui/assistant.py` | [AI_ASSISTANT](AI_ASSISTANT.md) |

`strata/ai_tools.py` serves ENGINE_API, FILL_MATERIALS, EFFECTS, BRUSHES, UV_PAINTING, CHANNELS, EXPORT, TRANSACTIONS and AI_ASSISTANT to the in-app agent at runtime. Do not rename or delete those files without updating `DOCS` there. Keep them short: every line costs tokens for the in-app agent too.

## Invariants

- `engine.py`, project data and rendering never import ImGui. UI calls engine operations; there is no second material pipeline in the UI.
- GPU objects are created, mutated and destroyed on the owning GL thread. Background jobs prepare CPU data and enqueue GPU work.
- Every user edit goes through an undoable transaction (`begin_edit`/`commit_edit`) with dirty-state and cache invalidation. One slider drag is one history entry.
- References use persistent `pid`s, never names or list positions. Copy layer forests with `Engine.clone_layers`.
- Every new editable feature covers serialization, undo, resize, portable save/reopen and export. A data field or reserved shortcut is not a feature.
- Interactive preview and export share one evaluator and one export manifest.
- Built-in channels `C/R/M/H/N/E/O` (color, roughness, metallic, height, normal, emissive, opacity) stay compatible.
- Add actions to the command registry (`ui/commands.py`) so menus, shortcuts and Ctrl+K search share them.
- Mesh arrays (`positions`, `uvs`, `indices`, ...) are replaced, never edited in place. `Mesh.bounds`, `mesh_revision` and `GPUMesh.cells` (per-dab scissor culling) cache by array identity.
- Per-frame paths stay cheap: no layer serialisation, shader-source generation or full-texture CPU work per frame or per dab. Asset thumbnails use `MaterialPreviews.texture(..., token=)` with staggered revalidation.
- During a stroke, `Compositor.composite(region=)` re-evaluates only the stroke's changed texels (dilation and normals widened by their reach) and must match a full composite bit for bit. It runs only when every layer from the stroke's root upward uses effects in `REGION_CONTENT_EFFECTS`/`REGION_MASK_EFFECTS`. Add a new effect there only if its shader is strictly per-texel; anything that samples neighbours (blur, bevel, graphs, anchors, authored shapes) stays out and takes the full path.

## Project format versions

`projectio.VERSION` is 16. Saves use the lowest version their features need; readers accept v1–v16.

| v | Feature that requires it |
| --- | --- |
| 3 | Portable resources, persistent IDs |
| 4 | Independent mask-paint effects |
| 5 | Raster resolution differing from set resolution |
| 6 | Managed (OCIO) color settings |
| 7 | Native paint journal |
| 8 | Physical projection repeat |
| 9 | Material UDIM tiles |
| 10 | Advanced bake settings |
| 11 | Native graphs, import reports |
| 12 | Authored objects, warp/decal projection |
| 13 | User channels, shader workflows |
| 14 | Saved export settings |
| 15 | Mask anchors, bevel, micro normals |
| 16 | Final authored coverage capture |

## Other docs

- [FEATURE_MAP.md](FEATURE_MAP.md): feature → entry modules, doc, focused check, evidence. Start here.
- [GOLDEN_FEATURE.md](GOLDEN_FEATURE.md): the reference shape (texture export) and checklist for a new editable feature.
- [STATUS.md](STATUS.md): what is done, open gaps, backlog.
- [TESTING.md](TESTING.md): environment, check scripts, known failures, release gates.
- [YOUTUBE_PIPELINE.md](YOUTUBE_PIPELINE.md) and [YOUTUBE_FEATURE_TRACKER.md](YOUTUBE_FEATURE_TRACKER.md): video-driven work.
- [MEMORY.md](MEMORY.md) is about GPU memory budgets, not agent memory.
