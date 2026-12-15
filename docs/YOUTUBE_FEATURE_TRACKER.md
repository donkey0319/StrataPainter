# YouTube feature tracker

One row per processed video and one row per ticket. Full frame logs of the first audits are in Git history before `e135718` (`docs/HELMET_EFFECT_AUDIT.md`, `docs/YOUTUBE_WORKFLOW_AUDIT.md`, `docs/WEATHERED_CAR_IMPLEMENTATION_HANDOFF.md`, `docs/GRENADE_TUTORIAL_RECONSTRUCTION.md`). Open them only when resuming that exact video. New reports go to `docs/videos/<video-id>.md`; keep them short (timestamped operations, tickets, acceptance checks).

## Videos

| Video ID | Source | Tickets | State |
| --- | --- | --- | --- |
| uxxliJba8m0 | Cryptic Visionary, beginner grenade | SP-TUT-01 | Reconstructed with an original replacement mesh (`examples/grenade_mesh.py`); save and replay fixes merged |
| GvjfkhCW3aM | J Hill, helmet (3:19:27) | H1–H6 | Implemented; qualification notes below |
| 3zgD-wwANCs, exE0-1ftNeE, nrNDxkm2zGY | Stitching, wear, outlines, ribbons | E1–E6 | Implemented; qualification notes below |
| d9hHn1Dk0us | ProductionCrate, weathered car (1:02:53) | C1–C8 | C1–C2 done, C5 partial, C3–C4 and C6–C8 open |

No row has finished the full desktop acceptance sequence. Check the code before re-implementing.

## E and H tickets

| ID | Implemented | Remaining |
| --- | --- | --- |
| E1 | Snap inside picked triangle (UV/3D), UV preview, Shift angle steps | Interactive zoom/seam checks; no 3D hover preview |
| E2 | Shape selector, Duplicate as outline (keeps anchors/profiles) | Outline copies single-tile only |
| E3 | Height/mask anchor with strength independent of micro normals | Normal + moving height stamps on a flat bake |
| E4 | Per-point insert/remove/smooth | Verify reference updates through UI history |
| E5 | Font on ribbon, caption/stretch/alignment at render resolution | Portable font replacement, high-res export |
| E6 | Motif fit, end margins, round/cut joins, start/end/corner alphas | Orientation on an L, spacing on curves; fit is per segment |
| H1 | Outline, directional bevel, Distort (image + noise, blur, tiling) | Linked three-layer paint, image replacement |
| H2 | Seeded scratches (≤128/repeat), tile grids (pyramid/rect/image) | Image rotation/flip, high-res knurl |
| H3 | Multi-input Mask Editor and Legacy Mask Builder recipes | Independent frequency bands, light highlight controls |
| H4 | Mask search in Assets; scratch/cloud/spot/leak/wipe/fingerprint sources | Desktop drops, independent edits |
| H5 | Sticker, Grained Leather, Woven Cloth; 4 interior warp offsets; lighting histogram | Dirt/interior drag/histogram in desktop; RGB bins pool components |
| H6 | Preview height AO; metal peak floor in albedo validation (both default off) | Visor transmission |

## Weathered car tickets (d9hHn1Dk0us)

| ID | State | Spec / remaining |
| --- | --- | --- |
| C1 | Done | Signed Highpass, radius 0–32 px. Remaining: old archive, cross-tile edges. |
| C2 | Done | Painted Steel Damage and Paintable Hole groups with persistent mask refs. Remaining: erasure, duplicate groups, history, separate Alpha/Height exports. |
| C3 | Open | UV Border Distance generator (`mesh.Topology`, `bake/baker.py`, `layers.GENERATORS`, `ui/effects.py`). Use **unpadded** UV boundaries; interior edges match on both geometry and UV endpoints, so diagonals and tile cuts are not borders. Cache per mesh revision/UV/set/tile/resolution. Controls: Distance, Smoothness, Balance, Contrast, Invert (uncovered stays black). Accept: flat two-triangle pane shows an 8 px rim with no diagonal; UV split appears; islands 1 texel apart do not merge; stable across camera and reopen. |
| C4 | Open | Rust-run generator (`shaders.genValue`, `stack/compositor/`, `ui/effects.py`). Seed from curvature/AO/noise; flow along gravity projected on the surface from baked position and a chosen up axis, never texture V. Controls: seed, coverage, contrast, spread, intensity, length, direction; add a Rust Drips smart mask. Accept: two panels with UVs rotated 90° drip the same physical direction; intensity 0 keeps local rust; seed reproduces after reload. |
| C5 | Partial | Rust Ground, Gun Edges, Rust, Dirt Ground masks plus metal/rubber/glass/visor examples exist (`material/presets.py`). Open: cross-set copy, Rust Drips (needs C4), group Sharpen (in `compositor._group` run content filters on composed channels after children, then merge through group mask; keep fast path), full Steel Painted Scraped Dirty stack. Accept: two loads at different resolutions stay independent. |
| C6 | Open | Weld bead on ribbon (`stack/authored.py`, `ui/authored.py`): overlapping crescent beads with raised center in Height and separate heat tint in Base Color; width, spacing, colors, roughness, border spread/opacity editable. Accept: halving spacing adds beads without widening border; border opacity 0 leaves Height identical; moving a point after reopen leaves no old pixels. |
| C7 | Open | Bake options (`baker.BakeSettings`, `bakecontrol.validate_settings`, `ui/bake.py`): explicit curvature source (mesh, normal map, combined) usable without a high mesh; AO scope All/Same mesh name (default All, persisted in provenance, thickness unchanged); per-set output size not overwritten silently. |
| C8 | Open | Regression checks: island polygon fill in split view leaves rim unchanged; Alt+Q twice restores visibility; lamp emits, glass opacity independent of body after reopen; copy "Blender (Principled BSDF)" export template, remove Height, verify six outputs at two sizes while the stock template keeps seven rows. |
