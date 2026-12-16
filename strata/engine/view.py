"""Engine: picking, per-frame update and rendering."""
from __future__ import annotations

import time
import numpy as np


class ViewMixin:
    # ------------------------------------------------------------------ viewport
    def _render_pick(self):
        tri_ids = None
        if any(not ts.visible for ts in self.sets):
            visible = [ts.tri_ids for ts in self.sets if ts.visible]
            tri_ids = np.concatenate(visible) if visible else np.empty(0, np.int64)
        self.renderer.render_pick(self.gm, self._vp, *self.view_size, tri_ids=tri_ids,
                                  displaced_sets=self.sets if self.shader_workflow["displacement_meters"] else None)

    def _request_pick(self):
        """Per-frame pick: drawn on first read, skipped while mesh, view and visibility are unchanged.
        Displaced geometry follows the painted height, so it is never treated as unchanged."""
        key = None
        if not self.shader_workflow["displacement_meters"]:
            key = (self.gm, self._vp.tobytes(), tuple(self.view_size),
                   tuple((ts, ts.visible, ts.tri_ids.ctypes.data, len(ts.tri_ids)) for ts in self.sets))
        self.renderer.request_pick(self._render_pick, key)

    def update_view(self, w, h):
        self.view_size = (max(int(w), 1), max(int(h), 1))
        cam = self.camera
        self._vp = cam.proj(self.view_size[0] / self.view_size[1]) @ cam.view()
        if self.gm is not None:
            if self.shader_workflow["displacement_meters"]:
                self.update()
            self._request_pick()

    def pick(self, x, y):
        """(position, normal) under a viewport pixel (origin bottom-left), or None."""
        info = self.renderer.read_pick_info(x, y)
        self._last_pick = info
        return None if info is None else (info["pos"], info["nrm"])

    def pick_info(self, x, y):
        """Like pick(), with uv, triangle, mesh part and texture set index."""
        info = self.renderer.read_pick_info(x, y)
        self._last_pick = info
        if info is not None:
            info["set"] = self._set_of_tri(info["tri"])
        return info

    def _set_of_tri(self, tri):
        mat = self.mesh.tri_material
        if not (0 <= tri < len(mat)):
            return -1
        m = int(mat[tri])
        for i, ts in enumerate(self.sets):
            if m in ts.materials:
                return i
        return 0 if len(self.sets) == 1 else -1

    def update(self):
        self._finish_stroke(apply_only=True)
        while self.undo_stack and self.history_usage() > self.history_budget_bytes:
            self.memory_notice = "Older undo steps were released to stay within the history budget."
            self._release_entry(self.undo_stack.pop(0))
        stroke = self._stroke
        region, composited = None, False
        if (stroke is not None and stroke.region != "full" and stroke.buffers
                and stroke.target in ("layer", "mask")):
            region = stroke.region or (0.0, 0.0, 0.0, 0.0)
        for ts in self.sets:
            if ts.comp is None:
                continue
            root = self._root_index(self.layer, ts) if (ts is self.ts and self.layer is not None) else None
            started = time.perf_counter()
            if ts.dirty:
                # Resume from the snapshot of the unchanged layers below the edit.
                cached = ts.comp._cache_idx
                resume = (cached if ts.dirty_from and cached is not None and cached <= ts.dirty_from
                          and ts.tiles is None else None)
                ts.comp.composite(ts.layers, self.normal_strength, resume_from=resume, cache_at=root)
            elif ts.paint_dirty:
                k = self._root_index(self._stroke_layer, ts) if self._stroke_layer is not None else root
                same_size = region is not None and tuple(stroke.buffers[0].size) == (ts.comp.res, ts.comp.res)
                ts.comp.composite(ts.layers, self.normal_strength, resume_from=k, cache_at=k,
                                  region=region if same_size else None)
            else:
                continue
            if self.renderer.mode == 6 and ts is self.ts and self.layer is not None:
                ts.comp.render_mask(self.layer)
            ts.dirty = ts.paint_dirty = False
            composited = True
            self.gpu.memory.timings.append({"set": ts.pid, "cpu_submission_seconds": time.perf_counter() - started,
                                            "passes": ts.comp.stats["passes"], "layers": ts.comp.stats["layers"]})
        if composited and stroke is not None and stroke is self._stroke:
            stroke.region = None                      # later dabs start a new changed region

    def render(self, rect, cursor=None):
        """Draw the viewport into the bound framebuffer. rect=(x,y,w,h) in framebuffer pixels."""
        target = self.ctx.fbo
        self.update()
        if self.shader_workflow["displacement_meters"]:
            self._request_pick()
        target.use()
        if any(ts.tiles is not None for ts in self.sets if ts.visible):
            self.render_materials(rect)
        else:
            sets = [(ts.key, ts.comp, ts.bakes) for ts in self.sets if ts.visible and ts.comp is not None]
            self.renderer.render_sets(self.gm, self.camera, self._vp, sets, rect)
        self.renderer.draw_symmetry(self.gm, self._vp, rect, self.brush,
                                    [ts.key for ts in self.sets if ts.visible and ts.comp is not None])
        if cursor is not None:
            hit, nrm = cursor
            self.renderer.draw_cursor(hit, nrm, self.brush_radius(hit), self._vp, rect)

    def render_materials(self, rect, indices=None, tile_resolution=512, refresh=True):
        """Stream material/tile outputs into the bound target; report missing tiles.

        Tiled viewport resolution is capped separately from authored/export data.
        Picking continues to use the original mesh and global UV coordinates.
        """
        if (isinstance(tile_resolution, bool) or not isinstance(tile_resolution, (int, np.integer))
                or not 1 <= tile_resolution <= 8192):
            raise ValueError("Tile viewport resolution must be between 1 and 8192")
        indices = list(range(len(self.sets))) if indices is None else list(indices)
        if any(isinstance(index, bool) or not isinstance(index, (int, np.integer))
               or not 0 <= index < len(self.sets) for index in indices):
            raise ValueError("Invalid material viewport index")
        target = self.ctx.fbo
        if refresh:
            self.update()
        target.use()
        self.renderer.render_sets(self.gm, self.camera, self._vp, [], rect)
        diagnostics = []
        for index in indices:
            ts = self.sets[index]
            if not ts.visible:
                continue
            if ts.tiles is None:
                target.use()
                self.renderer.render_sets(self.gm, self.camera, self._vp, [(ts.key, ts.comp, ts.bakes)], rect, background=False)
                continue
            for address in ts.tile_addresses:
                try:
                    with ts.tiles.cached_evaluation(address, min(ts.res, tile_resolution), refresh) as tile:
                        target.use()
                        self.renderer.render_sets(self.gm, self.camera, self._vp, [(ts.key, tile.comp, tile.bakes)],
                                                  rect, background=False, tile_address=address)
                except ValueError as error:
                    diagnostics.append({"set_pid": ts.pid, "udim": address.udim, "message": str(error)})
        target.use()
        self.tile_render_diagnostics = diagnostics
        return diagnostics

    def render_2d(self, rect, channel="color", zoom=1.0, pan=(0.0, 0.0), ts_index=None, wire=False):
        """2D view of a texture-set channel: color, roughness, metallic, height, opacity, normal,
        emissive, mask, or a mesh map (ao, curvature, thickness, id, position, world_normal)."""
        ts = self.sets[self.active if ts_index is None else ts_index]
        target = self.ctx.fbo
        self.update()
        target.use()
        c = ts.comp
        tex, comp = {"color": (c.color, -1), "roughness": (c.rmh, 0), "metallic": (c.rmh, 1),
                     "height": (c.rmh, 2), "opacity": (c.rmh, 3), "normal": (c.normal, -1),
                     "emissive": (c.emissive, -1), "mask": (c.mask_preview, 0)}.get(channel, (None, -1))
        if tex is None and channel in c.user_outputs:
            tex, comp = c.user_outputs[channel], 0
        if tex is None:
            m = ts.bakes.maps().get(channel)
            tex, comp = (m, -1) if m is not None else (c.color, -1)
        return self.renderer.render_2d(self.gm, ts.key, tex, rect, zoom, pan, comp, wire,
                                       color_transform=self.color if channel in ("color", "emissive") else None)
