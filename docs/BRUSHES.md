# Brush controls and pressure input (T07)

Properties > Brush exposes round, built-in and image alphas, alpha inversion,
stroke opacity, camera/tangent-wrap/tangent-planar/UV alignment, backface angle,
angle following, four jitter amounts and a deterministic jitter seed. Pressure
size and flow each have a minimum fraction at zero pressure. Size can use screen
pixels, object size or UV units. Mirror/radial symmetry includes axis, center in
normalized object coordinates, and radial count. Search the Properties panel to
isolate controls. Brush controls are session settings, saved with the project;
they do not add document undo steps. Each resulting stroke is one undo action.

Backface angle sets the maximum angle between the surface normal and the
direction toward the viewer. The default of 90° allows visible front-facing
surfaces to receive the same brush flow, even at shallow angles. Lower values
exclude steeper surfaces entirely. Existing projects retain their saved value.
If an older project skips the top of the cube, set Backface angle to 90° and
repaint the affected area. Previously painted pixels keep their stored opacity.
Use the Base Color view to inspect paint without material lighting.

On the default rounded cube, a GPU check at 60% flow measured 60% center
opacity on the front, side and top. Strokes across both rounded edges retained
the selected color. Custom angle cutoffs passed in perspective and orthographic
views.

Fast drags in 3D and UV views sample the path between frames when movement
exceeds three brush diameters with Lazy Mouse off. Intermediate samples follow
the visible surface and interpolate pressure. A sample on empty space or another
texture set interrupts the path. Both views include the release position.
Unobserved curves between input positions are approximated by straight segments.

Local GPU regression on an RTX 4050 used an 8-pixel brush at 15% spacing with
only two input positions. The 172-pixel 3D drag and 237-pixel UV drag produced
continuous painted centerlines on a sphere. Undo/redo, reentry, synthetic
pressure, simulated mouse release and tiled stroke generation also passed.

Projection has independent load/clear controls for all seven channels. Loading
validates the image before assignment and enables its channel; clearing affects
only that slot. Use the Material (brush) channel toggles to disable a projected
channel. S + left/middle/right drag rotates/moves/scales the shared projection or
stencil placement. Existing stencil, clone-source, smudge and quick-mask controls
remain available. Clone/smudge use Flow for strength; the UI explains that stroke
opacity applies to paint/projection rather than exposing an ineffective slider.

On Windows, `strata/paint/tablet.py` observes Windows Ink `WM_POINTER` pen messages on
the GLFW window. `GetPointerPenInfo` supplies pressure normalized from 0–1024;
the adapter checks the pressure-valid bit and clamps the result. It forwards all
messages to the original window procedure so GLFW retains position/button and
mouse-promotion handling. Ordinary mouse input, focus/capture loss and failed pen
queries restore pressure 1.0. Devices without pressure also use 1.0. The original
window procedure is restored before GLFW shuts down. Capture does no GPU work.
The production viewport forwards captured pressure to both stroke begin and move,
including straight-line/resumed painting. The panel shows adapter/source status.

The adapter uses the latest pressure at the UI frame rate, consistent with current
mouse sampling. It does not preserve every coalesced pen event, tilt, rotation,
barrel-button or eraser-end semantics. Windows Ink must be enabled in the device
driver; legacy WinTab is not implemented. Linux/macOS currently use mouse fallback.
**No physical tablet was available for this qualification.** Installing the native
observer and injecting synthetic pressure do not certify a physical device.

`Engine.begin_stroke(hit, pressure=1.0, info=None, seed=None)` now accepts an optional
seed. With no override it uses saved `Brush.seed` (default 17), independent of undo
history length. `Stroke.seed` records the normalized 32-bit value for the live
stroke. Identical settings, geometry, samples and seed reproduce jitter. Settings,
including the radius calculation, freeze at stroke start. This is not an operation
journal; persistent native replay remains T12. Repeated strokes deliberately use
the same seed until the artist changes it.

No archive version change: older brush dictionaries receive the default seed,
ordinary projects remain v3, and independent mask-paint projects remain v4.
Portable resource packaging already covers image alpha, stencil and projection
paths. Raster results retain their existing undo/save/export behavior.

## Limits

Windows Ink pressure only; Linux/macOS and WinTab use mouse pressure 1.0. Physical tablet hardware is unverified. Keep tablet capture independent of brush evaluation.

## Manual tablet check (not yet run)

Enable Windows Ink. On a paint layer enable Pressure size/flow (min size .1, min flow 0). Light vs firm strokes must differ; the panel shows `pen`, and a mouse immediately reports `mouse` at 1.0. Lift/recontact, leave and refocus the window: no stuck stroke or stale pressure. Then undo/redo, save/reopen, paint and export. Record device/driver versions.
