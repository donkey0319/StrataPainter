"""MaterialTiles: per-tile evaluation with normal edges."""

import copy
import os
from contextlib import contextmanager
from types import SimpleNamespace
import numpy as np
from ...stack.layers import Layer
from ...stack.channels import BY_KEY
from ...stack.userchannels import descriptor
from ...render import shaders as S
from .common import raster_name, unscissored, _LeasePaint, _AllocationProxy


class EvaluationMixin:
    @contextmanager
    def evaluate(self, address, resolution=None):
        res = self.res if resolution is None else resolution
        if type(res) is not int or not 1 <= res <= 8192 or address not in self.addresses:
            raise ValueError("Invalid material tile/resolution")
        with unscissored(self.engine):
            edges = self._normal_edges(address, res)
            with self._evaluate(address, resolution, edges) as tile:
                yield tile

    def _normal_edges(self, address, res):
        """Stream four neighbors, retaining only O(res) height/coverage strips."""
        varying = any(name.endswith(":H") for store in (self.store, self.base) for page in store.pages.values()
                      for name in set(page.saved) | set(page.textures))
        varying |= any(layer.visible and layer.enabled[3] and layer.kind == "fill" and
                       (layer.height != .5 or layer.bump or (layer.maps or {}).get("H") or
                        self.sequences.get(layer.pid, {}).get("H") or layer.effects)
                       for layer in self.engine._walk(self.ts.layers))
        if not varying:
            return None
        edges = np.zeros((4, res, 2), np.float32)
        geometry = self._edge_geometry(address, res)
        for edge, delta in enumerate(((-1, 0), (1, 0), (0, -1), (0, 1))):
            u, v = address.u + delta[0], address.v + delta[1]
            neighbor = next((item for item in self.addresses if (item.u, item.v) == (u, v)), None)
            if neighbor is None:
                continue
            with self._evaluate(neighbor, res) as tile:
                rect = ((res - 1, 0, 1, res), (0, 0, 1, res), (0, res - 1, res, 1), (0, 0, res, 1))[edge]
                position = None
                for component, texture in enumerate((tile.comp.rmh, tile.bakes.cov, tile.bakes.pos)):
                    fbo = self.engine.ctx.framebuffer([texture])
                    try:
                        values = np.frombuffer(fbo.read(viewport=rect, components=texture.components, dtype="f4"), np.float32)
                        values = values.reshape(res, texture.components)
                        if component < 2:
                            edges[edge, :, component] = values[:, 2 if component == 0 else 0]
                        else:
                            position = values
                    finally:
                        fbo.release()
                outer, inner = geometry[edge], geometry[edge + 4]
                direction = outer[:, :3] - inner[:, :3]
                step = np.linalg.norm(direction, axis=1)
                delta = position[:, :3] - outer[:, :3]
                distance = np.linalg.norm(delta, axis=1)
                along = (delta * direction).sum(axis=1) / np.maximum(step, 1e-12)
                perpendicular = np.linalg.norm(delta - direction * (along / np.maximum(step, 1e-12))[:, None], axis=1)
                tolerance = self.engine.mesh.radius * 1e-6
                continuous = ((outer[:, 3] > .5) & (inner[:, 3] > .5) & (position[:, 3] > .5) &
                              (distance <= step * 4 + tolerance) & (along >= -tolerance) &
                              (perpendicular <= step * .1 + tolerance))
                edges[edge, :, 1] *= continuous
        return edges

    def _edge_geometry(self, address, res):
        """Rasterize border/inward world positions in O(res) storage for seam ownership."""
        import moderngl
        e = self.engine
        vertex = S.UV_VS.replace("void main()", "uniform int u_edge; uniform float u_at; uniform float u_resolution;\nvoid main()")
        vertex = vertex.replace("gl_Position = vec4(in_uv * 2.0 - 1.0, 0.0, 1.0);",
            "vec2 q = u_edge < 2 ? in_uv.yx : in_uv; gl_Position = vec4(q.x * 2.0 - 1.0, (q.y - u_at) * 2.0 * u_resolution, 0.0, 1.0);")
        program = e.gpu.program("tile-edge-geometry", vertex, S.HEADER + "in vec3 v_pos; out vec4 o; void main() { o = vec4(v_pos, 1.0); }")
        texture = e.gpu.texture((res, 8), 4, dtype="f4", filt=False)
        fbo = None
        try:
            fbo = e.ctx.framebuffer([texture])
            fbo.use()
            e.ctx.scissor = None
            e.ctx.disable(moderngl.BLEND | moderngl.DEPTH_TEST | moderngl.CULL_FACE)
            fbo.clear()
            with self._geometry(address) as (_, gm):
                for row in range(8):
                    edge = row % 4
                    inset = min((.5 if row < 4 else 1.5) / res, .5)
                    e.gpu.set(program, "u_edge", edge)
                    e.gpu.set(program, "u_at", inset if edge in (0, 2) else 1 - inset)
                    e.gpu.set(program, "u_resolution", float(res))
                    e.ctx.viewport = (0, row, res, 1)
                    gm.render(program, self.ts.key)
            return np.frombuffer(fbo.read(components=4, dtype="f4"), np.float32).reshape(8, res, 4).copy()
        finally:
            if fbo is not None:
                fbo.release()
            texture.release()

    @contextmanager
    def _evaluate(self, address, resolution=None, edges=None):
        if resolution is not None and resolution != self.res:
            if type(resolution) is not int or not 1 <= resolution <= 8192:
                raise ValueError("Tile resolution must be an integer between 1 and 8192")
            staged = self.resized(resolution, (address,))
            try:
                with staged._evaluate(address, edges=edges) as result:
                    yield result
            finally:
                staged.close()
            return
        from ...bake.baker import Baker
        from ...stack.compositor import Compositor
        e, res = self.engine, self.res
        mesh, gm = self._page_mesh(address)
        comp = bakes = None
        proxy = _AllocationProxy(e.gpu)
        try:
            with self.store.lease(self.ts.pid, address) as lease:
                memo = {}
                def clone(layer):
                    if id(layer) in memo:
                        return memo[id(layer)]
                    copy_layer = Layer.from_dict(layer.to_dict())
                    memo[id(layer)] = copy_layer
                    copy_layer.children = [clone(child) for child in layer.children]
                    if layer.kind == "fill":
                        copy_layer.maps = dict(layer.maps or {})
                        for channel, paths in self.sequences.get(layer.pid, {}).items():
                            enabled = layer.enabled[BY_KEY[channel].index] if channel in BY_KEY else layer.user_channels.get(channel,{}).get("enabled",False)
                            if not layer.visible or not enabled:
                                continue
                            path = paths.get(str(address.udim))
                            if path is None or not os.path.isfile(path):
                                raise ValueError(f"Missing tile image: {layer.name}, {channel}, UDIM {address.udim}: {path or 'unassigned'}")
                            # The legacy compositor falls back to constants on a
                            # bitmap failure. An explicit tile assignment must
                            # reject decode/upload errors before evaluation.
                            e.resources.texture(path, descriptor(channel).resource_kind)
                            copy_layer.maps[channel] = path
                    if layer.kind == "paint":
                        copy_layer.tex = _LeasePaint(e.gpu, res, lease, layer.pid)
                    copy_layer.mask_tex = lease.get(raster_name(layer.pid, "mask"))
                    if layer.has_mask and copy_layer.mask_tex is None:
                        copy_layer.mask_tex = lease.texture(raster_name(layer.pid, "mask"), (res, res), 1)
                        e.gpu.fill(copy_layer.mask_tex, (self.mask_defaults.get(layer.pid, 1.),) * 4)
                    for source, effect in zip(layer.mask_effects, copy_layer.mask_effects):
                        if source.kind == "paint":
                            effect.tex = lease.get(raster_name(source.pid, "mask"))
                            if effect.tex is None:
                                effect.tex = lease.texture(raster_name(source.pid, "mask"), (res, res), 1)
                                e.gpu.fill(effect.tex, (self.mask_defaults.get(source.pid, float(source.params.get("initial", 0.))),) * 4)
                    return copy_layer
                layers = [clone(layer) for layer in self.ts.layers]
                settings = copy.deepcopy(self.ts.bake_settings)
                if settings.external_maps:
                    raise ValueError("Assigning external tile map sequences is not integrated yet")
                bakes = Baker(proxy).bake(gm, res, subset=self.ts.key, settings=settings, high=e._high_for(self.ts),
                                         cage=e._cage_for(self.ts), **e._corrections_for(self.ts, lease))
                comp = Compositor(proxy, res, bakes, e.mesh, e.resources)
                comp.authored_origin=address.to_list()
                comp.composite(layers, e.normal_strength)
                if edges is not None:
                    edge_texture = proxy.texture((res, 4), 2, edges, dtype="f4", filt=False)
                    try:
                        comp.finish_normal(e.normal_strength, edge_texture)
                    finally:
                        edge_texture.release()
                yield SimpleNamespace(name=self.ts.name, pid=self.ts.pid, key=self.ts.key, materials=self.ts.materials,
                                      res=res, layers=layers, comp=comp, bakes=bakes, address=address, gm=gm)
        except Exception:
            proxy.rollback()
            raise
        finally:
            if comp is not None:
                comp.release()
            if bakes is not None:
                bakes.release()
            gm.release()
            e.gpu.release_scratch()
