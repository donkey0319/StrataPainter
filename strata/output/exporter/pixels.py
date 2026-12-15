"""Export pixel work: colour conversion, padding (pull-push), resizing and channel composition."""
from __future__ import annotations
import re
import numpy as np
from ...stack.userchannels import is_user
from .templates import BACKGROUND, PAD, SOURCES, SOURCE_CHANNELS


# ---------------------------------------------------------------------------------- pixel work
def _srgb2lin(c):
    c = np.clip(c, 0, None)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _lin2srgb(c):
    c = np.clip(c, 0, None)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)


def pull_push(values: np.ndarray, cov: np.ndarray) -> np.ndarray:
    """Fill uncovered texels from coarser averages of covered ones (smooth 'diffusion' padding)."""
    v = values * cov[..., None]
    w = cov.astype(np.float32)
    levels = []
    while min(w.shape) > 1:
        levels.append((v, w))
        h, wd = w.shape
        h2, w2 = h // 2 * 2, wd // 2 * 2
        v = v[:h2, :w2].reshape(h2 // 2, 2, w2 // 2, 2, -1).sum((1, 3))
        w = w[:h2, :w2].reshape(h2 // 2, 2, w2 // 2, 2).sum((1, 3))
    filled = v / np.maximum(w, 1e-8)[..., None]
    for lv, lw in reversed(levels):
        up = np.repeat(np.repeat(filled, 2, 0), 2, 1)
        up = np.pad(up, ((0, lw.shape[0] - up.shape[0]), (0, lw.shape[1] - up.shape[1]), (0, 0)), mode="edge")
        a = np.clip(lw, 0, 1)[..., None]
        filled = lv / np.maximum(lw, 1e-8)[..., None] * a + up * (1 - a)
    return filled.astype(np.float32)


def _resize(img: np.ndarray, size: int) -> np.ndarray:
    h, w, c = img.shape
    if size == w:
        return img
    if size < w and w % size == 0:
        f = w // size
        return img.reshape(size, f, size, f, c).mean((1, 3))
    from PIL import Image
    return np.dstack([np.asarray(Image.fromarray(img[..., i].astype(np.float32), "F").resize(
        (size, size), Image.BICUBIC), np.float32) for i in range(c)])


class _SetData:
    """Reads (and pads) the composited channels and mesh maps of one texture set on demand."""

    def __init__(self, engine, ts, padding, dilation):
        self.e, self.ts, self.padding, self.dilation = engine, ts, padding, int(dilation)
        self._cache = {}
        g = engine.gpu
        self.iters = PAD if padding == "infinite" else self.dilation
        cov_tex = g.clone(ts.bakes.cov)
        self.cov = g.read(ts.bakes.cov)[::-1, :, 0] > 0.5
        if padding != "none" and self.iters > 0:
            g.dilate(cov_tex, ts.bakes.cov, self.iters)
        self.cov_dil = g.read(cov_tex)[::-1, :, 0] > 0.5 if padding != "none" else self.cov
        cov_tex.release()

    def _tex(self, name, tex, comps=None):
        key = name
        if key in self._cache:
            return self._cache[key]
        g = self.e.gpu
        t = g.clone(tex)
        if self.padding != "none":
            g.dilate(t, self.ts.bakes.cov, self.iters)
        a = g.read(t)[::-1].copy()
        t.release()
        if comps is not None:
            a = a[..., :comps]
        if self.padding in ("infinite", "dilation_diffusion"):
            a = np.where(self.cov_dil[..., None], a, pull_push(a, self.cov_dil))
        self._cache[key] = a
        return a

    def source(self, name: str) -> np.ndarray:
        """(H, W, C) float array for a source name (C = 3 for colour sources, else 1)."""
        comp, bakes = self.ts.comp, self.ts.bakes
        if name in ("0", "1", "0.5"):
            return np.full(self.cov.shape + (1,), float(name), np.float32)
        if is_user(name):
            if name not in comp.user_outputs:
                raise ValueError("Undeclared or unevaluated user channel: " + name)
            return self._tex(name, comp.user_outputs[name], 1)
        workflow = getattr(self.e, "shader_workflow", {"model": "metal_rough", "bindings": {}})
        bindings = workflow["bindings"]
        if workflow["model"] == "spec_gloss":
            if name in ("glossiness", "smoothness"):
                return np.clip(self.source(bindings["glossiness"]),0.,1.)
            if name == "roughness":
                return 1.0 - np.clip(self.source(bindings["glossiness"]),0.,1.)
            if name == "metallic":
                return np.zeros(self.cov.shape + (1,), np.float32)
            if name == "specular":
                # F0 channels are linear reflectance, including in LDR outputs.
                return np.clip(np.concatenate([self.source(bindings["specular_" + c]) for c in "rgb"], axis=2),0.,1.)
            if name == "diffuse":
                return self.source("basecolor")
        if name in ("coat", "coat_roughness"):
            return np.clip(self.source(bindings[name]),0.,1.) if name in bindings else np.full(self.cov.shape + (1,), 0. if name == "coat" else .1, np.float32)
        if name == "displacement_meters":
            return (self.source("height") - workflow.get("height_midlevel", .5)) * workflow.get("displacement_meters", 0.)
        channel = SOURCE_CHANNELS.get(name)
        if channel is not None:
            # Normal exports use the finished tangent normal (painted normal +
            # height + baked input), rather than its raw accumulator attachment.
            textures = (comp.color, comp.rmh, comp.emissive, comp.normal)
            buffer_keys = ("C", "R", "E", "N")
            data = self._tex(buffer_keys[channel.accumulator_index], textures[channel.accumulator_index], 4)
            values = data[..., channel.accumulator_components]
            if name == "normal_directx":
                values = values.copy()
                values[..., 1] = 1.0 - values[..., 1]
            pipeline = getattr(self.e, "color", None)
            if pipeline is not None and pipeline.managed and getattr(self, "encode_color", False) and channel.key in ("C", "E"):
                values = pipeline.encoded(values)
            return values
        rmho = lambda: self._tex("R", comp.rmh, 4)
        if name in ("glossiness", "smoothness"):
            return 1.0 - rmho()[..., 0:1]
        if name == "ao":
            return self._tex("AO", bakes.ao, 1)
        if name == "curvature":
            return self._tex("CV", bakes.curv, 1)
        if name == "thickness":
            return self._tex("TH", bakes.thick, 1)
        if name == "id":
            return self._tex("ID", bakes.id, 3)
        if name == "world_normal":
            return self._tex("WN", bakes.nrm, 3) * 0.5 + 0.5
        if name == "position":
            lo, hi = self.e.mesh.bounds
            p = self._tex("P", bakes.pos, 3)
            return (p - lo) / np.maximum(hi - lo, 1e-6)
        if name == "diffuse":
            pipeline = getattr(self.e, "color", None)
            if pipeline is not None and pipeline.managed:
                result = self._tex("C", comp.color, 4)[..., :3] * (1 - self.source("metallic"))
                return pipeline.encoded(result) if getattr(self, "encode_color", False) else result
            c, m = _srgb2lin(self.source("basecolor")), self.source("metallic")
            return _lin2srgb(c * (1 - m))
        if name == "specular":
            pipeline = getattr(self.e, "color", None)
            if pipeline is not None and pipeline.managed:
                metal = self.source("metallic")
                result = .04 * (1 - metal) + self._tex("C", comp.color, 4)[..., :3] * metal
                return pipeline.encoded(result) if getattr(self, "encode_color", False) else result
            c, m = _srgb2lin(self.source("basecolor")), self.source("metallic")
            return _lin2srgb(0.04 * (1 - m) + c * m)
        if name == "specular_level":
            return np.full(self.cov.shape + (1,), 0.5, np.float32)
        raise ValueError(f"unknown export source '{name}'")

    def channel(self, spec: str) -> np.ndarray:
        """One output channel (H, W): 'source' (grey, or luminance of a colour source) or 'source.g'."""
        base, _, comp = spec.partition(".")
        if spec in SOURCES:
            base, comp = spec, ""
        a = self.source(base)
        if comp:
            return a[..., "rgb".index(comp)]
        if a.shape[2] == 1:
            return a[..., 0]
        return a[..., 0] * 0.2126 + a[..., 1] * 0.7152 + a[..., 2] * 0.0722

    def background(self, spec):
        source = spec.partition(".")[0]
        v = self.e.user_channels[source]["default"] if is_user(source) and source in getattr(self.e,"user_channels",{}) else BACKGROUND.get(source, 0.0)
        pipeline = getattr(self.e, "color", None)
        if pipeline is not None and pipeline.managed and source in ("basecolor", "emissive") and not getattr(self, "encode_color", False):
            v = tuple(pipeline.working(v[:3]))
        return v


def _compose(data: _SetData, m: dict, file_format=None) -> np.ndarray:
    previous = getattr(data, "encode_color", False)
    data.encode_color = file_format is not None and file_format not in ("exr", "hdr", "pfm")
    try:
        return _compose_raw(data, m)
    finally:
        data.encode_color = previous


def _compose_raw(data: _SetData, m: dict) -> np.ndarray:
    chans, names = [], []
    if "rgb" in m or "rgba" in m:
        src = m.get("rgb") or m.get("rgba")
        a = data.source(src)
        a = np.repeat(a, 3, 2) if a.shape[2] == 1 else a
        chans += [a[..., i] for i in range(3)]
        names += [f"{src}.{c}" for c in "rgb"]
        if "a" in m:
            chans.append(data.channel(m["a"])); names.append(m["a"])
        elif "rgba" in m:
            chans.append(data.channel("opacity")); names.append("opacity")
    elif "l" in m:
        chans.append(data.channel(m["l"])); names.append(m["l"])
        if "a" in m:
            chans.append(data.channel(m["a"])); names.append(m["a"])
    else:
        # Preserve the requested positions for sparse packing (e.g. r+a or
        # g+b). Unspecified color components are zero, rather than compacting
        # provided components into the wrong positions.
        layout = "rgba" if "a" in m else ("rgb" if "g" in m or "b" in m else "r")
        for c in layout:
            spec = m.get(c, "0")
            chans.append(data.channel(spec)); names.append(spec)
    img = np.stack(chans, -1).astype(np.float32)
    if data.padding == "dilation_background":
        out = ~data.cov_dil
        for i, n in enumerate(names):
            bg = data.background(n)
            comp = n.partition(".")[2]
            val = bg["rgb".index(comp)] if isinstance(bg, tuple) and comp else (bg[0] if isinstance(bg, tuple) else bg)
            img[out, i] = val
    return img


def _expand(pattern: str, engine, ts, project=None) -> str:
    def clean(s):
        return re.sub(r"[^A-Za-z0-9_-]+", "_", s).strip("_") or "Mesh"
    name = pattern.replace("$mesh", clean(engine.mesh.name)).replace("$textureSet", clean(ts.name))
    name = name.replace("$project", clean(project or engine.mesh.name))
    return name
