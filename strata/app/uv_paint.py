"""App: 2D UV view painting input and cursors."""
from __future__ import annotations

import math
import numpy as np
from imgui_bundle import imgui
from ..paint.painter import TOOL_CLONE
from ..ui.theme import V2, col32
from ..paint.viewinput import ViewInput
try:
    from imgui_bundle import portable_file_dialogs as pfd
except Exception:  # pragma: no cover
    pfd = None


class UVPaintMixin:
    # ------------------------------------------------------------------ viewport input
    def _mouse_vp(self):
        """Mouse position in 3D-view framebuffer pixels, origin bottom-left."""
        return tuple(ViewInput(self.vp_rect, self.fb_scale).pixel(imgui.get_io().mouse_pos))

    def _uv_input(self):
        view = ViewInput(self.uv_rect, self.fb_scale)
        return view, self.uv.mapping(*view.size)

    def _mouse_uv(self):
        view, mapping = self._uv_input()
        return mapping.uv(view.pixel(imgui.get_io().mouse_pos))

    def _uv_target_key(self):
        e = self.engine
        effect = e.active_mask_paint()
        return (id(e.mesh), e.ts.pid, e.layer.pid if e.layer else None,
                e.brush.target, effect.pid if effect else None, e.brush.user_channel)

    def _uv_straight_line(self, snap=False):
        e = self.engine
        if self._last_uv_hit is None or self._last_uv_hit[0] != self._uv_target_key():
            self.msg("Paint a UV stroke on this target before drawing a straight line.")
            return
        reason = self._paint_block_reason(uv=True) or e.uv_tool_reason()
        if reason or self.poly_fill:
            self.msg(reason or "Choose Paint for a UV straight line.")
            return
        _, mapping = self._uv_input()
        start, end = np.asarray(self._last_uv_hit[1]), self._mouse_uv()
        if snap:
            a, b = mapping.pixel(start), mapping.pixel(end)
            delta = b - a
            angle = round(math.atan2(delta[1], delta[0]) / (math.pi / 12)) * math.pi / 12
            end = mapping.uv(a + np.linalg.norm(delta) * np.array((math.cos(angle), math.sin(angle))))
        if e.pick_uv(end) is None:
            return
        try:
            if e.begin_uv_stroke(start, mapping, pressure=self.tablet.pressure):
                e.stroke_uv_to(end, pressure=self.tablet.pressure, mapping=mapping)
                e.end_stroke()
                self._last_uv_hit = (self._uv_target_key(), tuple(end))
        except (ValueError, OSError) as error:
            e.cancel_stroke()
            self.msg("UV line failed: " + str(error))

    def _begin_uv_paint(self):
        e = self.engine
        why = self._paint_block_reason(uv=True) or e.uv_tool_reason()
        if self.poly_fill:
            why = "Polygon fill uses the 3D view; choose Paint for UV strokes."
        if why or not e.can_paint():
            self.msg(why or "This layer can't be painted.")
            return
        if e.brush.tool == TOOL_CLONE and self.clone_absolute:
            e.clone_uv_offset = None
        _, mapping = self._uv_input()
        try:
            uv = self._mouse_uv()
            previous = self._last_uv_hit
            resume = self._resume and previous is not None and previous[0] == self._uv_target_key()
            start = previous[1] if resume else uv
            if e.begin_uv_stroke(start, mapping, pressure=self.tablet.pressure):
                if resume:
                    e.stroke_uv_to(uv, pressure=self.tablet.pressure, mapping=mapping)
                self._resume = False
                self.drag = "uvpaint"
                self._last_uv_hit = (self._uv_target_key(), tuple(uv))
        except (ValueError, OSError) as error:
            e.cancel_stroke()
            self.drag = None
            self.msg("UV stroke failed: " + str(error))

    def _paint_uv_at_cursor(self):
        # Capture stays in the originating view; leaving it makes a gap.
        uv = self._mouse_uv() if self._over(self.uv_rect) else (-1., -1.)
        _, mapping = self._uv_input()
        try:
            self.engine.stroke_uv_to(uv, pressure=self.tablet.pressure, mapping=mapping)
            if self.engine.pick_uv(uv) is not None:
                self._last_uv_hit = (self._uv_target_key(), tuple(uv))
        except (ValueError, OSError) as error:
            self.engine.cancel_stroke()
            self.drag = None
            self.msg("UV stroke failed: " + str(error))

    def _draw_uv_cursor(self):
        if not self._over(self.uv_rect) or self.material_ui.transform_tool or self.poly_fill:
            return
        e = self.engine
        info = e.pick_uv(self._mouse_uv())
        if info is None:
            return
        _, mapping = self._uv_input()
        radius = e.uv_brush_radius(info["tri"], mapping) / mapping.units_per_pixel
        mx, my = imgui.get_io().mouse_pos
        sx, sy = self.fb_scale
        points = [V2(mx + math.cos(t) * radius / sx, my + math.sin(t) * radius / sy)
                  for t in np.linspace(0, 2 * math.pi, 65)]
        x, y, w, h = self.uv_rect
        draw = imgui.get_background_draw_list()
        draw.push_clip_rect(V2(x, y), V2(x + w, y + h))
        draw.add_polyline(points, col32(1, 1, 1, .9), 1., int(imgui.ImDrawFlags_.closed))
        draw.pop_clip_rect()
        self._draw_lazy_radius(self.uv_rect)

    def _draw_lazy_radius(self, rect):
        e = self.engine
        stroke = e._stroke or e._tile_stroke
        radius = (stroke.brush if stroke is not None else e.brush).lazy
        if radius <= 0 or self.poly_fill or imgui.get_io().key_alt:
            return

        mx, my = imgui.get_io().mouse_pos
        sx, sy = self.fb_scale
        rx, ry = radius / sx, radius / sy
        dash_count = max(4, round(math.tau * max(rx, ry) / 11))
        step = math.tau / dash_count
        x, y, w, h = rect
        draw = imgui.get_background_draw_list()
        draw.push_clip_rect(V2(x, y), V2(x + w, y + h), True)
        for i in range(dash_count):
            angles = (step * (i + fraction) for fraction in (0, .2, .4, .6))
            points = [V2(mx + math.cos(t) * rx, my + math.sin(t) * ry) for t in angles]
            draw.add_polyline(points, col32(1, 1, 1, .75), 1.25, 0)
        draw.pop_clip_rect()
