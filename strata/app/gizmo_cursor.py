"""App: axis gizmo, brush size space, cursor picking, line/fill tools and fill projection."""
from __future__ import annotations

import math
import numpy as np
from imgui_bundle import imgui
from ..paint.painter import TOOL_CLONE
from ..ui.theme import V2, col32
try:
    from imgui_bundle import portable_file_dialogs as pfd
except Exception:  # pragma: no cover
    pfd = None
from .common import FILL_MODES


class GizmoCursorMixin:
    # ------------------------------------------------------------------ axis gizmo
    _AXES = (("x", 0, (0.86, 0.36, 0.36)), ("y", 1, (0.52, 0.78, 0.38)), ("z", 2, (0.38, 0.58, 0.90)))
    _VIEW_NAMES = {"+z": "Front", "-z": "Back", "+x": "Right", "-x": "Left", "+y": "Top", "-y": "Bottom"}

    _gizmo_hover_axis = None

    def _draw_gizmo(self):
        """World-axis gizmo in the 3D view's bottom-right corner. Clicking an axis end views along it."""
        self._gizmo = None
        vx, vy, vw, vh = self.vp_rect
        s = self.ui_scale
        rad = 34 * s
        if vw < 4 * rad or vh < 4 * rad:
            return
        cx, cy = vx + vw - rad - 16 * s, vy + vh - rad - 16 * s
        rot = self.engine.camera.view()[:3, :3]
        dl = imgui.get_background_draw_list()
        mx, my = imgui.get_io().mouse_pos
        hover = self._gizmo_axis_at(mx, my) if self._over(self.vp_rect) else None
        if hover is not None or self.drag == "snaporbit":
            dl.add_circle_filled(V2(cx, cy), rad + 10 * s, col32(1, 1, 1, 0.06), 32)
        ends = []
        for name, i, col in self._AXES:
            d = rot[:, i]                       # world axis in camera space: x right, y up, z towards viewer
            for sign in (1, -1):
                ends.append((sign * d[2], f"{'+' if sign > 0 else '-'}{name}", sign, col,
                             cx + sign * d[0] * rad, cy - sign * d[1] * rad))
        ends.sort(key=lambda t: t[0])          # far ends first
        r_pos, r_neg = 8.5 * s, 6 * s
        hit = []
        for depth, axis, sign, col, ex, ey in ends:
            hov = self._gizmo_hover_axis == axis
            if sign > 0:
                dl.add_line(V2(cx, cy), V2(ex, ey), col32(*col, 0.9), 2 * s)
                dl.add_circle_filled(V2(ex, ey), r_pos, col32(*col, 1.0), 20)
                if hov:
                    dl.add_circle(V2(ex, ey), r_pos + 1.5 * s, col32(1, 1, 1, 0.95), 20, 1.5 * s)
                lab = axis[1].upper()
                ts = imgui.calc_text_size(lab)
                dl.add_text(V2(ex - ts.x / 2, ey - ts.y / 2), col32(0.08, 0.08, 0.09), lab)
                hit.append((axis, ex, ey, r_pos + 2 * s))
            else:
                dl.add_circle_filled(V2(ex, ey), r_neg, col32(*col, 0.35 if not hov else 0.7), 20)
                dl.add_circle(V2(ex, ey), r_neg, col32(*col, 0.8), 20, 1.0 * s)
                hit.append((axis, ex, ey, r_neg + 2 * s))
        self._gizmo = hit
        self._gizmo_hover_axis = None
        if hover is not None:
            self._gizmo_hover_axis = hover
            imgui.set_tooltip(f"{self._VIEW_NAMES[hover]} view ({hover.upper()})\n"
                              "Alt+Shift+Left drag snaps between axis views")

    def _gizmo_axis_at(self, mx, my):
        """Axis end of the gizmo under the mouse ('+x', '-y', ...) or None."""
        best = None
        for axis, ex, ey, r in reversed(self._gizmo or []):      # nearest ends were drawn last
            if (mx - ex) ** 2 + (my - ey) ** 2 <= r * r:
                best = axis
                break
        return best

    def _axis_view_name(self):
        """'Front', 'Top', ... when the camera looks straight along an axis, else 'Free'."""
        cam = self.engine.camera
        q = math.pi / 2
        if abs(abs(cam.pitch) - q) < 1e-3:
            return "Top" if cam.pitch > 0 else "Bottom"
        if abs(cam.pitch) > 1e-3 or abs(cam.yaw / q - round(cam.yaw / q)) > 1e-3:
            return "Free"
        return {0: "Front", 1: "Right", 2: "Back", 3: "Left"}[int(round(cam.yaw / q)) % 4]

    def _set_size_space(self, space):
        """Switch the brush size space, keeping the circle the same size on screen right now."""
        px = self.bsize.value / self._size_units_per_px()
        self.engine.brush.size_space = int(space)
        self.bsize.value = px * self._size_units_per_px()
        self.settings["brush_space"] = int(space)
        self._save_settings()

    def _size_units_per_px(self):
        """How much the size value changes per screen pixel of brush diameter, under the cursor
        (or at the middle of the mesh)."""
        e, b = self.engine, self.engine.brush
        sp = int(b.size_space)
        if sp == 0 or e.mesh is None:
            return 1.0
        hit = self.cursor[0] if self.cursor is not None else e.camera.target
        wpp = e.camera.world_per_pixel(hit, max(e.view_size[1], 1))
        if sp == 1:                                  # diameter = 2 * size_obj * mesh radius
            return 100 * wpp / (2 * e.mesh.radius)
        tri = (e._last_pick or {}).get("tri", -1)    # UV: diameter = size_uv * world-per-UV
        topo = e.mesh.topology
        per_uv = topo.uv_scale(tri) if 0 <= tri < topo.n_tris else e.mesh.radius
        return 100 * wpp / max(per_uv, 1e-9)

    def _over(self, rect):
        io = imgui.get_io()
        mx, my = io.mouse_pos
        x, y, w, h = rect
        return w > 1 and h > 1 and x <= mx < x + w and y <= my < y + h and not io.want_capture_mouse

    def _over_viewport(self):
        return self._over(self.vp_rect)

    def _pick_cursor(self):
        if not (self._over_viewport() or self.drag == "paint"):
            return None
        hit = self.engine.pick(*self._mouse_vp())
        if hit is not None and self.engine._set_of_tri(self.engine._last_pick["tri"]) != self.engine.active:
            return None
        return hit

    def _cursor_visible(self):
        return (self.cursor is not None and not imgui.get_io().key_alt and self._gizmo_hover_axis is None
                and not self.material_ui.transform_tool)

    def _paint_at_cursor(self, hit):
        if hit is None:
            self.engine.break_stroke_path()
            return
        try:
            self.engine.stroke_to(hit[0], pressure=self.tablet.pressure)
        except (ValueError, OSError) as error:
            self.engine.cancel_stroke()
            self.drag = None
            self.msg("3D stroke failed: " + str(error))
            return
        self._last_hit = hit[0]

    def _begin_paint(self):
        eng, b = self.engine, self.engine.brush
        why = self._paint_block_reason()
        if why or not eng.can_paint():
            self.msg(why or "This layer can't be painted.")
            return
        hit = eng.pick(*self._mouse_vp())
        if hit is None:
            return
        if eng._set_of_tri(eng._last_pick["tri"]) != eng.active:
            self.msg("This surface belongs to another texture set. Ctrl+Alt+Right click selects it.")
            return
        if b.tool == TOOL_CLONE and self.clone_absolute:
            eng.clone_offset = None            # absolute source: every stroke starts at the source
        if self._resume and self._last_hit is not None:
            self._resume = False
            if self._line_from_last(end=False):
                self.drag = "paint"
                return
        try:
            started = eng.begin_stroke(hit[0], pressure=self.tablet.pressure)
        except (ValueError, OSError) as error:
            self.msg("3D stroke failed: " + str(error))
            return
        if started:
            self.drag = "paint"
            self._last_hit = hit[0]

    def _line_from_last(self, snap=False, end=True):
        """Painter's Shift+click: a straight stroke from the end of the last one to the cursor."""
        eng, b = self.engine, self.engine.brush
        p0 = eng._view().project(self._last_hit)
        if p0 is None:
            return False
        x1, y1 = self._mouse_vp()
        dx, dy = x1 - p0[0], y1 - p0[1]
        if snap:
            length, step = math.hypot(dx, dy), math.pi / 12
            ang = round(math.atan2(dy, dx) / step) * step
            dx, dy = length * math.cos(ang), length * math.sin(ang)
        if b.tool == TOOL_CLONE and self.clone_absolute:
            eng.clone_offset = None
        if not eng.begin_stroke(self._last_hit, pressure=self.tablet.pressure):
            return False
        n = max(2, int(math.hypot(dx, dy) / 2))
        for k in range(1, n + 1):
            t = k / n
            hit = eng.pick(p0[0] + dx * t, p0[1] + dy * t)
            if hit is None or eng._set_of_tri(eng._last_pick["tri"]) != eng.active:
                eng.break_stroke_path()
            else:
                eng.stroke_to(hit[0], pressure=self.tablet.pressure)
                self._last_hit = hit[0]
        if end:
            eng.end_stroke()
        return True

    def _straight_line(self, snap):
        why = self._paint_block_reason()
        if why or not self.engine.can_paint():
            self.msg(why or "This layer can't be painted.")
            return
        if self._last_hit is None:
            self.msg("Shift+click draws a straight line from the end of the last stroke: paint a stroke first.")
            return
        self._line_from_last(snap=snap)

    def _poly_fill_click(self):
        eng, b = self.engine, self.engine.brush
        why = self._paint_block_reason(polygon=True)
        if why:
            self.msg(why)
            return
        tris = eng.select_triangles(*self._mouse_vp(), self.fill_mode)
        if len(tris) == 0:
            return
        try:
            filled = eng.polygon_fill(tris, erase=b.mode == 1)
        except (ValueError, OSError) as error:
            self.msg("Polygon fill failed: " + str(error))
            return
        if filled:
            self.msg(f"{'Erased' if b.mode else 'Filled'} {FILL_MODES[self.fill_mode].lower()}  ({len(tris)} triangles)")

    def _pick_texture_set(self):
        eng = self.engine
        info = eng.pick_info(*self._mouse_vp())
        if info is None or info.get("set", -1) < 0:
            self.msg("No texture set under the cursor.")
            return
        eng.set_active(info["set"])
        self.sel_uids, self._last_primary = set(), None
        self.msg(f"Texture set: {eng.ts.name}")

    def _finish_fill_projection(self, cancel=False):
        gesture = getattr(self, "_fill_projection_drag", None)
        if gesture is not None:
            if self.engine._edit_transaction is gesture["transaction"]:
                (self.engine.cancel_edit if cancel else self.engine.commit_edit)()
            self._fill_projection_drag = None
            if self.drag == "fill_projection":
                self.drag = None

    def _fill_projection_input(self, over3, over2):
        """Edit the same projection properties as numeric controls in one gesture."""
        io = imgui.get_io()
        ui, eng = self.material_ui, self.engine
        gesture = self._fill_projection_drag
        lay = eng.layer
        valid = (lay is not None and lay.kind == "fill" and eng.brush.target == 0
                 and (bool(lay.maps) or lay.authored is not None) and lay.pid == ui.transform_layer_pid and ui.transform_tool is not None)
        if gesture is not None:
            if not valid or self.engine._edit_transaction is not gesture["transaction"]:
                self._finish_fill_projection(cancel=True)
                return True
            if imgui.is_key_pressed(imgui.Key.escape):
                self._finish_fill_projection(cancel=True)
                return True
            mx, my = io.mouse_pos
            dx, dy = mx - gesture["mouse"][0], my - gesture["mouse"][1]
            original = gesture["original"]
            if gesture["tool"] == "translate":
                w, h = gesture["size"]
                values = {"offset": [original["offset"][0] - dx / w,
                                     original["offset"][1] + dy / h]}
            elif gesture["tool"] == "warp":
                corners=[list(point) for point in original["warp"]]
                index=gesture["corner"];w,h=gesture["size"]
                if index>=4:
                    offsets=[list(point) for point in original["interior"]]
                    offsets[index-4]=np.clip(np.asarray(offsets[index-4])+[dx/w,-dy/h],-.12,.12).tolist()
                    values={"interior":offsets}
                else:
                    corners[index]=[corners[index][0]+dx/w,corners[index][1]-dy/h]
                    values={"warp":corners}
            elif gesture["tool"] == "rotate":
                angle = original["rotation"] + dx * .5
                values = {"rotation": round(angle / 15) * 15 if io.key_shift else angle}
            else:
                factor = math.exp(float(np.clip(dx * .006, -8, 8)))
                values = {"scale": [float(np.sign(value) * np.clip(abs(value) * factor, .001, 1000))
                                    for value in original["scale"]]}
            try:
                eng.set_projection(lay, **values)
            except Exception as error:
                self._finish_fill_projection(cancel=True)
                self.msg(f"Projection edit failed: {error}")
                return True
            if not imgui.is_mouse_down(0):
                self._finish_fill_projection()
            return True
        if not valid or io.key_alt or io.key_ctrl or self.drag:
            return False
        if imgui.is_key_pressed(imgui.Key.escape):
            ui.transform_tool = None
            return True
        if not (over3 or over2):
            return False
        imgui.set_mouse_cursor(imgui.MouseCursor_.resize_all)
        if imgui.is_mouse_clicked(0):
            self._finish_property_edit()
            rect = self.vp_rect if over3 else self.uv_rect
            transaction = eng.begin_edit(lay.proj, label=ui.transform_tool.title() + " fill projection")
            self._fill_projection_drag = {
                "transaction": transaction, "tool": ui.transform_tool,
                "mouse": tuple(io.mouse_pos), "size": (max(rect[2], 1), max(rect[3], 1)),
                "corner":ui.warp_corner,
                "original": {"interior":lay.proj.interior or [[0.,0.]]*4,"warp":lay.proj.warp or [[0.,0.],[1.,0.],[1.,1.],[0.,1.]],"offset": list(lay.proj.offset), "scale": list(lay.proj.scale),
                             "rotation": lay.proj.rotation}}
            self.drag = "fill_projection"
            return True
        return False
