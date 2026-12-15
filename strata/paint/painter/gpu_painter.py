"""Painter: GPU dab rendering into stroke buffers, masks and layers."""
from __future__ import annotations
import math
import moderngl
import numpy as np
from ...render import shaders as S
from ...render.gpu import GPU, GPUMesh
from ...stack.layers import Brush, Layer
from ...stack.channels import CHANNEL_DESCRIPTORS, N_CH
from ...stack.userchannels import paint_channels, descriptor
from ...core.mathutil import glmat
from .common import COVER_BLEND, Dab, ERASE_BLEND, IDENTITY, PAINT_BLEND, View, _EYE3, _W_ROW, _mat3, channel_shader, stencil_matrix


class Painter:
    def __init__(self, gpu: GPU, resources=None):
        self.gpu = gpu
        self.resources = resources
        self.p_paint = gpu.program("brush_paint", S.UV_VS, S.BRUSH_PAINT_FS)
        self.p_mask = gpu.program("brush_mask", S.UV_VS, S.BRUSH_MASK_FS)
        self.p_sample = gpu.program("brush_sample", S.UV_VS, S.SAMPLE_TOOL_FS)
        self.p_apply = gpu.fs_program("stroke_apply", S.STROKE_APPLY_FS)
        self.p_apply_mask = gpu.fs_program("stroke_apply_mask", S.STROKE_APPLY_MASK_FS)
        self._fbos = {}

    # ------------------------------------------------------------------ framebuffers
    def _fbo(self, key, textures):
        k = (key, tuple(id(t) for t in textures))
        f = self._fbos.get(k)
        if f is None:
            f = self._fbos[k] = self.gpu.ctx.framebuffer(list(textures))
        return f

    def forget(self, lay: Layer):
        ids = set()
        if lay.tex:
            ids |= {id(t) for t in lay.tex.values()}
        if lay.mask_tex is not None:
            ids.add(id(lay.mask_tex))
        for k in [k for k in self._fbos if ids & set(k[1])]:
            self._fbos.pop(k).release()

    def forget_textures(self, textures):
        ids = {id(t) for t in textures}
        for k in [k for k in self._fbos if ids & set(k[1])]:
            self._fbos.pop(k).release()

    # ------------------------------------------------------------------ uniforms
    def _common(self, p, brush: Brush, view: View, dab: Dab | None, quick, mesh_radius: float):
        g = self.gpu
        set_ = g.set
        res = self.resources
        mapping = view.uv_mapping
        tile = np.asarray(view.tile_offset, float)
        set_(p, "u_uvView", int(mapping is not None))
        if mapping is not None:
            set_(p, "u_uvScale", tuple(mapping.scale))
            set_(p, "u_uvCenter", tuple(np.asarray(mapping.center) - tile))
            if "u_uvAxes" in p:
                p["u_uvAxes"].write(np.ascontiguousarray(mapping.axes.T, np.float32).tobytes())
        if dab is not None:
            T, B, N = dab.frame
            hit = np.asarray(dab.hit, float).copy()
            if mapping is not None:
                hit[:2] -= tile
            set_(p, "u_hit", tuple(map(float, hit)))
            set_(p, "u_radius", float(dab.radius))
            set_(p, "u_fT", tuple(map(float, T))); set_(p, "u_fB", tuple(map(float, B)))
            set_(p, "u_fN", tuple(map(float, N)))
            set_(p, "u_rot", tuple(map(float, dab.rot)))
            set_(p, "u_hitPx", tuple(map(float, dab.hit_px)))
            set_(p, "u_radiusPx", float(max(dab.radius_px, 1e-3)))
            set_(p, "u_hitUV", tuple(map(float, np.asarray(dab.hit_uv) - tile)))
            set_(p, "u_radiusUV", float(max(dab.radius_uv, 1e-6)))
            set_(p, "u_flow", float(dab.flow))
            set_(p, "u_occl", int(dab.occl))
            set_(p, "u_tol", float(dab.radius * 0.25 + mesh_radius * 0.004))
            if "u_symInv" in p:
                p["u_symInv"].write(glmat(dab.sym_inv))
            align = int(brush.alignment)
            if align == 3 and not np.allclose(dab.sym_inv, IDENTITY):
                align = 2          # UV alignment can't be mirrored: use planar for copies
            set_(p, "u_align", align)
            set_(p, "u_full", 0)
        else:
            set_(p, "u_full", 1)
            if "u_symInv" in p:
                p["u_symInv"].write(glmat(IDENTITY))
            set_(p, "u_flow", 1.0)
        if "u_vp" in p:
            p["u_vp"].write(glmat(view.vp))
        set_(p, "u_viewport", tuple(float(x) for x in view.size))
        set_(p, "u_campos", tuple(map(float, view.campos)))
        set_(p, "u_backCos", float(math.cos(math.radians(np.clip(brush.backface, 1.0, 180.0)))))
        set_(p, "u_hardness", float(brush.hardness))
        set_(p, "u_grain", float(brush.grain))
        set_(p, "u_grainScale", float(brush.grain_scale) / max(mesh_radius, 1e-3))
        units = {"u_pickPos": (0, view.pick_pos or g.black), "u_uvCoverage": (14, view.pick_pos or g.black)}
        alpha = res.alpha(brush.alpha) if (res and brush.alpha) else None
        set_(p, "u_hasAlpha", int(alpha is not None))
        set_(p, "u_alphaInv", int(bool(brush.alpha_invert)))
        units["u_alpha"] = (1, alpha or g.white)
        stencil = None
        if res and brush.stencil and brush.stencil_enabled:
            try:
                stencil = res.texture(brush.stencil, "gray")
            except Exception as e:
                print(f"[strata] stencil: {e}")
        set_(p, "u_hasStencil", int(stencil is not None))
        if stencil is not None:
            if "u_stencilXf" in p:
                p["u_stencilXf"].write(_mat3(stencil_matrix(brush.stencil_xform, stencil.size, view.size)))
            set_(p, "u_stencilTile", int(brush.stencil_tiling))
        units["u_stencil"] = (2, stencil or g.white)
        use_quick = quick is not None and brush.use_quick_mask
        set_(p, "u_hasQuick", int(use_quick))
        units["u_quick"] = (3, quick if use_quick else g.white)
        return units

    def _paint_values(self, p, brush: Brush, erase: bool):
        g = self.gpu
        en = [int(bool(brush.enabled[channel.index])) for channel in CHANNEL_DESCRIPTORS]
        if brush.user_channel and brush.target == 0:
            en = [0, 0, 0, 1, 0, 0, 0]
        if "u_en" in p:
            p["u_en"].value = tuple(en[:p["u_en"].array_length]) if p["u_en"].array_length > 1 else en[0]
        for channel in CHANNEL_DESCRIPTORS:
            value = brush.user_value if brush.user_channel and brush.target == 0 and channel.key == "H" else getattr(brush, channel.attribute)
            if self.resources is not None and channel.key in ("C", "E"):
                value = self.resources.pipeline.working(value)
            uniform_value = tuple(map(float, value)) if channel.value_components > 1 else float(value)
            g.set(p, "u_" + channel.attribute, uniform_value)

    def _map_units(self, p, brush: Brush, view: View, projection: bool, erase=False):
        g, res = self.gpu, self.resources
        units, has = {}, [0] * N_CH
        size = None
        maps = brush.proj_maps if projection else brush.maps
        if res and (projection or (not brush.user_channel and not erase)):
            for channel in CHANNEL_DESCRIPTORS:
                i = channel.index
                path = maps.get(channel.key)
                if not path or not brush.enabled[i]:
                    continue
                try:
                    t = res.texture(path, channel.resource_kind)
                except Exception as e:
                    print(f"[strata] brush map {path}: {e}")
                    continue
                units[f"u_p{i}"] = (4 + i, t)
                has[i] = 1
                size = size or t.size
        for channel in CHANNEL_DESCRIPTORS:
            units.setdefault(f"u_p{channel.index}", (4 + channel.index, g.black))
        active = projection and any(has)
        g.set(p, "u_projActive", (1 if projection else 2) if any(has) else 0)
        if "u_hasP" in p:
            p["u_hasP"].value = tuple(has[:p["u_hasP"].array_length]) if p["u_hasP"].array_length > 1 else has[0]
        if active and "u_projXf" in p:
            p["u_projXf"].write(_mat3(stencil_matrix(brush.proj_xform, size, view.size)))
            g.set(p, "u_projTile", int(brush.proj_tiling))
        return units

    def _begin_draw(self, fbo, size):
        ctx = self.gpu.ctx
        fbo.use()
        ctx.viewport = (0, 0, size[0], size[1])
        ctx.scissor = None
        ctx.disable(moderngl.DEPTH_TEST | moderngl.CULL_FACE)

    # ------------------------------------------------------------------ dabs
    @staticmethod
    def _dab_scissor(gm: GPUMesh, view: View, dab: Dab, size):
        """Texture-space rectangle holding every texel a dab can write, or None.
        dabAlpha() rejects surface points farther than 3 radii from the hit, so
        only triangles reaching that sphere can produce fragments."""
        reach = float(dab.radius) * 3.0 * (1.0 + 1e-4) + 1e-6
        w, h = size
        if view.uv_mapping is not None:
            # UV view: the sphere test runs on (v_uv, 0) against the tile-local hit.
            hit = np.asarray(dab.hit, float).copy()
            hit[:2] -= np.asarray(view.tile_offset, float)
            if len(hit) > 2 and abs(hit[2]) > reach:
                return (0, 0, 0, 0)
            x0 = max(int(np.floor((hit[0] - reach) * w)) - 2, 0)
            y0 = max(int(np.floor((hit[1] - reach) * h)) - 2, 0)
            x1 = min(int(np.ceil((hit[0] + reach) * w)) + 2, w)
            y1 = min(int(np.ceil((hit[1] + reach) * h)) + 2, h)
            return (x0, y0, x1 - x0, y1 - y0) if x1 > x0 and y1 > y0 else (0, 0, 0, 0)
        inverse = np.asarray(dab.sym_inv, float)
        linear = inverse[:3, :3]
        if (np.abs(linear.T @ linear - _EYE3).max() > 1e-6 or np.abs(inverse[3] - _W_ROW).max() > 1e-12):
            return None            # only rigid symmetry maps the sphere to a sphere
        centre = linear.T @ (np.asarray(dab.hit, float)[:3] - inverse[:3, 3])
        lo, hi, uv_lo, uv_hi = gm.cells()
        gap = np.maximum(np.maximum(lo - centre, centre - hi), 0.0)
        near = np.einsum("ij,ij->i", gap, gap) <= reach * reach
        if not near.any():
            return (0, 0, 0, 0)
        x0 = max(int(np.floor(uv_lo[near, 0].min() * w)) - 2, 0)
        y0 = max(int(np.floor(uv_lo[near, 1].min() * h)) - 2, 0)
        x1 = min(int(np.ceil(uv_hi[near, 0].max() * w)) + 2, w)
        y1 = min(int(np.ceil(uv_hi[near, 1].max() * h)) + 2, h)
        if x1 <= x0 or y1 <= y0:
            return (0, 0, 0, 0)
        return (x0, y0, x1 - x0, y1 - y0)

    def dab_paint(self, gm: GPUMesh, subset, buffers: list, brush: Brush, view: View, dab: Dab,
                  quick, projection: bool):
        """Accumulate one dab into a 7-texture stroke buffer (paint, erase or projection)."""
        keys = [c.key for c in paint_channels(brush)]
        vertex = S.UV_BRUSH_VS if view.uv_mapping is not None else S.UV_VS
        p = self.gpu.program("brush_sparse_" + str(view.uv_mapping is not None) + "".join(keys),
                             vertex, channel_shader(S.BRUSH_PAINT_FS, keys))
        units = self._common(p, brush, view, dab, quick, gm.mesh.radius)
        units.update(self._map_units(p, brush, view, projection, erase=bool(brush.mode)))
        self._paint_values(p, brush, False)
        self.gpu.bind(p, units)
        ctx = self.gpu.ctx
        self._begin_draw(self._fbo("stroke", buffers), buffers[0].size)
        rect = ctx.scissor = self._dab_scissor(gm, view, dab, buffers[0].size)
        ctx.enable(moderngl.BLEND)
        ctx.blend_equation = moderngl.FUNC_ADD
        ctx.blend_func = PAINT_BLEND
        try:
            self.gpu.draw_quad(p) if view.uv_mapping is not None else gm.render(p, subset)
        finally:
            ctx.disable(moderngl.BLEND)
            ctx.scissor = None
        return rect

    def dab_mask(self, gm: GPUMesh, subset, buffer, brush: Brush, view: View, dab: Dab, quick):
        """Accumulate one dab's coverage into a single-channel stroke buffer."""
        p = (self.gpu.program("uv_brush_mask", S.UV_BRUSH_VS, S.BRUSH_MASK_FS)
             if view.uv_mapping is not None else self.p_mask)
        units = self._common(p, brush, view, dab, quick, gm.mesh.radius)
        self.gpu.set(p, "u_direct", 0)
        self.gpu.bind(p, units)
        ctx = self.gpu.ctx
        self._begin_draw(self._fbo("mstroke", [buffer]), buffer.size)
        rect = ctx.scissor = self._dab_scissor(gm, view, dab, buffer.size)
        ctx.enable(moderngl.BLEND)
        ctx.blend_equation = moderngl.FUNC_ADD
        ctx.blend_func = COVER_BLEND
        try:
            self.gpu.draw_quad(p) if view.uv_mapping is not None else gm.render(p, subset)
        finally:
            ctx.disable(moderngl.BLEND)
            ctx.scissor = None
        return rect

    def dab_sample(self, gm: GPUMesh, subset, targets: list, sources: list, brush: Brush, view: View,
                   dab: Dab, quick, offset_px):
        """Smudge / clone: for each target texture pull texels from `sources` at a screen offset."""
        g = self.gpu
        p = (g.program("uv_brush_sample", S.UV_BRUSH_VS, S.SAMPLE_TOOL_FS)
             if view.uv_mapping is not None else self.p_sample)
        units = self._common(p, brush, view, dab, quick, gm.mesh.radius)
        g.set(p, "u_offsetPx", tuple(float(x) for x in offset_px))
        ctx = g.ctx
        for tgt, src in zip(targets, sources):
            scratch = g.scratch("sample_cur", tgt.size, tgt.components, tgt.dtype)
            g.blit(tgt, scratch)
            u = dict(units)
            u["u_pickUV"] = (4, view.pick_uv or g.black)
            u["u_cur"] = (5, scratch)
            u["u_src"] = (6, scratch if src is None else src)
            g.bind(p, u)
            self._begin_draw(self._fbo("sample", [tgt]), tgt.size)
            ctx.disable(moderngl.BLEND)
            g.draw_quad(p) if view.uv_mapping is not None else gm.render(p, subset)

    # ------------------------------------------------------------------ stroke buffers
    def apply_paint(self, layer_tex: dict, snapshot: dict, buffers: list, stroke_opacity: float, erase: bool):
        """layer = snapshot (+) stroke buffer * stroke opacity, all seven channels at once."""
        g = self.gpu
        keys = list(snapshot)
        p = g.fs_program("apply_sparse_" + "".join(keys), channel_shader(S.STROKE_APPLY_FS, keys))
        units = {}
        for index, key in enumerate(keys):
            channel = descriptor(key)
            i = channel.index
            units[f"u_s{i}"] = (i, snapshot[channel.key])
            units[f"u_k{i}"] = (N_CH + i, buffers[index])
        g.bind(p, units)
        g.set(p, "u_so", float(stroke_opacity))
        g.set(p, "u_erase", int(erase))
        targets = [layer_tex[key] for key in keys]
        self._begin_draw(self._fbo("apply", targets), targets[0].size)
        g.ctx.disable(moderngl.BLEND)
        g.draw_quad(p)

    def apply_mask(self, target, snapshot, buffer, stroke_opacity: float, value: float):
        g, p = self.gpu, self.p_apply_mask
        g.bind(p, {"u_snap": (0, snapshot), "u_stroke": (1, buffer)})
        g.set(p, "u_so", float(stroke_opacity))
        g.set(p, "u_value", float(value))
        self._begin_draw(self._fbo("apply_mask", [target]), target.size)
        g.ctx.disable(moderngl.BLEND)
        g.draw_quad(p)

    # ------------------------------------------------------------------ polygon fill
    def fill_tris(self, gm: GPUMesh, tri_ids, target: dict | object, brush: Brush, view: View,
                  erase=False, mask_value=None):
        """Fill whole triangles. target: layer tex dict (paint channels from the brush) or a single
        mask texture (mask_value)."""
        g = self.gpu
        ctx = g.ctx
        if isinstance(target, dict):
            keys = [c.key for c in paint_channels(brush)]
            if not keys:
                return
            p = g.program("fill_sparse_" + "".join(keys), S.UV_VS, channel_shader(S.BRUSH_PAINT_FS, keys))
            units = self._common(p, brush, view, None, None, gm.mesh.radius)
            units.update(self._map_units(p, brush, view, False, erase=erase))
            self._paint_values(p, brush, erase)
            g.bind(p, units)
            textures = [target[key] for key in keys]
            self._begin_draw(self._fbo("fill", textures), textures[0].size)
            ctx.enable(moderngl.BLEND)
            ctx.blend_equation = moderngl.FUNC_ADD
            ctx.blend_func = ERASE_BLEND if erase else PAINT_BLEND
            gm.render_tris(p, tri_ids)
            ctx.disable(moderngl.BLEND)
        else:
            p = self.p_mask
            units = self._common(p, brush, view, None, None, gm.mesh.radius)
            g.set(p, "u_direct", 1)
            g.set(p, "u_value", float(0.0 if erase else (1.0 if mask_value is None else mask_value)))
            g.bind(p, units)
            self._begin_draw(self._fbo("mfill", [target]), target.size)
            ctx.disable(moderngl.BLEND)
            gm.render_tris(p, tri_ids)

    def release(self):
        for f in self._fbos.values():
            f.release()
        self._fbos.clear()
