"""_Part: one Strata layer's worth of content assembled from Painter content actions."""
from __future__ import annotations
import math
from ...stack.layers import N_CH
from .model import BM_NORMAL, BM_REPLACE, CH_BASE, CH_EMISSIVE, CH_GLOSS, CH_HEIGHT, CH_METAL, CH_NORMAL, CH_OPACITY, CH_ROUGH, CH_TO_STRATA, HEIGHT_SCALE, KEPT, _clamp, linear_to_srgb
from .blending import _blend_scalar
from .procedural import guess_procedural_values


# ----------------------------------------------------------------------------- content model
class _Part:
    """One Strata layer's worth of content built from one or more Painter content actions."""

    def __init__(self, kind="fill"):
        self.kind = kind
        self.set = 0                                  # Painter channel bits provided
        self.values = {}                              # strata channel index -> value
        self.maps = {}                                # CH_KEY -> image path
        self.proj = None
        self.variation, self.bump, self.var_scale = 0.0, 0.0, 1.0
        self.blending = None                          # Blending of the action (inside a folder)
        self.jobs = []
        self.effects = []
        self.base_unknown = False
        self.adjust = False                           # adjustment layer (filter of the stack below)
        self.pass_ch = 0                              # channels a filter reads from the stack below
        self.label = ""

    def enabled(self):
        en = [False] * N_CH
        for bit, i in CH_TO_STRATA:
            if self.set & bit:
                en[i] = True
        if self.set & CH_GLOSS:
            en[1] = True
        return en


_ADJUSTMENTS = ("hsl", "hsl_perceptive", "fx_hsl", "blur", "fx_blur", "blur_grayscale", "contrast_luminosity", "sharpen", "fx_sharpen", "warp", "fx_warp", "gradient", "fx_gradient", "gradient_map")


def _adjustment_part(ch) -> _Part:
    """A filter with no content of its own: Painter applies it to the stack below. In Strata that is a
    fill layer whose channels are Passthrough (content = the stack below), carrying the effect."""
    pt = _Part("fill")
    pt.adjust = True
    pt.set = ch & KEPT & ~CH_NORMAL
    return pt


def _uniform_into(part: _Part, ch, col, mode=BM_NORMAL, op=1.0):
    col = col if isinstance(col, list) else [float(col or 0)] * 3
    col = (list(col) + [col[-1]] * 3)[:3]
    v0 = part.values

    def put(i, v):
        if i in v0 and isinstance(v, float) and isinstance(v0[i], float):
            v0[i] = _blend_scalar(v0[i], v, mode, op)
        elif i in v0 and isinstance(v, list) and isinstance(v0[i], list) and mode != BM_NORMAL:
            v0[i] = [_blend_scalar(a, b, mode, op) for a, b in zip(v0[i], v)]
        elif i not in v0 or op >= 0.99 or mode in (BM_NORMAL, BM_REPLACE):
            if i in v0 and op < 0.99:
                if isinstance(v, float):
                    v = v0[i] + (v - v0[i]) * op
                else:
                    v = [a + (b - a) * op for a, b in zip(v0[i], v)]
            v0[i] = v

    if ch & CH_BASE:
        put(0, [linear_to_srgb(x) for x in col])
    if ch & CH_ROUGH:
        put(1, float(col[0]))
    elif ch & CH_GLOSS and not part.set & CH_ROUGH:
        put(1, 1.0 - float(col[0]))
    if ch & CH_METAL:
        put(2, float(col[0]))
    if ch & CH_HEIGHT:
        put(3, 0.5 + float(col[0]) * HEIGHT_SCALE)
    if ch & CH_NORMAL:
        put(4, [float(x) for x in col])
    if ch & CH_EMISSIVE:
        put(5, [linear_to_srgb(x) for x in col])
    if ch & CH_OPACITY:
        put(6, float(col[0]))
    part.set |= ch & KEPT


def _procedural_into(part: _Part, proc, ch, uv_scale):
    g = guess_procedural_values(proc, ch) if proc is not None else {"textured": True}
    if ch & CH_BASE:
        if "color" in g:
            part.values[0] = g["color"]
        elif 0 not in part.values:
            part.values[0] = [0.5, 0.5, 0.5]
            part.base_unknown = True
        part.variation = max(part.variation, 0.3)
    if ch & (CH_ROUGH | CH_GLOSS):
        if "rough" in g:
            part.values[1] = g["rough"]
        elif 1 not in part.values:
            part.values[1] = 0.5
        part.variation = max(part.variation, 0.25)
    if ch & CH_METAL:
        if "metal" in g:
            part.values[2] = g["metal"]
        elif 2 not in part.values:
            part.values[2] = 0.0
    if ch & CH_HEIGHT:
        part.values.setdefault(3, 0.5)
        part.bump = max(part.bump, g.get("height_bump", 0.15))
    part.var_scale = _clamp(math.sqrt(max(uv_scale, 0.05)) * 1.5, 0.3, 8.0)
    part.set |= ch & (CH_BASE | CH_ROUGH | CH_GLOSS | CH_METAL | CH_HEIGHT)
