"""App: Properties panel (brush, fill, layer, mask)."""
from __future__ import annotations

import math
import os
import numpy as np
from imgui_bundle import imgui
from ..stack.channels import CHANNEL_DESCRIPTORS
from ..stack.layers import BLEND_MODES, GENERATORS, HEIGHT_BLEND, STENCIL_TILING, SYMMETRY
from ..paint.painter import TOOL_CLONE, TOOL_PAINT, TOOL_PROJECTION, TOOL_SMUDGE
from ..ui.theme import (ACCENT, ICON, V2, V4,
                       WARN_COL, col32)
from ..ui.brushpreview import BrushPreview
from ..project.resources import BUILTIN_ALPHAS
from ..stack.layers import ALIGNMENTS
try:
    from imgui_bundle import portable_file_dialogs as pfd
except Exception:  # pragma: no cover
    pfd = None
from .common import FILL_MODES, _tip, _ellipsize, SIZE_SPACE_UI


class PropertiesPanelMixin:
    # --- Properties -----------------------------------------------------------
    def properties_panel(self):
        if self.workspace_mode == "bake":
            self.bake_ui.workspace()
            return
        eng, b = self.engine, self.engine.brush
        lay = eng.layer
        s = self.ui_scale
        crumb = self._editing_context()
        imgui.text_disabled(_ellipsize(crumb, imgui.get_content_region_avail().x))
        _tip(crumb)
        imgui.text_wrapped("Writes: " + self._writing_channels())
        n_sel = len(self.sel_uids)
        if n_sel > 1:
            imgui.text_colored(V4(*ACCENT, 1), f"{n_sel} layers selected: layer settings apply to all")
        imgui.set_next_item_width(-1)
        _, self.prop_filter = imgui.input_text_with_hint("##pfilter", f"{ICON.search}  Search properties", self.prop_filter)
        self._flt = self.prop_filter.strip().lower()
        imgui.begin_child("##props")
        brush_rel = (lay is None or lay.kind == "paint" or b.target in (1, 2) or self.poly_fill
                     or b.tool != TOOL_PAINT)
        if lay is None:
            imgui.push_text_wrap_pos(0)
            imgui.text_colored(V4(*WARN_COL, 1), "No layer selected. Add a paint layer (Layer Stack, first button) "
                                                 "or double-click a material in Assets.")
            imgui.pop_text_wrap_pos()
        if lay is not None and lay.kind == "fill" and b.target == 0:
            self._props_fill(lay)
        if b.target == 1 and lay is not None:
            self._props_mask_paint()
        if brush_rel:
            self._props_brush()
            if b.target == 0 and (lay is None or lay.kind == "paint"):
                self._props_brush_material()
        if lay is not None:
            self._props_layer(lay)
            self._props_mask(lay)
            self.effects_ui.draw(lay)
        if self._flt and not imgui.is_any_item_hovered() and imgui.get_cursor_pos_y() < 30 * s:
            imgui.text_disabled("No property matches.")
        imgui.end_child()

    def _load_image(self, title):
        if pfd is None:
            self.msg("File dialogs unavailable")
            return ""
        r = pfd.open_file(title, "", ["Images", "*.png *.jpg *.jpeg *.tga *.tif *.tiff *.exr *.hdr *.bmp *.webp"]).result()
        return r[0] if r else ""

    def _load_mesh_file(self, title):
        if pfd is None:
            self.msg("Native file dialog is unavailable.")
            return ""
        result = pfd.open_file(title, "", ["Meshes", "*.obj *.fbx *.gltf *.glb *.ply *.stl"]).result()
        return result[0] if result else ""

    def _load_native_file(self):
        if pfd is None:
            return ""
        result = pfd.open_file("Native asset", "", ["Strata assets", "*.ssmat *.ssmask *.sbrush *.json"]).result()
        return result[0] if result else ""

    def _props_brush(self):
        e, b = self.engine, self.engine.brush
        labels = ["Tool", "Fill mode", "Size", "Hardness", "Flow", "Spacing", "Angle", "Grain", "Grain scale",
                  "Strength", "Clone source", "Lazy mouse", "Symmetry", "Axis", "Copies", "Size space",
                  "Alpha", "Invert alpha", "Stroke opacity", "Alignment", "Backface angle", "Follow angle",
                  "Size jitter", "Flow jitter", "Angle jitter", "Position jitter", "Pressure size", "Pressure flow",
                  "Minimum size", "Minimum flow", "Jitter seed", "Symmetry center", "Tablet input", "2D alignment"]
        if self._section("Brush", labels):
            tools = [("Paint", "tool.paint"), ("Eraser", "tool.erase"), ("Projection", "tool.projection"),
                     ("Polygon fill", "tool.fill"), ("Smudge", "tool.smudge"), ("Clone (relative)", "tool.clone"),
                     ("Clone (absolute)", "tool.clone_abs")]
            if self._row("Tool", "1 Paint, 2 Eraser, 3 Projection, 4 Polygon fill, 5 Smudge, 6 Clone"):
                cur = next((i for i, (_, c) in enumerate(tools) if self.reg[c].checked()), 0)
                ch, v = imgui.combo("##tool", cur, [f"{n}   ({self.reg.shortcut(c)})" for n, c in tools])
                if ch:
                    self.reg.run(tools[v][1], self.msg)
            if not self.poly_fill:
                self._draw_brush_preview()
            if self.poly_fill:
                if self._row("Fill mode", "What one click fills"):
                    _, self.fill_mode = imgui.combo("##fillmode", self.fill_mode, FILL_MODES)
                if e.ts.tiles is not None:
                    imgui.text_wrapped(f"Tiled fill rasterizes this paint target at {e.res}px. Later resizing resamples it.")
            else:
                if self._row("Size space", "World: the brush covers the same area of the mesh at any zoom\n"
                                           "Screen: the brush keeps the same size on screen\n"
                                           "UV: the brush covers the same area of the texture"):
                    names = [n for n, *_ in SIZE_SPACE_UI]
                    ch, v = imgui.combo("##sizespace", int(b.size_space), names)
                    if ch:
                        self._set_size_space(v)
                _, why, slo, shi, sfmt = self.bsize.spec
                self.p_slider("Size", self.bsize, "value", slo, shi, sfmt, log=True,
                              tip=f"Size in {why}\n[ ]  or  Ctrl+Right drag")
                self.p_slider("Hardness", b, "hardness", tip="Ctrl+Right drag vertically")
                self.p_slider("Flow", b, "flow", tip="Ctrl+Left drag")
                self.p_slider("Spacing", b, "spacing", 0.02, 1.0, tip="Distance between dabs, relative to size")
                self._advanced_brush()
                self.p_slider("Angle", b, "angle", 0.0, 360.0, "%.0f deg", tip="Ctrl+Left drag vertically")
                self.p_slider("Grain", b, "grain", tip="Breaks the dab up with noise")
                if b.grain > 0:
                    self.p_slider("Grain scale", b, "grain_scale", 2, 200, "%.0f", log=True)
                if b.tool == TOOL_SMUDGE:
                    self.p_slider("Strength", b, "smudge_strength", tip="How far paint is dragged")
                if b.tool == TOOL_CLONE and self._row("Clone source", "Hold V and click on the model"):
                    imgui.text_disabled("set  (V + click to move it)" if e.clone_source is not None or e.clone_uv_source is not None else "V + click to set")
            if self._row("Lazy mouse", "D toggles. 0 = off"):
                ch, v = imgui.slider_float("##lazy", float(b.lazy), 0, 200, "%.0f px" if b.lazy else "off")
                if ch:
                    b.lazy = v
            self.p_combo("Symmetry", b, "symmetry", SYMMETRY, dirty=False, tip="L toggles")
            if b.symmetry:
                if self._row("Axis"):
                    b.sym_axis = self._seg("p_axis", ["X", "Y", "Z"], int(b.sym_axis) % 3, None,
                                           (imgui.get_content_region_avail().x - 2) / 3)
                if b.symmetry == 2 and self._row("Copies"):
                    _, b.radial_count = imgui.slider_int("##radial", int(b.radial_count), 2, 32)
                if self._row("Symmetry center", "Center in normalized object coordinates"):
                    ch, v = imgui.input_float3("##symcenter", b.sym_center)
                    if ch and all(math.isfinite(x) for x in v):
                        b.sym_center = list(v)
            self._end_section()
        labels = ["Stencil image", "Ignore stencil", "Tiling"]
        if self._section("Stencil", labels, default_open=bool(b.stencil)):
            if self._row("Stencil image", "Masks the brush through a screen-space image. Place it with S + mouse."):
                bw = (imgui.get_content_region_avail().x - 2) / 2
                if imgui.button("Load..." if not b.stencil else os.path.basename(b.stencil)[:18], V2(bw, 0)):
                    p = self._load_image("Stencil image")
                    if p:
                        b.stencil, b.stencil_enabled = p, True
                        b.stencil_xform = [0.5, 0.5, 1.0, 0.0]
                imgui.same_line(0, 2)
                imgui.begin_disabled(not b.stencil)
                if imgui.button("Clear##st", V2(-1, 0)):
                    b.stencil = None
                imgui.end_disabled()
            if b.stencil:
                if self._row("Ignore stencil", "N"):
                    ch, v = imgui.checkbox("##ign", not b.stencil_enabled)
                    if ch:
                        b.stencil_enabled = not v
                self.p_combo("Tiling", b, "stencil_tiling", STENCIL_TILING, dirty=False)
                imgui.text_disabled("S + Left drag rotate, Middle move, Right scale")
            self._end_section()
        if b.tool == TOOL_PROJECTION and not self.poly_fill:
            if self._section("Projection", [c.value_label + " image" for c in CHANNEL_DESCRIPTORS] + ["Tiling"]):
                for channel in CHANNEL_DESCRIPTORS:
                    if not self._row(channel.value_label + " image", "Screen projection. Place it with S + mouse."):
                        continue
                    imgui.push_id("projection_" + channel.key)
                    cur = b.proj_maps.get(channel.key)
                    if imgui.button(os.path.basename(cur)[:18] if cur else "Load..."):
                        p = self._load_image(channel.value_label + " projection")
                        if p:
                            try:
                                e.resources.texture(p, channel.resource_kind)
                                b.proj_maps = {**b.proj_maps, channel.key: p}
                                b.enabled[channel.index] = True
                            except Exception as error:
                                self.msg(f"Projection image failed: {error}")
                    imgui.same_line()
                    if imgui.button("Clear##pj"):
                        b.proj_maps.pop(channel.key, None)
                    imgui.pop_id()
                self.p_combo("Tiling", b, "proj_tiling", STENCIL_TILING, dirty=False)
                imgui.text_disabled("S + Left drag rotate, Middle move, Right scale")
                self._end_section()

    def _advanced_brush(self):
        b = self.engine.brush
        if self._row("Alpha", "Round, built-in shape, or an image file"):
            choices = ["Round"] + BUILTIN_ALPHAS + ["Image..."]
            name = (b.alpha or "").removeprefix("builtin:")
            cur = BUILTIN_ALPHAS.index(name) + 1 if name in BUILTIN_ALPHAS else (len(choices) - 1 if b.alpha else 0)
            ch, v = imgui.combo("##alpha", cur, choices)
            if ch:
                if v == len(choices) - 1:
                    path = self._load_image("Brush alpha")
                    if path:
                        try:
                            self.engine.resources.alpha(path)
                            b.alpha = path
                        except Exception as error:
                            self.msg(f"Alpha image failed: {error}")
                else:
                    b.alpha = "builtin:" + choices[v] if v else None
            if b.alpha and cur == len(choices) - 1:
                imgui.text_disabled(os.path.basename(b.alpha))
        self.p_check("Invert alpha", b, "alpha_invert", dirty=False)
        if b.tool in (TOOL_SMUDGE, TOOL_CLONE):
            if self._row("Stroke opacity"):
                imgui.text_wrapped("Use Flow for clone/smudge; stroke opacity applies to paint/projection.")
        else:
            self.p_slider("Stroke opacity", b, "stroke_opacity")
        if self._row("2D alignment"):
            imgui.text_wrapped("UV strokes align in texture space. Object symmetry and polygon fill use 3D.")
        self.p_combo("Alignment", b, "alignment", ALIGNMENTS, dirty=False, tip="3D alignment; 2D strokes always align in UV space")
        self.p_slider("Backface angle", b, "backface", 1, 180, "%.0f deg",
                      tip="Paint up to this angle from the view at full brush strength. Use 90° for all front-facing surfaces.")
        self.p_check("Follow angle", b, "follow_path", dirty=False)
        for label, attr in (("Size jitter", "size_jitter"), ("Flow jitter", "flow_jitter"),
                            ("Angle jitter", "angle_jitter"), ("Position jitter", "pos_jitter")):
            self.p_slider(label, b, attr)
        if self._row("Jitter seed", "Same seed and samples reproduce the same jitter; frozen at stroke start"):
            ch, value = imgui.input_int("##seed", int(b.seed))
            if ch:
                b.seed = value % (2 ** 31)
        self.p_check("Pressure size", b, "pressure_size", dirty=False)
        self.p_slider("Minimum size", b, "min_size", tip="Size fraction at zero pressure")
        self.p_check("Pressure flow", b, "pressure_flow", dirty=False)
        self.p_slider("Minimum flow", b, "min_flow", tip="Flow fraction at zero pressure")
        if self._row("Tablet input"):
            imgui.text_wrapped(self.tablet.status)
            imgui.text_disabled(f"{self.tablet.source}: {self.tablet.pressure:.2f}")

    def _draw_brush_preview(self):
        if not hasattr(self, "brush_preview"):
            self.brush_preview = BrushPreview()
        try:
            texture = self.brush_preview.update(self.engine)
        except (OSError, ValueError, MemoryError) as error:
            imgui.text_disabled("Brush preview unavailable")
            _tip(str(error))
            return
        width = max(1, min(imgui.get_content_region_avail().x, self.brush_preview.SIZE * self.ui_scale))
        crop = self.brush_preview.CROP
        imgui.image(imgui.ImTextureRef(texture.glo), V2(width, width * (1 - 2 * crop)),
                    V2(0, 1 - crop), V2(1, crop))
        _tip("Brush tip and sample stroke on a flat surface, with rising pressure. "
             "Preview size is fitted to this panel.")

    def _props_brush_material(self):
        b = self.engine.brush
        labels = ["Preview", "Channels"] + [channel.value_label for channel in CHANNEL_DESCRIPTORS]
        if not self._section("Material (brush)", labels):
            return
        if self._row("Preview"):
            size = min(64 * self.ui_scale, imgui.get_content_region_avail().x)
            if size > 0:
                p = imgui.get_cursor_screen_pos()
                imgui.dummy(V2(size, size))
                draw = imgui.get_window_draw_list()
                center = V2(p.x + size / 2, p.y + size / 2)
                draw.add_circle_filled(center, size / 2, col32(*b.color))
                # Paint a soft specular spot inside the flat swatch.
                light = V2(center.x, center.y - size * 0.17)
                roughness = float(np.clip(b.rough, 0, 1))
                metallic = float(np.clip(b.metal, 0, 1))
                spread = size * (0.08 + 0.23 * roughness)
                strength = 0.92 - 0.53 * roughness
                reflection = [1 - metallic * 0.65 * (1 - value) for value in b.color]
                for ring in range(16, 0, -1):
                    fraction = ring / 16
                    amount = strength * (1 - fraction * fraction) ** 2
                    color = [base + (lit - base) * amount for base, lit in zip(b.color, reflection)]
                    draw.add_circle_filled(light, spread * fraction, col32(*color))
        self.p_channels("Channels", b, False, tip="Which channels the brush paints")
        self._material_channels(b, dirty=False, brush_maps=True)
        self._end_section()

    def _brush_map_button(self, brush, channel, width):
        key = channel.key
        path = brush.maps.get(key)
        imgui.push_id("brush_map_" + key)
        if imgui.button("Replace..." if path else "Load...", V2(width, 0)):
            replacement = self._load_image(channel.value_label + " brush map")
            if replacement:
                try:
                    self.engine.resources.texture(replacement, channel.resource_kind)
                    brush.maps = {**brush.maps, key: replacement}
                    brush.enabled[channel.index] = True
                except Exception as error:
                    self.msg(f"Brush map failed: {error}")
        if path:
            _tip(path + "\nRight-click to clear the map.")
            if imgui.begin_popup_context_item():
                if imgui.menu_item_simple("Clear map"):
                    brush.maps = {k: value for k, value in brush.maps.items() if k != key}
                imgui.end_popup()
        else:
            _tip("Load " + channel.value_label.lower() + " brush map")
        imgui.pop_id()

    def _material_channels(self, obj, dirty, brush_maps=False):
        for channel in CHANNEL_DESCRIPTORS:
            tip = channel.semantic
            if channel.key == "H":
                tip = "0.5 = flat, above 0.5 raised, below carved"
            elif channel.key == "N":
                tip = "Encoded tangent-space normal: (0.5, 0.5, 1) is flat"
            elif channel.key == "O":
                tip = "Opacity channel value; layer opacity controls the whole layer separately"
            if not self._row(channel.value_label, tip):
                continue
            if brush_maps:
                style = imgui.get_style()
                button_width = imgui.calc_text_size("Replace...").x + 2 * style.frame_padding.x
                value_width = max(imgui.get_frame_height(), imgui.get_content_region_avail().x
                                  - button_width - style.item_spacing.x)
                imgui.set_next_item_width(value_width)
                value_x = imgui.get_cursor_pos_x()
            imgui.begin_disabled(bool(getattr(obj, "maps", {}).get(channel.key)))
            if channel.value_components == 3:
                self.p_color(channel.value_label, obj, channel.attribute, dirty=dirty, tip=tip, in_row=True)
            else:
                self.p_slider(channel.value_label, obj, channel.attribute, dirty=dirty, tip=tip, in_row=True)
            imgui.end_disabled()
            if brush_maps:
                imgui.same_line()
                imgui.set_cursor_pos_x(value_x + value_width + style.item_spacing.x)
                self._brush_map_button(obj, channel, button_width)

    def _props_mask_paint(self):
        b = self.engine.brush
        if not self._section("Mask painting", ["Paint value"]):
            return
        if self._row("Paint value", "X swaps white and black"):
            v = self._seg("p_mval", ["White (show)", "Black (hide)"], 0 if b.mask_value > 0.5 else 1,
                          ["Reveal the layer  (X)", "Hide the layer  (X)"], (imgui.get_content_region_avail().x - 1) / 2)
            b.mask_value = 1.0 if v == 0 else 0.0
        self._end_section()

    def _props_fill(self, lay):
        labels = [channel.value_label for channel in CHANNEL_DESCRIPTORS]
        if self._section("Fill material", labels):
            self._material_channels(lay, dirty=True)
            self._end_section()
            if lay.maps:
                imgui.text_wrapped("Bitmap maps override matching constants. Clear a bitmap slot to edit its constant.")
        labels = ["Color / rough noise", "Height noise", "Noise scale", "Random seed"]
        if self._section("Variation", labels):
            self.p_slider("Color / rough noise", lay, "variation", dirty=True)
            self.p_slider("Height noise", lay, "bump", dirty=True)
            self.p_slider("Noise scale", lay, "var_scale", 0.1, 20, dirty=True, log=True)
            if self._row("Random seed"):
                if imgui.button("New seed", V2(-1, 0)):
                    import random
                    self._edit_properties("Randomize material", [(lay, {"seed": random.random()})])
            self._end_section()

        self.material_ui.draw(lay)

    def _props_layer(self, lay):
        eng = self.engine
        labels = ["Name", "Blend", "Opacity", "Height blend", "Channels", "Painting"]
        if not self._section("Layer", labels):
            self.material_ui.channel_blending(lay)
            return
        if self._row("Name", "Double-click the layer to rename it in place"):
            ch, name = imgui.input_text("##name", lay.name)
            self._edit_value("Rename layer", lay, "name", name, ch, continuous=True)
        self.p_combo("Blend", lay, "blend", BLEND_MODES, multi=True)
        self.p_slider("Opacity", lay, "opacity", dirty=True, multi=True)
        self.p_combo("Height blend", lay, "hblend", HEIGHT_BLEND, multi=True,
                     tip="Normal replaces height; Add stacks it on top of the layers below")
        self.p_channels("Channels", lay, True, multi=True, tip="Which channels this layer affects")
        if lay.kind == "paint" and self._row("Painting"):
            if imgui.button("Clear painting", V2(-1, 0)):
                eng.clear_paint()
        self._end_section()
        self.material_ui.channel_blending(lay)

    def _props_mask(self, lay):
        eng = self.engine
        g = lay.gen
        labels = ["Painted mask", "Generator", "Level", "Softness", "Noise breakup", "Noise scale", "Invert", "Preview"]
        if not self._section("Mask", labels):
            return
        if self._row("Painted mask", "A paintable black/white mask. Combines with the generator."):
            bw = (imgui.get_content_region_avail().x - 2) / 3
            if not lay.has_mask:
                if imgui.button("Add white", V2(bw * 1.5, 0)):
                    eng.add_mask(1.0)
                imgui.same_line(0, 2)
                if imgui.button("Add black", V2(-1, 0)):
                    eng.add_mask(0.0)
            else:
                if imgui.button("Fill white", V2(bw, 0)):
                    eng.fill_mask(1.0)
                imgui.same_line(0, 1)
                if imgui.button("Fill black", V2(bw, 0)):
                    eng.fill_mask(0.0)
                imgui.same_line(0, 1)
                if imgui.button("Remove", V2(-1, 0)):
                    eng.remove_mask()
        self.p_combo("Generator", g, "kind", GENERATORS,
                     tip="Procedural mask from the baked mesh maps. Also: drag one from Assets.")
        if g.kind:
            self.p_slider("Level", g, "level", dirty=True)
            self.p_slider("Softness", g, "softness", 0.0, 0.5, dirty=True)
            if g.kind != 6:
                self.p_slider("Noise breakup", g, "noise_amount", 0.0, 1.5, dirty=True)
            self.p_slider("Noise scale", g, "noise_scale", 0.1, 10, dirty=True, log=True)
            self.p_check("Invert", g, "invert")
        if self._row("Preview"):
            on = eng.renderer.mode == 6
            if imgui.button("Back to material view" if on else "Show mask in viewport", V2(-1, 0)):
                eng.renderer.mode, eng.dirty = (0 if on else 6), True
        self._end_section()
