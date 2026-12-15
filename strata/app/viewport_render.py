"""App: 3D/2D viewport rendering, cursor, fill wireframe and GL error draining."""
from __future__ import annotations

import glfw
import numpy as np
from imgui_bundle import imgui
from ..ui.theme import ICON, V2
try:
    from imgui_bundle import portable_file_dialogs as pfd
except Exception:  # pragma: no cover
    pfd = None


class ViewportRenderMixin:
    def _render_views(self, wh):
        sx, sy = self.fb_scale
        if self.drag == "uvpaint":
            self._paint_uv_at_cursor()
        vx, vy, vw, vh = self.vp_rect
        if vw > 1 and vh > 1:
            rect = (int(vx * sx), int((wh - vy - vh) * sy), int(vw * sx), int(vh * sy))
            self.engine.update_view(rect[2], rect[3])
            self.cursor = self._pick_cursor() if self.drag in (None, "paint") else None
            if self.drag == "paint":
                self._paint_at_cursor(self.cursor)
            self.ctx.screen.use()
            self._render_3d(rect, self.cursor if self._cursor_visible() else None)
        ux, uy, uw, uh = self.uv_rect
        if uw > 1 and uh > 1:
            self.ctx.screen.use()
            self.uv.render(self.engine, (int(ux * sx), int((wh - uy - uh) * sy), int(uw * sx), int(uh * sy)), refresh=not self.paused)
            diagnostics = self.uv.diagnostics
            if diagnostics and diagnostics != getattr(self, "_uv_tile_report", None):
                self.msg("UV tile preview: " + "; ".join(f"{item['udim']}: {item['message']}" for item in diagnostics))
            elif not diagnostics and getattr(self, "_uv_tile_report", None):
                self.msg("UV tile preview refreshed.")
            self._uv_tile_report = diagnostics
            self._draw_uv_cursor()

    def _apply_cursor(self):
        """Show the mouse cursor ImGui asks for (resize arrows over splitters and edges, I-beam in text)."""
        want = imgui.get_mouse_cursor()
        if self._over(self.vp_rect) and self.engine.ts is not None:
            hit = self.engine._last_pick
            if hit is not None and self.engine._set_of_tri(hit["tri"]) != self.engine.active:
                want = imgui.MouseCursor_.not_allowed
        if (self.engine.comp is not None and self._cursor_visible() and want == imgui.MouseCursor_.arrow
                and (self._over_viewport() or self.drag == "paint")):
            want = imgui.MouseCursor_.none           # the brush circle is the cursor on the mesh
        if want == self._cur_cursor:
            return
        self._cur_cursor = want
        name = next((n for n in self._CURSOR_SHAPES if getattr(imgui.MouseCursor_, n, None) == want), None)
        cur = None
        if name is not None:
            if name not in self._glfw_cursors:
                self._glfw_cursors[name] = None
                for shape in self._CURSOR_SHAPES[name]:
                    if hasattr(glfw, shape):
                        try:
                            self._glfw_cursors[name] = glfw.create_standard_cursor(getattr(glfw, shape))
                        except Exception:          # shape missing from this GLFW library build
                            continue
                        if self._glfw_cursors[name]:
                            break
            cur = self._glfw_cursors[name]
        try:
            glfw.set_input_mode(self.window, glfw.CURSOR,
                                glfw.CURSOR_HIDDEN if want == imgui.MouseCursor_.none else glfw.CURSOR_NORMAL)
            glfw.set_cursor(self.window, cur)        # None restores the normal arrow
        except Exception:
            pass

    def _render_3d(self, rect, cursor):
        """engine.render(), plus Painter's view options: pause, texture-set isolation, quick-mask display."""
        e = self.engine
        r = e.renderer
        if not self.paused:
            e.update()
        mode = r.mode
        if self.quick_edit and e.ts is not None and e.ts.quick is not None:
            e.gpu.blit(e.ts.quick, e.comp.mask_preview)      # show the quick mask while editing it
            r.mode = 6
        self.ctx.screen.use()
        sets = [(ts.key, ts.comp, ts.bakes) for i, ts in enumerate(e.sets)
                if ts.visible and ts.comp is not None and (not self.isolate or i == e.active)]
        if any(ts.tiles is not None for i, ts in enumerate(e.sets) if ts.visible and (not self.isolate or i == e.active)):
            diagnostics = e.render_materials(rect, [e.active] if self.isolate else None, refresh=not self.paused)
            if diagnostics and diagnostics != getattr(self, "_tile_render_report", None):
                self.msg("Tiled preview: " + "; ".join(f"{item['udim']}: {item['message']}" for item in diagnostics))
            elif not diagnostics and getattr(self, "_tile_render_report", None):
                self.msg("Tiled preview refreshed.")
            self._tile_render_report = diagnostics
        else:
            r.render_sets(e.gm, e.camera, e._vp, sets, rect)
        r.mode = mode
        if self.poly_fill and sets:
            self._draw_fill_wire(rect, cursor)
        self._draw_set_highlight(rect)
        r.draw_symmetry(e.gm, e._vp, rect, e.brush, [key for key, _, _ in sets])
        if cursor is not None:
            hit, nrm = cursor
            r.draw_cursor(hit, nrm, e.brush_radius(hit), e._vp, rect)
            self._draw_lazy_radius(self.vp_rect)

    def _draw_fill_wire(self, rect, cursor):
        """Polygon fill shows the mesh's faces and edges, and tints what a click would fill."""
        e = self.engine
        topo = e.mesh.topology
        visible = (e.active,) if e.ts.visible else ()
        only = np.concatenate([e.sets[i].tri_ids for i in visible]) if visible else np.empty(0, np.int64)
        key = (id(e.mesh), visible)
        hl = None
        tri = (e._last_pick or {}).get("tri", -1) if cursor is not None else -1
        if 0 <= tri < topo.n_tris and e.ts is not None:
            hk = (id(e.mesh), int(tri), self.fill_mode, e.active)
            if self._wire_hl is None or self._wire_hl[0] != hk:
                tris = topo.expand([tri], self.fill_mode)
                tris = tris[np.isin(tris, e.ts.tri_ids)]
                self._wire_hl = (hk, e.mesh.positions[e.mesh.indices[tris]])
            hl = self._wire_hl
        e.renderer.draw_wire(key, lambda: topo.wire_segments(only), e.camera, e._vp, rect, hl)

    def _draw_set_highlight(self, rect):
        e = self.engine
        chosen = self._hover_set
        io = imgui.get_io()
        if (chosen is None and io.key_ctrl and io.key_alt and self._over(self.vp_rect)
                and not any(imgui.is_mouse_down(k) for k in (0, 1, 2))):
            info = e.pick_info(*self._mouse_vp())
            chosen = info["set"] if info else None
        if chosen is None or not 0 <= chosen < len(e.sets) or not e.sets[chosen].visible:
            return
        empty = np.empty((0, 2, 3), np.float32)
        ts = e.sets[chosen]
        key = ("set-hover", id(e.mesh), ts.pid)
        e.renderer.draw_wire(("set-hover-empty",), lambda: (empty, empty), e.camera, e._vp, rect,
                             (key, e.mesh.positions[e.mesh.indices[ts.tri_ids]]))

    def welcome(self, vp):
        x, y, w, h = vp
        imgui.set_next_window_pos(V2(x + w / 2, y + h / 2), 0, V2(0.5, 0.5))
        imgui.begin("##welcome", None, imgui.WindowFlags_.no_decoration | imgui.WindowFlags_.always_auto_resize
                    | imgui.WindowFlags_.no_saved_settings)
        imgui.text("No project open")
        imgui.text_disabled("Drop a mesh or .strata file here, or:")
        self._cmd_btn(ICON.plus, "file.new", label="New project  (Ctrl+N)")
        imgui.same_line()
        self._cmd_btn(ICON.open, "file.open", label="Open  (Ctrl+O)")
        imgui.end()

    def _drain_gl_errors(self):
        # moderngl never checks glGetError, but the PyOpenGL-based ImGui backend does, so a
        # stale flag from a harmless driver query would surface there as an exception.
        for _ in range(16):
            if self.ctx.error == "GL_NO_ERROR":
                break
