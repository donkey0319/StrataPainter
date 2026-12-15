"""Painter per-channel blending -> Strata blend modes and opacities."""
from __future__ import annotations
from dataclasses import dataclass, field
from ...stack.layers import Layer, N_CH
from ..hbo import HObj, val
from .model import BM_DISABLE, BM_NORMAL, BM_PASSTHRU, CH_GLOSS, CH_ROUGH, CH_TO_STRATA, Notes, S_NORMAL, TO_STRATA_BLEND, _bits, _clamp


# ----------------------------------------------------------------------------- blending
@dataclass
class Blending:
    modes: list = field(default_factory=lambda: [-1] * N_CH)      # Strata blend per channel, -1 = Normal
    raw_ops: list = field(default_factory=lambda: [None] * N_CH)  # Painter opacity per channel (None = 1)
    disabled: list = field(default_factory=lambda: [False] * N_CH)
    passthru: bool = False

    def apply(self, lay: Layer, relevant=None):
        """Layer opacity = the strongest channel the layer uses; channel opacities are relative to it."""
        rel = relevant if relevant is not None and any(relevant) else [True] * N_CH
        ops = [1.0 if o is None else o for o in self.raw_ops]
        used = [o for o, r in zip(ops, rel) if r]
        top = max(used) if used else 1.0
        top = top if top > 1e-4 else 1.0
        lay.opacity = top
        lay.chan_opacity = [_clamp(o / top) if r else 1.0 for o, r in zip(ops, rel)]
        lay.chan_blend = list(self.modes)
        lay.blend = self.modes[0] if self.modes[0] >= 0 else S_NORMAL


def read_blending(entries, notes: Notes | None = None) -> Blending:
    """perChannelBlending -> per-channel Strata blend modes and opacities."""
    b = Blending()
    for e in entries or []:
        if not isinstance(e, HObj):
            continue
        ch = _bits(e.get("channelTypes"))
        mode = int(val(e.get("blendingMode"), BM_NORMAL))
        o = _clamp(float(val(e.get("opacity"), 1.0)))
        sm = TO_STRATA_BLEND.get(mode, S_NORMAL)
        if mode == BM_PASSTHRU:
            b.passthru = True
        for bit, i in CH_TO_STRATA:
            if ch & bit or (i == 1 and ch & CH_GLOSS and not ch & CH_ROUGH and b.raw_ops[1] is None):
                b.modes[i] = sm
                b.raw_ops[i] = o
                if mode == BM_DISABLE or o <= 0.001:
                    b.disabled[i] = True
    return b


# ----------------------------------------------------------------------------- scalar blending
def _blend_scalar(a, b, mode, t):
    """Combine two uniform channel values (Painter mode) - used when merging uniform fills."""
    if mode in (BM_DISABLE,) or t <= 0:
        return a
    r = {3: min(a, b), 4: a * b, 7: max(a, b), 8: 1 - (1 - a) * (1 - b), 10: a + b, 29: a - b,
         30: b - a, 31: a + b - 0.5, 17: abs(a - b), 23: a / max(b, 1e-4)}.get(mode, b)
    return a + (r - a) * t


# ----------------------------------------------------------------------------- procedural masks
