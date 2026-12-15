"""Compositor: blending layers and groups into the stack."""
from __future__ import annotations

from ..layers import Layer, N_CH, B_NORMAL, B_PASSTHROUGH


class BlendMixin:
    # ------------------------------------------------------------------ blending
    def _channel_ops(self, lay: Layer):
        modes = [lay.blend_for(i) for i in range(N_CH)]
        modes = [B_NORMAL if m == B_PASSTHROUGH else m for m in modes]
        ops = [float(lay.opacity * lay.chan_opacity[i] * (1.0 if lay.enabled[i] else 0.0)) for i in range(N_CH)]
        return modes, ops

    def _blend(self, lay: Layer, t: int, mask):
        g, p = self.gpu, self.p_blend
        prev = self.acc[self.cur]
        units = {f"u_prev{i}": (i, prev[i]) for i in range(4)}
        units.update({f"u_t{i}": (4 + i, tex) for i, tex in enumerate(self.T[t])})
        units["u_mask"] = (9, mask if mask is not None else g.white)
        g.bind(p, units)
        modes, ops = self._channel_ops(lay)
        g.set(p, "u_mode", tuple(modes))
        g.set(p, "u_chOp", tuple(ops))
        nxt = 1 - self.cur
        self._use(self.acc_fbo[nxt])
        self._draw(p)
        self.cur = nxt

    # ------------------------------------------------------------------ groups
    def _save_set(self, depth):
        while len(self._saves) <= depth:
            s = self._tex_set(self.acc_dtypes)
            self._saves.append((s, self.gpu.ctx.framebuffer(s)))
        return self._saves[depth]

    def _group(self, grp: Layer, depth: int):
        save, sfbo = self._save_set(depth)
        self._copy_set(self.acc[self.cur], sfbo)
        for child in grp.children:
            self._item(child, depth + 1)
        mask = self._mask(grp)
        modes, ops = self._channel_ops(grp)
        if mask is None and all(m == B_NORMAL for m in modes) and all(o == 1.0 for o in ops):
            return                                 # plain folder: nothing to merge
        g, p = self.gpu, self.p_group
        units = {f"u_save{i}": (i, save[i]) for i in range(4)}
        units.update({f"u_cur{i}": (4 + i, tex) for i, tex in enumerate(self.acc[self.cur])})
        units["u_mask"] = (8, mask if mask is not None else g.white)
        g.bind(p, units)
        g.set(p, "u_mode", tuple(modes))
        g.set(p, "u_chOp", tuple(ops))
        nxt = 1 - self.cur
        self._use(self.acc_fbo[nxt])
        self._draw(p)
        self.cur = nxt

    def _capture_anchors(self, lay: Layer):
        for e in lay.effects:
            if e.kind == "anchor" and e.enabled and e.params.get("name"):
                entry = self._anchor_storage.get(e.pid)
                if entry is None:
                    s = self._tex_set(self.acc_dtypes)
                    entry = self._anchor_storage[e.pid] = (s, self.gpu.ctx.framebuffer(s))
                self._copy_set(self.acc[self.cur], entry[1])
                self.anchors[e.pid] = entry
