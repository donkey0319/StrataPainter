"""Engine: layer-tree queries, selection and paint/mask allocation."""
from __future__ import annotations

from ..stack.layers import Layer, Effect
from ..paint.paintstore import PaintTextures
from .common import TextureSet


class TreeMixin:
    # ------------------------------------------------------------------ layer tree helpers
    @staticmethod
    def _walk(layers):
        for lay in layers:
            yield from lay.walk()

    def all_layers(self, ts: TextureSet | None = None):
        return list(self._walk((ts or self.ts).layers)) if (ts or self.ts) else []

    def find(self, layer: Layer, ts: TextureSet | None = None):
        """(parent list, index, parent group or None) of a layer in the active (or given) set."""
        def rec(lst, parent):
            for i, l in enumerate(lst):
                if l is layer:
                    return lst, i, parent
                if l.children:
                    r = rec(l.children, l)
                    if r:
                        return r
            return None
        for t in ([ts] if ts else [self.ts] + [s for s in self.sets if s is not self.ts]):
            if t is None:
                continue
            r = rec(t.layers, None)
            if r:
                return r
        return None

    def _root_index(self, layer: Layer, ts: TextureSet | None = None) -> int:
        ts = ts or self.ts
        for i, top in enumerate(ts.layers):
            if any(l is layer or any(effect is layer for effect in l.effects + l.mask_effects) for l in top.walk()):
                return i
        return -1

    @property
    def layer(self) -> Layer | None:
        ts = self.ts
        if ts is None:
            return None
        if ts.focus is not None and self.find(ts.focus, ts):
            return ts.focus
        return ts.layers[ts.selected] if 0 <= ts.selected < len(ts.layers) else None

    def select(self, layer: Layer):
        """Select any layer, including one inside a group."""
        ts = self.ts
        r = self._root_index(layer, ts)
        if r < 0:
            return
        if getattr(self, "_tile_stroke", None) is not None:
            self._finish_stroke()
        ts.selected = r
        ts.focus = layer if ts.layers[r] is not layer else None
        self.dirty = True

    # ------------------------------------------------------------------ GPU allocation
    def _alloc_paint(self, lay: Layer, res=None):
        res = res or self.res
        lay.raster_res = int(res)
        lay.tex = PaintTextures(self.gpu, res)

    def _alloc_mask(self, lay: Layer, value: float, res=None):
        res = lay.raster_res or res or self.res
        lay.raster_res = int(res)
        res = res or self.res
        lay.mask_tex = self.gpu.texture((res, res), 1)
        self.gpu.fill(lay.mask_tex, (value, value, value, 1))

    def _release_layer(self, lay: Layer, force=False):
        if isinstance(lay, Effect):
            if lay.tex is not None:
                self.painter.forget_textures([lay.tex])
                lay.tex.release()
                lay.tex = None
            return
        live = set() if force else self._live_layers()
        for effect in lay.effects + lay.mask_effects:
            if force or id(effect) not in live:
                self._release_layer(effect)
        self.painter.forget(lay)
        if lay.tex:
            for t in lay.tex.values():
                t.release()
            lay.tex = None
        if lay.mask_tex is not None:
            lay.mask_tex.release()
            lay.mask_tex = None

    def _prepare(self, lay: Layer):
        """Allocate GPU data for a layer tree being inserted."""
        for l in lay.walk():
            if l.kind == "paint" and l.tex is None:
                self._alloc_paint(l)
            if l.has_mask and l.mask_tex is None:
                self._alloc_mask(l, 1.0)
            for effect in l.mask_effects:
                if effect.kind == "paint" and effect.tex is None:
                    effect.tex = self.gpu.texture((self.res, self.res), 1)
                    self.gpu.fill(effect.tex, (float(effect.params.get("initial", 0)),) * 4)

    # ------------------------------------------------------------------ undo snapshots of the tree
    @staticmethod
    def _tree(layers):
        return [(l, TreeMixin._tree(l.children), list(l.effects), list(l.mask_effects)) for l in layers]

    @staticmethod
    def _restore_tree(tree):
        out = []
        for l, children, eff, meff in tree:
            l.children = TreeMixin._restore_tree(children)
            l.effects, l.mask_effects = list(eff), list(meff)
            out.append(l)
        return out
