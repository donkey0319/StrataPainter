"""App: viewport overlays, paint-block reasons, status bar and quick brush."""
from __future__ import annotations

import time
import numpy as np
from imgui_bundle import imgui
from ..paint.painter import TOOL_CLONE, TOOL_PAINT, TOOL_PROJECTION, TOOL_SMUDGE, stencil_matrix
from ..render.renderer import DISPLAY_MODES
from ..ui.theme import (ACCENT, ICON, TEXT_DIM, V2, V4,
                       WARN_COL, col32)
try:
    from imgui_bundle import portable_file_dialogs as pfd
except Exception:  # pragma: no cover
    pfd = None
from .common import VIEW_3D, VIEW_SPLIT, VIEW_2D, _tip, _esc_closes, _ellipsize


class ViewportOverlayMixin:
    # ------------------------------------------------------------------ viewport overlay, status
    def _xform(self):
        b = self.engine.brush
        return b.proj_xform if (b.tool == TOOL_PROJECTION and not self.poly_fill) else b.stencil_xform

    def _image_overlay(self, path, kind, xform, alpha, rect=None):
        """Draw a stencil / projection image where the brush will sample it."""
        e = self.engine
        vx, vy, vw, vh = self.vp_rect if rect is None else rect
        if vw < 2 or not path:
            return
        try:
            tex = e.resources.texture(path, kind)
        except Exception:
            return
        if tex is None:
            return
        sx, sy = self.fb_scale
        Mi = np.linalg.inv(stencil_matrix(xform, tex.size, (vw * sx, vh * sy)))
        pts = []
        for u, v in ((0, 0), (1, 0), (1, 1), (0, 1)):
            px, py, _ = Mi @ np.array([u, v, 1.0])
            pts.append(V2(vx + px / sx, vy + vh - py / sy))
        dl = imgui.get_background_draw_list()
        dl.push_clip_rect(V2(vx, vy), V2(vx + vw, vy + vh))
        dl.add_image_quad(imgui.ImTextureRef(tex.glo), pts[0], pts[1], pts[2], pts[3],
                          V2(0, 0), V2(1, 0), V2(1, 1), V2(0, 1), col32(1, 1, 1, alpha))
        dl.add_polyline(pts, col32(*ACCENT, 0.8), 1.5, int(imgui.ImDrawFlags_.closed))
        dl.pop_clip_rect()

    def _viewport_guides(self, b):
        if b.tool == TOOL_PROJECTION and not self.poly_fill and b.proj_maps:
            self._image_overlay(next(iter(b.proj_maps.values())), "color", b.proj_xform, 0.55)
            self._image_overlay(next(iter(b.proj_maps.values())), "color", b.proj_xform, 0.55, self.uv_rect)
        if b.stencil and b.stencil_enabled:
            self._image_overlay(b.stencil, "gray", b.stencil_xform, 0.35)
            self._image_overlay(b.stencil, "gray", b.stencil_xform, 0.35, self.uv_rect)
        self._draw_gizmo()

    def viewport_overlay(self, vp):
        s = self.ui_scale
        x, y, w, h = vp
        eng, r, b = self.engine, self.engine.renderer, self.engine.brush
        # Keep submitting the controls that own the display popup. Only the
        # foreground guides and hints would draw over an open popup.
        popup_flags = imgui.PopupFlags_.any_popup_id | imgui.PopupFlags_.any_popup_level
        if not imgui.is_popup_open("", popup_flags):
            self._viewport_guides(b)
        if w < 200 * s or h < 80 * s:
            return
        imgui.set_next_window_pos(V2(x + 8 * s, y + 8 * s))
        imgui.set_next_window_bg_alpha(0.72)
        W = imgui.WindowFlags_
        flags = (W.no_decoration | W.always_auto_resize | W.no_saved_settings | W.no_focus_on_appearing
                 | W.no_nav | W.no_docking | W.no_move)
        imgui.push_style_var(imgui.StyleVar_.window_rounding, 4 * s)
        imgui.begin("##vp_overlay", None, flags)
        imgui.pop_style_var()
        mode = 1 if self.workspace_mode == "bake" else 0
        chosen = self._seg("workspace_mode", ["Painting", "Baking"], mode, ["Painting (F9)", "Baking (F8)"])
        if chosen != mode:
            self._set_workspace_mode("bake" if chosen else "paint")
        imgui.set_next_item_width(150 * s)
        ch, v = imgui.combo("##disp", r.mode, DISPLAY_MODES)
        if ch:
            r.mode, eng.dirty = v, True
        _tip("Display channel.  M material,  C / Shift+C channels,  B / Shift+B mesh maps")
        imgui.same_line()
        mode = [VIEW_3D, VIEW_SPLIT, VIEW_2D].index(self.view_mode)
        v = self._seg("vp_lay", [ICON.cube, ICON.split, ICON.image], mode,
                      ["3D view  (F2)", "3D + 2D views  (F1,  F4 swaps)", "2D view  (F3)"])
        self.view_mode = [VIEW_3D, VIEW_SPLIT, VIEW_2D][v]
        imgui.same_line()
        cam = self._seg("vp_cam", ["Persp", "Ortho"], int(eng.camera.ortho),
                        ["Perspective camera  (F5)", "Orthographic camera  (F6)"])
        eng.camera.ortho = bool(cam)
        imgui.same_line()
        self._cmd_btn(ICON.frame, "view.frame")
        if self.ui_hidden:
            imgui.same_line()
            self._cmd_btn(ICON.hide, "view.hide_ui", label="Show panels")
        chips = []
        if self.material_ui.transform_tool and eng.layer is not None:
            chips.append(f"{self.material_ui.transform_tool.title()} fill projection: left-drag, Esc cancels")
        if self.quick_edit:
            chips.append("Editing quick mask (U applies)")
        elif eng.quick_mask_enabled and eng.ts is not None and eng.ts.quick is not None:
            chips.append("Quick mask on")
        if self.paused:
            chips.append("Engine paused (Shift+Esc)")
        if self.isolate:
            chips.append(f"Isolated: {eng.ts.name} (Alt+Q)")
        if b.symmetry:
            chips.append(f"Symmetry {'XYZ'[int(b.sym_axis) % 3]} (L)")
        if b.lazy > 0:
            chips.append(f"Lazy {b.lazy:.0f} px (D)")
        if self._resume:
            chips.append("Next stroke resumes the last one (A)")
        imgui.text_disabled(_ellipsize(self._editing_context(), 440 * s))
        _tip(self._editing_context() + "\nWrites: " + self._writing_channels())
        if chips:
            imgui.text_colored(V4(*ACCENT, 1), "   ".join(chips))
        why = self._paint_block_reason(uv=self.view_mode == VIEW_2D or self._over(self.uv_rect), polygon=self.poly_fill)
        if why:
            imgui.push_text_wrap_pos(imgui.get_cursor_pos_x() + 360 * s)
            imgui.text_colored(V4(*WARN_COL, 1), why)
            imgui.pop_text_wrap_pos()
        if any(ts.tiles is not None for ts in self.engine.sets):
            imgui.text_disabled("3D tile preview: up to 512 px; authored/export resolution is unchanged.")
        imgui.end()
        if imgui.is_popup_open("", popup_flags):
            return
        ux, uy, uw, uh = self.uv_rect
        if uw > 1:
            fg = imgui.get_foreground_draw_list()
            fg.push_clip_rect(V2(ux, uy), V2(ux + uw, uy + uh))
            tiled = eng.ts is not None and eng.ts.tiles is not None
            label = f"2D  |  {DISPLAY_MODES[r.mode]}" + ("  |  tile preview up to 512 px" if tiled else "")
            fg.add_text(V2(ux + 10 * s, uy + uh - 42 * s), col32(*TEXT_DIM), label)
            fg.add_text(V2(ux + 10 * s, uy + uh - 23 * s), col32(*TEXT_DIM),
                        "Left: paint   Alt+Left: rotate   Alt+Middle: pan   Alt+Right: zoom")
            if tiled:
                _, mapping = self._uv_input()
                sx, sy = self.fb_scale
                for address in eng.ts.tile_addresses:
                    pixel = mapping.pixel(address.to_list())
                    fg.add_text(V2(ux + pixel[0] / sx + 5 * s, uy + uh - pixel[1] / sy - 22 * s),
                                col32(*TEXT_DIM), str(address.udim))
            if self._over(self.uv_rect) or self.view_mode == VIEW_2D:
                reason = ("Polygon fill: use 3D." if self.poly_fill else (
                    "Symmetry: use 3D or turn it off." if b.symmetry else (
                    eng.uv_tool_reason())))
                if reason:
                    fg.add_text(V2(ux + 10 * s, uy + uh - 63 * s), col32(*WARN_COL), reason)
            fg.pop_clip_rect()
        hint = {"size": f"Size {self.bsize.text()}   Hardness {b.hardness:.2f}",
                "flow": f"Flow {b.flow:.2f}   Angle {b.angle:.0f}",
                "st_rot": f"Rotate {self._xform()[3]:.0f} deg" + ("  (snapped)" if imgui.get_io().key_shift else ""),
                "st_move": "Move", "st_zoom": f"Scale {self._xform()[2]:.2f}",
                "snaporbit": f"{self._axis_view_name()} view  (Alt+Shift drag steps between axis views)",
                "split": "Drag to resize the 3D and 2D views  (double-click: half and half)"}.get(self.drag)
        if hint:
            mx, my = imgui.get_io().mouse_pos
            fg = imgui.get_foreground_draw_list()
            sz = imgui.calc_text_size(hint)
            fg.add_rect_filled(V2(mx + 14, my - sz.y - 12), V2(mx + 22 + sz.x, my - 4), col32(0, 0, 0, 0.7), 3)
            fg.add_text(V2(mx + 18, my - sz.y - 8), col32(1, 1, 1), hint)

    def _paint_block_reason(self, uv=False, polygon=False):
        eng, b = self.engine, self.engine.brush
        if not uv and eng.shader_workflow["displacement_meters"]:
            return "Displaced surface preview: edit in 2D, or set displacement range to zero for 3D painting."
        if b.target == 0 and b.user_channel and b.tool != TOOL_PAINT:
            return "User channels support Paint and Erase. Select the Paint tool."
        if not polygon and eng.ts is not None and eng.ts.tiles is not None and (b.tool in (TOOL_CLONE, TOOL_SMUDGE) or b.target == 2 or eng.quick_mask_enabled):
            return "Tiled clone, smudge and quick-mask strokes are not integrated yet."
        if eng.ts is not None and eng.ts.tiles is not None and polygon and (b.target == 2 or eng.quick_mask_enabled):
            return "Tiled quick-mask polygon fill is not integrated yet."
        lay = eng.layer
        if b.target == 2:
            return ""
        if lay is None:
            return "No layer selected: add a paint layer to start painting."
        if lay.is_group and b.target == 0:
            return "A folder is selected: select a paint layer inside it, or paint the folder's mask."
        if not lay.visible:
            return "The selected layer is hidden: show it (eye icon) to paint."
        parent = eng.find(lay)[2]
        while parent is not None:
            if not parent.visible:
                return "The selected layer's folder is hidden: show the folder to paint."
            parent = eng.find(parent)[2]
        if self.workspace_mode == "bake" and lay.pid not in (
                eng.ts.bake_settings.ray_correction_pid, eng.ts.bake_settings.distance_correction_pid):
            return "Baking mode: select a correction field in Properties, or press F9 to paint materials."
        if not eng.ts.visible:
            return "The active texture set is hidden: show it in Texture Set List to paint."
        if b.target == 1 and not lay.mask_enabled:
            return "The selected mask is disabled: Shift+click its thumbnail to enable it."
        if b.target == 0 and not b.user_channel and not any(b.enabled):
            return "No paint channels enabled: enable material channels in Properties."
        if b.target == 0 and lay.kind != "paint":
            return "Fill layer selected: paint its mask (mask thumbnail) or add a paint layer."
        if not self.poly_fill and b.tool == TOOL_CLONE and eng.clone_source is None and not (self._over(self.uv_rect) or self.view_mode == VIEW_2D):
            return "Clone: hold V and click on the model to set the source first."
        if not self.poly_fill and b.tool == TOOL_PROJECTION and not b.proj_maps:
            return "Projection: load an image in Properties > Projection first."
        return ""

    def status_bar(self, ww, wh, h):
        self._fixed_window("##status", 0, wh - h, ww, h, pad=(8, 3))
        imgui.align_text_to_frame_padding()
        tip = ("LMB paint  |  Alt+LMB orbit  |  Alt+MMB pan  |  Alt+RMB zoom  |  RMB brush menu  |  "
               "Ctrl+RMB size  |  Ctrl+K find any command")
        recent = time.time() - self.status_t < 6
        right = ""
        eng = self.engine
        if eng.comp is not None:
            right = f"{self._tool_label()[1]}: {self._editing_context()}     {eng.res} px     {self.fps:4.0f} fps"
            right = _ellipsize(right, max(ww * .58, 1))
        rw = imgui.calc_text_size(right).x
        text = self.status if recent and self.status else tip
        if recent and self.status:
            imgui.text(_ellipsize(text, ww - rw - 40))
        else:
            imgui.text_disabled(_ellipsize(text, ww - rw - 40))
        imgui.same_line(ww - rw - 14)
        imgui.text_disabled(right)
        imgui.end()

    def busy_overlay(self, ww, wh):
        imgui.set_next_window_pos(V2(ww / 2, wh / 2), 0, V2(0.5, 0.5))
        imgui.begin("##busy", None, imgui.WindowFlags_.no_decoration | imgui.WindowFlags_.always_auto_resize)
        imgui.text(self.pending[0])
        if self.busy_detail:
            imgui.text_disabled(self.busy_detail)
        imgui.end()

    def quick_brush(self):
        """Right-click in the viewport: the brush settings at the cursor (Painter-style quick menu)."""
        s = self.ui_scale
        if self.quick_open:
            imgui.open_popup("##quick_brush")
            self.quick_open = False
        self.quick_is_open = imgui.begin_popup("##quick_brush")
        if not self.quick_is_open:
            return
        _esc_closes()
        b = self.engine.brush
        imgui.text_colored(V4(*ACCENT, 1), "Brush")
        b.mode = self._seg("q_tool", [f"{ICON.paint} Paint", f"{ICON.erase} Erase"], b.mode, ["1", "2"])
        imgui.same_line()
        b.target = self._seg("q_tgt", ["Layer", "Mask"], b.target, ["", "M"])
        log = imgui.SliderFlags_.logarithmic
        _, _, slo, shi, sfmt = self.bsize.spec
        for label, attr, lo, hi, fmt, fl in (("Size", "@size", slo, shi, sfmt, log), ("Hardness", "hardness", 0, 1, "%.2f", 0),
                                             ("Flow", "flow", 0, 1, "%.2f", 0), ("Spacing", "spacing", 0.02, 1, "%.2f", 0)):
            obj, at = (self.bsize, "value") if attr == "@size" else (b, attr)
            imgui.set_next_item_width(200 * s)
            ch, v = imgui.slider_float(label, float(getattr(obj, at)), lo, hi, fmt, fl)
            if ch:
                setattr(obj, at, v)
        if b.target == 0:
            imgui.set_next_item_width(200 * s)
            ch, c = imgui.color_edit3("Color", list(b.color), imgui.ColorEditFlags_.no_inputs)
            if ch:
                b.color = list(c)
        else:
            v = self._seg("q_mv", ["White", "Black"], 0 if b.mask_value > 0.5 else 1, ["X", "X"])
            b.mask_value = 1.0 if v == 0 else 0.0
        imgui.text_disabled("More in Properties.")
        imgui.end_popup()
