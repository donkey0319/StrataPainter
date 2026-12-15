"""App: menu bar, toolbar, tool strip, dock strip and panel dispatch."""
from __future__ import annotations

from imgui_bundle import imgui
from ..stack.layers import GENERATORS
from ..paint.painter import TOOL_PAINT, TOOL_SMUDGE
from ..material.presets import SMART_MATERIALS
from ..render.renderer import DISPLAY_MODES
from ..ui.theme import (ACCENT, ICON, V2, V4,
                       WARN_COL, floating_frame)
try:
    from imgui_bundle import portable_file_dialogs as pfd
except Exception:  # pragma: no cover
    pfd = None
from .common import W_ASSETS, W_TSL, W_LAYERS, W_TSS, W_PROPS, W_DISPLAY, W_HISTORY, W_LOG, W_KEYS, W_SETTINGS, W_AI, DOCKED, FLOATING, FILL_MODES, _tip


class ChromeMixin:
    # ------------------------------------------------------------------ chrome: menu, toolbar, strips
    def _menu_cmd(self, cid, label=None):
        c = self.reg[cid]
        ok, why = c.state()
        checked = c.checked() if c.checked else False
        if imgui.menu_item(label or c.name, self.reg.shortcut(cid), checked, ok)[0]:
            self.reg.run(cid, self.msg)
        if not ok and why:
            _tip(why)

    def menu_bar(self):
        h = 0
        if imgui.begin_main_menu_bar():
            h = imgui.get_window_size().y
            if imgui.begin_menu("File"):
                for cid in ("file.new", "file.open", None, "file.import_spp", "file.import_preset", None,
                            "file.save", "file.save_as", "file.save_portable", "file.resources", "file.recover",
                            "file.autosave", None, "file.export", "file.delivery", None, "file.quit"):
                    imgui.separator() if cid is None else self._menu_cmd(cid)
                imgui.end_menu()
            if imgui.begin_menu("Edit"):
                for cid in ("edit.undo", "edit.redo", None, "edit.settings"):
                    imgui.separator() if cid is None else self._menu_cmd(cid)
                imgui.end_menu()
            if imgui.begin_menu("Mode"):
                self._menu_cmd("mode.paint")
                self._menu_cmd("mode.bake")
                self._menu_cmd("na.render")
                imgui.end_menu()
            if imgui.begin_menu("Layer"):
                self._menu_cmd("layer.add_paint"); self._menu_cmd("layer.add_fill")
                if imgui.begin_menu("Add smart material", self.engine.comp is not None):
                    for n in SMART_MATERIALS:
                        self._menu_cmd("smart." + n, n)
                    imgui.end_menu()
                imgui.separator()
                for cid in ("layer.duplicate", "layer.delete", "layer.up", "layer.down"):
                    self._menu_cmd(cid)
                imgui.separator()
                for cid in ("layer.mask_white", "layer.mask_black", "layer.mask_remove"):
                    self._menu_cmd(cid)
                if imgui.begin_menu("Mask generator", self._lay_ok() is True):
                    for k in range(1, len(GENERATORS)):
                        self._menu_cmd(f"gen.{k}", GENERATORS[k])
                    imgui.end_menu()
                imgui.separator()
                self._menu_cmd("layer.clear")
                imgui.separator()
                self._menu_cmd("layer.authored")
                self._menu_cmd("layer.channels")
                imgui.end_menu()
            if imgui.begin_menu("Viewport"):
                if imgui.begin_menu("Display channel"):
                    for i, n in enumerate(DISPLAY_MODES):
                        self._menu_cmd(f"view.mode{i}", n)
                    imgui.separator()
                    for cid in ("view.material", "view.next_channel", "view.prev_channel", "view.next_map", "view.prev_map"):
                        self._menu_cmd(cid)
                    imgui.end_menu()
                imgui.separator()
                for cid in ("view.split", "view.3d", "view.2d", None, "view.frame", "view.reset_2d", "view.frame_uv_tiles",
                            "view.material_tiles", "view.uv_wire", "view.hide_ui"):
                    imgui.separator() if cid is None else self._menu_cmd(cid)
                imgui.separator()
                self._menu_cmd("win." + W_DISPLAY, "Display settings...")
                imgui.end_menu()
            if imgui.begin_menu("Window"):
                for w in DOCKED:
                    self._menu_cmd("win." + w)
                imgui.separator()
                for w in FLOATING:
                    self._menu_cmd("win." + w)
                imgui.separator()
                self._menu_cmd("win.reset", "Reset layout")
                self._menu_cmd("win.palette", "Command palette...")
                imgui.end_menu()
            extension_menus = {}
            for cid in self.reg.order:
                if cid.startswith("extension."):
                    extension_menus.setdefault(self.reg[cid].category, []).append(cid)
            for category, commands in extension_menus.items():
                if imgui.begin_menu(category):
                    for cid in commands:self._menu_cmd(cid)
                    imgui.end_menu()
            if imgui.begin_menu("Help"):
                self._menu_cmd("help.shortcuts")
                self._menu_cmd("win.palette", "Find any command...")
                imgui.end_menu()
            # right side: command search, Painter users look for it top-right
            label = f"{ICON.search}  Search commands   {self.reg.shortcut('win.palette')}"
            w = imgui.calc_text_size(label).x + 16 * self.ui_scale
            imgui.same_line(imgui.get_window_width() - w - 8 * self.ui_scale)
            imgui.push_style_color(imgui.Col_.button, V4(0.17, 0.18, 0.2, 1))
            if imgui.small_button(label):
                self.palette.request()
            imgui.pop_style_color()
            _tip("Find and run any action, layer operation, material or panel by name.")
            imgui.end_main_menu_bar()
        return h

    def _fixed_window(self, name, x, y, w, h, pad=(6, 5)):
        imgui.set_next_window_pos(V2(x, y))
        imgui.set_next_window_size(V2(w, h))
        W = imgui.WindowFlags_
        flags = (W.no_decoration | W.no_move | W.no_saved_settings | W.no_bring_to_front_on_focus
                 | W.no_docking | W.no_scroll_with_mouse | W.no_nav_focus)
        imgui.push_style_var(imgui.StyleVar_.window_padding, V2(pad[0] * self.ui_scale, pad[1] * self.ui_scale))
        imgui.begin(name, None, flags)
        imgui.pop_style_var()

    def toolbar(self, ww, top):
        """Painter's contextual toolbar: settings of the active tool, always in reach."""
        s = self.ui_scale
        h = round(imgui.get_frame_height() + 10 * s)
        self._fixed_window("##toolbar", 0, top, ww, h)
        eng, b = self.engine, self.engine.brush
        icon, name = self._tool_label()
        imgui.align_text_to_frame_padding()
        imgui.text_colored(V4(*ACCENT, 1), f"{icon}  {name}")
        self._sep_v()
        log = imgui.SliderFlags_.logarithmic
        if self.poly_fill:
            imgui.align_text_to_frame_padding()
            imgui.text_disabled("Fill")
            imgui.same_line()
            imgui.set_next_item_width(120 * s)
            ch, v = imgui.combo("##tb_fill", self.fill_mode, FILL_MODES)
            if ch:
                self.fill_mode = v
            _tip("What one click fills")
            imgui.same_line()
            b.mode = self._seg("tb_fmode", ["Fill", "Erase"], b.mode, ["Fill with the brush material  (4)", "Erase  (2 is the Eraser)"])
            imgui.same_line()
        else:
            _, _, slo, shi, sfmt = self.bsize.spec
            items = [("Size", "@size", slo, shi, sfmt, 104, log,
                      f"Brush size, {self.bsize.spec[0].lower()} space  ([ ]  or Ctrl+Right drag)"),
                     ("Flow", "flow", 0, 1, "%.2f", 70, 0, "Paint per dab  (Ctrl+Left drag)"),
                     ("Hardness", "hardness", 0, 1, "%.2f", 70, 0, "Edge hardness  (Ctrl+Right drag vertically)"),
                     ("Spacing", "spacing", 0.02, 1, "%.2f", 64, 0, "Distance between dabs, relative to size")]
            if b.tool == TOOL_SMUDGE:
                items.append(("Strength", "smudge_strength", 0, 1, "%.2f", 70, 0, "How far paint is dragged"))
            for label, attr, lo, hi, fmt, w, flags, tip in items:
                imgui.align_text_to_frame_padding()
                imgui.text_disabled(label)
                imgui.same_line()
                imgui.set_next_item_width(w * s)
                obj, at = (self.bsize, "value") if attr == "@size" else (b, attr)
                ch, v = imgui.slider_float(f"##tb_{attr}", float(getattr(obj, at)), lo, hi, fmt, flags)
                if ch:
                    setattr(obj, at, v)
                _tip(tip)
                imgui.same_line()
        self._sep_v()
        if self.quick_edit:
            imgui.align_text_to_frame_padding()
            imgui.text_colored(V4(*WARN_COL, 1), f"{ICON.quickmask}  Editing quick mask")
            _tip("U applies it,  I inverts,  Y clears")
            imgui.same_line()
        else:
            imgui.align_text_to_frame_padding()
            imgui.text_disabled("Paint into")
            imgui.same_line()
            t = self._seg("tb_target", [f"{ICON.layers} Layer", f"{ICON.mask} Mask"], min(b.target, 1),
                          ["Paint the layer's content", "Paint the layer's mask (or click the mask thumbnail)"])
            if b.target != t:
                self._set_target(t)
            imgui.same_line()
        if b.target in (1, 2):
            v = self._seg("tb_mval", ["White", "Black"], 0 if b.mask_value > 0.5 else 1,
                          ["Reveal  (X swaps)", "Hide  (X swaps)"])
            b.mask_value = 1.0 if v == 0 else 0.0
        else:
            lay = eng.layer
            if lay is not None and lay.kind == "paint" and b.tool in (TOOL_PAINT,) and not b.mode:
                ch, c = imgui.color_edit3("##tb_color", list(b.color),
                                          imgui.ColorEditFlags_.no_inputs | imgui.ColorEditFlags_.no_label)
                if ch:
                    b.color = list(c)
                _tip("Brush base colour  (P picks it from the model)")
        self._sep_v()
        if self._icon_btn(f"{ICON.sym} Symmetry", "Mirror painting  (L)", active=b.symmetry > 0, size=V2(0, 0)):
            self._toggle_symmetry()
        if b.symmetry:
            imgui.same_line()
            ax = self._seg("tb_axis", ["X", "Y", "Z"], int(b.sym_axis) % 3, ["Mirror across X", "Across Y", "Across Z"])
            b.sym_axis = ax
        imgui.same_line()
        if self._icon_btn(f"{ICON.lazy} Lazy", "Lazy mouse: the brush trails the cursor for smooth lines  (D)",
                          active=b.lazy > 0, size=V2(0, 0)):
            self._toggle_lazy()
        if b.lazy > 0:
            imgui.same_line()
            imgui.set_next_item_width(60 * s)
            ch, v = imgui.slider_float("##tb_lazy", float(b.lazy), 1, 200, "%.0f px")
            if ch:
                b.lazy = v
        # right-aligned: undo / redo / export, when there is room
        fhh = imgui.get_frame_height()
        right_w = fhh * 1.15 * 2 + imgui.calc_text_size(f"{ICON.export}  Export").x + 40 * s
        imgui.same_line()
        if imgui.get_cursor_pos_x() < ww - right_w:
            imgui.set_cursor_pos_x(ww - right_w)
            self._cmd_btn(ICON.undo, "edit.undo")
            imgui.same_line()
            self._cmd_btn(ICON.redo, "edit.redo")
            imgui.same_line()
            self._cmd_btn(ICON.export, "file.export", label="Export")
        else:
            imgui.dummy(V2(1, 1))
        imgui.end()
        return h

    def tool_strip(self, top, bottom):
        s = self.ui_scale
        w = round(42 * s)
        self._fixed_window("##tools", 0, top, w, bottom - top, pad=(4, 6))
        bs = V2(w - 8 * s, w - 8 * s)
        for icon, cid in ((ICON.paint, "tool.paint"), (ICON.erase, "tool.erase"), (ICON.image, "tool.projection"),
                          (ICON.polyfill, "tool.fill"), (ICON.smudge, "tool.smudge"), (ICON.clone, "tool.clone")):
            self._cmd_btn(icon, cid, size=bs)
        imgui.separator()
        self._cmd_btn(ICON.picker, "tool.pick", size=bs, active=False)
        self._cmd_btn(ICON.mask, "tool.target", size=bs)
        self._cmd_btn(ICON.quickmask, "quick.edit", size=bs)
        n_bottom = 3
        y = imgui.get_window_height() - n_bottom * (bs.y + imgui.get_style().item_spacing.y) - 6 * s
        if y > imgui.get_cursor_pos_y():
            imgui.set_cursor_pos_y(y)
        self._cmd_btn(ICON.frame, "view.frame", size=bs)
        self._cmd_btn(ICON.hide, "view.hide_ui", size=bs)
        self._cmd_btn(ICON.search, "win.palette", size=bs)
        imgui.end()
        return w

    def dock_strip(self, ww, top, bottom):
        """Painter's right-edge dock: secondary panels one click away."""
        s = self.ui_scale
        w = round(40 * s)
        self._fixed_window("##dockstrip", ww - w, top, w, bottom - top, pad=(4, 6))
        bs = V2(w - 8 * s, w - 8 * s)
        for icon, win in ((ICON.sun, W_DISPLAY), (ICON.history, W_HISTORY), (ICON.log, W_LOG),
                          (ICON.keys, W_KEYS), (ICON.gear, W_SETTINGS)):
            p = imgui.get_cursor_screen_pos()
            self._strip_btn_pos[win] = (p.x, p.y)
            self._cmd_btn(icon, "win." + win, size=bs)
        imgui.end()
        return w

    # ------------------------------------------------------------------ panels
    def panels(self, ww):
        for name, fn in ((W_ASSETS, self.assets_panel), (W_TSL, self.texset_panel),
                         (W_LAYERS, self.layers_panel), (W_TSS, self.texset_settings_panel),
                         (W_PROPS, self.properties_panel), (W_AI, self.assistant_ui.draw)):
            if not self.show[name]:
                continue
            if (name == W_LAYERS and self._focus_layers
                    and not imgui.is_popup_open("", imgui.PopupFlags_.any_popup_id | imgui.PopupFlags_.any_popup_level)):
                imgui.set_next_window_focus()      # Layer Stack is the front tab, as in Painter
                self._focus_layers -= 1
            if name == W_AI:
                # Add the new tab without resetting a user's saved layout.
                properties = imgui.internal.find_window_by_name(W_PROPS)
                if properties is not None and properties.dock_id:
                    imgui.set_next_window_dock_id(properties.dock_id, imgui.Cond_.first_use_ever)
                imgui.set_next_window_size(V2(370 * self.ui_scale, 430 * self.ui_scale), imgui.Cond_.first_use_ever)
            visible, _ = imgui.begin(name, None)   # docked panels close from the Window menu only
            if name != W_AI or visible:
                fn()
            imgui.end()
        s = self.ui_scale
        sizes = {W_DISPLAY: (330, 330), W_HISTORY: (300, 360), W_LOG: (460, 260), W_KEYS: (560, 600),
                 W_SETTINGS: (360, 260)}
        for i, (name, fn) in enumerate(((W_DISPLAY, self.display_panel), (W_HISTORY, self.history_panel),
                                        (W_LOG, self.log_panel), (W_KEYS, self.keys_panel),
                                        (W_SETTINGS, self.settings_panel))):
            if not self.show[name]:
                continue
            w, h = sizes[name][0] * s, sizes[name][1] * s
            bx, by = self._strip_btn_pos.get(name, (ww - 60 * s, 110 * s))
            imgui.set_next_window_pos(V2(bx - w - 6 * s, by), imgui.Cond_.first_use_ever)
            imgui.set_next_window_size(V2(w, h), imgui.Cond_.first_use_ever)
            vis, opened = imgui.begin(name, True)
            if vis:
                if not imgui.is_window_docked():
                    floating_frame()
                fn()
            imgui.end()
            if not opened:
                self.show[name] = False
