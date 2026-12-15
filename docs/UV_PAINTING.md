# UV-space painting (T08)

F3 opens the 2D view; F1 shows split views and F4 swaps their sides. Left-drag
paints the active texture set. Middle-drag pans and the wheel zooms. Viewport >
UV wireframe toggles the active set's wire overlay. All display modes (`DISPLAY_MODES`)
include their corresponding channels or mesh-map diagnostics; Material is a flat
base-color inspection in 2D rather than a lit surface. The cursor uses the same
coordinate mapping and size calculation as brush evaluation.

Alt+left rotates around the pointer; Alt+Shift+left snaps to orthogonal angles.
Alt+middle or Ctrl+Alt+left pans; Alt+right zooms. The wheel also zooms around the
pointer. Ctrl+right adjusts brush size/hardness, Ctrl+left flow/angle, and
Shift+right rotates the environment. A right-click opens quick brush properties;
the existing right-drag pan remains available. View rotation is shared by rendering,
wireframe, picking, clone sampling, stencil/projection and native stroke replay.
Reset 2D view or Frame UV tiles clears rotation. Shift-click draws a straight UV
stroke from the previous UV stroke on the same target; Ctrl+Shift-click snaps it.

Paint, erase, base masks, independent mask paint, quick masks, seven-channel
projection, stencil placement, clone and smudge use the existing engine painter
and undo/storage/compositor/export pipeline. Hold V and click a UV island to set
the separate UV clone source; source coordinates remain valid when offscreen.
S + left/middle/right drag rotates/moves/scales projection or stencil placement
relative to the originating pane. Pressure and deterministic seeds apply in both
views. Changes are immediately visible in the other view.

Native UV strokes always align in texture space and ignore 3D backface/occlusion
tests. Screen size stays fixed in framebuffer pixels; UV size stays fixed in UV
units; object size converts using the hit triangle's scalar world-per-UV scale
(an approximation for stretched UVs). Object mirror/radial symmetry, polygon fill
and Shift straight-line/resume shortcuts currently use the 3D view; the UI explains
these limits. Brush spacing, angle following, alpha and jitter remain supported.

Only the active set's covered UV pixels can receive paint. Empty/outside-tile
background does not start a stroke or add history. Leaving islands/panes breaks
the input path, so reentry does not bridge a sampled gap. Overlapping or mirrored
islands intentionally share the same texture pixels; each dab evaluates once per
texel rather than accumulating once per overlapping triangle. For object sizing,
the first containing triangle in active-set order supplies scale provenance.

## Engine/input API

`strata/paint/viewinput.py` has CPU-only `ViewInput` (logical window coordinates to local
framebuffer pixels) and `UVMapping` (framebuffer pixels to UV, shared by rendering,
input, cursor and evaluation). All use bottom-left local pixel coordinates.

- `pick_uv(uv)` returns an active-set sample or None.
- `begin_uv_stroke(uv, mapping, pressure=1., seed=None)` starts an ordinary engine
  stroke targeting the current layer/mask/effect/quick mask; returns False on an
  invalid target or unsupported UV tool configuration.
- `stroke_uv_to(uv, pressure=1., mapping=None)` feeds the native UV path. An optional
  updated mapping keeps live view changes consistent. Use `end_stroke()` normally.
- `uv_brush_radius(tri, mapping, brush=None)` gives UV-space radius.
- `set_uv_clone_source(uv)` validates/sets the UV source; `uv_tool_reason()` explains
  unsupported configuration. Changing sets/projects clears the UV clone source.

Native 3D `begin_stroke/stroke_to` remain backward compatible. View provenance is
live only; persistent operation journals and resolution-aware replay remain T12.
Painted results use existing raster storage. No schema change: ordinary projects
remain v3 and independent mask-paint projects remain v4.

## Tiles and limits

Keep native UV and native 3D stroke coordinates distinct (journal and reimport depend on it). Main 2D and 3D views support live tiled paint, erase, masks and projection as one undo action with frozen brush settings and cancellation; viewport tile maps are capped at 512 px. Tiled clone, smudge and quick mask are rejected. See [tiles](architecture/TILES.md).
