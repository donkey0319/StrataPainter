"""App: viewport mouse/keyboard input and shortcuts."""
from __future__ import annotations

import math
import numpy as np
from imgui_bundle import imgui
from ..paint.painter import TOOL_PROJECTION
try:
    from imgui_bundle import portable_file_dialogs as pfd
except Exception:  # pragma: no cover
    pfd = None


class ViewportInputMixin:
    def viewport_input(self):
        io = imgui.get_io()
        eng, b = self.engine, self.engine.brush
        if io.want_text_input or imgui.is_popup_open("", imgui.PopupFlags_.any_popup_id):
            if self.drag in ("paint", "uvpaint"):
                eng.end_stroke()
            self.drag = None
            return
        if getattr(eng, "_tile_stroke", None) is not None and imgui.is_key_pressed(imgui.Key.escape):
            eng.cancel_stroke()
            self.drag = None
            return
        over3, over2 = self._over(self.vp_rect), self._over(self.uv_rect)
        if self.authored_ui.input(over3,over2):return
        if self._fill_projection_input(over3, over2):
            return
        if self.effects_ui.pick():
            return
        alt, ctrl, shift = io.key_alt, io.key_ctrl, io.key_shift
        typing = io.want_text_input
        s_held = imgui.is_key_down(imgui.Key.s) and not typing
        v_held = imgui.is_key_down(imgui.Key.v) and not typing
        mx, my = io.mouse_pos
        has_image = bool(b.stencil) or (b.tool == TOOL_PROJECTION and bool(b.proj_maps))
        if not self.drag and imgui.is_mouse_clicked(0) and self._over_split():
            if imgui.is_mouse_double_clicked(0):
                self.split_frac = 0.5
                self._save_settings()
            else:
                self.drag = "split"
        if not self.drag and over3 and imgui.is_mouse_clicked(0) and not alt:
            axis = self._gizmo_axis_at(mx, my)
            if axis is not None:
                eng.camera.snap_to_axis(axis)
                self.msg(f"{self._axis_view_name()} view")
                return
        if not self.drag:
            if over3:
                if s_held and not has_image and any(imgui.is_mouse_clicked(k) for k in (0, 1, 2)):
                    self.msg("S + mouse moves the stencil or projection image: load one in Properties first.")
                elif imgui.is_mouse_clicked(0):
                    if alt and shift:
                        self.drag, self.drag_start = "snaporbit", (mx, my, eng.camera.yaw, eng.camera.pitch)
                    elif alt and ctrl:
                        self.drag = "pan_l"
                    elif alt:
                        self.drag = "orbit"
                    elif s_held:
                        self.drag, self.drag_start = "st_rot", (mx, my, list(self._xform()))
                    elif v_held:
                        eng.set_clone_source(*self._mouse_vp())
                        self.msg("Clone source set. Paint with the Clone tool (6).")
                    elif shift:
                        self._straight_line(snap=ctrl)
                    elif ctrl:
                        self.drag, self.drag_start = "flow", (mx, my, b.flow, b.angle)
                    elif self.poly_fill:
                        self._poly_fill_click()
                    else:
                        self._begin_paint()
                elif imgui.is_mouse_clicked(1):
                    if ctrl and alt:
                        self._pick_texture_set()
                    elif s_held:
                        self.drag, self.drag_start = "st_zoom", (mx, my, list(self._xform()))
                    elif alt:
                        self.drag = "zoom"
                    elif ctrl:
                        self.drag, self.drag_start = "size", (mx, my, self.bsize.value, b.hardness,
                                                              self._size_units_per_px())
                    elif shift:
                        self.drag = "light"
                    else:
                        self.drag, self.drag_start = "rmb", (mx, my, 0, 0)
                elif imgui.is_mouse_clicked(2):
                    if s_held:
                        self.drag, self.drag_start = "st_move", (mx, my, list(self._xform()))
                    else:
                        self.drag = "pan"
                if io.mouse_wheel:
                    if ctrl:
                        self.bsize.scale(1.1 ** io.mouse_wheel)
                    else:
                        eng.camera.zoom(io.mouse_wheel)
            elif over2:
                if s_held and has_image and any(imgui.is_mouse_clicked(k) for k in (0, 1, 2)):
                    kind = "st_rot" if imgui.is_mouse_clicked(0) else ("st_zoom" if imgui.is_mouse_clicked(1) else "st_move")
                    self._image_view = "uv"
                    self.drag, self.drag_start = kind, (mx, my, list(self._xform()))
                elif imgui.is_mouse_clicked(0) and alt and not ctrl:
                    view, mapping = self._uv_input()
                    pixel = view.pixel((mx, my))
                    self.drag = "uvrotate"
                    self.drag_start = (mx, my, self.uv.rotation, mapping.uv(pixel), pixel, view.size, shift)
                elif imgui.is_mouse_clicked(0) and alt and ctrl:
                    self.drag, self.drag_start = "uvpan", 0
                elif imgui.is_mouse_clicked(0) and not alt:
                    if v_held:
                        self.msg("UV clone source set." if eng.set_uv_clone_source(self._mouse_uv()) else "Choose a UV island for the clone source.")
                    elif shift:
                        self._uv_straight_line(snap=ctrl)
                    elif ctrl:
                        self.drag, self.drag_start = "flow", (mx, my, b.flow, b.angle)
                    else:
                        self._begin_uv_paint()
                elif imgui.is_mouse_clicked(1):
                    if alt:
                        view, mapping = self._uv_input()
                        pixel = view.pixel((mx, my))
                        self.drag, self.drag_start = "uvzoom", (mx, my, self.uv.zoom, mapping.uv(pixel), pixel, view.size, False)
                    elif ctrl:
                        self.drag, self.drag_start = "size", (mx, my, self.bsize.value, b.hardness, self._size_units_per_px())
                    elif shift:
                        self.drag = "light"
                    else:
                        self.drag, self.drag_start = "uvrmb", (mx, my)
                elif imgui.is_mouse_clicked(2):
                    self.drag, self.drag_start = "uvpan", 2
                if io.mouse_wheel:
                    if ctrl:
                        self.bsize.scale(1.1 ** io.mouse_wheel)
                    else:
                        view, mapping = self._uv_input()
                        pixel = view.pixel((mx, my))
                        self.uv.zoom_by(io.mouse_wheel)
                        self.uv.anchor(mapping.uv(pixel), pixel, view.size)
        if self.drag:
            d = self.drag
            if d in ("paint", "uvpaint", "flow", "snaporbit", "pan_l", "st_rot", "split", "uvrotate"):
                held = imgui.is_mouse_down(0)
            elif d == "orbit":
                held = imgui.is_mouse_down(0) or imgui.is_mouse_down(1)
            elif d in ("zoom", "size", "light", "rmb", "st_zoom", "uvzoom", "uvrmb", "uvpan_r"):
                held = imgui.is_mouse_down(1)
            elif d == "uvpan":
                held = imgui.is_mouse_down(self.drag_start)
            else:
                held = imgui.is_mouse_down(2)
            dx, dy = io.mouse_delta
            vw, vh = max(self.vp_rect[2], 1), max(self.vp_rect[3], 1)
            if d == "orbit":
                eng.camera.orbit(dx, dy)
            elif d == "split":
                _, _, _, x0, w0 = self._split_hit or (0, 0, 0, 0, 1)
                self.split_frac = float(np.clip((mx - x0) / max(w0, 1), 0.15, 0.85))
            elif d == "snaporbit":
                x0, y0, yaw0, p0 = self.drag_start
                q = math.pi / 2
                eng.camera.yaw = round((yaw0 - (mx - x0) * 0.008) / q) * q
                eng.camera.pitch = float(np.clip(round((p0 + (my - y0) * 0.008) / q) * q, -q, q))
            elif d in ("pan", "pan_l"):
                eng.camera.pan(dx, dy, self.vp_rect[3])
            elif d == "zoom":
                eng.camera.zoom(-dy * 0.03)
            elif d == "light":
                eng.renderer.env_rot = float((eng.renderer.env_rot + dx * 0.01 + np.pi) % (2 * np.pi) - np.pi)
            elif d == "size":
                x0, y0, s0, h0, upp = self.drag_start
                self.bsize.value = s0 + (mx - x0) * upp          # the circle grows with the mouse
                b.hardness = float(np.clip(h0 - (my - y0) * 0.004, 0, 1))
            elif d == "flow":
                x0, y0, f0, a0 = self.drag_start
                b.flow = float(np.clip(f0 + (mx - x0) * 0.004, 0, 1))
                b.angle = float((a0 + (my - y0) * 0.5) % 360)
            elif d in ("st_rot", "st_move", "st_zoom"):
                if getattr(self, "_image_view", None) == "uv":
                    vw, vh = self.uv_rect[2:]
                x0, y0, xf0 = self.drag_start
                xf = self._xform()
                if d == "st_rot":
                    rot = xf0[3] + (mx - x0) * 0.5
                    xf[3] = round(rot / 15) * 15 if shift else rot
                elif d == "st_move":
                    xf[0] = xf0[0] + (mx - x0) / vw
                    xf[1] = xf0[1] - (my - y0) / vh
                else:
                    xf[2] = float(np.clip(xf0[2] * math.exp((mx - x0) * 0.006), 0.02, 20))
            elif d == "rmb":
                x0, y0, _, _ = self.drag_start
                if abs(mx - x0) + abs(my - y0) > 4:
                    self.drag = "orbit"          # right drag still orbits
            elif d == "uvpan":
                self.uv.pan(dx, dy, self.uv_rect[2], self.uv_rect[3])
            elif d == "uvpan_r":
                self.uv.pan(dx, dy, self.uv_rect[2], self.uv_rect[3])
            elif d in ("uvrotate", "uvzoom"):
                x0, y0, original, anchor, pixel, size, snap = self.drag_start
                if d == "uvrotate":
                    angle = original + (mx - x0) * .008
                    self.uv.rotation = round(angle / (math.pi / 2)) * (math.pi / 2) if shift or snap else angle
                else:
                    self.uv.zoom = float(np.clip(original * math.exp((my - y0) * .03), self.uv.min_zoom, 32.))
                self.uv.anchor(anchor, pixel, size)
            elif d == "uvrmb":
                x0, y0 = self.drag_start
                if abs(mx - x0) + abs(my - y0) > 4:
                    self.drag = "uvpan_r"
            if not held:
                if d in ("paint", "uvpaint"):
                    if d == "uvpaint":
                        self._paint_uv_at_cursor()
                    else:
                        self._paint_at_cursor(self._pick_cursor())
                    eng.end_stroke()
                if d in ("st_rot", "st_move", "st_zoom"):
                    self._image_view = None
                if d in ("rmb", "uvrmb"):
                    self.quick_open = True
                if d == "split":
                    self._save_settings()
                self.drag = None

    def shortcuts(self):
        io = imgui.get_io()
        if self.rebind:
            self._capture_rebind(io)
            return
        if io.want_text_input:
            return
        if imgui.is_popup_open("", imgui.PopupFlags_.any_popup_id):
            return
        self.reg.dispatch(io, self.msg)
