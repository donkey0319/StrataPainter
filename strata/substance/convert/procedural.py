"""Best-guess values for procedural materials, gradients, HSL and fill projection."""
from __future__ import annotations
import math
import re
from ...stack.layers import Projection
from ..hbo import HObj, val
from .model import CH_BASE, CH_GLOSS, CH_HEIGHT, CH_METAL, CH_ROUGH, PROJ_TO_STRATA, _clamp, _num, _tw, proc_name, tweaks


# ----------------------------------------------------------------------------- content procedurals
_METAL_WORDS = ("metal", "steel", "iron", "gold", "copper", "bronze", "silver", "chrome", "aluminium",
                "aluminum", "brass", "cobalt")


def guess_procedural_values(proc: HObj, channels: int) -> dict:
    """Best-guess uniform values for a procedural material/texture driving `channels`."""
    tw = tweaks(proc)
    name = proc_name(proc).lower()
    out = {"textured": True}
    colors = []
    for k, v in tw.items():
        kl = k.lower()
        if isinstance(v, list) and len(v) in (3, 4) and all(isinstance(x, float) for x in v) \
                and ("color" in kl or "colour" in kl or kl in ("tint",)):
            colors.append((0 if ("base" in kl or kl in ("color", "colour")) else 1, v[:3]))
    if channels & CH_BASE and colors:
        colors.sort(key=lambda c: c[0])
        top = [c for p, c in colors if p == colors[0][0]]
        out["color"] = [_clamp(sum(c[i] for c in top) / len(top)) for i in range(3)]      # sRGB parameters
    if channels & (CH_ROUGH | CH_GLOSS):
        r = _tw(tw, "roughness", "Roughness", "rough", "base_roughness", "Roughness_Value", "roughness_value")
        if isinstance(r, (int, float)):
            out["rough"] = _clamp(float(r))
        else:
            gl = _tw(tw, "glossiness", "Glossiness", "gloss")
            if isinstance(gl, (int, float)):
                out["rough"] = 1 - _clamp(float(gl))
    if channels & CH_METAL:
        m = _tw(tw, "metallic", "Metallic", "metalness", "metal")
        if isinstance(m, (int, float)):
            out["metal"] = _clamp(float(m))
        elif any(w in name for w in _METAL_WORDS):
            out["metal"] = 1.0
    if channels & CH_HEIGHT:
        h = _tw(tw, "height_intensity", "Height_Intensity", "height", "Height")
        out["height_bump"] = _clamp(abs(_num(h, 0.3)) * 0.5, 0.05, 0.5)
    return out


def _gradient_colors(tw) -> list:
    """Colours of a Painter gradient-map filter (sRGB), in order, limited to color_quantity."""
    found = []
    for k, v in tw.items():
        m = re.fullmatch(r"colou?r_?(\d+)", k.lower())
        if m and isinstance(v, list) and len(v) >= 3:
            found.append((int(m.group(1)), [_clamp(float(x)) for x in v[:3]]))
    found.sort()
    q = int(_num(_tw(tw, "color_quantity"), len(found)) or len(found))
    return [c for _, c in found[:max(q, 1)]]


def _hsl_params(tw):
    """Painter HSL filters use 0.5 = unchanged; Strata's hsl effect uses offsets around 0."""
    return {"hue": _num(_tw(tw, "hue"), 0.5) - 0.5,
            "saturation": (_num(_tw(tw, "saturation"), 0.5) - 0.5) * 2.0,
            "lightness": (_num(_tw(tw, "luminosity", "lightness"), 0.5) - 0.5) * 2.0}


def _projection(fill: HObj) -> Projection:
    p = Projection()
    p.mode = PROJ_TO_STRATA.get(int(val(fill.get("projection"), 0)), 0)
    xf = fill.get("uvTransformation")
    if isinstance(xf, HObj):
        sc, off, rot = val(xf.get("scaleFactors")), val(xf.get("translation")), _num(val(xf.get("rotation")), 0.0)
    else:
        sc, off, rot = val(fill.get("uvScale")), val(fill.get("uvPosition")), _num(val(fill.get("uvRotation")), 0.0)
    if isinstance(sc, list) and len(sc) >= 2:
        p.scale = [float(sc[0]), float(sc[1])]
    elif isinstance(sc, (int, float)):
        p.scale = [float(sc), float(sc)]
    if isinstance(off, list) and len(off) >= 2:
        p.offset = [float(off[0]), float(off[1])]
    p.rotation = float(rot)
    p.sharpness = 1.0 + 8.0 * _num(val(fill.get("sideHardness")), 0.5)
    return p


def _uv_scale(fill: HObj) -> float:
    s = _projection(fill).scale
    return float(math.sqrt(abs(s[0] * s[1]))) if s else 1.0


def _levels_params(lv) -> dict:
    p = {"in_lo": 0.0, "in_hi": 1.0, "gamma": 1.0, "out_lo": 0.0, "out_hi": 1.0}
    if isinstance(lv, HObj):
        p["in_lo"] = _num(val(lv.get("inputMinimum")), 0.0)
        p["in_hi"] = _num(val(lv.get("inputMaximum")), 1.0)
        p["gamma"] = _num(val(lv.get("gamma")), 1.0) or 1.0
        p["out_lo"] = _num(val(lv.get("outputMinimum")), 0.0)
        p["out_hi"] = _num(val(lv.get("outputMaximum")), 1.0)
    return p
