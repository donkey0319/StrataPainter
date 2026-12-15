"""Painter-to-Strata constants, value helpers, import data classes (PaintJob, ImportResult, ...), notes and the embedded-image cache."""
from __future__ import annotations
import collections
import hashlib
import os
import re
from dataclasses import dataclass, field
import numpy as np
from ...stack.layers import Layer, BLEND, N_CH, group as _group
from ..hbo import HObj, text, val


def make_group_layer(name):
    g = _group(name)
    g.enabled = [True] * N_CH
    return g


# ----------------------------------------------------------------------------- Painter enums
# channelTypes bits (Painter channel order: baseColor, height, specular, opacity, emissive,
# displacement, glossiness, roughness, ..., metallic, ..., normal, ambientOcclusion, diffuse)
CH_BASE, CH_HEIGHT, CH_SPECULAR, CH_OPACITY, CH_EMISSIVE = 1, 2, 4, 8, 16


CH_DISPLACEMENT, CH_GLOSS, CH_ROUGH, CH_METAL = 32, 64, 128, 8192


CH_NORMAL, CH_AO, CH_DIFFUSE = 1 << 22, 1 << 23, 1 << 24


ALL_CHANNELS = 0xFFFFFFFF


# Strata channel index for each Painter channel we keep (Glossiness lands on Roughness, inverted)
CH_TO_STRATA = ((CH_BASE, 0), (CH_ROUGH, 1), (CH_METAL, 2), (CH_HEIGHT, 3), (CH_NORMAL, 4),
                (CH_EMISSIVE, 5), (CH_OPACITY, 6))


KEPT = CH_BASE | CH_ROUGH | CH_GLOSS | CH_METAL | CH_HEIGHT | CH_NORMAL | CH_EMISSIVE | CH_OPACITY


UNSUPPORTED_CH = CH_SPECULAR | CH_DISPLACEMENT | CH_AO | CH_DIFFUSE


# Painter BlendingMode_* (shader-doc lib-defines) -> Strata layers.BLEND_MODES index
BM_DISABLE, BM_REPLACE, BM_NORMAL, BM_PASSTHRU = 0, 1, 2, 25


P_BLEND_NAMES = ["Disable", "Replace", "Normal", "Darken (Min)", "Multiply", "Color Burn", "Linear Burn",
                 "Lighten (Max)", "Screen", "Color Dodge", "Linear Dodge (Add)", "Overlay", "Soft Light",
                 "Hard Light", "Vivid Light", "Linear Light", "Pin Light", "Difference", "Exclusion",
                 "Tint", "Saturation", "Color", "Value", "Divide", "Inverse Divide", "Passthrough",
                 "Normal Map Combine", "Normal Map Detail", "Normal Map Inverse Detail", "Subtract",
                 "Inverse Subtract", "Signed Addition"]


TO_STRATA_BLEND = {i: BLEND[n] for i, n in enumerate(P_BLEND_NAMES)}


S_NORMAL, S_DISABLE = BLEND["Normal"], BLEND["Disable"]


# Painter fill projection -> Strata PROJECTIONS index (UV, Tri-planar, Planar, Spherical, Cylindrical)
PROJ_TO_STRATA = {0: 0, 1: 2, 2: 1, 3: 3, 4: 4}


# Painter height is signed around 0; Strata stores 0.5 = flat.
HEIGHT_SCALE = 0.5


# Painter mesh-map names -> (Strata bake name, layers.MESH_MAPS index for mesh_map effects)
BAKED = (("world_space_normal", "world_normal", 7), ("world space normal", "world_normal", 7),
         ("normalworldspace", "world_normal", 7), ("ambient_occlusion", "ao", 0),
         ("ambient occlusion", "ao", 0), ("ambientocclusion", "ao", 0), ("curvature", "curvature", 1),
         ("thickness", "thickness", 2), ("position", "position", 4), ("_id", "id", 9))


def _clamp(x, lo=0.0, hi=1.0):
    return lo if x < lo else hi if x > hi else x


def linear_to_srgb(c: float) -> float:
    """Painter stores uniform colours linear; Strata's layer colours are sRGB."""
    c = _clamp(float(c))
    return c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def _bits(v) -> int:
    v = val(v, 0)
    return int(v) & 0xFFFFFFFF if isinstance(v, int) else 0


def _num(v, default=0.0):
    if isinstance(v, (list, tuple)):
        return float(v[0]) if v else default
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def name_of(url) -> str:
    u = re.sub(r"\?.*$", "", text(url))
    return u.rstrip("/").split("/")[-1] or u


def proc_name(proc) -> str:
    """'/mg_dirt/mg_dirt?version=..' -> 'mg_dirt' (the graph name)."""
    url = text(proc.get("urlToSbsRes")) if isinstance(proc, HObj) else ""
    url = re.sub(r"\?.*$", "", url)
    parts = [p for p in url.split("/") if p]
    return parts[-1] if parts else ""


def tweaks(proc) -> dict:
    out = {}
    for t in (proc.get("tweaks") or []) if isinstance(proc, HObj) else []:
        if isinstance(t, HObj):
            out[text(t.get("identifier"))] = val(t.get("value"))
    return out


def _tw(tw: dict, *names, default=None):
    """First tweak whose name matches one of names (case-insensitive)."""
    low = {k.lower(): v for k, v in tw.items()}
    for n in names:
        v = low.get(n.lower())
        if v is not None:
            return v
    return default


def baked_map(url: str):
    """Painter URL of a baked mesh map -> (Strata bake name, MESH_MAPS index), or None."""
    u = text(url).lower()
    name = re.sub(r"\?.*$", "", u.replace("resourcealias:", ""))
    for key, bake, idx in BAKED:
        if key.replace("_", "") in name.replace("_", "").replace(" ", "") or key in name:
            return bake, idx
    return None


# ----------------------------------------------------------------------------- results
@dataclass
class PaintJob:
    """One recorded Painter paint/eraser action, replayed by strata.substance.replay."""
    strokes: list                     # HObj DataStroke list
    brush: dict                       # size, size_space, spacing, flow, hardness, pressure flags...
    color: list = None                # sRGB base colour
    rough: float = None
    metal: float = None
    height: float = None              # Strata height (0.5 = flat)
    normal: list = None
    emissive: list = None
    opac: float = None
    mask_value: float = 1.0           # when painting a mask
    erase: bool = False
    label: str = ""

    def channels(self):
        return [self.color is not None, self.rough is not None, self.metal is not None,
                self.height is not None, self.normal is not None, self.emissive is not None,
                self.opac is not None]


@dataclass
class ImportedLayer:
    """A converted layer plus what the engine still has to do on the GPU."""
    layer: Layer                                        # children are in .children, not layer.children
    children: list = field(default_factory=list)        # ImportedLayer, bottom first (folders)
    mask_fill: float | None = None                      # painted-mask start value; None = no painted mask
    jobs: list = field(default_factory=list)            # PaintJob for a paint layer's content
    mask_jobs: list = field(default_factory=list)       # PaintJob for the painted mask
    path: str = ""

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()


@dataclass
class MaskBuild:
    """A Painter mask stack in Strata terms: a painted (or uniform) base plus mask effects."""
    base: float = 1.0                 # uniform start value of the painted mask
    painted: bool = False
    jobs: list = field(default_factory=list)
    effects: list = field(default_factory=list)

    @property
    def trivial(self):
        return not self.effects and not self.painted and self.base >= 0.999


@dataclass
class ImportResult:
    name: str
    layers: list                      # ImportedLayer, bottom first
    notes: list
    kind: str = ""
    version: str = ""
    report: dict = field(default_factory=dict)

    def summary(self) -> str:
        n = sum(1 for il in self.layers for _ in il.walk())
        s = f"{self.name}: {n} layer{'s' if n != 1 else ''}"
        if self.notes:
            s += f", {len(self.notes)} approximation{'s' if len(self.notes) != 1 else ''}"
        return s


class Notes:
    """Approximation report: one line per kind of change, with a few examples."""

    def __init__(self):
        self.c = collections.Counter()
        self.ex = collections.defaultdict(list)

    def add(self, msg, example=None):
        self.c[msg] += 1
        if example and example not in self.ex[msg]:
            self.ex[msg].append(example)

    def lines(self):
        out = []
        for m, n in self.c.most_common():
            ex = self.ex.get(m)
            line = m + (f" (x{n})" if n > 1 else "")
            if ex:
                line += ": " + ", ".join(ex[:4]) + (", ..." if len(ex) > 4 else "")
            out.append(line)
        return out


# ----------------------------------------------------------------------------- image cache
def cache_dir() -> str:
    d = os.environ.get("STRATA_SUBSTANCE_CACHE") or os.path.join(os.path.expanduser("~"), ".strata",
                                                                 "substance_cache")
    os.makedirs(d, exist_ok=True)
    return d


def cached_image(spf, url) -> str | None:
    """Write an embedded .image resource to the cache folder (once) and return its path."""
    if spf is None:
        return None
    key = spf.resource_key(url)
    if not key:
        return None
    h = hashlib.sha256(spf.raw(key)).hexdigest()
    path = os.path.join(cache_dir(), h + ".png")
    if os.path.exists(path):
        return path
    img = spf.image(key, max_size=None)
    if img is None:
        return None
    if not np.isfinite(img).all() or np.any(img < 0) or np.any(img > 1):
        raise ValueError("Embedded HDR image needs an explicit float-image adapter; no clamped fallback was made")
    from ...core.imageio import write_image
    if img.shape[2] == 2:
        img = np.dstack([img[..., :1]] * 3 + [img[..., 1:2]])
    tmp = path + ".tmp.png"
    write_image(tmp, np.clip(img, 0.0, 1.0), "16")
    os.replace(tmp, path)
    return path
