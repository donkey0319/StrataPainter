# Developer and agent docs

Read this page, then open **only** the doc for the area you are changing. Open work is in [STATUS.md](STATUS.md). History of past milestones (T00–T22), research and tutorial audits lives in Git history before commit `e135718`; do not restore it to the tree.

## Code map

Python 3.12 or 3.13, ModernGL (OpenGL 3.3), GLFW, imgui-bundle, numpy. `python run.py` launches the app; `python -m strata` is the CLI.

| Area | Modules (`strata/`) | Doc |
| --- | --- | --- |
| Engine facade (no UI) | `engine/` (`core.py` holds `Engine`; `edits`, `history`, `layerops`, `stroke`, `persistence`, ... are its mixins), `stack/layers.py`, `project/transactions.py`, `project/deltas.py` | [ENGINE_API](ENGINE_API.md), [TRANSACTIONS](TRANSACTIONS.md) |
| App window, panels, commands | `app/` (`window.py` holds `App`; one mixin module per panel or input area), `ui/*`, `paint/viewinput.py` | [PAINTER_UX_IMPLEMENTATION](PAINTER_UX_IMPLEMENTATION.md) |
| GPU helpers, GLSL | `render/gpu.py`, `render/renderer.py`, `render/shaders/` (one module per pipeline stage) | — |
| Compositing, channels | `stack/compositor/`, `stack/channels.py`, `stack/userchannels.py` | [CHANNELS](CHANNELS.md), [SHADER_WORKFLOWS](SHADER_WORKFLOWS.md) |
| Fill materials, presets, library | `material/materials.py`, `material/presets.py`, `material/library.py`, `material/materialpreview.py`, `ui/material.py`, `ui/native.py` (native shelf) | [FILL_MATERIALS](FILL_MATERIALS.md), [BAKE_DISPLAY_LIBRARY](BAKE_DISPLAY_LIBRARY.md) |
| Effects, masks, anchors, graphs | `stack/layers.py`, `stack/compositor/`, `stack/graphs.py`, `ui/effects.py` | [EFFECTS](EFFECTS.md), [PROCEDURAL_IMPORTS](PROCEDURAL_IMPORTS.md) |
| Brushes, painting, tablet | `paint/painter/`, `paint/alphas.py`, `paint/tablet.py` | [BRUSHES](BRUSHES.md) |
| UV-space painting | `ui/uvview.py`, `paint/viewinput.py`, `paint/painter/` | [UV_PAINTING](UV_PAINTING.md) |
| Paths, ribbons, text, warp | `stack/authored.py`, `ui/authored.py` | [AUTHORED_OBJECTS](AUTHORED_OBJECTS.md) |
| Baking | `bake/baker.py`, `bake/bakecontrol.py`, `geometry/meshmap.py`, `geometry/raycast.py` | [BAKE_DISPLAY_LIBRARY](BAKE_DISPLAY_LIBRARY.md), [ADVANCED_BAKING](ADVANCED_BAKING.md) |
| Memory, history, journal | `project/memory.py`, `paint/paintstore.py`, `project/journal.py`, `stack/evaluation.py` | [MEMORY](MEMORY.md), [PAINT_OPERATIONS](PAINT_OPERATIONS.md) |
| UDIM tiles | `udim/tiles.py`, `udim/tilestore.py`, `udim/tilecache.py`, `udim/tilepreview.py`, `udim/tilestroke.py`, `udim/materialtiles/` | [architecture/TILES](architecture/TILES.md) |
| Color, tangents, math, OS services | `core/color.py`, `core/imageio.py`, `core/mathutil.py`, `core/system.py`, `geometry/tangents.py` (+ `geometry/blender_worker.py` for MikkTSpace) | [architecture/COLOR](architecture/COLOR.md) |
| Mesh, reimport, UV prep | `geometry/mesh.py`, `geometry/reimport.py`, `geometry/uvprep.py`, `geometry/unwrap_worker.py` | [MESH_REVISIONS](MESH_REVISIONS.md), [UV_PREPARATION_SCALE](UV_PREPARATION_SCALE.md) |
| Save/load, recovery | `project/projectio.py`, `project/archivecodec.py`, `project/resources.py`, `output/bundleio.py`, `core/parallel.py` | [PERSISTENCE](PERSISTENCE.md) |
| Export | `output/exporter/`, `output/exportsettings.py`, `ui/export.py` | [EXPORT](EXPORT.md) |
| Delivery, batch, extensions | `output/delivery.py`, `output/blender_delivery.py`, `output/offline.py`, `cli.py`, `output/extensions.py` | [DELIVERY](DELIVERY.md), [EXTENSIONS](EXTENSIONS.md) |
| Substance import | `substance/`: `spfile.py`, `qt.py`, `hbo.py`, `assbin.py` decode files; `convert/` builds layers; `importer.py` is the entry point; `replay.py` + `session.py` replay strokes; `apply.py`, `report.py`, `library.py` | [PROCEDURAL_IMPORTS](PROCEDURAL_IMPORTS.md) |
| In-app AI assistant | `ai/` (`tools.py` tool server, `bridge.py`, `mcp.py`, `connect.py`, `providers.py`, `auth.py`), `ui/assistant.py`, `ui/chat_text.py`, `ui/chat_markdown.py` | [AI_ASSISTANT](AI_ASSISTANT.md) |

Package layout: `ai/` assistant bridge and tools · `app/` window and panels (ImGui) · `bake/` mesh-map baking · `core/` colour, math, image IO, OS services · `engine/` headless facade · `geometry/` meshes, tangents, UV prep, reimport · `material/` fill materials, presets, library · `output/` texture export, delivery, extensions · `paint/` brushes, strokes, tablet, view input · `project/` save/load, resources, history, memory · `render/` GPU, renderer, GLSL · `stack/` layers, compositor, channels, graphs, authored objects · `substance/` Painter import · `udim/` tiles · `ui/` panel components. Split packages re-export their public names from `__init__.py`, so `from strata.engine import Engine` and `from strata.output.exporter import export_textures` keep working.

`strata/ai/tools.py` serves ENGINE_API, FILL_MATERIALS, EFFECTS, BRUSHES, UV_PAINTING, CHANNELS, EXPORT, TRANSACTIONS and AI_ASSISTANT to the in-app agent at runtime. Do not rename or delete those files without updating `DOCS` there. Keep them short: every line costs tokens for the in-app agent too.

## Invariants

- `engine/`, project data and rendering never import ImGui. UI calls engine operations; there is no second material pipeline in the UI.
- GPU objects are created, mutated and destroyed on the owning GL thread. Background jobs prepare CPU data and enqueue GPU work.
- Every user edit goes through an undoable transaction (`begin_edit`/`commit_edit`) with dirty-state and cache invalidation. One slider drag is one history entry.
- References use persistent `pid`s, never names or list positions. Copy layer forests with `Engine.clone_layers`.
- Every new editable feature covers serialization, undo, resize, portable save/reopen and export. A data field or reserved shortcut is not a feature.
- Interactive preview and export share one evaluator and one export manifest.
- Built-in channels `C/R/M/H/N/E/O` (color, roughness, metallic, height, normal, emissive, opacity) stay compatible.
- Add actions to the command registry (`ui/commands.py`) so menus, shortcuts and Ctrl+K search share them.
- Mesh arrays (`positions`, `uvs`, `indices`, ...) are replaced, never edited in place. `Mesh.bounds`, `mesh_revision` and `GPUMesh.cells` (per-dab scissor culling) cache by array identity.
- Strata runs on Windows, macOS and Linux. Only `core/system.py` tests the OS or uses OS-only APIs (process flags and termination, file locks, opening folders, install and Documents folders, executable names, path rules). Other modules call its helpers; a platform-only feature such as Windows Ink pen pressure lives in its own backend with a documented fallback elsewhere. `tools/verify.py` (os portability) enforces this.
- Per-frame paths stay cheap: no layer serialisation, shader-source generation or full-texture CPU work per frame or per dab. Asset thumbnails use `MaterialPreviews.texture(..., token=)` with staggered revalidation.
- The viewport pick buffer is lazy: `Engine.update_view` only *requests* it (`Renderer.request_pick`), keyed by mesh, view matrix, size and set visibility (never cached with displacement). It is drawn when something reads `pick_info`/`pick_fbo`/`pick_pos`/`pick_uv`, and a repeated single-pixel read of an unchanged buffer costs no GPU read-back. Code that draws the pick buffer for another view calls `render_pick` directly; that supersedes the request and invalidates the key.
- The window's ImGui backend is `ui/imgui_backend.py` (GLFW input, ModernGL drawing; the app never imports PyOpenGL). It draws into the bound framebuffer and leaves blending and the scissor disabled, so every pass must set the blend, depth and cull state it needs.
- During a stroke, `Compositor.composite(region=)` re-evaluates only the stroke's changed texels (dilation and normals widened by their reach) and must match a full composite bit for bit. It runs only when every layer from the stroke's root upward uses effects in `REGION_CONTENT_EFFECTS`/`REGION_MASK_EFFECTS`. Add a new effect there only if its shader is strictly per-texel; anything that samples neighbours (blur, bevel, graphs, anchors, authored shapes) stays out and takes the full path.
- A property edit marks its set dirty only from the edited layer's top-level root (`TextureSet.mark_dirty_from`); `Engine.update` then resumes from the accumulator snapshot at or below that root. Any other `dirty = True` recomposites everything, so code that changes layers some other way stays correct without extra work. Anchors disable resuming.
- `Compositor` caches each layer's final mask (`stack/compositor/maskcache.py`), keyed on every input the mask passes read. Only stacks of parameter-driven effects are cached: painted masks, paint effects, images, graphs, anchors and user channels always re-evaluate. A new mask effect kind joins `CACHEABLE_MASK_EFFECTS` only if its output depends on nothing but its params, the bakes, the mesh and the mask below. `python -m verification.compositor` checks both caches against fresh composites bit for bit.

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
| 10 | Advanced bake settings (pairing, cage, supersampling, corrections) |
| 11 | Native graphs, import reports |
| 12 | Authored objects, warp/decal projection |
| 13 | User channels, shader workflows |
| 14 | Saved export settings |
| 15 | Mask anchor, bevel, outline, distort, tiles, scratches, highpass mask effects; generator micro normals or height source |
| 16 | Final authored coverage capture |

## Other docs

- [FEATURE_MAP.md](FEATURE_MAP.md): feature → entry modules, doc, focused check, evidence. Start here.
- [GOLDEN_FEATURE.md](GOLDEN_FEATURE.md): the reference shape (texture export) and checklist for a new editable feature.
- [STATUS.md](STATUS.md): what is done, open gaps, backlog.
- [TESTING.md](TESTING.md): environment, check scripts, known failures, release gates.
- [YOUTUBE_PIPELINE.md](YOUTUBE_PIPELINE.md) and [YOUTUBE_FEATURE_TRACKER.md](YOUTUBE_FEATURE_TRACKER.md): video-driven work.
- [MEMORY.md](MEMORY.md) is about GPU memory budgets, not agent memory.
