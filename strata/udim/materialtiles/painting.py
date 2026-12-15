"""MaterialTiles: polygon fill, UV recording and dab application."""

import copy
from contextlib import contextmanager
import numpy as np
from ..tilestore import TileStore
from ...paint.paintstore import PaintTextures
from ...stack.layers import Layer, Brush
from ...stack.channels import CHANNEL_DESCRIPTORS
from ...stack.userchannels import descriptor
from ...render.gpu import GPUMesh
from ...paint.painter import Stroke, Surface, View, Dab, TOOL_CLONE, TOOL_SMUDGE, TOOL_PROJECTION
from ...paint.viewinput import uv_triangle
from ...project.journal import freeze_brush, validate_operation
from ...render import shaders as S
from .common import raster_name, snapshot_bytes, operation_from_stroke, touches_tile, unscissored, tile_views, _Recorder, _LeasePaint


class PaintingMixin:
    def fill_triangles(self, owner, tris, brush, mask=False, erase=False, value=1.):
        """Stage a raster fill; flatten only this owner's affected target for replay."""
        e = self.engine
        if mask and (not isinstance(value, (int, float)) or not np.isfinite(value) or not 0 <= value <= 1):
            raise ValueError("Mask fill must be finite and between zero and one")
        selected_tiles = {address: np.intersect1d(tris, self.layout.pages[address].source_triangles)
                          for address in self.addresses}
        if not any(len(selected) for selected in selected_tiles.values()):
            return False
        before = self.snapshot()
        flags = [(layer, layer.has_mask) for layer in e._walk(self.ts.layers)]
        target = "mask" if mask else "layer"
        names = {raster_name(owner.pid, "mask")} if mask else {raster_name(owner.pid, channel.key) for channel in list(CHANNEL_DESCRIPTORS) + [descriptor(key) for key in e.user_channels]}
        initial_state = before
        if mask and isinstance(owner, Layer) and not owner.has_mask:
            meta = copy.deepcopy(before[0])
            for backing in (meta["backing"], meta["base"]):
                for page in backing["pages"]:
                    page["textures"] = [record for record in page["textures"] if record["name"] not in names]
            meta["operations"] = [operation for operation in meta["operations"]
                                  if operation["owner_pid"] != owner.pid or operation["target"] != "mask"]
            meta["mask_defaults"][owner.pid] = 0. if value > .5 and not erase else 1.
            initial_state = (meta, before[1])
        staged = type(self).from_snapshot(e, self.ts, *initial_state, resident_bytes=self.store.limit)
        try:
            if mask:
                initial = (0. if value > .5 and not erase else 1.) if isinstance(owner, Layer) and not owner.has_mask else 1.
                staged.mask_defaults.setdefault(owner.pid, float(getattr(owner, "params", {}).get("initial", initial)))
            for address, selected in selected_tiles.items():
                if not len(selected):
                    continue
                with staged._geometry(address) as (_, gm), staged.store.lease(self.ts.pid, address) as page:
                    if mask:
                        texture = page.get(raster_name(owner.pid, "mask"))
                        if texture is None:
                            texture = page.texture(raster_name(owner.pid, "mask"), (self.res, self.res), 1)
                            e.gpu.fill(texture, (staged.mask_defaults[owner.pid],) * 4)
                        textures = texture
                    else:
                        textures = _LeasePaint(e.gpu, self.res, page, owner.pid)
                        textures.ensure([channel.key for channel in CHANNEL_DESCRIPTORS if brush.enabled[channel.index]])
                    e.painter.fill_tris(gm, selected, textures, brush, e._view(), erase, value if mask else None)
            # Raster edits are canonical bases at authored resolution. Other
            # owners retain their bases and native journals without modification.
            base_meta, base_arrays = staged.base.snapshot()
            authored_meta, authored_arrays = staged.store.snapshot()
            pages = {tuple(page["address"]): page for page in base_meta["pages"]}
            for page in pages.values():
                page["textures"] = [record for record in page["textures"] if record["name"] not in names]
            for source in authored_meta["pages"]:
                records = [record for record in source["textures"] if record["name"] in names]
                if not records:
                    continue
                address = tuple(source["address"])
                if address not in pages:
                    pages[address] = {"set_pid": self.ts.pid, "address": list(address), "textures": []}
                    base_meta["pages"].append(pages[address])
                for record in records:
                    record = copy.deepcopy(record)
                    member = record["array"]
                    record["array"] = "fill_" + member
                    base_arrays[record["array"]] = authored_arrays[member]
                    pages[address]["textures"].append(record)
            replacement = TileStore.from_snapshot(e.gpu, self.base.limit, base_meta, base_arrays,
                                                   forget=e.painter.forget_textures)
            staged.base.close()
            staged.base = replacement
            staged.operations = [operation for operation in staged.operations
                                 if operation["owner_pid"] != owner.pid or operation["target"] != target]
            result = staged.snapshot()
        finally:
            staged.close()
        self.replace(*result)
        if mask and isinstance(owner, Layer):
            owner.has_mask = True
        e._push_undo(("tile_pixels", self.ts, before, flags, e._edit_serial, snapshot_bytes(before)))
        e.dirty = True
        return True

    def _page_mesh(self, address):
        if address not in self.layout.pages:
            raise ValueError("Tile does not belong to this material")
        mesh = self.layout.pages[address].raster_mesh(self.engine.mesh, retain_topology=True)
        gm = GPUMesh(self.engine.gpu, mesh)
        gm.add_subset(self.ts.key, self.layout.pages[address].source_triangles)
        return mesh, gm

    @contextmanager
    def _geometry(self, address):
        mesh, gm = self._page_mesh(address)
        try:
            yield mesh, gm
        finally:
            gm.release()

    def _record_uv(self, samples, mapping, brush, owner):
        e = self.engine
        if brush.tool in (TOOL_CLONE, TOOL_SMUDGE) or brush.target == 2 or e.quick_mask_enabled:
            raise ValueError("Tiled clone/smudge/quick-mask dispatch is not integrated yet")
        if brush.symmetry:
            raise ValueError("Object symmetry is unavailable for native UV operations")
        target = "layer" if brush.target == 0 else "mask"
        dummy = PaintTextures(e.gpu, 1) if target == "layer" else e.gpu.texture((1, 1), 1)
        if target == "mask":
            e.gpu.fill(dummy, (0, 0, 0, 0))
        view = View(np.eye(4), mapping.size, np.array([0., 0., 1.]), np.array([1., 0., 0.]),
                    e.gpu.white, None, lambda p: mapping.units_per_pixel, uv_mapping=mapping)
        stroke = None
        try:
            stroke = Stroke(_Recorder(e.painter), e.gm, self.ts.key, brush, view,
                            lambda p, tri: e.uv_brush_radius(tri, mapping, brush), target, dummy,
                            seed=brush.seed, mask_value=brush.mask_value)
            for uv, pressure in samples:
                tri = uv_triangle(e.mesh, self.ts.tri_ids, uv, single_tile=False)
                if tri is None:
                    stroke.recorded_samples.append({"event": "break", "uv": list(uv), "seconds": 0.})
                    stroke.last, stroke.last_px, stroke.carry = None, None, 0.
                    continue
                point = np.array([*uv, 0.], float)
                surface = Surface(point, np.array([0., 0., 1.]), np.asarray(uv), tri, pressure)
                (stroke.start if stroke.last is None else stroke.feed)(surface)
            return operation_from_stroke(self, stroke, owner)
        finally:
            if stroke is not None:
                stroke.release()
            if target == "layer":
                e.painter.forget_textures(list(dummy.values()))
                for texture in dummy.values():
                    texture.release()
            else:
                dummy.release()

    def _apply_operation(self, operation, store=None, resolution=None, addresses=None):
        e, store = self.engine, store or self.store
        res = resolution or self.res
        brush = Brush()
        brush.load_dict(operation["brush"])
        for address in self.addresses if addresses is None else addresses:
            # Only tiles touched by the recorded UV footprint need authored storage.
            touched = any(touches_tile(self, operation, record, address, brush) for record in operation["dabs"])
            if not touched:
                continue
            with unscissored(e), self._geometry(address) as (_, gm), store.lease(self.ts.pid, address) as lease:
                stroke, coverage = None, None
                try:
                    if operation["target"] == "layer":
                        textures = _LeasePaint(e.gpu, res, lease, operation["owner_pid"])
                    else:
                        name = raster_name(operation["owner_pid"], "mask")
                        textures = lease.get(name)
                        if textures is None:
                            textures = lease.texture(name, (res, res), 1)
                            value = self.mask_defaults.get(operation["owner_pid"], 0.)
                            e.gpu.fill(textures, (value,) * 4)
                    if operation["coordinate_space"] == "uv":
                        coverage = self._coverage(gm, res)
                    with tile_views(e, operation, address, coverage) as get_view:
                        stroke = Stroke(e.painter, gm, self.ts.key, brush, get_view(0), lambda p, tri: 1.,
                                        operation["target"], textures, seed=operation["seed"], mask_value=brush.mask_value)
                        for record in operation["dabs"]:
                            stroke.view = get_view(record["view"])
                            values = copy.deepcopy(record["values"])
                            for key in ("hit", "hit_px", "hit_uv", "sym_inv"):
                                values[key] = np.asarray(values[key])
                            values["frame"] = tuple(np.asarray(value) for value in values["frame"])
                            dab = Dab(**values)
                            if operation["target"] == "layer":
                                e.painter.dab_paint(gm, self.ts.key, stroke.buffers, stroke.brush, stroke.view, dab, None,
                                                   projection=brush.tool == TOOL_PROJECTION)
                            else:
                                e.painter.dab_mask(gm, self.ts.key, stroke.buffers[0], stroke.brush, stroke.view, dab, None)
                            stroke.changed = True
                        stroke.apply()
                finally:
                    if coverage is not None:
                        coverage.release()
                    if stroke is not None:
                        stroke.release()

    def _coverage(self, gm, res):
        e = self.engine
        texture = e.gpu.texture((res, res), 1, dtype="f1", filt=False)
        fbo = None
        try:
            fbo = e.ctx.framebuffer([texture])
            fbo.use()
            e.ctx.viewport = (0, 0, res, res)
            import moderngl
            e.ctx.disable(moderngl.BLEND | moderngl.DEPTH_TEST | moderngl.CULL_FACE)
            fbo.clear()
            program = e.gpu.program("tile_coverage", S.UV_VS, S.HEADER + "out vec4 o; void main() { o = vec4(1.0); }")
            gm.render(program, self.ts.key)
            return texture
        except Exception:
            texture.release()
            raise
        finally:
            if fbo is not None:
                fbo.release()

    def paint_uv(self, points, mapping, brush=None):
        e = self.engine
        if e.ts is not self.ts or not e.can_paint():
            raise ValueError("Select a paintable layer/effect in this material first")
        brush = freeze_brush(brush or e.brush)
        if brush.target == 0 and not any(brush.enabled):
            return False
        owner = e.active_mask_paint() or e.layer if brush.target == 1 else e.layer
        points = list(points)
        if any(len(point) not in (2, 3) for point in points):
            raise ValueError("UV samples require two coordinates and optional pressure")
        samples = [(np.asarray(point[:2], float), float(point[2]) if len(point) == 3 else 1.) for point in points]
        if any(uv.shape != (2,) or not np.isfinite(uv).all() or not np.isfinite(pressure) for uv, pressure in samples):
            raise ValueError("Invalid UV/pressure sample")
        operation = self._record_uv(samples, mapping, brush, owner)
        validate_operation(operation)
        if not operation["dabs"]:
            return False
        before = self.snapshot()
        flags = [(layer, layer.has_mask) for layer in e._walk(self.ts.layers)]
        try:
            if brush.target == 1:
                if owner is e.layer:
                    if not owner.has_mask:
                        self.mask_defaults[owner.pid] = 0. if brush.mask_value > .5 else 1.
                        owner.has_mask = True
                    else:
                        self.mask_defaults.setdefault(owner.pid, 1.)
                else:
                    self.mask_defaults.setdefault(owner.pid, float(owner.params.get("initial", 0.)))
            self._apply_operation(operation)
            self.operations.append(operation)
        except Exception:
            self.replace(*before)
            for layer, has_mask in flags:
                layer.has_mask = has_mask
            raise
        e._push_undo(("tile_pixels", self.ts, before, flags, e._edit_serial, snapshot_bytes(before)))
        e.dirty = True
        return True
