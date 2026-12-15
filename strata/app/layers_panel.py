"""App: Texture Set list/settings and the Layer Stack panel."""
from __future__ import annotations

from imgui_bundle import imgui
from ..stack.channels import CHANNEL_DESCRIPTORS
from ..stack.layers import BLEND_MODES, GENERATORS, MASK_EFFECTS, CONTENT_EFFECTS
from ..material.presets import SMART_MATERIALS
from ..ui.theme import (ACCENT, FILL_COL, ICON, PAINT_COL, SEL_BG, SEL_BG_SOFT, TEXT_DIM, V2, V4,
                       col32)
try:
    from imgui_bundle import portable_file_dialogs as pfd
except Exception:  # pragma: no cover
    pfd = None
from .common import CHANNEL_MODES, BLEND_SHORT, _tip, _esc_closes, _ellipsize


class LayersPanelMixin:
    # --- Texture sets ---------------------------------------------------------
    def texset_panel(self):
        eng = self.engine
        for i, ts in enumerate(eng.sets):
            if imgui.button((ICON.eye if ts.visible else ICON.eye_off) + f"##ts_visibility_{i}"):
                ts.visible = not ts.visible
            _tip("Hide in 3D scene" if ts.visible else "Show in 3D scene")
            imgui.same_line()
            label = f"{ICON.box}  {ts.name}##ts{i}"
            if imgui.selectable(label, i == eng.active)[0] and i != eng.active:
                eng.set_active(i)
                self.sel_uids, self._last_primary = set(), None
            if imgui.is_item_hovered():
                self._hover_set = i
            if imgui.begin_popup_context_item("##texture_set_menu" + ts.pid):
                if imgui.menu_item("Isolate this texture set", "Alt+Q", self.isolate and i == eng.active)[0]:
                    eng.set_active(i)
                    self.isolate = not self.isolate
                for text, value in (("Show all texture sets", True), ("Hide all texture sets", False)):
                    if imgui.menu_item(text, "", False)[0]:
                        for item in eng.sets:
                            item.visible = value
                        self.isolate = False
                imgui.end_popup()
            _tip("Click to paint this texture set.  Ctrl+Alt+Right click in the viewport picks the set under the cursor.")
            r = f"{ts.res} px"
            imgui.same_line(imgui.get_window_width() - imgui.calc_text_size(r).x - 14 * self.ui_scale)
            imgui.text_disabled(r)
        extra = "  |  isolated (Alt+Q)" if self.isolate else ""
        imgui.text_disabled(f"{len(eng.all_layers())} layers  |  {len(eng.mesh.positions):,} verts{extra}")

    def texset_settings_panel(self):
        eng = self.engine
        self._flt = ""
        if imgui.button("Material tiles..."):
            self.tiles_ui.open = True
        if self._section("Texture set", ["Resolution", "Normal from height"]):
            self.material_ui.texture_set_resolution()
            self.p_slider("Normal from height", eng, "normal_strength", 0.0, 5.0, dirty=True,
                          tip="How strongly the height channel turns into normal-map detail.")
            self._end_section()
        if self._section("Channels", []):
            for channel, i in zip(CHANNEL_DESCRIPTORS, CHANNEL_MODES):
                if self._row(channel.value_label):
                    if imgui.small_button(f"View##ch{i}"):
                        eng.renderer.mode, eng.dirty = i, True
            self._end_section()
        self.bake_ui.mesh_maps()
        if self._section("Mesh maps (baked)", []):
            for name, mode, tip in (("Ambient occlusion", 7, "Drives Dirt / AO generators"),
                                    ("Curvature", 8, "Drives Edge Wear"),
                                    ("World position", None, "Drives Upward Facing / Height Gradient"),
                                    ("World normal", None, ""), ("UV coverage", 9, "Padding / UV checker")):
                if self._row(name, tip):
                    if mode is None:
                        imgui.text_disabled("baked")
                    elif imgui.small_button(f"View##mm{mode}"):
                        eng.renderer.mode, eng.dirty = mode, True
            self._end_section()

    # --- Layer stack ----------------------------------------------------------
    def layers_panel(self):
        eng = self.engine
        s = self.ui_scale
        imgui.set_next_item_width(-1)
        _, self.layer_channel = imgui.combo("##layer_channel", self.layer_channel,
                                          ["All channels"] + [c.value_label for c in CHANNEL_DESCRIPTORS])
        _tip("Inspect blend/opacity for this channel. This does not change brush channel enables or the viewport.")
        self._cmd_btn(ICON.paint, "layer.add_paint")
        imgui.same_line(0, 2)
        self._cmd_btn(ICON.fill, "layer.add_fill")
        imgui.same_line(0, 2)
        self._cmd_btn(ICON.folder, "layer.add_group")
        imgui.same_line(0, 2)
        if self._icon_btn(ICON.smart, "Add smart material..."):
            imgui.open_popup("##smart_pop")
        imgui.same_line(0, 2)
        if self._icon_btn(ICON.mask, "Add mask / mask generator...", eng.layer is not None):
            imgui.open_popup("##mask_pop")
        self._sep_v()
        self._cmd_btn(ICON.copy, "layer.duplicate")
        imgui.same_line(0, 2)
        self._cmd_btn(ICON.up, "layer.up")
        imgui.same_line(0, 2)
        self._cmd_btn(ICON.down, "layer.down")
        imgui.same_line(0, 2)
        self._cmd_btn(ICON.trash, "layer.delete")
        if imgui.begin_popup("##smart_pop"):
            _esc_closes()
            imgui.text_disabled("Smart materials")
            for n in SMART_MATERIALS:
                if imgui.selectable(n, False)[0]:
                    self._add_smart(n)
            imgui.end_popup()
        if imgui.begin_popup("##mask_pop"):
            _esc_closes()
            for cid in ("layer.mask_white", "layer.mask_black", "layer.mask_remove", "layer.mask_toggle"):
                self._menu_cmd(cid)
            imgui.separator()
            imgui.text_disabled("Generator")
            for k in range(1, len(GENERATORS)):
                self._menu_cmd(f"gen.{k}", GENERATORS[k])
            imgui.end_popup()
        n_sel = len(self.sel_uids)
        if n_sel > 1:
            imgui.text_colored(V4(*ACCENT, 1), f"{n_sel} layers selected: Properties edits apply to all")

        imgui.begin_child("##stack", V2(0, 0), imgui.ChildFlags_.borders)
        row_h = round(38 * s)
        ts = row_h - 10 * s
        indent = 16 * s
        dl = imgui.get_window_draw_list()
        rows = self._flat()
        row_layers = [r[0] for r in rows]
        drop_asset = drop_layer = drop_sp = drop_native = None
        io = imgui.get_io()
        for lay, depth, parent in rows:
            imgui.push_id(str(lay.uid))
            p = imgui.get_cursor_screen_pos()
            w = imgui.get_content_region_avail().x
            primary = lay is eng.layer
            selected = lay.uid in self.sel_uids
            imgui.set_next_item_allow_overlap()
            clicked = imgui.invisible_button("##row", V2(w, row_h))
            hovered = imgui.is_item_hovered()
            if imgui.begin_drag_drop_source():
                imgui.set_drag_drop_payload_py_id("STRATA_LAYER", lay.uid)
                imgui.text(lay.name)
                imgui.text_disabled("Drag top/bottom to insert; drop in a folder's center to nest.")
                imgui.end_drag_drop_source()
            if imgui.begin_drag_drop_target():
                fraction = (io.mouse_pos.y - p.y) / row_h
                placement = ("inside" if lay.is_group and .25 <= fraction <= .75
                             else "above" if fraction < .5 else "below")
                if placement != "inside":
                    line_y = p.y if placement == "above" else p.y + row_h
                    dl.add_line(V2(p.x, line_y), V2(p.x + w, line_y), col32(*ACCENT), 2 * s)
                pl = imgui.accept_drag_drop_payload_py_id("STRATA_LAYER")
                if pl is not None:
                    drop_layer = (pl.data_id, lay, placement)
                pl = imgui.accept_drag_drop_payload_py_id("STRATA_ASSET")
                if pl is not None:
                    drop_asset = (pl.data_id, lay)
                pl = imgui.accept_drag_drop_payload_py_id("STRATA_SP")
                if pl is not None:
                    drop_sp = (pl.data_id, lay)
                pl = imgui.accept_drag_drop_payload_py_id("STRATA_NATIVE")
                if pl is not None:
                    drop_native = (pl.data_id, lay)
                imgui.end_drag_drop_target()
            if imgui.begin_popup_context_item("##ctx"):
                _esc_closes()
                if not selected:
                    self._click_layer(lay, rows=row_layers)
                self._layer_context_menu(lay)
                imgui.end_popup()
            if clicked:
                self._click_layer(lay, rows=row_layers)
            if hovered and imgui.is_mouse_double_clicked(0):
                self.renaming, self.rename_buf, self._rename_focus = lay.uid, lay.name, True
            if primary:
                bg = col32(*SEL_BG, 1.0)
            elif selected:
                bg = col32(*SEL_BG_SOFT, 1.0)
            elif hovered:
                bg = col32(1, 1, 1, 0.05)
            else:
                bg = col32(0, 0, 0, 0)
            dl.add_rect_filled(p, V2(p.x + w, p.y + row_h), bg, 3)
            dl.add_line(V2(p.x, p.y + row_h), V2(p.x + w, p.y + row_h), col32(1, 1, 1, 0.05))
            fh = imgui.get_frame_height()
            x = p.x + 3 * s
            # eye
            imgui.set_cursor_screen_pos(V2(x, p.y + (row_h - fh) / 2))
            imgui.push_style_color(imgui.Col_.button, V4(0, 0, 0, 0))
            if imgui.button(ICON.eye if lay.visible else ICON.eye_off, V2(fh, fh)):
                v = not lay.visible
                self._edit_properties("Toggle layer visibility", [
                    (l, {"visible": v}) for l in (self._sel_layers() if selected else [lay])])
            _tip("Show / hide layer")
            x += fh + 2 * s + depth * indent
            # folder: expand arrow
            if lay.is_group:
                imgui.set_cursor_screen_pos(V2(x, p.y + (row_h - fh) / 2))
                if imgui.button(ICON.caret_d if lay.expanded else ICON.caret_r, V2(fh * 0.8, fh)):
                    lay.expanded = not lay.expanded
                _tip("Expand / collapse folder")
                x += fh * 0.8 + 2 * s
            imgui.pop_style_color()
            ty = p.y + (row_h - ts) / 2
            imgui.set_cursor_screen_pos(V2(x, ty))
            if imgui.invisible_button("##content", V2(ts, ts)):
                self._click_layer(lay, target=0, rows=row_layers)
            _tip("Folder" if lay.is_group else "Layer content: click to paint / edit the layer itself")
            self._layer_thumb(dl, lay, x, ty, ts)
            if primary and eng.brush.target == 0:
                dl.add_rect(V2(x - 2, ty - 2), V2(x + ts + 2, ty + ts + 2), col32(1, 1, 1, 0.9), rounding=3, thickness=2)
            x += ts + 4 * s
            has_mask = lay.has_mask or lay.gen.kind or lay.mask_effects
            if has_mask:
                imgui.set_cursor_screen_pos(V2(x, ty))
                if imgui.invisible_button("##mask", V2(ts, ts)):
                    if io.key_alt:
                        self._click_layer(lay, rows=row_layers)
                        r = eng.renderer
                        r.mode, eng.dirty = (0 if r.mode == 6 else 6), True
                    elif io.key_shift:
                        self._toggle_mask(lay)
                    else:
                        self._click_layer(lay, target=1, rows=row_layers)
                _tip("Mask: click to paint it.  Alt+click shows it in the viewport, Shift+click disables it."
                     + (f"\nGenerator: {GENERATORS[lay.gen.kind]}" if lay.gen.kind else ""))
                self._mask_thumb(dl, lay, x, ty, ts)
                if primary and eng.brush.target == 1:
                    dl.add_rect(V2(x - 2, ty - 2), V2(x + ts + 2, ty + ts + 2), col32(1, 1, 1, 0.9), rounding=3, thickness=2)
                x += ts + 6 * s
            ci = self.layer_channel - 1
            blend = lay.blend if ci < 0 or lay.chan_blend[ci] in (None, -1) else lay.chan_blend[ci]
            opacity = lay.opacity if ci < 0 else lay.chan_opacity[ci]
            bname = BLEND_MODES[blend] if 0 <= blend < len(BLEND_MODES) else "?"
            bo = f"{BLEND_SHORT.get(bname, bname[:4])} {int(round(opacity * 100))}"
            bw = imgui.calc_text_size("Ovrl 100").x + imgui.get_style().frame_padding.x * 2 + 4 * s
            bx = p.x + w - bw - 4 * s
            imgui.set_cursor_screen_pos(V2(bx, p.y + (row_h - fh) / 2))
            imgui.push_style_color(imgui.Col_.button, V4(0, 0, 0, 0))
            if imgui.button(bo, V2(bw, fh)):
                self._click_layer(lay, rows=row_layers)
                imgui.open_popup("##blend")
            imgui.pop_style_color()
            _tip("Blend mode and opacity: click to change")
            if imgui.begin_popup("##blend"):
                _esc_closes()
                imgui.set_next_item_width(180 * s)
                modes = ["Inherit layer"] + BLEND_MODES if ci >= 0 else BLEND_MODES
                current = 0 if ci >= 0 and lay.chan_blend[ci] in (None, -1) else blend + (1 if ci >= 0 else 0)
                ch, v = imgui.combo("Blend", current, modes)
                self._edit_value("Layer blend", lay, "chan_blend" if ci >= 0 else "blend",
                                 v - 1 if ci >= 0 else v, ch, multi=True, element=ci if ci >= 0 else None)
                imgui.set_next_item_width(180 * s)
                ch, v = imgui.slider_float("Opacity", opacity, 0, 1, "%.2f")
                self._edit_value("Layer opacity", lay, "chan_opacity" if ci >= 0 else "opacity", v, ch,
                                 multi=True, continuous=True, element=ci if ci >= 0 else None)
                imgui.end_popup()
            name_w = bx - x - 4 * s
            if self.renaming == lay.uid:
                imgui.set_cursor_screen_pos(V2(x, p.y + (row_h - fh) / 2))
                imgui.set_next_item_width(name_w)
                if self._rename_focus:
                    imgui.set_keyboard_focus_here()
                    self._rename_focus = False
                F = imgui.InputTextFlags_
                enter, self.rename_buf = imgui.input_text("##rename", self.rename_buf, F.enter_returns_true | F.auto_select_all)
                if imgui.is_key_pressed(imgui.Key.escape):
                    self.renaming = None
                elif enter or imgui.is_item_deactivated():
                    if self.rename_buf.strip():
                        self._edit_properties("Rename layer", [(lay, {"name": self.rename_buf.strip()})])
                    self.renaming = None
            else:
                tcol = imgui.get_color_u32(imgui.Col_.text) if lay.visible else col32(*TEXT_DIM)
                lh = imgui.get_text_line_height()
                dl.add_text(V2(x, p.y + row_h / 2 - lh + 1), tcol, _ellipsize(lay.name, name_w))
                if lay.is_group:
                    sub, kc = f"Folder | {len(lay.children)} layers", TEXT_DIM
                else:
                    sub = "Paint" if lay.kind == "paint" else "Fill"
                    kc = PAINT_COL if lay.kind == "paint" else FILL_COL
                if lay.gen.kind:
                    sub += " | " + GENERATORS[lay.gen.kind]
                elif lay.has_mask:
                    sub += " | painted mask"
                if has_mask and not lay.mask_enabled:
                    sub += " (mask off)"
                dl.add_text(V2(x, p.y + row_h / 2 + 1), col32(*kc, 0.75), _ellipsize(sub, name_w))
            imgui.set_cursor_screen_pos(V2(p.x, p.y + row_h + 1))
            if primary:
                self.effects_ui.rows(lay, eng.brush.target == 1)
            imgui.pop_id()
        avail = imgui.get_content_region_avail()
        imgui.invisible_button("##drop_bottom", V2(max(avail.x, 1), max(avail.y, row_h)))
        if imgui.begin_drag_drop_target():
            pl = imgui.accept_drag_drop_payload_py_id("STRATA_ASSET")
            if pl is not None:
                drop_asset = (pl.data_id, None)
            pl = imgui.accept_drag_drop_payload_py_id("STRATA_SP")
            if pl is not None:
                drop_sp = (pl.data_id, None)
            pl = imgui.accept_drag_drop_payload_py_id("STRATA_NATIVE")
            if pl is not None:
                drop_native = (pl.data_id, None)
            pl = imgui.accept_drag_drop_payload_py_id("STRATA_LAYER")
            if pl is not None:
                drop_layer = (pl.data_id, None, "below")
            imgui.end_drag_drop_target()
        if not eng.layers:
            imgui.set_cursor_pos(V2(10 * s, 10 * s))
            imgui.text_disabled("Empty. Add a layer with the buttons above,\nor drag a material from Assets.")
        imgui.end_child()
        if drop_layer is not None:
            uid, dst, placement = drop_layer
            src = next((l for l in eng.all_layers() if l.uid == uid), None)
            if src is not None:
                self._drop_layer_on(src, dst, placement)
        if drop_asset is not None:
            gi, dst = drop_asset
            kind, key = self._assets[gi]
            if dst is None:
                parent, index = None, 0
            elif dst.is_group:
                parent, index = dst, len(dst.children)
            else:
                _, i, parent = eng.find(dst)
                index = i + 1
            if kind == "mat":
                self._add_fill_material(key, index=index, parent=parent)
            elif kind == "smart":
                self._add_smart(key, index=index, parent=parent)
            elif kind == "recipe" and dst is not None:
                self._append_recipe(dst,key)
            elif dst is not None:
                self._apply_generator(key, layer=dst)
            else:
                self.msg("Drop a mask generator onto a layer.")
        if drop_native is not None:
            self.native_ui.drop(*drop_native)
        if drop_sp is not None and 0 <= drop_sp[0] < len(self.sp_items):
            it, dst = self.sp_items[drop_sp[0]], drop_sp[1]
            if it.kind == "smart_material":
                top = dst                          # imported stacks go in at the top level, above dst's folder
                while top is not None:
                    _, i, par = eng.find(top)
                    if par is None:
                        break
                    top = par
                self._add_sp_smart(it.path, index=0 if top is None else i + 1)
            elif dst is not None:
                eng.select(dst)
                self._sync_selection()
                self._apply_sp_mask(it.path, replace=io.key_ctrl)
            else:
                self.msg("Drop a smart mask onto a layer.")

    def _layer_context_menu(self, lay):
        if imgui.menu_item("Rename", "Double-click", False)[0]:
            self.renaming, self.rename_buf, self._rename_focus = lay.uid, lay.name, True
        if imgui.begin_menu("Add effect"):
            mask = self.engine.brush.target == 1
            for kind in (MASK_EFFECTS if mask else CONTENT_EFFECTS):
                if imgui.menu_item(kind.replace("_", " ").title(), "", False)[0]:
                    effect = self.engine.add_effect(kind, layer=lay, mask=mask)
                    self.effects_ui.selected[(lay.pid, mask)] = effect.pid
                    self.prop_filter = "Mask effects" if mask else "Content effects"
            imgui.end_menu()
        for cid in ("layer.copy", "layer.cut", "layer.paste", "layer.duplicate", "layer.delete", None,
                    "layer.copy_content", "layer.paste_content", None, "layer.group", "layer.ungroup",
                    "layer.up", "layer.down", None, "layer.mask_white", "layer.mask_black", "layer.mask_remove",
                    "layer.mask_toggle"):
            imgui.separator() if cid is None else self._menu_cmd(cid)
        if imgui.begin_menu("Mask generator"):
            for k in range(1, len(GENERATORS)):
                self._menu_cmd(f"gen.{k}", GENERATORS[k])
            if imgui.menu_item("None", "", lay.gen.kind == 0)[0]:
                self._apply_generator(0)
            imgui.end_menu()
        imgui.separator()
        self._menu_cmd("layer.clear")

    def _layer_thumb(self, dl, lay, x, y, ts):
        a, b = V2(x, y), V2(x + ts, y + ts)
        if lay.is_group:
            dl.add_rect_filled(a, b, col32(0.17, 0.18, 0.2), 3)
            g = ICON.folder_open if lay.expanded else ICON.folder
            gs = imgui.calc_text_size(g)
            dl.add_text(V2(x + (ts - gs.x) / 2, y + (ts - gs.y) / 2), col32(*FILL_COL), g)
        elif lay.kind == "fill":
            dl.add_rect_filled(a, b, col32(0.1, 0.1, 0.11), 3)
            self._sphere_preview(dl, [lay], a, ts)
        else:
            h = ts / 2
            for i in range(2):
                for j in range(2):
                    c = 0.32 if (i + j) % 2 else 0.22
                    dl.add_rect_filled(V2(x + i * h, y + j * h), V2(x + (i + 1) * h, y + (j + 1) * h), col32(c, c, c))
            g = ICON.paint
            gs = imgui.calc_text_size(g)
            dl.add_text(V2(x + (ts - gs.x) / 2, y + (ts - gs.y) / 2), col32(*PAINT_COL), g)
        dl.add_rect(a, b, col32(0, 0, 0, 0.6), 3)
        dl.add_line(V2(x, y + ts + 1), V2(x + ts, y + ts + 1),
                    col32(.85, .25, .23) if lay.effects else col32(.4, .4, .4), 2)

    def _mask_thumb(self, dl, lay, x, y, ts):
        a, b = V2(x, y), V2(x + ts, y + ts)
        W, K, G = col32(0.92, 0.92, 0.92), col32(0.05, 0.05, 0.05), col32(0.5, 0.5, 0.5)
        if lay.gen.kind or lay.mask_effects:
            dl.add_rect_filled_multi_color(a, b, W, G, K, G)
            g = ICON.generator
            gs = imgui.calc_text_size(g)
            dl.add_text(V2(x + (ts - gs.x) / 2, y + (ts - gs.y) / 2), col32(*ACCENT), g)
        else:
            dl.add_rect_filled(a, V2(x + ts / 2, y + ts), W)
            dl.add_rect_filled(V2(x + ts / 2, y), b, K)
        if not lay.mask_enabled:                      # Shift+click: mask bypassed
            dl.add_rect_filled(a, b, col32(0.1, 0.1, 0.1, 0.6))
            dl.add_line(a, b, col32(0.95, 0.35, 0.3), 2)
        dl.add_rect(a, b, col32(0, 0, 0, 0.6), 3)
        dl.add_line(V2(x, y + ts + 1), V2(x + ts, y + ts + 1),
                    col32(.85, .25, .23) if lay.mask_effects else col32(.4, .4, .4), 2)
