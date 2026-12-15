"""Procedural mask classification and mg_mask_editor / mg_mask_builder decomposition into Strata effects."""
from __future__ import annotations
import math
from ...stack.layers import Effect, MaskGen, BLEND, GEN
from ..hbo import HObj
from .model import S_NORMAL, _clamp, _num, _tw, proc_name, tweaks


_EDGE_NAMES = ("edge", "wear", "damage", "bevel", "scratch_edge", "chipp", "uv_border")


_DIRT_NAMES = ("dirt", "grease", "cavity", "driping", "dripping", "leak", "rust_drip")


_UP_NAMES = ("dust", "snow", "sand", "top")


_GRAD_NAMES = ("position", "gradient", "height_blend")


_PATTERN_NAMES = ("stitch", "tile_generator", "pattern", "stripe", "lines", "weave", "fiber", "fibre",
                  "thread", "hexa", "checker", "circles", "waveform", "shape", "font", "scratches_generator")


_SPOT_NAMES = ("spot", "cell", "crystal", "voronoi", "bnw", "gaussian")


_GRUNGE_NAMES = ("grunge", "dirt", "rust", "scratch", "concrete", "leak", "crack")


def _lv_bc(balance, contrast, invert=False):
    """Painter balance / contrast as Strata levels (in_lo, in_hi, out_lo, out_hi)."""
    c = 1.0 - _clamp(float(balance))
    w = max(0.5 * (1.0 - _clamp(float(contrast), 0.0, 0.995)), 0.004)
    lo, hi = c - w, c + w
    if invert:
        lo, hi = 1.0 - hi, 1.0 - lo
        return {"in_lo": lo, "in_hi": hi, "gamma": 1.0, "out_lo": 1.0, "out_hi": 0.0}
    return {"in_lo": lo, "in_hi": hi, "gamma": 1.0, "out_lo": 0.0, "out_hi": 1.0}


def _mesh_map(idx, blend=S_NORMAL, opacity=1.0, name="", **lv):
    p = {"map": int(idx), "in_lo": 0.0, "in_hi": 1.0, "gamma": 1.0, "out_lo": 0.0, "out_hi": 1.0}
    p.update(lv)
    return Effect(kind="mesh_map", blend=blend, opacity=_clamp(opacity), params=p, name=name)


def _gen_effect(gen: MaskGen, blend=S_NORMAL, opacity=1.0, name=""):
    return Effect(kind="generator", blend=blend, opacity=_clamp(opacity), params={"gen": gen}, name=name)


def _texture_gen(name: str, tw: dict, uv_scale: float, scale_key=("scale", "Scale", "tiling", "Tiling")):
    """Grunge / noise texture -> a continuous Strata noise generator."""
    n = name.lower()
    kind = GEN["Noise"]
    if any(k in n for k in _SPOT_NAMES):
        kind = GEN["Spots (cellular)"]
    elif any(k in n for k in _GRUNGE_NAMES):
        kind = GEN["Grunge (ridged noise)"]
    balance = _num(_tw(tw, "balance", "Grunge_Balance", "histogram_position", "Balance", "position"), 0.5)
    contrast = _num(_tw(tw, "contrast", "Grunge_Contrast", "historgram_contrast", "histogram_contrast",
                        "Contrast"), 0.0)
    inv = _num(_tw(tw, "invert", "Invert"), 0) > 0.5
    sc = _num(_tw(tw, *scale_key), 1.0) * max(uv_scale, 0.05)
    if "scratch" in n or "crack" in n:
        # thin features: the ridges of Strata's ridged noise, thresholded high, read as fine lines
        return MaskGen(GEN["Grunge (ridged noise)"], level=_clamp(0.97 - 0.12 * balance, 0.75, 0.97),
                       softness=_clamp(0.03 + 0.04 * (1.0 - contrast), 0.02, 0.08), noise_amount=0.0,
                       noise_scale=_clamp(sc * 1.5, 0.5, 16.0), invert=inv)
    return MaskGen(kind, level=_clamp(1.0 - balance, 0.02, 0.98),
                   softness=_clamp(0.5 * (1.0 - contrast) + 0.01, 0.01, 0.5), noise_amount=0.0,
                   noise_scale=_clamp(sc, 0.25, 12.0), invert=inv)


def classify_mask_procedural(proc: HObj, uv_scale=1.0) -> tuple[MaskGen, str]:
    """A single mask generator / texture procedural -> one Strata MaskGen. Returns (gen, how)."""
    name = proc_name(proc)
    n = name.lower()
    tw = tweaks(proc)
    inv = _num(_tw(tw, "invert", "global_invert", "Invert"), 0) > 0.5

    if n == "mg_curvature" or n == "curvature":
        bal = _num(_tw(tw, "global_balance", "balance"), 0.5)
        con = _num(_tw(tw, "global_contrast", "contrast"), 0.0)
        g = MaskGen(GEN["Edge Wear"], level=_clamp(0.5 + 0.5 * (1 - bal), 0.5, 0.98),
                    softness=_clamp(0.25 * (1 - con) + 0.005, 0.005, 0.25), noise_amount=0.0)
        g.invert = inv ^ (_num(_tw(tw, "curvature_invert"), 0) > 0.5)
        return g, "curvature"

    if n.startswith("mg_") and any(k in n for k in _EDGE_NAMES):
        wear = _num(_tw(tw, "Wear_Level", "wear_level", "Edge_Wear", "level", "Damage_Level"), 0.6)
        contrast = _num(_tw(tw, "Wear_Contrast", "contrast", "Damage_Contrast"), 0.5)
        amt = _num(_tw(tw, "Grunge_Amount", "grunge_amount"), 0.3)
        sc = _num(_tw(tw, "grunge_scale", "Grunge_Scale"), 2.0)
        return MaskGen(GEN["Edge Wear"], level=_clamp(0.92 - 0.35 * wear, 0.5, 0.97),
                       softness=_clamp(0.12 * (1 - contrast) + 0.02, 0.01, 0.3),
                       noise_amount=_clamp(amt, 0, 1), noise_scale=_clamp(sc / 2, 0.3, 6), invert=inv), "edge wear"

    if n.startswith("mg_") and any(k in n for k in _DIRT_NAMES):
        lvl = _num(_tw(tw, "dirt_level", "Grease_Level", "level", "Dirt_Level", "Rust_Level"), 0.6)
        contrast = _num(_tw(tw, "dirt_contrast", "contrast", "Grease_Contrast"), 0.4)
        amt = _num(_tw(tw, "grunge_amount", "Grunge_Amount"), 0.3)
        sc = _num(_tw(tw, "Grunge_Scale", "grunge_scale"), 3.0)
        return MaskGen(GEN["Dirt / Cavity"], level=_clamp(0.85 - 0.7 * lvl, 0.05, 0.9),
                       softness=_clamp(0.25 * (1 - contrast) + 0.03, 0.02, 0.4),
                       noise_amount=_clamp(amt, 0, 1), noise_scale=_clamp(sc / 2.5, 0.3, 6), invert=inv), "dirt"

    if n in ("mg_ambient_occlusion", "ambient_occlusion"):
        bal = _num(_tw(tw, "global_balance", "balance"), 0.5)
        con = _num(_tw(tw, "global_contrast", "contrast"), 0.0)
        return MaskGen(GEN["Ambient Occlusion"], level=_clamp(1 - bal, 0.02, 0.98),
                       softness=_clamp(0.5 * (1 - con) + 0.01, 0.01, 0.5), noise_amount=0.0, invert=inv), "ao"

    if n.startswith("mg_") and any(k in n for k in _UP_NAMES):
        lvl = _num(_tw(tw, "Dust_Level", "dust_level", "level", "Snow_Level"), 0.5)
        contrast = _num(_tw(tw, "Dust_Contrast", "contrast"), 0.5)
        amt = _num(_tw(tw, "grunge_amount", "Grunge_Amount", "Dust_Grunge"), 0.4)
        return MaskGen(GEN["Upward Facing (dust)"], level=_clamp(0.95 - 0.4 * lvl, 0.4, 0.98),
                       softness=_clamp(0.15 * (1 - contrast) + 0.02, 0.01, 0.4),
                       noise_amount=_clamp(amt, 0, 1), noise_scale=2.0, invert=inv), "upward facing"

    if n == "light" or n.startswith("mg_light"):
        az = math.radians(_num(_tw(tw, "Light_Direction_Horizontal", "horizontal_angle", "angle"), 30.0))
        el = math.radians(_num(_tw(tw, "Light_Direction_Vertical", "vertical_angle", "elevation"), 45.0))
        bal = _num(_tw(tw, "balance", "Light_Balance"), 0.5)
        con = _num(_tw(tw, "contrast", "Light_Contrast"), 0.3)
        return MaskGen(GEN["Directional Light"], level=_clamp(1 - bal, 0.02, 0.98),
                       softness=_clamp(0.5 * (1 - con) + 0.01, 0.01, 0.5), noise_amount=0.0,
                       azimuth=az, elevation=el, invert=inv), "light"

    if n.startswith("mg_") and any(k in n for k in _GRAD_NAMES) or n.startswith("gradient_linear"):
        bal = _num(_tw(tw, "global_balance", "balance", "position"), 0.5)
        con = _num(_tw(tw, "global_contrast", "contrast"), 0.0)
        return MaskGen(GEN["Position Gradient"], level=_clamp(1 - bal, 0.02, 0.98),
                       softness=_clamp(0.5 * (1 - con) + 0.01, 0.01, 0.5), noise_amount=0.0, axis=1,
                       invert=inv), "position gradient"

    if n.startswith("mg_") or n.startswith("mask_"):
        return _texture_gen(name, tw, uv_scale), "unknown generator"

    if any(k in n for k in _PATTERN_NAMES):
        return MaskGen(GEN["Noise"], level=0.74, softness=0.04, noise_amount=0.0,
                       noise_scale=_clamp(6.0 * max(uv_scale, 0.5), 3.0, 12.0)), "pattern"

    return _texture_gen(name, tw, uv_scale), "texture"


# blend codes inside mg_mask_editor / mg_mask_builder (Substance Designer Blend node order:
# Copy, Add, Subtract, Multiply, Add Sub, Max, Min, Switch, Divide, Overlay, Screen, Soft Light)
_SD_BLEND = {0: S_NORMAL, 1: BLEND["Linear Dodge (Add)"], 2: BLEND["Subtract"], 3: BLEND["Multiply"],
             4: BLEND["Signed Addition"], 5: BLEND["Lighten (Max)"], 6: BLEND["Darken (Min)"], 7: S_NORMAL,
             8: BLEND["Divide"], 9: BLEND["Overlay"], 10: BLEND["Screen"], 11: BLEND["Soft Light"]}


_ADD = BLEND["Linear Dodge (Add)"]


def _sd_blend(v, default=1):
    return _SD_BLEND.get(int(_num(v, default)), _ADD)


# mg_mask_editor parameter names: (Painter 2018-2020 names, newer names)
_ME_KEYS = {
    "tex": (("tex", "tex_blend_mode", "scale_tex", "invert_tex", "tex_contrast", "tex_lum"),
            ("texture_opacity", "texture_blendmode", "texture_scale", "texutre_invert", "texture_contrast",
             "texture_brightness")),
    "tex2": (("tex2", "tex2_blend_mode", "tex2_scale", "invert_tex_sec", "tex2_contrast", "tex2_lum"),
             ("texture2_opacity", "texture2_blendmode", "texture2_scale", "texture2_invert", "texture2_contrast",
              "texture2_brightness")),
    "ao": (("ao", "ao_blend_mode", "ao_balance", "invert_ao", "ao_contrast", "ao_blur"),
           ("ao_opacity", "ao_blendmode", "ao_balance", "ao_invert", "ao_contrast", "ao_blur")),
    "curv": (("curv", "curv_blend_mode", "Curvature_Mode", "invert_invert", "curv_contrast", "curv_lum"),
             ("curvature_opacity", "curvature_blendmode", "curvature_mode", "curvature_invert", "curvature_contrast",
              "curvature_brightness")),
    "ws": (("ws", "ws_blend", "world_balance", "ws_invert", "ws_contrast", "Object_Space_Direction_{}"),
           ("ws_opacity", "ws_blendmode", "ws_balance", "ws_invert", "ws_contrast", "ws_direction_{}")),
    "pos": (("Position_Gradient", "grad_blend", "Gradient_Direction_Balance", "grad_invert", "grad_contrast",
             "Gradient_Direction_{}"),
            ("position_opacity", "position_blendmode", "position_balance", "position_invert", "position_contrast",
             "position_direction_{}")),
    "thick": (("thick", None, None, "thick_invert", "Thickness_thick_Contrast", None),
              ("thickness_opacity", None, None, "thickness_invert", "thickness_contrast", None)),
}


_AXES_OLD = (("Right_to_Left", "_Invert", "_Blending_Mode", ""), ("Top_To_Bottom", "_Invert", "_Blending_Mode", ""),
             ("Front_to_Back", "_Invert", "_Blending_Mode", ""))


_AXES_NEW = (("rightleft", "_invert", "_blendmode", "_opacity"), ("topbottom", "_invert", "_blendmode", "_opacity"),
             ("frontback", "_invert", "_blendmode", "_opacity"))


def mask_editor_effects(tw: dict, label="Mask editor") -> list:
    """mg_mask_editor -> mask effects that rebuild it term by term on a black start, in the editor's
    order: two grunge textures, AO, curvature (convex or concave), world-space direction, position
    gradient and thickness, each weighted and blended; then global balance / contrast / invert / blur."""
    new = "ao_opacity" in tw or "texture_opacity" in tw
    K = {k: v[1 if new else 0] for k, v in _ME_KEYS.items()}
    fx = [Effect(kind="fill", params={"value": 0.0}, name=f"{label}: start")]

    def g(name, default=0.0):
        return default if name is None else _num(_tw(tw, name), default)

    def add(e):
        if e.opacity > 0.005:
            fx.append(e)

    for key, nm, gen_kind, seed in (("tex", "texture", GEN["Grunge (ridged noise)"], 0.0),
                                    ("tex2", "texture 2", GEN["Noise"], 0.37)):
        w_, mode_, scale_, inv_, con_, bri_ = K[key]
        w = g(w_)
        if w > 0.005:
            con, bri = g(con_), g(bri_)
            gen = MaskGen(gen_kind, level=_clamp(0.5 - 0.5 * bri, 0.02, 0.98),
                          softness=_clamp(0.5 * (1.0 - _clamp(con, -1.0, 0.98)), 0.02, 0.9), noise_amount=0.0,
                          noise_scale=_clamp(g(scale_, 1.0), 0.25, 12.0),
                          invert=g(inv_) > 0.5 or (key == "tex" and g("texture_invert") > 0.5), seed=seed)
            add(_gen_effect(gen, _sd_blend(_tw(tw, mode_), 7 if key == "tex" else 1), w, f"{label}: {nm}"))
    w_, mode_, bal_, inv_, con_, _ = K["ao"]
    if g(w_) > 0.005:
        add(_mesh_map(0, _sd_blend(_tw(tw, mode_)), g(w_), f"{label}: ambient occlusion",
                      **_lv_bc(g(bal_, 0.5), g(con_), g(inv_) > 0.5)))
    w_, mode_, cmode_, inv_, con_, _ = K["curv"]
    if g(w_) > 0.005:
        span = 0.5 * max(1.0 - _clamp(g(con_), 0.0, 0.96), 0.04)
        concave = int(g(cmode_, 1)) == 2
        inv = (g(inv_) > 0.5) ^ concave
        lo, hi = (0.5 - span, 0.5) if concave else (0.5, 0.5 + span)
        add(_mesh_map(1, _sd_blend(_tw(tw, mode_)), g(w_), f"{label}: {'concave' if concave else 'convex'} curvature",
                      in_lo=lo, in_hi=hi, out_lo=1.0 if inv else 0.0, out_hi=0.0 if inv else 1.0))
    for key, base_idx, nm in (("ws", 6, "world normal"), ("pos", 3, "position")):
        w_, mode_, bal_, inv_, con_, axis_ = K[key]
        w = g(w_)
        if w <= 0.005:
            continue
        for k, (ax, inv_s, mode_s, op_s) in enumerate(_AXES_NEW if new else _AXES_OLD):
            base = axis_.format(ax)
            aw = g(base + op_s if new else base)
            if aw > 0.005:
                inv = (g(base + inv_s) > 0.5) ^ (g(inv_) > 0.5)
                add(_mesh_map(base_idx + k, _sd_blend(_tw(tw, base + mode_s, mode_)), w * aw,
                              f"{label}: {nm} {'XYZ'[k]}", **_lv_bc(g(bal_, 0.5), g(con_), inv)))
    w_, _, _, inv_, con_, _ = K["thick"]
    if g(w_) > 0.005:
        add(_mesh_map(2, _ADD, g(w_), f"{label}: thickness", **_lv_bc(0.5, g(con_), g(inv_) > 0.5)))
    if len(fx) == 1:
        return fx
    bal, con = g("global_balance", 0.5), g("global_contrast")
    if abs(bal - 0.5) > 1e-3 or con > 1e-3:
        fx.append(Effect(kind="levels", params=_lv_bc(bal, con), name=f"{label}: balance / contrast"))
    if g("global_invert") > 0.5:
        fx.append(Effect(kind="invert", name=f"{label}: invert"))
    blur = g("global_blur")
    if blur > 0.005:
        fx.append(Effect(kind="blur", params={"radius": _clamp(blur * 24.0, 0.5, 48.0)}, name=f"{label}: blur"))
    return fx


def mask_builder_effects(tw: dict, label="Mask builder") -> list:
    """mg_mask_builder: weighted AO, convex/concave curvature, top-down gradient, world-space normal
    and grunge, then Level (higher = more coverage) / Contrast / Invert."""
    fx = [Effect(kind="fill", params={"value": 0.0}, name=f"{label}: start")]
    w = _num(_tw(tw, "AO"), 0.0)
    if w > 0.005:
        r = max(_num(_tw(tw, "AO_Range"), 0.5), 0.05)
        inv = not (_num(_tw(tw, "AO_Invert"), 0) > 0.5)          # the builder's AO term marks occlusion
        fx.append(_mesh_map(0, _ADD, w, f"{label}: ambient occlusion",
                            in_lo=1.0 - r if not inv else 1.0 - r, in_hi=1.0,
                            out_lo=1.0 if inv else 0.0, out_hi=0.0 if inv else 1.0))
    w = _num(_tw(tw, "Curvature"), 0.0)
    if w > 0.005:
        cx = _num(_tw(tw, "Curvature_Convex_Range"), 0.5)
        cc = _num(_tw(tw, "Curvature_Concave_Range"), 0.0)
        if cx > 0.005:
            fx.append(_mesh_map(1, _ADD, w, f"{label}: convex curvature", in_lo=0.5, in_hi=0.5 + 0.5 * max(cx, 0.05)))
        if cc > 0.005:
            fx.append(_mesh_map(1, _ADD, w, f"{label}: concave curvature", in_lo=0.5 - 0.5 * max(cc, 0.05),
                                in_hi=0.5, out_lo=1.0, out_hi=0.0))
    w = _num(_tw(tw, "Top_Down_Gradient"), 0.0)
    if w > 0.005:
        inv = _num(_tw(tw, "Gradient_Invert"), 0) > 0.5
        fx.append(_mesh_map(4, _ADD, w, f"{label}: top-down gradient",
                            out_lo=1.0 if inv else 0.0, out_hi=0.0 if inv else 1.0))
    w = _num(_tw(tw, "World_Space_Normal"), 0.0)
    if w > 0.005:
        fx.append(_mesh_map(7, _ADD, w, f"{label}: world-space normal", in_lo=0.5, in_hi=1.0))
    w = _num(_tw(tw, "Scratches"), 0.0)
    if w > 0.005:
        g = MaskGen(GEN["Grunge (ridged noise)"], level=0.9, softness=0.04, noise_amount=0.0,
                    noise_scale=_clamp(_num(_tw(tw, "Scratches_Scale"), 0.5) * 8.0, 1.0, 16.0), seed=0.53)
        fx.append(_gen_effect(g, _ADD, w, f"{label}: scratches"))
    w = _num(_tw(tw, "Grunge"), 0.0)
    if w > 0.005:
        g = MaskGen(GEN["Grunge (ridged noise)"], level=0.5, softness=0.5, noise_amount=0.0,
                    noise_scale=_clamp(_num(_tw(tw, "Grunge_Scale"), 2.0) / 2.0, 0.25, 8.0))
        fx.append(_gen_effect(g, BLEND["Multiply"], w, f"{label}: grunge"))
    if len(fx) == 1:
        return fx
    fx.append(Effect(kind="levels", params=_lv_bc(_num(_tw(tw, "Level"), 0.5), _num(_tw(tw, "Contrast"), 0.4)),
                     name=f"{label}: level / contrast"))
    if _num(_tw(tw, "Invert"), 0) > 0.5:
        fx.append(Effect(kind="invert", name=f"{label}: invert"))
    return fx


def _strongest(fx: list):
    """Collapse a decomposed editor to its main term (used when it can't be rebuilt in place)."""
    terms = [e for e in fx if e.kind in ("mesh_map", "generator")]
    return max(terms, key=lambda e: e.opacity) if terms else None
