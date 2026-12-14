# YouTube feature tracker

The [weathered car handoff](WEATHERED_CAR_IMPLEMENTATION_HANDOFF.md) tracks proposed C1–C8 separately. Its tickets include additions and regression checks against the E and H work below.

Use the IDs from [workflow audit](YOUTUBE_WORKFLOW_AUDIT.md) (061ca75) and
[helmet audit](HELMET_EFFECT_AUDIT.md) (c578718). Update these rows when new
evidence arrives. Check the implemented column before starting another edit.
All rows have code. None has completed the full desktop acceptance sequence.

| ID | Implemented | Remaining work or qualification |
| --- | --- | --- |
| E1 | Snap within the picked triangle in UV or 3D. UV preview and Shift angle steps. | Verify zoom, seam placement and moves interactively. No 3D hover preview. |
| E2 | Shape selector and Duplicate as outline. Closed region copy retains anchors and profiles. Undo and redo checked. | Single tile only for outline copies. Verify triangle export and invalid conversions in UI. |
| E3 | Height or mask anchor and strength independent of micro normals. Linked output, zero strength and missing/cyclic diagnostics checked. | Verify simultaneous normal and moving height stamps on a flat bake. |
| E4 | Insert after, Remove and Smooth per point. Four samples round a corner. Older points stay sharp. | Smoothing changed GPU coverage. Verify reference updates through UI history. |
| E5 | Select a font and apply it to a ribbon. Caption, stretch and alignment use the font atlas at render resolution. | Caption edits changed pixels. Check portable font replacement and higher resolution export. |
| E6 | Fit whole motifs, reserve end margins, choose round or cut joins and attach start, end and corner alpha images. | End and corner coverage checked. Check orientation on an L and spacing on curves. Fit operates per sampled segment. |
| H1 | Outline, directional bevel and Distort with image and noise weights, image blur and tiling. Reuses mask anchors. | Placement and blur checked. Verify linked three-layer paint and image replacement. Blur affects image only. |
| H2 | Seeded quadratic scratches and rectangular tile grids with pyramid, rectangle and image patterns. | Check image rotation, flip and high resolution knurl. Scratches capped at 128 per repeat. |
| H3 | Multi-input Mask Editor and Legacy Mask Builder recipes. Two disabled independent fills, generator rows, blur and levels. | Wear bands use separate thresholds on one curvature map. Independent spatial frequency bands and dedicated light highlight controls remain open. |
| H4 | Search Masks in Assets or append from Mask effects. Two editable recipes plus procedural scratch, cloud, spot, leak, wipe and fingerprint sources. | Factory identity and rendered sources checked. Verify desktop drops and independent edits. |
| H5 | Linked Sticker, Grained Leather and Woven Cloth alongside Dusty Rubber. Four interior offsets in Warp corner. Lighting histogram refreshes on channel choice or Refresh. | Moving backing changed border. Verify dirt, interior drag and histogram in desktop. RGB bins pool components. |
| H6 | Lighting has preview height AO and a linear peak floor for metals in 3D albedo validation. Both default off. | AO changed viewport and packed export bytes remained identical. Verify metal thresholds visually. Visor transmission remains unqualified. |

Local regression on 2026-12-14 used the project Python environment, standalone
OpenGL and a 128 px sphere. The combined portable save reopened with identical
scratch mask bytes. This does not establish tutorial parity. The local tests
directory was absent. The known low-flow baseline was not rerun.

## Weathered car follow-up

[ProductionCrate handoff](WEATHERED_CAR_IMPLEMENTATION_HANDOFF.md) arrived in
1292cb5 during the first implementation pass. Track it separately from H and E.

| ID | Implemented | Remaining work or qualification |
| --- | --- | --- |
| C1 | Signed Highpass, radius 0–32 px. GPU square at 64 and 128 px passed neutral tolerance, polarity, wider radius, zero radius, bypass and zero opacity. Invalid radii rejected. | Blur samples one texture only. Check an older archive and cross-tile edges. |
| C2 | Painted Steel Damage and Paintable Hole insert single-tile groups with a selected paint source, persistent mask references and independent rim filters. Cutout alpha survived portable reopen. | Exercise erasure, duplicate groups, history and separate Alpha and Height exports. |
| C3 | Open | Compute UV border distance from geometry and unpadded UVs. Outline cannot infer seams. |
| C4 | Open | Project gravity onto the mesh for rust runs. The Leak pattern is UV based. |
| C5 | Partial. Rust Ground, Gun Edges, Rust and Dirt Ground masks rendered. Added metal, dry rubber, dirty glass and visor examples. | Cross-set copying, directional drips, group sharpening and full stacked material remain open. Glass uses opacity. |
| C6 | Existing editable ribbon and point controls | Weld bead profile and independent heat tint remain open. |
| C7 | Open | Separate curvature sources, AO name scope and per-set bake checks. |
| C8 | Open | Run the car-specific selection, visibility, emission, glass and export checks. |
