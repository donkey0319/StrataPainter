# Painter-compatible workspace

Interactions modeled on Substance 3D Painter. Remaining gaps are in [STATUS](STATUS.md).

## Artist-facing changes

- New installations start with the split 3D/2D view; saved workspace preferences remain authoritative.
- Mode > Baking / F8 opens nonmodal bake controls in Properties, leaving the canvas available for navigation and existing correction-field painting. F9 returns to Painting. Ctrl+Shift+B retains the existing bake-settings dialog. Per-set pending bake controls survive switching sets within the workspace.
- Properties, the canvas and status identify the active texture set and content/mask target. Properties lists the brush's enabled write channels independently of display inspection. Folder thumbnails now switch between content and mask correctly.
- Layers has an All channels / individual channel selector. Row blend and opacity controls edit the selected channel, including inheritance. Multiple selected layers retain their other channel overrides.
- Content and mask thumbnails indicate attached effects. The selected thumbnail's effects appear below its layer, with selection, enablement and contextual reorder/duplicate/delete controls. Right-click a layer to add a content or mask effect.
- Layer drops preview above/below insertion and folder nesting. A selected forest moves in one native undo action, preserving relative order and preventing cycles. Selecting parent and descendant does not move the descendant twice.
- Native and imported smart-mask drops merge by default; Ctrl-drop replaces their effects. Existing transactional import/library code performs the actual application.
- Hovering a texture-set row, or holding Ctrl+Alt over the model, highlights its geometry. Polygon-fill wireframe is restricted to the active set. Other-set surfaces show a prohibited cursor; starting an ordinary stroke there does not create empty paint history.
- UV navigation supports Alt+left rotation, orthogonal snapped rotation, Alt+middle or Ctrl+Alt+left pan, Alt+right zoom, brush adjustment chords, environment rotation, and right-click quick properties. The initiating button retains gesture ownership after modifiers are released. Wheel zoom is anchored under the pointer.
- Rotation is shared by UV rendering, wireframe, picking, paint uniforms, clone offsets, tile bounds and native stroke provenance. Shift-click and Ctrl+Shift-click draw ordinary/snapped UV straight lines from the previous UV stroke on the same target. Resume connects that endpoint to the next UV stroke through the native stroke path.
- W/E/R select existing fill projection translate/rotate/scale operations; Q shows/finishes projection editing. These drive the existing viewport transform and native undo, rather than reserving nonfunctional commands. General world/object-space gizmos remain separate work.
- Export has Export settings, Output templates and List of exports tabs. The visual template editor supports output add/duplicate/remove, RGB/RGBA/grayscale/component layouts, source selection and source dragging. Apply validates through the shared manifest. The JSON editor remains available for advanced definitions.
- Save settings and successful exports preserve the resolved output configuration in the document. Reopening restores template, folder, format/depth, resolution, padding, map overrides and selected set IDs. Loading settings never exports automatically. Successful/failed writes remain visible in List of exports. Export controls fit the tested 150% and 200% UI scales.
- Theme rules (`ui/theme.py`): amber `WARN_COL` is only for warnings; layer-type tags use neutral or cool colours. Each dialog's main action uses `primary_button`; secondary actions stay neutral. Slider grabs are narrow and dark so the value text on them stays readable. Undocked secondary panels (Display Settings, History, Log, Shortcuts, Settings) draw `floating_frame` (a lighter edge and a shadow) to separate them from the panels underneath.
- Popup/text entry capture prevents viewport editing. Hidden sets, hidden parent folders, disabled masks, missing channel enables and ordinary material painting in Baking mode have explicit explanations.

## Architecture and compatibility

The existing engine, renderer, shader pipeline, ImGui workspace, transaction registry and manifest writer remain in use. No dependency was added.

`Engine.move_layers_to(layers, parent=None, index=None)` moves a forest as one stack action. Its insertion index refers to the destination list before removal of the moving layers. The existing single-layer API retains its original semantics.

`UVMapping.rotation` is an optional angle in radians, defaulting to zero for existing records. Its forward/inverse point and vector transforms are shared by painting and display. Native operation records retain the mapping for replay. Reset/Frame UV tiles clears rotation.

Projects that save export settings use **optional schema v14**. Projects without that configuration retain their existing minimum schema. Current readers accept v1–v16; older Strata releases reject v14 rather than silently dropping the saved configuration. Export settings are bounded, validated, undoable metadata and participate in modified-state tracking. New projects clear them. Portable storage does not change their meaning or trigger filesystem writes on load.

New modules:

- `strata/output/exportsettings.py`: validation of inert export metadata.
- `strata/ui/export.py`: graphical editing over the existing manifest API.
