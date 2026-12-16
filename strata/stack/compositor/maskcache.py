"""Compositor: cache of evaluated procedural mask stacks.

A layer's mask depends only on its own mask settings, the bakes and the mesh. Dragging a
slider recomposites every layer above the edit, so this cache keeps each unchanged layer's
final mask and skips re-evaluating its generators, scratches and blurs. The key holds every
input the mask passes read. Stacks with inputs that change in place (painted masks, paint
effects, images, graphs, anchors) are never cached, so a hit returns exactly the texels a
fresh evaluation would write.
"""
from __future__ import annotations

import dataclasses
from collections import OrderedDict

import numpy as np

# Mask effect kinds that read only their parameters, the bakes and the mask below.
CACHEABLE_MASK_EFFECTS = frozenset({
    "fill", "generator", "levels", "invert", "color_select", "mesh_map", "threshold",
    "bevel", "outline", "distort", "scratches", "tiles", "blur", "highpass"})
MASK_CACHE_BYTES = 256 << 20


def _canonical(value):
    """Exact, hashable form of a parameter value (repr would round numpy arrays)."""
    if isinstance(value, float):
        return ("float", value.hex())       # exact bits: -0.0 and 0.0 stay distinct
    if isinstance(value, (str, bytes, bool, int, type(None))):
        return (type(value).__name__, value)
    if isinstance(value, np.ndarray):
        return ("ndarray", value.dtype.str, value.shape, value.tobytes())
    if isinstance(value, np.generic):
        return ("npscalar", value.dtype.str, value.tobytes())
    if isinstance(value, dict):
        return ("dict", tuple((_canonical(k), _canonical(v)) for k, v in value.items()))
    if isinstance(value, (list, tuple)):
        return (type(value).__name__, tuple(_canonical(v) for v in value))
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return (type(value).__name__, tuple((f.name, _canonical(getattr(value, f.name)))
                                           for f in dataclasses.fields(value)))
    raise TypeError(f"uncacheable mask parameter {type(value).__name__}")


class MaskCacheMixin:
    def _mask_cache_key(self, lay):
        """Every input of the layer's mask evaluation, or None when it must not be cached."""
        if lay.has_mask and lay.mask_tex is not None:
            return None
        effects = []
        for e in lay.mask_effects:
            if not e.enabled:
                continue
            pr = e.params
            if (e.kind not in CACHEABLE_MASK_EFFECTS or pr.get("map") or pr.get("user_channel")
                    or (e.kind == "generator" and (pr.get("micro_normal") or pr.get("height_pid")))):
                return None
            effects.append((e.kind, e.blend, e.opacity, pr))
        mesh = self.mesh
        bakes = tuple(id(texture) for _, texture in self._bakes_units(0).values())
        try:
            return _canonical((self.res, id(self.bakes), bakes, id(mesh), float(mesh.radius),
                               np.asarray(mesh.bounds, np.float64), np.asarray(mesh.center, np.float64),
                               lay.mask_enabled, lay.gen, lay.seed, lay.proj, lay.part_mask, effects))
        except TypeError:
            return None

    def _cached_mask(self, lay, key):
        entry = self._mask_cache.get(id(lay))
        if entry is None or entry[0] is not lay or entry[1] != key:
            return None
        self._mask_cache.move_to_end(id(lay))
        return entry[2]

    def _store_mask(self, lay, key, result):
        ctx = self.gpu.ctx
        # A scissored (region) evaluation is only valid inside the scissor.
        if getattr(self, "_scissor", None) is not None:
            return
        source = next((fbo for tex, fbo in zip(self.masks, self.mask_fbo) if tex is result), None)
        if source is None:
            return
        entry = self._mask_cache.pop(id(lay), None)
        if entry is not None and entry[0] is not lay:
            self._release_mask_entry(entry)
            entry = None
        if entry is None:
            limit = max(2, MASK_CACHE_BYTES // (self.res * self.res))
            while len(self._mask_cache) >= limit:
                self._release_mask_entry(self._mask_cache.popitem(last=False)[1])
            texture = self.gpu.texture((self.res, self.res), 1, purpose="mask cache")
            entry = (lay, key, texture, ctx.framebuffer([texture]))
        ctx.scissor = None                          # the blit honours the scissor test
        ctx.copy_framebuffer(entry[3], source)
        self._mask_cache[id(lay)] = (lay, key, entry[2], entry[3])

    def _prune_mask_cache(self, layers):
        live = {id(lay) for root in layers for lay in root.walk()}
        for lid in [lid for lid in self._mask_cache if lid not in live]:
            self._release_mask_entry(self._mask_cache.pop(lid))

    def clear_mask_cache(self):
        for entry in self._mask_cache.values():
            self._release_mask_entry(entry)
        self._mask_cache = OrderedDict()

    @staticmethod
    def _release_mask_entry(entry):
        entry[3].release()
        entry[2].release()
