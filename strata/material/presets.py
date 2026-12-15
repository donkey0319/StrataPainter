"""Material presets and smart materials (layer stacks driven by baked-map generators)."""
from ..stack.layers import Layer, MaskGen, Effect, Projection

# name: (base colour sRGB, roughness, metallic)
MATERIALS = {
    "Steel": ((0.56, 0.57, 0.58), 0.32, 1.0),
    "Iron": ((0.53, 0.51, 0.49), 0.5, 1.0),
    "Aluminium": ((0.91, 0.92, 0.92), 0.28, 1.0),
    "Gold": ((1.0, 0.77, 0.34), 0.22, 1.0),
    "Copper": ((0.95, 0.64, 0.54), 0.3, 1.0),
    "Brass": ((0.91, 0.78, 0.42), 0.3, 1.0),
    "Red Plastic": ((0.7, 0.08, 0.06), 0.42, 0.0),
    "Blue Paint": ((0.12, 0.25, 0.5), 0.5, 0.0),
    "Olive Paint": ((0.28, 0.31, 0.17), 0.6, 0.0),
    "Orange Paint": ((0.85, 0.36, 0.05), 0.48, 0.0),
    "Leather": ((0.28, 0.135, 0.075), 0.55, 0.0),
    "Cloth": ((0.21, 0.29, 0.37), 0.93, 0.0),
    "Rubber": ((0.05, 0.05, 0.05), 0.85, 0.0),
    "Ceramic": ((0.9, 0.9, 0.88), 0.12, 0.0),
    "Rust": ((0.42, 0.2, 0.09), 0.85, 0.0),
    "Dirt": ((0.22, 0.17, 0.12), 0.95, 0.0),
    "Dust": ((0.65, 0.62, 0.57), 1.0, 0.0),
}


def fill(name, mat, **kw) -> Layer:
    col, r, m = MATERIALS[mat]
    lay = Layer(name=name, kind="fill", color=list(col), rough=r, metal=m)
    for k, v in kw.items():
        setattr(lay, k, v)
    return lay


def _worn_paint(paint="Blue Paint", metal="Steel"):
    return [
        fill(f"{metal} base", metal, variation=0.15, var_scale=2.0),
        fill(paint, paint, variation=0.08, height=0.55, enabled=[True, True, True, True],
             gen=MaskGen(kind=1, level=0.86, softness=0.05, noise_amount=0.35, noise_scale=2.0, invert=True)),
        fill("Grime", "Dirt", opacity=0.85, enabled=[True, True, True, False],
             gen=MaskGen(kind=2, level=0.45, softness=0.2, noise_amount=0.5, noise_scale=1.5)),
    ]


def _linked_sticker():
    source = Effect("mask_anchor", params={"name":"Sticker footprint","capture":1})
    def footprint():
        return Effect("anchor", params={"source_pid":source.pid,"source":"Sticker footprint"})
    return [
        fill("Sticker backing", "Ceramic", height=.55, mask_effects=[source],
             proj=Projection(decal=True, warp=[[.25,.35],[.75,.35],[.75,.65],[.25,.65]])),
        fill("Printed border", "Blue Paint", mask_effects=[
            footprint(), Effect("outline", params={"placement":1,"width":5.})]),
        fill("Sticker dirt", "Dirt", opacity=.4, mask_effects=[
            footprint(), _gen_fx(12, blend=1, level=.65, softness=.1)])]


def _damage(hole):
    anchor = Effect("mask_anchor",params={"name":"Hole" if hole else "Paint damage"})
    def reference():
        return Effect("anchor",params={"source_pid":anchor.pid,"source":anchor.params["name"]})
    def rim(radius):
        rows=[reference(),Effect("highpass",params={"radius":radius})]
        if hole:rows.append(Effect("invert"))
        rows.append(Effect("levels",params={"in_lo":.5}))
        if hole:rows.append(Effect("distort",params={"strength":2.}))
        return rows
    height=[False,False,False,True,False,False,False]
    if not hole:
        return [fill("Steel","Steel"),
                fill("Steel Painted Stained","Blue Paint",mask_effects=[
                    _gen_fx(12),Effect("invert"),Effect("paint",blend=8),anchor]),
                fill("Paint Edges","Steel",height=.53,enabled=height,mask_effects=rim(4.))]
    return [fill("Hole","Steel",opac=0.,enabled=[False]*6+[True],
                 mask_effects=[Effect("paint"),anchor]),
            fill("Hole Rust","Rust",enabled=[True,True]+[False]*5,mask_effects=rim(12.)),
            fill("Hole Metal Edge","Aluminium",enabled=[True]*3+[False]*4,mask_effects=rim(4.)),
            fill("Hole Dent","Steel",height=.45,enabled=height,mask_effects=[
                reference(),Effect("distort",params={"strength":2.}),Effect("blur")])]


SMART_MATERIALS = {
    "Brushed Metal": lambda: [fill("Steel","Steel"),fill("Grain","Aluminium",rough=.44,
                             mask_effects=[Effect("scratches",params={"count":128.,"scale":4.})])],
    "Polished Metal": lambda: [fill("Polished aluminium","Aluminium",rough=.12)],
    "Scratched Steel": lambda: [fill("Steel","Steel"),fill("Scuffs","Iron",
                               mask_effects=SMART_MASKS["Subtle Paint Scratches"]())],
    "Metal Rust": lambda: [fill("Iron","Iron"),fill("Oxide","Rust",proj=Projection(mode=1),
                           mask_effects=SMART_MASKS["Rust"]())],
    "Dry Rubber": lambda: [fill("Dry rubber","Rubber",rough=.94,bump=.1,variation=.18)],
    "Dirty Glass": lambda: [fill("Glass","Ceramic",rough=.08,opac=.24,enabled=[True]*4+[False,False,True]),
                            fill("Dirt","Dirt",mask_effects=SMART_MASKS["Dust Stains"]())],
    "Tinted Visor": lambda: [fill("Tint","Ceramic",color=[.08,.16,.19],rough=.1,opac=.45,
                            enabled=[True]*4+[False,False,True])],
    "Paintable Hole": lambda: _damage(True),
    "Painted Steel Damage": lambda: _damage(False),
    "Linked Sticker": _linked_sticker,
    "Grained Leather": lambda: [fill("Hide","Leather",variation=.18,var_scale=14.,bump=.14),
                                fill("Pores","Dirt",opacity=.3,gen=MaskGen(kind=13,noise_scale=8.))],
    "Woven Cloth": lambda: [fill("Fabric","Cloth"),fill("Thread","Cloth",color=[.35,.4,.48],
                           height=.55,mask_effects=[Effect("tiles",params={"columns":96.,"rows":64.})])],
    "Worn Blue Paint on Steel": lambda: _worn_paint("Blue Paint", "Steel"),
    "Worn Orange Paint on Iron": lambda: _worn_paint("Orange Paint", "Iron"),
    "Rusty Iron": lambda: [
        fill("Iron base", "Iron", variation=0.2, var_scale=3.0),
        fill("Rust", "Rust", variation=0.35, bump=0.35, var_scale=3.0, hblend=1,
             gen=MaskGen(kind=6, level=0.55, softness=0.06, noise_scale=1.2)),
        fill("Rust in cavities", "Rust", variation=0.3, bump=0.2, var_scale=4.0, hblend=1,
             gen=MaskGen(kind=2, level=0.35, softness=0.12, noise_amount=0.6, noise_scale=2.0)),
    ],
    "Aged Gold": lambda: [
        fill("Gold", "Gold", variation=0.1, var_scale=2.0),
        fill("Polished edges", "Gold", rough=0.08, enabled=[False, True, False, False],
             gen=MaskGen(kind=1, level=0.8, softness=0.08, noise_amount=0.2)),
        fill("Tarnish", "Dirt", opacity=0.9, enabled=[True, True, True, False],
             gen=MaskGen(kind=2, level=0.4, softness=0.18, noise_amount=0.5, noise_scale=2.0)),
    ],
    "Dusty Rubber": lambda: [
        fill("Rubber", "Rubber", variation=0.15, var_scale=4.0, bump=0.06),
        fill("Dust", "Dust", opacity=0.9, enabled=[True, True, True, False],
             gen=MaskGen(kind=4, level=0.82, softness=0.1, noise_amount=0.5, noise_scale=2.5)),
    ],
    "Glazed Ceramic, Chipped": lambda: [
        fill("Clay", "Dirt", color=[0.55, 0.38, 0.27], rough=0.9, variation=0.2),
        fill("Glaze", "Ceramic", height=0.56,
             gen=MaskGen(kind=1, level=0.9, softness=0.02, noise_amount=0.5, noise_scale=3.0, invert=True)),
    ],
}


# ---------------------------------------------------------------------------------- smart masks
# A smart mask is a reusable mask stack: a legacy generator slot and/or a list of mask effects.



def _gen_fx(kind, blend=0, opacity=1.0, **kw):
    return Effect("generator", blend=blend, opacity=opacity, params={"gen": MaskGen(kind=kind, **kw)})


def _mask_editor():
    # Optional inputs start disabled so adding a recipe needs no external images.
    return [
        _gen_fx(1, level=.75, softness=.15, noise_amount=0.),
        _gen_fx(1, blend=13, opacity=.5, level=.92, softness=.03, noise_amount=0.),
        _gen_fx(3, blend=13, opacity=.3),
        _gen_fx(11, blend=1, opacity=.2),
        _gen_fx(8, blend=1, opacity=.2),
        _gen_fx(7, blend=1, opacity=.2),
        _gen_fx(9, blend=13, opacity=.2),
        Effect("fill", enabled=False, blend=1, params={"proj":Projection()}),
        Effect("fill", enabled=False, blend=13, params={"proj":Projection()}),
        Effect("blur", params={"radius":1.}),
        Effect("levels")]


SMART_MASKS = {
    "Rust Ground": lambda: [_gen_fx(5,invert=True),_gen_fx(12,blend=1,noise_scale=2.),
                            _gen_fx(6,blend=13,noise_scale=7.,opacity=.25),Effect("levels")],
    "Gun Edges": lambda: [_gen_fx(1),Effect("scratches",blend=8,enabled=False)],
    "Rust": lambda: [_gen_fx(12,level=.6,softness=.15),Effect("invert",enabled=False),Effect("levels")],
    "Dirt Ground": lambda: [_gen_fx(5,invert=True),_gen_fx(3,blend=13,opacity=.55),
                            _gen_fx(2,blend=13,opacity=.55),_gen_fx(6,blend=1,noise_scale=7.)],
    "Multi-input Mask Editor": _mask_editor,
    "Legacy Mask Builder": lambda: [_gen_fx(1), _gen_fx(2, blend=13),
                                    _gen_fx(12, blend=1, opacity=.4), Effect("levels")],
    "Source • Cloud": lambda: [_gen_fx(6, noise_scale=2., softness=.32)],
    "Source • Leak": lambda: [Effect("tiles",params={"columns":32.,"rows":2.,"variation":.8,"offset":.6}),
                              Effect("distort",params={"tiling":6.,"strength":12.})],
    "Source • Wipe": lambda: [Effect("tiles",params={"pattern":3,"columns":1.,"rows":1.}),
                              Effect("distort",params={"strength":16.})],
    "Source • Fingerprint": lambda: [Effect("tiles",params={"pattern":4,"columns":1.,"rows":1.}),
                                     Effect("distort",params={"strength":8.})],
    "Subtle Paint Scratches": lambda: [
        Effect("scratches", params={"count": 64., "width": .003}),
        Effect("distort", params={"strength": 3., "tiling": 8.}),
        Effect("levels", params={"out_hi": .55})],
    "Dust Stains": lambda: [
        _gen_fx(12, level=.54, softness=.16, noise_scale=2.),
        _gen_fx(13, blend=13, opacity=.35, level=.72, softness=.1),
        Effect("blur", params={"radius": 1.5})],
    "Edge Wear": lambda: [_gen_fx(1, level=0.82, softness=0.05, noise_amount=0.4, noise_scale=2.0)],
    "Edge Wear (subtle)": lambda: [_gen_fx(1, level=0.9, softness=0.03, noise_amount=0.6, noise_scale=3.0)],
    "Dirt in Cavities": lambda: [_gen_fx(2, level=0.45, softness=0.2, noise_amount=0.5, noise_scale=1.5)],
    "Dust (top surfaces)": lambda: [_gen_fx(4, level=0.8, softness=0.1, noise_amount=0.5, noise_scale=2.5)],
    "Ambient Occlusion Grime": lambda: [_gen_fx(3, level=0.35, softness=0.15, noise_amount=0.3)],
    "Thin Areas": lambda: [_gen_fx(7, level=0.25, softness=0.1, invert=True, noise_amount=0.1)],
    "Bottom Fade": lambda: [_gen_fx(5, level=0.3, softness=0.25, invert=True, noise_amount=0.3)],
    "Grunge Patches": lambda: [_gen_fx(12, level=0.62, softness=0.08, noise_scale=1.5)],
    "Spots": lambda: [_gen_fx(13, level=0.78, softness=0.05, noise_scale=1.2)],
    "Worn Edges + Cavity Dirt": lambda: [
        _gen_fx(1, level=0.84, softness=0.05, noise_amount=0.4, noise_scale=2.0),
        _gen_fx(2, blend=13, level=0.5, softness=0.2, noise_amount=0.5)],
    "Sun Bleached (light from above)": lambda: [_gen_fx(9, level=0.6, softness=0.2, azimuth=0.4, elevation=1.2)],
}
