"""Engine: brush strokes in 3D and UV space."""
from __future__ import annotations

import time
import numpy as np
from ..stack.layers import Effect
from ..paint.painter import Stroke, Surface, View, TOOL_CLONE, TOOL_SMUDGE
from ..paint.viewinput import UVMapping, uv_triangle
from ..project import deltas
from ..project.journal import freeze_brush


class StrokeMixin:
    # ------------------------------------------------------------------ painting
    def brush_radius(self, hit, tri=-1, brush=None):
        b = self.brush if brush is None else brush
        if b.size_space == 1 and self.mesh is not None:
            return b.size_obj * self.mesh.radius
        if b.size_space == 2 and self.mesh is not None:
            topo = self.mesh.topology
            if tri < 0 and self._last_pick is not None:
                tri = self._last_pick.get("tri", -1)
            s = topo.uv_scale(tri) if 0 <= tri < topo.n_tris else self.mesh.radius
            return b.size_uv * 0.5 * s
        return b.size_px * 0.5 * self.camera.world_per_pixel(hit, self.view_size[1])

    def can_paint(self):
        lay = self.layer
        if self.brush.target == 2:
            return self.ts is not None
        if lay is None or not lay.visible:
            return False
        if self.brush.target == 1:
            effect = self.active_mask_paint()
            return effect is None or (effect.enabled and lay.mask_enabled)
        return lay.kind == "paint"

    def _view(self) -> View:
        cam = self.camera
        return View(vp=self._vp, size=self.view_size, campos=cam.eye, right=cam.right,
                    pick_pos=self.renderer.pick_pos, pick_uv=self.renderer.pick_uv,
                    wpp=lambda p: cam.world_per_pixel(p, self.view_size[1]))

    def _surface(self, hit, pressure=1.0, info=None) -> Surface:
        hit = np.asarray(hit, float)
        if info is None and self._last_pick is not None and np.linalg.norm(self._last_pick["pos"] - hit) < 1e-5:
            info = self._last_pick
        if info is None:
            px = self._view().project(hit)
            if px is not None:
                info = self.renderer.read_pick_info(px[0], px[1])
                if info is not None and np.linalg.norm(info["pos"] - hit) > self.mesh.radius * 0.05:
                    info = None
        if info is None:
            return Surface(hit, np.array([0.0, 1.0, 0.0]), np.zeros(2), -1, pressure)
        return Surface(hit, np.asarray(info["nrm"], float), np.asarray(info["uv"], float),
                       int(info.get("tri", -1)), pressure)

    def ensure_quick_mask(self, value=1.0):
        ts = self.ts
        if ts.quick is None:
            ts.quick = self.gpu.texture((ts.res, ts.res), 1)
            self.gpu.fill(ts.quick, (value, value, value, 1))
        return ts.quick

    def clear_quick_mask(self, value=1.0):
        self.gpu.fill(self.ensure_quick_mask(value), (value, value, value, 1))

    def set_clone_source(self, x, y):
        """Viewport pixel (origin bottom-left) the clone tool copies from."""
        self.clone_source = np.array([float(x), float(y)])
        self.clone_offset = None

    def begin_stroke(self, hit, pressure=1.0, info=None, seed=None, view=None):
        if self.shader_workflow["displacement_meters"] and (view is None or view.uv_mapping is None):
            return False  # Edit in UV space while inspecting displaced geometry.

        if self.ts is not None and self.ts.tiles is not None:
            if self.brush.tool in (TOOL_CLONE, TOOL_SMUDGE) or self.brush.target == 2 or self.quick_mask_enabled:
                raise ValueError("Tiled clone, smudge and quick-mask strokes are not integrated yet")
            if not self.can_paint() or (self.brush.target == 0 and not self.brush.user_channel and not any(self.brush.enabled)):
                return False
            self.commit_edit()
            self._finish_stroke()
            surface = self._surface(hit, pressure, info)
            if surface.tri not in self.ts.tri_ids:
                return False
            from ..udim.tilestroke import TileStroke
            self._tile_stroke = TileStroke(self.ts.tiles, pressure=pressure, seed=seed, surface=surface,
                                           view=self._view() if view is None else view)
            return True
        self.commit_edit()
        lay = self.layer
        if not self.can_paint():
            return False
        self._finish_stroke()
        b = freeze_brush(self.brush)
        if b.user_channel and b.user_channel not in self.user_channels:
            raise ValueError("The selected user channel is no longer declared")
        if b.target == 0 and not b.user_channel and not any(b.enabled):
            return False
        target = {0: "layer", 1: "mask", 2: "quick"}.get(int(b.target), "layer")
        effect = self.active_mask_paint() if target == "mask" else None
        if target == "mask" and effect is None and (lay.mask_tex is None or not lay.has_mask):
            self.add_mask(0.0 if b.mask_value > 0.5 else 1.0, layer=lay)
        if target == "layer":
            textures = lay.tex
        elif target == "mask":
            textures = effect.tex if effect is not None else lay.mask_tex
        else:
            textures = self.ensure_quick_mask()
        view = self._view() if view is None else view
        surf = self._surface(hit, pressure, info)
        offset = None
        if int(b.tool) == TOOL_CLONE:
            if view.uv_mapping is not None:
                source = getattr(self, "clone_uv_source", None)
                if source is None:
                    return False
                if getattr(self, "clone_uv_offset", None) is None:
                    self.clone_uv_offset = np.asarray(source) - surf.uv
                offset = view.uv_mapping.pixel_delta(self.clone_uv_offset)
            else:
                if self.clone_source is None:
                    return False
                if self.clone_offset is None:
                    start = view.project(surf.pos)
                    self.clone_offset = self.clone_source - (start if start is not None else 0)
                offset = self.clone_offset
        quick = self.ts.quick if (self.quick_mask_enabled and target != "quick") else None
        self._stroke = Stroke(self.painter, self.gm, self.ts.key, b, view,
                              lambda p, tri: self.brush_radius(p, tri), target, textures, quick=quick,
                              mask_value=b.mask_value, clone_offset=offset,
                              seed=b.seed if seed is None else seed)
        frozen = self._stroke.brush
        stroke = self._stroke
        if view.uv_mapping is not None:
            stroke.radius_fn = lambda p, tri: self.uv_brush_radius(tri, stroke.view.uv_mapping, frozen)
        else:
            stroke.radius_fn = lambda p, tri: self.brush_radius(p, tri, brush=frozen)
        self._stroke_layer = (effect or lay) if target != "quick" else None
        self.journal.begin(self, stroke, self._stroke_layer)
        self._stroke.start(surf)
        self._mark_stroke_dirty()
        return True

    def _mark_stroke_dirty(self):
        if self._stroke is None or self._stroke.target == "quick":
            return
        owner = self._stroke_layer
        for ts in self.sets:
            if any(layer is owner or any(effect is owner for effect in layer.mask_effects) for layer in self._walk(ts.layers)):
                ts.paint_dirty = True

    def _sample_stroke(self, view, pixel, pressure):
        if view.uv_mapping is not None:
            info = self.pick_uv(view.uv_mapping.uv(pixel))
        else:
            info = self.renderer.read_pick_info(*pixel)
            if info is not None and self._set_of_tri(info["tri"]) != self.active:
                return None
        return None if info is None else self._surface(info["pos"], pressure, info)

    def break_stroke_path(self):
        tile = getattr(self, "_tile_stroke", None)
        stroke = tile.recorder if tile is not None else self._stroke
        if stroke is not None:
            stroke.break_path()

    def stroke_to(self, hit, pressure=1.0, info=None):
        if getattr(self, "_tile_stroke", None) is not None:
            try:
                if self._tile_stroke.operation["coordinate_space"] != "surface":
                    raise ValueError("Use stroke_uv_to for a UV stroke")
                self._tile_stroke.feed_surface(self._surface(hit, pressure, info), self._view())
            except Exception:
                self.cancel_stroke()
                raise
            return
        if self._stroke is None:
            return
        if self._stroke.view.uv_mapping is not None:
            raise ValueError("Use stroke_uv_to for a UV stroke")
        self._stroke.view = self._view()
        self._stroke.feed(self._surface(hit, pressure, info), self._sample_stroke)
        self._mark_stroke_dirty()

    def end_stroke(self):
        self._finish_stroke()

    def pick_uv(self, uv):
        """Native UV sample in the active set; None on empty/outside-tile background."""
        if self.ts is None or self.mesh is None:
            return None
        tri = uv_triangle(self.mesh, self.ts.tri_ids, uv, single_tile=self.ts.tiles is None)
        if tri is None:
            return None
        uv = np.asarray(uv, float)
        return {"pos": np.array([*uv, 0.]), "nrm": np.array([0., 0., 1.]), "uv": uv,
                "tri": tri, "set": self.active}

    def uv_brush_radius(self, tri, mapping, brush=None):
        b = self.brush if brush is None else brush
        if b.size_space == 0:
            return b.size_px * .5 * mapping.units_per_pixel
        if b.size_space == 2:
            return b.size_uv * .5
        scale = self.mesh.topology.uv_scale(tri) if tri >= 0 else self.mesh.radius
        return b.size_obj * self.mesh.radius / max(scale, 1e-9)

    def uv_tool_reason(self):
        if self.ts is not None and self.ts.tiles is not None:
            if self.brush.tool in (TOOL_CLONE, TOOL_SMUDGE) or self.brush.target == 2 or self.quick_mask_enabled:
                return "Tiled clone, smudge and quick-mask strokes are not integrated yet."
        if self.brush.symmetry:
            return "Object symmetry is unavailable in 2D: turn Symmetry off, or paint in 3D."
        if self.brush.tool == TOOL_CLONE and getattr(self, "clone_uv_source", None) is None:
            return "Clone in 2D: hold V and click a UV island to set a separate UV source."
        return ""

    def set_uv_clone_source(self, uv):
        if self.pick_uv(uv) is None:
            return False
        self.clone_uv_source = np.asarray(uv, float).copy()
        self.clone_uv_offset = None
        return True

    def _uv_view(self, mapping):
        return View(np.eye(4), mapping.size, np.array([0., 0., 1.]), np.array([1., 0., 0.]),
                    self.bakes.cov, None, lambda p: mapping.units_per_pixel, uv_mapping=mapping)

    def begin_uv_stroke(self, uv, mapping: UVMapping, pressure=1., seed=None):
        info = self.pick_uv(uv)
        if info is None or self.uv_tool_reason():
            return False
        if self.ts.tiles is not None:
            if not self.can_paint() or (self.brush.target == 0 and not self.brush.user_channel and not any(self.brush.enabled)):
                return False
            self.commit_edit()
            self._finish_stroke()
            from ..udim.tilestroke import TileStroke
            self._tile_stroke = TileStroke(self.ts.tiles, uv, mapping, pressure, seed)
            return True
        view = self._uv_view(mapping)
        return self.begin_stroke(info["pos"], pressure, info, seed, view=view)

    def stroke_uv_to(self, uv, pressure=1., mapping=None):
        if getattr(self, "_tile_stroke", None) is not None:
            try:
                self._tile_stroke.feed(uv, pressure, mapping)
            except Exception:
                self.cancel_stroke()
                raise
            return
        if self._stroke is None:
            return
        if self._stroke.view.uv_mapping is None:
            raise ValueError("Use stroke_to for a 3D stroke")
        if mapping is not None:
            self._stroke.view = self._uv_view(mapping)
            if self._stroke.tool == TOOL_CLONE:
                self._stroke.clone_offset = mapping.pixel_delta(self.clone_uv_offset)
        info = self.pick_uv(uv)
        if info is None:
            self._stroke.recorded_samples.append({"event": "break", "uv": np.asarray(uv).tolist(),
                                                  "seconds": time.monotonic() - self._stroke.started_at})
            self._stroke.last = None  # reentry starts a fresh dab, without bridging empty space
            self._stroke.last_px = None
            self._stroke.carry = 0.
            return
        self._stroke.feed(self._surface(info["pos"], pressure, info), self._sample_stroke)
        self._mark_stroke_dirty()

    def _finish_stroke(self, apply_only=False):
        if getattr(self, "_tile_stroke", None) is not None:
            if not apply_only:
                session, self._tile_stroke = self._tile_stroke, None
                try:
                    session.finish()
                except Exception:
                    session.cancel()
                    raise
            return
        st = self._stroke
        if st is None:
            return
        st.apply()
        if apply_only:
            return
        snap = st.release(keep_snapshot=True)
        owner = self.ts if st.target == "quick" else self._stroke_layer
        regions = {}
        try:
            for key, texture in snap.items():
                bounds = deltas.changed_bounds(self.gpu, texture, self._delta_texture(owner, key, st.target))
                if bounds is not None:
                    regions[key] = (bounds, deltas.crop(self.gpu, texture, bounds))
        except Exception as error:
            for _, texture in regions.values():
                texture.release()
            self.memory_notice = f"Region history fallback: {error}"
            entry = (("quick", self.ts, {"quick": snap["mask"]}) if st.target == "quick" else ("tex", owner, snap))
            self._push_undo(entry, journal_stroke=True)
        else:
            for texture in snap.values():
                texture.release()
            if regions or (st.dabs and st.target != "quick"):
                self._push_undo(("delta", owner, regions, self._edit_serial, st.target), journal_stroke=True)
        self._stroke = None
        self._stroke_layer = None
        try:
            self.journal.finish(self, st, owner)
        except Exception:
            self.journal.invalidate(owner, st.target)
            raise
        finally:
            self.journal.remember(self._edit_serial)

    @staticmethod
    def _delta_texture(owner, key, target):
        if target == "quick":
            return owner.quick
        if target == "mask":
            return owner.tex if isinstance(owner, Effect) else owner.mask_tex
        return owner.tex[key]

    def _cancel_stroke(self):
        if getattr(self, "_tile_stroke", None) is not None:
            session, self._tile_stroke = self._tile_stroke, None
            session.cancel(restore=False)
        if self._stroke is not None:
            self._stroke.release()
            self._stroke = None
            self._stroke_layer = None

    def cancel_stroke(self):
        """Restore authored pixels without allocating another snapshot (budget-safe)."""
        if getattr(self, "_tile_stroke", None) is not None:
            session, self._tile_stroke = self._tile_stroke, None
            session.cancel()
            return True
        if self._stroke is None:
            return False
        stroke, owner = self._stroke, self._stroke_layer
        target = self.ts if stroke.target == "quick" else owner
        for key, saved in stroke.snapshot.items():
            self.gpu.blit(saved, self._delta_texture(target, key, stroke.target))
        self._cancel_stroke()
        self._invalidate_properties([self] if stroke.target == "quick" else [owner])
        return True
