"""Compositor: full and region composites, user channels, semantic packing, caches and the final normal pass."""
from __future__ import annotations

import numpy as np
import moderngl
from ...render import shaders as S
from ..layers import Layer, bind_anchor_references
from .common import CONTENT_KINDS, REGION_CONTENT_EFFECTS, REGION_MASK_EFFECTS, DILATE_ITERS


class StackPassMixin:
    # ------------------------------------------------------------------ composite
    def composite(self, layers, normal_strength=1.0, resume_from: int | None = None,
                  cache_at: int | None = None, region=None):
        """Evaluate `layers` (bottom first). With resume_from=i and a valid snapshot taken at i on a
        previous call (cache_at=i), layers below i are skipped. region: normalised UV bounds
        (u0, v0, u1, v1) of the only texels changed since the previous composite, or None.
        It is used only when the result is provably identical to a full evaluation."""
        self._set_mesh_uniforms()
        ctx = self.gpu.ctx
        ctx.disable(moderngl.BLEND | moderngl.DEPTH_TEST | moderngl.CULL_FACE)
        # Accumulator clears happen before _use(). An ImGui/window scissor must
        # not leave channels that no layer writes (especially Normal) uncleared.
        ctx.scissor = None
        self._scissor = None
        state = (float(normal_strength), id(self.bakes), id(self.mesh), self.res)
        previous, self._final_state = getattr(self, "_final_state", None), None
        self.stats = {"layers": 0, "passes": 0}
        self.anchors.clear()
        self._prune_mask_cache(layers)
        self.anchor_diagnostics = bind_anchor_references(layers)
        # Mask previews run after the whole composite. They must retain the same
        # dependency boundary as the layer's original mask evaluation, rather than
        # seeing captures from layers evaluated later in this frame.
        self._anchor_available_before.clear()
        available = set()
        def dependencies(nodes):
            for layer in nodes:
                if not layer.visible or layer.opacity <= 0:
                    continue
                if layer.is_group:
                    dependencies(layer.children)
                self._anchor_available_before.setdefault(id(layer), frozenset(available))
                available.update(e.pid for e in layer.effects + layer.mask_effects
                                 if e.kind in ("anchor", "mask_anchor") and e.enabled and e.params.get("name"))
        dependencies(layers)
        live_ids = {e.pid for root in layers for lay in root.walk() for e in lay.effects
                    if e.kind == "anchor"}
        for pid in list(self._anchor_storage):
            if pid not in live_ids:
                textures, framebuffer = self._anchor_storage.pop(pid)
                framebuffer.release()
                for texture in textures:
                    texture.release()
        live_masks = {e.pid for root in layers for lay in root.walk() for e in lay.mask_effects
                      if e.kind == "mask_anchor"}
        for pid in list(self._mask_anchor_storage):
            if pid not in live_masks:
                texture, framebuffer = self._mask_anchor_storage.pop(pid)
                framebuffer.release()
                texture.release()
        anchored = any(e.kind == "anchor" for root in layers for lay in root.walk()
                       for e in lay.effects + lay.mask_effects) or bool(live_masks)
        if anchored:
            # A partial accumulator snapshot does not include dependency captures.
            resume_from = cache_at = None
        start, resumed = 0, False
        if (region is not None and not anchored and previous == state and resume_from is not None
                and self._cache is not None and self._cache_idx == resume_from and resume_from <= len(layers)
                and self._region_safe(layers[resume_from:])):
            try:
                self._composite_region(layers, resume_from, normal_strength, region)
            finally:
                self._scissor = ctx.scissor = None
            self._final_state = state
            if not getattr(self, "_scalar_pass", False):
                self._evaluate_user_channels(layers)
            return
        if resume_from is not None and self._cache is not None and self._cache_idx == resume_from \
                and resume_from <= len(layers) and previous == state:
            self._copy_set(self._cache[0], self.acc_fbo[self.cur])
            start, resumed = resume_from, True
        else:
            self._clear_acc(self.cur)
            self._cache_idx = None
        for i in range(start, len(layers)):
            # A resumed run already holds the snapshot at `start`; a later cache_at
            # moves the snapshot up (its contents were copied to the accumulator).
            if cache_at is not None and i == cache_at and not (resumed and i == start):
                self._snapshot_cache(i)
            self._item(layers[i], 0)
        if cache_at is not None and cache_at >= len(layers) and not (resumed and cache_at == start):
            self._snapshot_cache(cache_at)
        self._finish(normal_strength)
        self._final_state = state
        if not getattr(self, "_scalar_pass", False):
            self._evaluate_user_channels(layers)

    @staticmethod
    def _region_safe(layers):
        for root in layers:
            for lay in root.walk():
                if lay.authored is not None or lay.proj.decal:
                    return False
                if any(e.enabled and e.kind in CONTENT_KINDS and not e.params.get("user_channel")
                       and e.kind not in REGION_CONTENT_EFFECTS for e in lay.effects):
                    return False
                for e in lay.mask_effects:
                    if not e.enabled:
                        continue
                    if e.kind not in REGION_MASK_EFFECTS:
                        return False
                    if e.kind == "generator" and (e.params.get("micro_normal") or e.params.get("height_pid")):
                        return False
        return True

    def _composite_region(self, layers, start, normal_strength, region):
        """Re-evaluate only the texels a stroke changed. The accumulators still hold the
        previous final result; every pass below is per-texel except dilation and
        normal-from-height, whose updates are widened by their reach. Dilation leaves
        covered and far texels untouched and overwrites ring texels before they are
        read, so previous dilated values are valid inputs outside the region."""
        res = self.res
        x0 = max(int(np.floor(region[0] * res)) - 2, 0)
        y0 = max(int(np.floor(region[1] * res)) - 2, 0)
        x1 = min(int(np.ceil(region[2] * res)) + 2, res)
        y1 = min(int(np.ceil(region[3] * res)) + 2, res)
        if x1 <= x0 or y1 <= y0:
            return                                   # nothing changed since the last composite

        def grow(margin):
            a, b = max(x0 - margin, 0), max(y0 - margin, 0)
            return (a, b, min(x1 + margin, res) - a, min(y1 + margin, res) - b)

        first = self.cur
        self._scissor = grow(0)
        self._copy_set(self._cache[0], self.acc_fbo[first])
        for i in range(start, len(layers)):
            self._item(layers[i], 0)
        if self.cur != first:
            self._copy_set(self.acc[self.cur], self.acc_fbo[first])
            self.cur = first
        self._scissor = None
        # Output region S = R + n. Iteration i writes S + (n - 1 - i), reading one texel beyond.
        n = DILATE_ITERS
        self.gpu.dilate_set(self.acc[first], self.acc[1 - first], self.bakes.cov, n,
                            scissors=[grow(2 * n - 1 - i) for i in range(n)], coverage_scissor=grow(2 * n))
        self._scissor = grow(n + 1)                   # normals read height one texel away
        self.finish_normal(normal_strength)

    def _evaluate_user_channels(self, layers):
        from ..userchannels import mapped_layers, validate_resolution
        definitions = self.resources.user_channels
        for key in list(self.user_outputs):
            if key not in definitions:
                self.user_outputs.pop(key).release()
        if not definitions:
            return
        validate_resolution(definitions, self.res)
        if self._user_compositor is None:
            self._user_compositor = type(self)(self.gpu, self.res, self.bakes, self.mesh, self.resources)
            self._user_compositor._scalar_pass = True
        scalar = self._user_compositor
        scalar.bakes, scalar.mesh = self.bakes, self.mesh
        scalar.authored_origin = getattr(self, "authored_origin", (0, 0))
        for key, definition in definitions.items():
            mapped, originals = mapped_layers(layers, key, definition["default"])
            scalar._mask = lambda layer, shape=None: self._mask(originals[id(layer)], shape)
            scalar._scalar_default = definition["default"]
            scalar.composite(mapped)
            if key not in self.user_outputs:
                self.user_outputs[key] = self.gpu.texture((self.res, self.res), 1, dtype="f2", purpose="user channel/" + key)
            p = self.gpu.fs_program("user_extract", S.HEADER + "uniform sampler2D u_source; in vec2 v_uv; out float o; void main(){o=texture(u_source,v_uv).b;}")
            fbo = self.gpu.ctx.framebuffer([self.user_outputs[key]])
            try:
                self._use(fbo)
                self.gpu.bind(p, {"u_source": (0, scalar.rmh)})
                self._draw(p)
            finally:
                fbo.release()
        workflow = self.resources.shader_workflow
        if workflow["model"] == "spec_gloss" or workflow["bindings"]:
            self._pack_semantics(workflow)

    def _pack_semantics(self, workflow):
        if not self.semantic_textures:
            self.semantic_textures = [self.gpu.texture((self.res, self.res), 4, dtype="f2", purpose="shader semantics") for _ in range(2)]
        names = ("specular_r", "specular_g", "specular_b", "glossiness", "coat", "coat_roughness")
        defaults = (.04, .04, .04, .5, 0., .1)
        source = S.HEADER + "in vec2 v_uv; layout(location=0) out vec4 a; layout(location=1) out vec4 b;\n"
        source += "\n".join(f"uniform sampler2D t{i}; uniform int h{i};" for i in range(6))
        source += "void main(){" + "".join(f"float v{i}=h{i}==1?texture(t{i},v_uv).r:{value};" for i,value in enumerate(defaults))
        source += "a=clamp(vec4(v0,v1,v2,v3),0.,1.);b=clamp(vec4(v4,v5,0.,1.),0.,1.);}"
        p = self.gpu.fs_program("shader_semantics", source)
        units = {}
        for i, name in enumerate(names):
            texture = self.user_outputs.get(workflow["bindings"].get(name))
            units[f"t{i}"] = (i, texture or self.gpu.black)
            self.gpu.set(p, f"h{i}", int(texture is not None))
        fbo = self.gpu.ctx.framebuffer(self.semantic_textures)
        try:
            self._use(fbo); self.gpu.bind(p, units); self._draw(p)
        finally:
            fbo.release()

    def _snapshot_cache(self, i):
        if self._cache is None:
            s = self._tex_set(self.acc_dtypes)
            self._cache = (s, self.gpu.ctx.framebuffer(s))
        self._copy_set(self.acc[self.cur], self._cache[1])
        self._cache_idx = i

    def invalidate_cache(self):
        self._cache_idx = None
        self.anchors.clear()
        self.clear_mask_cache()

    def _finish(self, normal_strength):
        # All layers are evaluated, so the other accumulator set is free until the
        # next blend overwrites it: use it as the dilation ping-pong partner.
        self.gpu.dilate_set(self.acc[self.cur], self.acc[1 - self.cur], self.bakes.cov, DILATE_ITERS)
        self.finish_normal(normal_strength)

    def finish_normal(self, normal_strength, edges=None):
        """Combine authored/baked normals with height, optionally across tile edges."""
        g, a = self.gpu, self.acc[self.cur]
        p = self.p_normal
        self._use(self.nfbo)
        baked = self.bakes.normal_hp
        g.bind(p, {"u_rmh": (0, a[1]), "u_nch": (1, a[3]), "u_baked": (2, baked or g.flat_normal),
                   "u_edges": (3, edges or g.black)})
        g.set(p, "u_hasEdges", int(edges is not None))
        g.set(p, "u_hasNch", 1)
        g.set(p, "u_hasBaked", int(baked is not None))
        g.set(p, "u_strength", float(normal_strength))
        self._draw(p)

    def _item(self, lay: Layer, depth: int):
        if not lay.visible or lay.opacity <= 0.0:
            return
        if lay.is_group:
            self._group(lay, depth)
        else:
            self._layer(lay)
        self._capture_anchors(lay)
