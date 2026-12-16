"""Compositor: mask base, mask effect passes and anchors."""
from __future__ import annotations

import numpy as np
from ..layers import Layer, Effect, Projection, N_CH, MaskGen
from ..channels import CHANNEL_DESCRIPTORS, BY_KEY
from .common import MASK_KINDS


class MaskMixin:
    # ------------------------------------------------------------------ masks
    def _mask(self, lay: Layer, shape=None):
        """Evaluate the mask stack; returns a texture or None (= fully visible)."""
        self._set_mesh_uniforms()
        if not lay.has_mask_stack() and shape is None:
            return None
        key = self._mask_cache_key(lay) if shape is None else None
        if key is not None:
            cached = self._cached_mask(lay, key)
            if cached is not None:
                return cached
        result = self._evaluate_mask(lay, shape)
        if key is not None:
            self._store_mask(lay, key, result)
        return result

    def _evaluate_mask(self, lay: Layer, shape=None):
        if shape is not None and not lay.mask_enabled:
            self.gpu.fill(self.masks[0],(1.,1.,1.,1.))
            m=self._mask_pass(0,11,{"u_map":(1,shape)},lambda p:None)
            return self.masks[m]
        g = self.gpu
        p = self.p_mbase
        units = self._bakes_units(1)
        has_paint = lay.has_mask and lay.mask_tex is not None
        units["u_maskTex"] = (0, lay.mask_tex if has_paint else g.white)
        g.bind(p, units)
        g.set(p, "u_hasMask", int(has_paint))
        self._set_gen(p, lay.gen, lay.seed)
        m = 0
        self._use(self.mask_fbo[m])
        self._draw(p)
        for e in lay.mask_effects:
            if not e.enabled:
                continue
            if e.kind == "mask_anchor":
                if not e.params.get("capture", 0):
                    self._capture_mask_anchor(e, self.masks[m])
                continue
            m = self._mask_effect(lay, e, m)
        if lay.part_mask is not None:
            m = self._part_filter(lay, m)
        if shape is not None:m=self._mask_pass(m,11,{"u_map":(1,shape)},lambda p:None)
        for e in lay.mask_effects:
            if e.enabled and e.kind == "mask_anchor" and e.params.get("capture", 0) == 1:
                self._capture_mask_anchor(e, self.masks[m])
        return self.masks[m]

    def _set_gen(self, p, gen: MaskGen, seed: float):
        g = self.gpu
        g.set(p, "u_gKind", int(gen.kind))
        g.set(p, "u_gLevel", float(gen.level))
        g.set(p, "u_gSoft", float(gen.softness))
        g.set(p, "u_gNoiseAmt", float(gen.noise_amount))
        g.set(p, "u_gNoiseScale", float(gen.noise_scale))
        g.set(p, "u_gInvert", int(bool(gen.invert)))
        g.set(p, "u_gAxis", int(gen.axis))
        g.set(p, "u_gAz", float(gen.azimuth))
        g.set(p, "u_gEl", float(gen.elevation))
        s = seed + gen.seed
        g.set(p, "u_gSeed", (s * 3.1, s * 7.7, s * 1.3))

    def _mask_pass(self, m, kind, units, setup, blend=0, opacity=1.0):
        g, p = self.gpu, self.p_meffect
        u = self._bakes_units(3)
        u["u_prev"] = (0, self.masks[m])
        u.setdefault("u_map", (1, g.black))
        u.setdefault("u_partLUT", (2, g.black))
        u.update(units)
        g.bind(p, u)
        g.set(p, "u_kind", kind)
        g.set(p, "u_blend", int(blend))
        g.set(p, "u_opacity", float(opacity))
        g.set(p, "u_hasMap", 0)
        g.set(p, "u_microNormal", 0)
        g.set(p, "u_microStrength", 1.0)
        g.set(p, "u_lvIn", (0.0, 1.0, 1.0))
        g.set(p, "u_lvOut", (0.0, 1.0))
        setup(p)
        n = 1 - m
        self._use(self.mask_fbo[n])
        self._draw(p)
        return n

    def _mask_effect(self, lay: Layer, e: Effect, m: int) -> int:
        g = self.gpu
        pr = e.params
        kind = e.kind
        if kind == "graph":
            from ..graphs import evaluate
            with evaluate(g, pr["graph"], self.masks[m], 0) as result:
                return self._mask_pass(m, 9, {"u_map": (1, result)}, lambda p: None, e.blend, e.opacity)
        if kind == "paint":
            def painted(p):
                g.set(p, "u_hasMap", int(e.tex is not None))
                g.set(p, "u_value", float(pr.get("initial", 0)))
                self._set_proj(p, Projection())  # independent paint is always in mesh UV space
            return self._mask_pass(m, 1, {"u_map": (1, e.tex or g.black)}, painted, e.blend, e.opacity)
        if kind in ("blur", "highpass"):
            radius = float(pr.get("radius", 4.0))
            blurred = self.masks[m]
            if radius or kind == "blur":
                g.blur(self.masks[m], self.mask_tmp, radius)
                blurred = self.mask_tmp
            return self._mask_pass(m, 17 if kind=="highpass" else 9,
                                   {"u_map": (1, blurred)}, lambda p: None, e.blend, e.opacity)
        if kind not in MASK_KINDS:
            return m
        k = MASK_KINDS[kind]
        units = {}

        def setup(p):
            if kind == "fill":
                g.set(p, "u_value", float(pr.get("value", 1.0)))
                g.set(p, "u_hasMap", int(units.get("u_map") is not None and pr.get("map") is not None))
                self._set_proj(p, pr.get("proj") or lay.proj)
            elif kind == "generator":
                self._set_gen(p, pr["gen"], lay.seed)
                # The part lookup sampler is free during generator passes.
                height = pr.get("height_pid")
                g.set(p, "u_heightDetail", float(pr.get("height_strength", 1.)) if "u_partLUT" in units else 0.)
                g.set(p, "u_comp", 0 if height in self._mask_anchor_storage else BY_KEY["H"].accumulator_components[0])
                g.set(p, "u_microNormal", int(pr.get("micro_normal", False)))
                g.set(p, "u_microStrength", float(pr.get("micro_strength", 1.0)))
            elif kind in ("levels", "mesh_map"):
                g.set(p, "u_lvIn", (float(pr.get("in_lo", 0)), float(pr.get("in_hi", 1)), float(pr.get("gamma", 1))))
                g.set(p, "u_lvOut", (float(pr.get("out_lo", 0)), float(pr.get("out_hi", 1))))
                g.set(p, "u_meshMap", int(pr.get("map", 0)))
            elif kind == "color_select":
                cols = [tuple(float(c) for c in col[:3]) for col in pr.get("colors", [])][:8]
                arr = np.zeros((8, 3), np.float32)
                if cols:
                    arr[:len(cols)] = cols
                if "u_colors" in p:
                    p["u_colors"].write(arr.tobytes())
                g.set(p, "u_nColors", len(cols))
                g.set(p, "u_tol", float(pr.get("tolerance", 0.1)))
                g.set(p, "u_hard", float(pr.get("hardness", 0.8)))
            elif kind == "anchor":
                g.set(p, "u_comp", 0 if pr.get("source_pid") in self._mask_anchor_storage
                      else self._anchor_comp(int(pr.get("channel", 3))))
            elif kind in ("bevel", "outline", "distort", "scratches", "tiles"):
                from ..layers import EFFECT_DEFAULTS
                for key in EFFECT_DEFAULTS[kind]:
                    if key not in ("map", "radius"):
                        g.set(p, "u_fx_" + key, float(pr[key]))
                g.set(p, "u_hasMap", int("u_map" in units))
                g.set(p, "u_fx_seed", float(pr.get("seed", 1)))
                g.set(p, "u_fx_direction", float(pr.get("direction", 0)))
                g.set(p, "u_fx_curve", float(pr.get("curve", 1)))
                g.set(p, "u_bevelRadius", float(pr.get("radius", 4.0)))
            elif kind == "threshold":
                g.set(p, "u_th", (float(pr.get("level", 0.5)), float(pr.get("softness", 0.02))))

        if kind in ("fill", "distort", "tiles") and pr.get("map"):
            try:
                units["u_map"] = (1, self.resources.texture(pr["map"], "gray"))
            except Exception as ex:
                print(f"[strata] could not load {pr['map']}: {ex}")
        elif kind == "anchor" or (kind == "generator" and pr.get("micro_normal")):
            source = pr.get("source_pid")
            allowed = self._anchor_available_before.get(id(lay), ())
            src = self.anchors.get(source) if source in allowed else None
            ch = int(pr.get("channel", 3))
            tex = None
            if src is not None:
                if kind == "generator":
                    tex = src[0][BY_KEY["N"].accumulator_index] if source not in self._mask_anchor_storage else None
                else:
                    channel = CHANNEL_DESCRIPTORS[ch] if 0 <= ch < N_CH else BY_KEY["H"]
                    tex = src[0][channel.accumulator_index]
            units["u_map"] = (1, tex or (g.flat_normal if kind == "generator" else g.black))
        if kind == "generator" and pr.get("height_pid"):
            source = pr["height_pid"]
            if source in self._anchor_available_before.get(id(lay), ()) and source in self.anchors:
                units["u_partLUT"] = (2, self.anchors[source][0][BY_KEY["H"].accumulator_index])
        return self._mask_pass(m, k, units, setup, e.blend, e.opacity)

    def _capture_mask_anchor(self, effect, mask):
        entry = self._mask_anchor_storage.get(effect.pid)
        if entry is None:
            texture = self.gpu.texture((self.res, self.res), 1)
            entry = self._mask_anchor_storage[effect.pid] = (texture, self.gpu.ctx.framebuffer([texture]))
        self._use(entry[1])
        self.gpu.bind(self.p_preview, {"u_src": (0, mask)})
        self._draw(self.p_preview)
        self.anchors[effect.pid] = ([entry[0]] * 4, entry[1])

    @staticmethod
    def _anchor_comp(ch: int) -> int:
        channel = CHANNEL_DESCRIPTORS[ch] if 0 <= ch < N_CH else BY_KEY["H"]
        return channel.accumulator_components[0] if channel.value_components == 1 else -1

    def _part_filter(self, lay: Layer, m: int) -> int:
        key = tuple(sorted(int(i) for i in lay.part_mask))
        lut = self._luts.get(key)
        if lut is None:
            vals = np.zeros(1024, np.float32)
            for i in key:
                if 0 <= i < 1024:
                    vals[i] = 1.0
            lut = self._luts[key] = self.resources.lut(vals)
        return self._mask_pass(m, 10, {"u_partLUT": (2, lut)}, lambda p: None)
