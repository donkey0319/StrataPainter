# ProductionCrate weathered car • implementation handoff

[Learn EVERYTHING About Substance Painter!](https://www.youtube.com/watch?v=d9hHn1Dk0us) · ProductionCrate · 1:02:53 · December 14, 2026

**Start with C1 and C2.** One painted mask must update a cutout, dent, exposed rim and rust without repainting. A second use of the same Highpass filter lifts chipped paint. C3 and C4 cover dirt on glass and gravity-driven rust. C5–C7 cover library content, editable welds and baking. C8 is an integration check.

Baseline updated to `b074759` during review. Reuse the existing `outline`, `distort`, `scratches`, `tiles`, Multi-input Mask Editor and Legacy Mask Builder. Check [the feature tracker](YOUTUBE_FEATURE_TRACKER.md) before extending them. The [helmet audit](HELMET_EFFECT_AUDIT.md) overlaps C4–C5.

**F** means a sampled player frame. **N** means narration. Times locate the evidence, not always the click. The edit proposals and numerical tests below are StrataPainter design recommendations. They are not claims about Adobe's internal algorithms. No artist project or commercial resources were used.

## Operation log

| Evidence | Observed operation | Current route or gap |
| --- | --- | --- |
| N [1:31](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=91s) · N [6:32](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=392s) · F [6:58](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=418s) | Open an FBX, use the low mesh without a separate high mesh and change the ID source. The artist calls for random colors. | Bake Mesh Maps → Mesh Part and Random exist. Check the no-high curvature route in C7. |
| F [7:36](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=456s) · N [7:44](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=464s) · N [8:01](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=481s) · F [9:55](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=595s) | Demonstrate Only Same Mesh Name, return to Always for contact dirt, choose curvature from normals, then isolate a small secondary panel for a 2K bake. | Global occlusion fits the final car. Name pairing for high-poly transfer does not select AO occluders. C7. |
| N [10:44](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=644s) · F [15:36](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=936s) · N [16:45](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=1005s) | Cycle baked maps. On the rack, a Skin Vegetation layer over Metal Brushed shows Mask Builder – Legacy. Later switch to polished metal. | Mesh map inspection and fill stacks exist. The first preset name is unclear. Do not infer it from the generator. C5. |
| N [18:19](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=1099s) · F [18:31](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=1111s) · F [19:25](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=1165s) · N [21:01](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=1261s) | Apply Rust Ground to Metal Rust, isolate the mask, then adjust Base Color Levels and two texture scales in Mask Editor. | Levels and mask inspection exist. An editable two-texture recipe needs C5. |
| F [22:50](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=1370s) · N [24:37](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=1477s) · F [25:47](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=1547s) | Expand Steel Painted Scraped Dirty. Toggle Base Metal, Paint, Roughness Variation, Dirt and Sharpen. Enable triplanar grunge. Dirt shows Mask Builder and Grunge Leak Small. | Use a group and projected mask fills. Verify sharpening the accumulated result rather than a blank paint layer. C5. |
| N [27:42](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=1662s) · N [27:57](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=1677s) · F [28:16](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=1696s) · N [29:27](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=1767s) · F [29:33](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=1773s) | Apply Metal Rust triplanarly, drop the Gun Edges preset, then subtract Grunge Scratches Rough. Bright bare scratches cross the rusty door. | Projection and Subtract exist. The named mask and pattern need substitutes. C5. |
| F [30:40](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=1840s) · N [31:42](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=1902s) · F [32:07](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=1927s) · F [33:04](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=1984s) · F [34:21](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=2061s) | Invert Rust on Steel Painted Stained. Reference its group mask from Paint Edges. Highpass produces a mid-gray field with two edge lobes. Levels keeps one side. Stamping an atom into the source updates the raised edge. | Mask anchors, independent paint, Levels and Height exist. A neutral-centered Highpass is missing. C1–C2. |
| N [35:09](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=2109s) · F [35:24](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=2124s) · N [36:07](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=2167s) · F [36:39](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=2199s) | Add Rust Drips above paint with Height off. The panel shows MG Dripping Rust (Outdated). Save the folder as a smart material and apply it to another set. | Native smart-material archives exist. The importer groups drip names with dirt. C4–C5 cover direction and independent copies. |
| F [37:37](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=2257s) · N [38:03](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=2283s) · F [39:23](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=2363s) · F [40:00](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=2400s) · N [40:10](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=2410s) | Change shader, add Opacity, hide accessories and put Dust over Glass Film Dirty Mirror. UV Border Distance confines it to the perimeter. Overlay Grunge Wipe Smudgy Heavy and try clouds instead. | Opacity, set visibility and Overlay exist. A UV border field is missing. C3. |
| F [41:33](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=2493s) · N [41:46](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=2506s) · N [42:14](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=2534s) · F [43:15](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=2595s) | Split 3D and UV views, fill the tread island on the rubber mask, tint Glass Visor and set the headlight bulb's emissive color. | Use Polygon Fill in UV island mode, a tinted opacity fill and Emissive. Named glass presets are approximations. C8. |
| N [45:11](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=2711s) · F [46:29](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=2789s) · N [46:40](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=2800s) | Insert a weld below weathering. The blue curve follows a tube. Metal Welding exposes border spread, opacity and metal roughness. Adjust the curve after placing it. | Editable paths exist. A repeated alpha alone cannot reproduce the material profile. C6. |
| N [48:07](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=2887s) · F [48:20](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=2900s) · N [49:02](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=2942s) · F [50:20](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=3020s) | Paint a black mask's Paint row on Hole. Publish it, then drive negative Height through Warp before Blur. The visible Warp intensity is 0.012 with divider 10. | Existing mask anchor, blur and warp routes can approximate the dent. Do not use the displayed value as a texel displacement. C2. |
| F [51:47](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=3107s) · F [52:16](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=3136s) · F [53:32](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=3212s) · N [53:43](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=3223s) · F [54:59](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=3299s) | Inspect a circular high-pass response, invert Levels for the outside rim, repeat at a different width for rust, disable rust Height, then edit the original paint again. | Reuse one live source and three independent consumers. C1–C2. |
| F [56:50](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=3410s) · N [57:03](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=3423s) · F [58:55](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=3535s) | Choose Dirt Ground and copy the dirt layer to other sets. Solo the tiny headlights to judge resolution. | Use a portable material, set visibility and Alt+Q. Re-evaluate destination maps and preserve local scale. C5 and C8. |
| F [59:53](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=3593s) · F [1:00:36](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=3636s) · N [1:01:52](https://www.youtube.com/watch?v=d9hHn1Dk0us&t=3712s) | Select Blender (Principled BSDF), remove displacement from the template globally and connect the car maps in Blender. | The native template calls this row Height. Remove it once in a copy and verify all sets. C8. |

## Implementation tickets

### C1 · P0 · Add a signed Highpass mask filter

**Entry points.** [layers.py](../strata/layers.py) `MASK_EFFECTS` and `Effect`, [ui/effects.py](../strata/ui/effects.py) effect editor, [compositor.py](../strata/compositor.py) `_mask_effect` and `_mask_pass`, [shaders.py](../strata/shaders.py) mask fragment program, [projectio.py](../strata/projectio.py) effect validation.

- Append `highpass` to the mask effect menu. Use an unused shader dispatch value after examining the current table. Preserve every prior identifier. Expose Radius in texture pixels, proposed default 4 and range 0–32, and the existing blend, opacity and bypass controls.
- Follow the blur branch. Keep the incoming scalar mask M intact, blur it into the temporary texture, then sample both once into the alternate output. Compute `clamp(0.5 + M - blur(M, radius), 0, 1)` before applying the row blend and opacity once. Radius zero yields 0.5 at full strength. Bypass returns M. Avoid source and destination aliasing.
- Preserve neutral gray until a later Levels row. Do not replace the operation with Sharpen, Bevel or Outline. They cannot expose both signs for downstream selection. Reject nonfinite and out-of-range values on load. Follow the current project's feature version gate and leave older projects unchanged.

**Acceptance.** Render a centered white square on black. Flat interior and exterior must be 0.5 within 0.002 away from edges. Just inside must exceed 0.5 and just outside must be below it. Increasing radius broadens the response. Verify bypass and zero opacity return the source. Test a second resolution, save/reopen, and an older project without this row. Document any tile-edge limitation.

### C2 · P0 · Reproduce two live damage stacks

**Entry points.** [engine.py](../strata/engine.py) `add_effect`, `set_mask_paint_target` and `add_smart_material`, [layers.py](../strata/layers.py) `bind_anchor_references` and `renew_persistent_ids`, [library.py](../strata/library.py) `save_smart_material` and `load_smart_material`, [presets.py](../strata/presets.py). Use ordinary editable layers. The table is in **evaluation order** from source to result, regardless of how rows are drawn on screen.

| Layer | Enabled channels and intent | Mask rows in evaluation order |
| --- | --- | --- |
| Steel Painted Stained | Existing painted group | Rust pattern → invert → subtractive damage or paint correction → named mask anchor A |
| Paint Edges | Height only, slightly above neutral | Reference A → Highpass → Levels retaining the bright inner side |
| Hole | Opacity only, value zero | Black base → white Paint effect → named mask anchor B |
| Hole Rust | Rust color and roughness, Height off | Reference B → wider Highpass → inverted Levels retaining dark exterior → subtle Warp |
| Hole Metal Edge | Bright metallic exposed rim | Reference B → narrower Highpass → inverted Levels → subtle Warp |
| Hole Dent | Height only, slightly below neutral | Reference B → subtle Warp → Blur |

- Keep the two examples independently usable. Put A and B after the editable source rows. Choose references by persistent ID, never layer name. For an initial levels test map [0.5, 1] to [0, 1] for the inner side. Invert the signal before that remap for the outer side. Choose height relative to StrataPainter's neutral value, not Painter's raw slider.
- Offer the hole stack as one insertable native group with the paint row targeted. Use the current distortion effect if available, otherwise the graph warp approximation. Do not flatten the references or add a special brush engine. Ensure the group's opacity composition allows the cutout to reach the underlying surface.

**Acceptance.** Stamp a circle and a long mark, then erase half of each on B. Alpha, depressed Height, bright metal and outer rust must all follow both edits. Flat background stays untouched. Changing only rust radius must not move the dent. Toggling rust must leave Height unchanged. Insert a second copy and edit only its source. Verify independence after rename, undo/redo and portable reopen. Check the exported Alpha and Height separately before the final Blender export.

### C3 · P1 · Generate dirt by UV border distance

**Entry points.** [mesh.py](../strata/mesh.py) `Topology`, [baker.py](../strata/baker.py) UV coverage, [layers.py](../strata/layers.py) `GENERATORS`, [ui/effects.py](../strata/ui/effects.py) generator controls and [compositor.py](../strata/compositor.py) mask dispatch.

- Append UV Border Distance to the native generator choices. Generate a scalar field from the active set's **unpadded UV boundaries**. Identify shared interior edges by matching both geometry endpoints and UV endpoints. Retain open rims and actual UV splits. A triangle diagonal is not a border. A tile cut through a continuous chart is not a seam.
- Rasterize boundary segments and compute nearest distance inside each island. Cache the field by mesh revision, UV layout, set, tile and resolution. Invalidate on resize, UV changes and replacement. Release it with the owning set. Avoid deriving this from a dilated bake or screen-space outline.
- Expose Distance, Smoothness, Balance, Contrast and Invert. Start with a white rim fading to black. Keep uncovered pixels black even when inverted. Add a Dust preset using this field followed by an Overlay fill with independently adjustable scale. Allow replacing the smudge with cloud noise without rebuilding the border.

**Acceptance.** On a flat pane made of two triangles, a nominal 8 px rim follows the perimeter with no diagonal. Split the UVs and the split becomes visible. Two islands separated by one texel must not merge. Rotate the camera, change the overlay and reopen. Border position must remain fixed. Verify glass opacity underneath is not overwritten by an unintended channel.

### C4 · P1 · Add a directional rust-run generator

**Entry points.** [shaders.py](../strata/shaders.py) `genValue` and mask shader, [compositor.py](../strata/compositor.py) baked map bindings, [ui/effects.py](../strata/ui/effects.py), [substance/convert.py](../strata/substance/convert.py) `_DIRT_NAMES`.

- Seed runs from creases and occlusion using curvature, AO and stable noise. Use baked position with a selectable up axis to orient downward flow. Project gravity onto the surface or trace in object space. Never assume decreasing texture V means down. Keep accumulation near sources and taper the streaks downstream.
- Expose seed, rust coverage, contrast, spread, drip intensity, length and direction. Persist parameters. Do not change existing Dirt / Cavity output. Add a Rust Drips smart mask referencing the new generator. Use a triplanar rust fill with Height disabled.
- Only change importer mapping for recognized drip variants once tested. Keep unsupported controls in the conversion report. Preserve the current fallback for unknown assets.

**Acceptance.** Place the same recessed detail on upright panels with UVs rotated 90 degrees relative to each other. Runs must follow the same physical downward axis on both and stay fixed when orbiting. Intensity zero removes the trail but leaves localized rust. The same seed must reproduce after reload.

### C5 · P1 · Supply editable weathering recipes and cross-set reuse

**Entry points.** Extend [presets.py](../strata/presets.py) `SMART_MASKS`, `SMART_MATERIALS` and `MATERIALS`. Reuse `_mask_editor`, `_worn_paint` and the Cloud, Leak and Wipe source factories. [app.py](../strata/app.py) already populates Assets → Masks and routes double-click and drop through `_append_recipe` to [library.py](../strata/library.py) `apply_smart_mask`. Test saved archives separately through [ui/native.py](../strata/ui/native.py). Do not add another browser.

| Tutorial search term | Proposed native recipe or edit | Verify in the UI |
| --- | --- | --- |
| Rust Ground | Blend low-position bias, cavity grime and two independently scaled breakup textures. End with Levels. | Lower surfaces accumulate more rust. Changing texture 2 leaves texture 1's scale intact. |
| Gun Edges | Use an edge-wear mask with an optional subtractive scratches row. Keep the basic edge result accessible before adding scratches. | Black cuts in the white mask expose the lower steel. Scaling the scratches changes density without moving the edge. |
| Rust | Provide an irregular patch mask with invert, global balance and contrast. | Invert exchanges exposed metal and painted areas. Make the resulting mask available to C2. |
| Rust Drips | Install the C4 recipe independently of Rust Ground. | Searching rust reveals both. Turning off Height on the top rust layer preserves the chipped profile. |
| Dirt Ground | Combine lower-position gradient, AO and cavity response with triplanar grain. | Copy from body to wheel. Dirt follows wheel cavities rather than the original hood UVs. |
| Steel Painted Scraped Dirty | Group base metal, painted wear, roughness variation and dirt with a leak pattern. Apply Sharpen to the composed result. | Toggle each child bottom-up. Roughness variation must not recolor the paint. Sharpen must affect both paint and exposed metal within the group mask. |

In [compositor.py](../strata/compositor.py), `_group` currently processes children and the group mask without running the ordinary content filter chain. For the finishing pass, read the composed channels after the child loop, write to separate buffers and merge through the group mask before returning. Keep the saved backdrop intact. Preserve the existing fast path when there are no enabled filters. Check a nested group, a masked-out region and an unrelated sibling. Expose only supported group filters in the editor.

Include searchable original substitutes for brushed and polished metal, scratched steel, painted stained steel, metal rust, dry rubber, dirty glass and tinted visor. Source patterns should cover rough scratches, small leaks, heavy wiped smudges and clouds. Prefer existing native assets and aliases where the behavior matches. Do not bundle third-party assets or imply an identical commercial material.

**Acceptance.** Create a material from the completed group, load twice at different set resolutions and inspect the children. Every internal reference must resolve to its own copy. Editing one copy leaves the other unchanged. Unavailable external anchors must be diagnosed. Applying a mask, undoing and redoing must preserve any previously painted pixels and the intended replace or append behavior.

### C6 · P2 · Make the weld an editable material stroke

**Entry points.** [authored.py](../strata/authored.py) `path`, `validate`, `coordinates` and `evaluate`, [ui/authored.py](../strata/ui/authored.py) `AuthoredUI.draw`, [shaders.py](../strata/shaders.py) ribbon material sampling. Inspect the current curve implementation before adding any point controls.

- Use a ribbon with longitudinal distance and signed cross-width coordinates. Generate overlapping crescent beads with a raised center and a wider discolored border. Keep width, bead spacing, metal color, metal roughness, border spread and border opacity independently editable. Use Height for the ridge and keep the surrounding tint in Base Color.
- Insert below rust and dirt. Preserve the surface points and seed. Moving a point must resample along the new length. Enter ends placement while retaining editability. If seam crossing is unsupported, offer a split at the seam with a clear message.

**Acceptance.** Place a three-point bend on a tube. Halve spacing and check that bead count increases without widening the border. Set border opacity to zero and verify Height is identical. Move the middle point after reopening and confirm no pixels remain at the original location.

### C7 · P2 · Separate bake options that sound alike

**Entry points.** [baker.py](../strata/baker.py) `BakeSettings`, `Baker._bake`, `_bake_ao` and `_curv_from_normal`, [bakecontrol.py](../strata/bakecontrol.py) `validate_settings`, [ui/bake.py](../strata/ui/bake.py) `BakeUI.workspace` and [app.py](../strata/app.py) bake controls.

- The current normal-detail contribution runs in the high-source branch. Add an explicit curvature source choice for mesh, normal map and existing combined behavior. Make a supplied normal usable without a high mesh. Distinguish a flat tangent normal from geometric curvature. If a required map is absent, explain the fallback before baking. Preserve prior defaults and external-map ownership.
- As a secondary feature, add AO scope All or Same mesh name. Keep All as the default. This is different from low/high source pairing. Restrict the depth pass to the receiving part's name group and accumulate only into its receiver coverage. Keep the common scene transform. Avoid silently changing thickness, which shares the current pass. Persist scope and include it in bake provenance.
- Preserve Mesh Part → Random. Exercise per-set output size independently of the common settings. If a global apply overwrites explicit size overrides, make that reset deliberate and visible.

**Acceptance.** Without a high source, supply a normal with one raised detail and verify a local curvature change. A flat normal must not invent a feature. Position two named pieces close together. All should show contact AO and Same name should remove only the cross-part contribution. Verify thickness is unchanged. Bake one 2K panel beside a 4K body without changing either assignment.

### C8 · Regression checks before adding more UI

- [mesh.py](../strata/mesh.py) `Topology.expand` supports triangle, coplanar polygon, UV island, part and material selection. Exercise [engine.py](../strata/engine.py) `polygon_fill` in split view. A tread island selection must leave the rim unchanged. Hide the rack, then toggle Alt+Q twice and confirm prior visibility returns.
- Verify the lamp emits and glass uses Opacity. Save and reopen with a second opaque material. Opacity changes on the glass must not affect the body. Compare an isolated Alpha export with the painted cutout.
- Copy [exporter.py](../strata/exporter.py) `OUTPUT_TEMPLATES["Blender (Principled BSDF)"]`. In [ui/export.py](../strata/ui/export.py) remove the Height row once from the working template and apply. Expect Base Color, Roughness, Metallic, OpenGL Normal, Emission and Alpha. Verify the preview and files for two different sizes. Reopen the stock template and confirm its seven rows are intact. Blender's material hookup is external.

## Verification boundary

Local CPU checks on the working tree exercised a rounded cube's UV island and part expansion, random mesh-part ID settings round trip, warp and sharpen graph validation, and removal of Height from a copy of the Blender template. An independent five-sample box-blur step gave 0.5 on both plateaus, 0.1 just outside and 0.9 just inside. This only tests the proposed C1 sign convention. No new filter was executed.

The original video was sampled, not replayed continuously. No interactive StrataPainter reproduction, GPU render match or Blender round trip was performed for this document. Keep new tests and evidence local. For each implemented ticket record the tested commit, actual UI path, fixture, expected and observed output, and any remaining approximation here. Preserve the documented low-flow baseline.
