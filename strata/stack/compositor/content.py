"""Compositor: layer content evaluation and content effects."""
from __future__ import annotations

import numpy as np
from ..layers import Layer, N_CH, B_PASSTHROUGH
from ..channels import CHANNEL_DESCRIPTORS
from .common import CONTENT_KINDS


class ContentMixin:
    # ------------------------------------------------------------------ one layer
    def _layer(self, lay: Layer):
        self.stats["layers"] += 1
        if lay.authored is not None or lay.proj.decal:
            from ..authored import evaluate
            with evaluate(self,lay) as shape:
                t=self._content(lay,shape)
                t=self._content_effects(lay,t)
                self._blend(lay,t,self._mask(lay,shape))
        else:
            t = self._content(lay)
            t = self._content_effects(lay, t)
            mask = self._mask(lay)
            self._blend(lay, t, mask)

    def _content(self, lay: Layer, shape=None) -> int:
        g, p = self.gpu, self.p_content
        prev = self.acc[self.cur]
        units = {f"u_prev{i}": (7 + i, prev[i]) for i in range(4)}
        units["u_pos"] = (11, self.bakes.pos)
        units["u_nrm"] = (12, self.bakes.nrm)
        units["u_authored"]=(13,shape or g.black)
        g.set(p,"u_ribbon",int(lay.authored is not None and lay.authored["kind"]=="ribbon"))
        has_map = [0] * N_CH
        if lay.kind == "paint" and lay.tex:
            g.set(p, "u_type", 1)
            for channel in CHANNEL_DESCRIPTORS:
                i, k = channel.index, channel.key
                units[f"u_s{i}"] = (i, lay.tex.get(k) or g.black)
        else:
            g.set(p, "u_type", 0)
            for channel in CHANNEL_DESCRIPTORS:
                i, k = channel.index, channel.key
                tex = None
                path = (lay.maps or {}).get(k)
                if path and path.startswith("bake:"):
                    tex = self._bake_map(path[5:])
                elif path:
                    try:
                        tex = self.resources.texture(path, channel.resource_kind)
                    except Exception as e:      # missing file: fall back to the constant
                        print(f"[strata] could not load {path}: {e}")
                has_map[i] = int(tex is not None)
                units[f"u_s{i}"] = (i, tex or g.black)
            self._set_proj(p, lay.proj)
        g.bind(p, units)
        g.set(p, "u_hasMap", tuple(has_map))
        g.set(p, "u_pass", tuple(int(lay.blend_for(i) == B_PASSTHROUGH) for i in range(N_CH)))
        for channel in CHANNEL_DESCRIPTORS:
            value = getattr(lay, channel.attribute)
            if channel.key in ("C", "E"):
                value = self.pipeline.working(value)
            value = tuple(float(c) for c in value) if channel.value_components > 1 else float(value)
            g.set(p, "u_" + channel.attribute, value)
        g.set(p, "u_var", float(lay.variation)); g.set(p, "u_bump", float(lay.bump))
        g.set(p, "u_varScale", float(lay.var_scale))
        s = lay.seed
        g.set(p, "u_seed", (s * 3.1, s * 7.7, s * 1.3))
        self._use(self.T_fbo[0])
        self._draw(p)
        return 0

    def _bake_map(self, name):
        """A mesh map of this texture set used as layer content ('bake:curvature' etc.)."""
        tex = self.bakes.maps().get(name) if self.bakes is not None else None
        if tex is not None and tex.components == 1:
            tex.swizzle = "RRR1"
        return tex

    def _set_proj(self, p, proj):
        g = self.gpu
        g.set(p, "u_projMode", int(proj.mode))
        from ...geometry.uvprep import projection_scale
        g.set(p, "u_projScale", projection_scale(self.mesh, proj))
        g.set(p, "u_projOffset", tuple(float(x) for x in proj.offset))
        g.set(p, "u_projRot", float(np.radians(proj.rotation)))
        g.set(p, "u_projSharp", float(proj.sharpness))
        g.set(p, "u_projAxis", int(proj.axis))
        from ..authored import warp_matrix
        from ...core.mathutil import glmat
        interior = proj.interior or [(0.,0.)]*4
        g.set(p,"u_insideX",tuple(float(row[0]) for row in interior))
        g.set(p,"u_insideY",tuple(float(row[1]) for row in interior))
        g.set(p,"u_hasWarp",int(proj.warp is not None))
        g.set(p,"u_projClip",int(proj.decal))
        if "u_projWarp" in p:p["u_projWarp"].write(glmat(warp_matrix(proj.warp)))

    def _ensure_T1(self):
        if len(self.T) < 2:
            self.T.append(self._tex_set(self.t_dtypes))
            self.T_fbo.append(self.gpu.ctx.framebuffer(self.T[1]))

    def _content_effects(self, lay: Layer, t: int) -> int:
        effects = [e for e in lay.effects if e.enabled and e.kind in CONTENT_KINDS and not e.params.get("user_channel")]
        if not effects:
            return t
        self._ensure_T1()
        g, p = self.gpu, self.p_ceffect
        for e in effects:
            if e.kind == "graph":
                t = self._graph_content(e, t)
                continue
            kind = CONTENT_KINDS[e.kind]
            src = self.T[t]
            units = {f"u_t{i}": (i, tex) for i, tex in enumerate(src)}
            if kind == 4:
                if self.TB is None:
                    self.TB = self._tex_set(self.t_dtypes)
                for a, b in zip(src, self.TB):
                    g.blur(a, b, float(e.params.get("radius", 4.0)))
                units.update({f"u_b{i}": (5 + i, tex) for i, tex in enumerate(self.TB)})
            else:
                units.update({f"u_b{i}": (5 + i, g.black) for i in range(5)})
            g.bind(p, units)
            pr = e.params
            g.set(p, "u_kind", kind)
            g.set(p, "u_channel", int(pr.get("channel", -1 if kind == 4 else 0)))
            g.set(p, "u_opacity", float(e.opacity))
            g.set(p, "u_effectBlend", int(e.blend))
            g.set(p, "u_hsl", (float(pr.get("hue", 0)), float(pr.get("saturation", 0)), float(pr.get("lightness", 0))))
            g.set(p, "u_target", int(pr.get("target", 0)))
            g.set(p, "u_lvIn", (float(pr.get("in_lo", 0)), float(pr.get("in_hi", 1)), float(pr.get("gamma", 1))))
            g.set(p, "u_lvOut", (float(pr.get("out_lo", 0)), float(pr.get("out_hi", 1))))
            g.set(p, "u_bc", (float(pr.get("brightness", 0)), float(pr.get("contrast", 0))))
            t = 1 - t
            self._use(self.T_fbo[t])
            self._draw(p)
        return t

    def _graph_content(self, effect, t):
        from ..graphs import evaluate
        g, p = self.gpu, self.p_ceffect
        channel = int(effect.params.get("channel", 0))
        if not 0 <= channel < N_CH:
            raise ValueError("Native graph content requires one channel")
        index, component = ((0,-1),(1,0),(1,1),(1,2),(3,-1),(2,-1),(1,3))[channel]
        src = self.T[t]
        with evaluate(g, effect.params["graph"], src[index], component) as result:
            units = {f"u_t{i}": (i, tex) for i, tex in enumerate(src)}
            units.update({f"u_b{i}": (5+i, result if i == 0 else g.black) for i in range(5)})
            g.bind(p, units)
            for key, value in {"u_kind":6,"u_channel":channel,"u_opacity":float(effect.opacity),"u_effectBlend":int(effect.blend)}.items():
                g.set(p,key,value)
            t = 1-t
            self._use(self.T_fbo[t])
            self._draw(p)
        return t
