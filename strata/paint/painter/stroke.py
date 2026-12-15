"""Stroke: lazy mouse, spacing, pressure and jitter turning samples into dabs."""
from __future__ import annotations
import math
import time
import numpy as np
from ...render.gpu import GPUMesh
from ...stack.layers import Brush
from ...stack.userchannels import paint_channels
from ...core.mathutil import normalize
from .common import Dab, Surface, TOOL_CLONE, TOOL_PAINT, TOOL_PROJECTION, TOOL_SMUDGE, View, symmetry_transforms
from .gpu_painter import Painter


# ---------------------------------------------------------------------------------- strokes
class Stroke:
    """Turns a stream of surface samples into dabs: lazy mouse, spacing, pressure, jitter,
    follow-path and symmetry. GPU work is delegated to the Painter."""

    def __init__(self, painter: Painter, gm: GPUMesh, subset, brush: Brush, view: View, radius_fn,
                 target: str, textures, quick=None, mask_value=1.0, clone_offset=None, seed=0):
        self.painter, self.gm, self.subset = painter, gm, subset
        self.brush = Brush()
        self.brush.load_dict(brush.to_dict())       # settings are frozen for the stroke
        if view.uv_mapping is not None:
            self.brush.alignment = 3
        self.view = view
        self.radius_fn = radius_fn
        self.target = target                         # "layer" | "mask" | "quick"
        self.textures = textures                     # dict key->tex (layer) or single texture
        self.quick = quick if target != "quick" else None
        self.mask_value = mask_value
        self.seed = int(seed) % (2 ** 32)
        self.rng = np.random.default_rng(self.seed)
        self.syms = symmetry_transforms(self.brush)
        b = self.brush
        self.tool = int(b.tool)
        self.erase = b.mode == 1
        self.direct = self.tool in (TOOL_SMUDGE, TOOL_CLONE)
        if b.user_channel and target == "layer" and self.tool != TOOL_PAINT:
            raise ValueError("User channel strokes support Paint and Erase; choose Paint")
        g = painter.gpu
        # Admit the complete initial working set before lazy raster allocation.
        # A late buffer-budget failure must not publish empty authored channels.
        itemsize = {"f1": 1, "f2": 2, "f4": 4}
        required = 0
        if target == "layer":
            channels = paint_channels(b)
            for channel in channels:
                if channel.key in textures:
                    texture = textures[channel.key]
                    size, components, dtype = texture.size, texture.components, texture.dtype
                else:
                    size = (textures.resolution, textures.resolution)
                    components, dtype = channel.paint_components, channel.paint_dtype
                    required += size[0] * size[1] * components * itemsize[dtype]
                required += size[0] * size[1] * components * itemsize[dtype]
                if not self.direct:
                    required += size[0] * size[1] * max(4, channel.paint_components) * itemsize[channel.paint_dtype]
        else:
            required = textures.size[0] * textures.size[1] * (textures.components * itemsize[textures.dtype] + (0 if self.direct else 2))
        g.memory.check(required)
        if target == "layer":
            channels = paint_channels(b)
            if hasattr(textures, "ensure"):
                textures.ensure([c.key for c in channels])
            self.snapshot = {channel.key: g.clone(textures[channel.key], purpose="stroke snapshot/" + channel.key) for channel in channels}
            if not self.direct:
                size = textures[channels[0].key].size
                # Brush shader outputs remain vec4, including scalar value/coverage channels.
                self.buffers = [g.texture(size, max(4, channel.paint_components), dtype=channel.paint_dtype, purpose="stroke buffer/" + channel.key)
                                for channel in channels]
                for t in self.buffers:
                    g.fill(t, (0, 0, 0, 0))
        else:
            self.snapshot = {"mask": g.clone(textures)}
            if not self.direct:
                self.buffers = [g.texture(textures.size, 1, dtype="f2")]
                g.fill(self.buffers[0], (0, 0, 0, 0))
        if self.direct:
            self.buffers = []
        self.clone_offset = np.zeros(2) if clone_offset is None else np.asarray(clone_offset, float)
        self.last = None            # last dab surface
        self.lazy = None
        self.carry = 0.0
        self.changed = False
        self.dabs = 0
        # Normalised UV bounds (u0, v0, u1, v1) of texels written since the
        # last composite; None = nothing, "full" = unknown. The first composite
        # of a stroke is always full.
        self.region = "full"
        self.last_px = None
        self.recorded_views, self.recorded_samples, self.recorded_dabs = [], [], []
        self.started_at = time.monotonic()

    def _record_view(self):
        from ...project.journal import view_record
        view = view_record(self.view)
        if not self.recorded_views or view != self.recorded_views[-1]:
            self.recorded_views.append(view)
        return len(self.recorded_views) - 1

    def _record_sample(self, surface, event):
        self.recorded_samples.append({"event": event, "seconds": time.monotonic() - self.started_at,
                                      "view": self._record_view(), "position": np.asarray(surface.pos).tolist(),
                                      "normal": np.asarray(surface.nrm).tolist(), "uv": np.asarray(surface.uv).tolist(),
                                      "triangle": int(surface.tri), "pressure": float(surface.pressure)})

    # -- input
    def start(self, s: Surface):
        self._record_sample(s, "start")
        self.lazy = s.pos.copy()
        self.last = s
        self._dab(s, None)

    def break_path(self):
        if self.last is not None:
            self.recorded_samples.append({"event": "break", "seconds": time.monotonic() - self.started_at})
        self.last, self.last_px, self.carry = None, None, 0.

    def feed(self, s: Surface, sample_at=None):
        if sample_at is not None and self.last is not None and self.brush.lazy <= 0:
            # Finish pick-buffer reads before submitting more GPU draws.
            for mid in self._intermediate_samples(s, sample_at):
                if mid is None:
                    self.break_path()
                else:
                    self._advance(mid, True)
        self._advance(s, sample_at is not None)

    def _intermediate_samples(self, s, sample_at):
        # Sparse live input can span many brush widths. Follow the visible
        # surface between frames instead of drawing a chord through the mesh.
        last = self.last
        r = self._radius(s.pos, s.tri, s.pressure)
        if np.linalg.norm(s.pos - last.pos) <= 6 * r:
            return ()
        a, b = self.view.project(last.pos), self.view.project(s.pos)
        if a is None or b is None:
            return (None,)
        stride = np.clip(r / max(self.view.wpp(s.pos), 1e-12), 1., 8.)
        count = min(4096, math.ceil(np.linalg.norm(b - a) / stride))
        samples = []
        for i in range(1, count):
            f = i / count
            samples.append(sample_at(self.view, a + (b - a) * f,
                                     last.pressure + (s.pressure - last.pressure) * f))
        return samples

    def _advance(self, s, live):
        b = self.brush
        if self.last is None:
            self.start(s)
            return
        self._record_sample(s, "feed")
        if b.lazy > 0:
            lazy_w = b.lazy * self.view.wpp(s.pos)
            d = float(np.linalg.norm(s.pos - self.lazy))
            if d <= lazy_w:
                return
            self.lazy = self.lazy + (s.pos - self.lazy) * (1 - lazy_w / d)
            s = Surface(self.lazy.copy(), s.nrm, s.uv, s.tri, s.pressure)
        last = self.last
        seg = s.pos - last.pos
        dist = float(np.linalg.norm(seg))
        r = self._radius(s.pos, s.tri, s.pressure)
        step = max(b.spacing * r * 2, 1e-6)
        # Adjacent pick pixels can still jump between foreground and background.
        limit = 6 * r
        if live:
            pixel = self.view.wpp(s.pos)
            limit = max(limit, 4 * pixel)
            # Zero tablet pressure must not generate thousands of invisible dabs.
            step = max(step, .02 * pixel)
        if dist > limit and b.lazy <= 0 and (not live or self.view.uv_mapping is None):
            self.break_path()
            self.start(s)
            return
        t = max(0., step - self.carry)
        while t <= dist:
            f = t / max(dist, 1e-12)
            q = Surface(last.pos + seg * f, normalize(last.nrm * (1 - f) + s.nrm * f),
                        last.uv * (1 - f) + s.uv * f, s.tri, last.pressure * (1 - f) + s.pressure * f)
            self._dab(q, seg)
            t += step
        self.carry = dist - (t - step)
        self.last = Surface(s.pos, s.nrm, s.uv, s.tri, s.pressure)

    def _radius(self, pos, tri, pressure):
        b = self.brush
        r = self.radius_fn(pos, tri)
        if b.pressure_size:
            r *= b.min_size + (1 - b.min_size) * float(np.clip(pressure, 0, 1))
        return r

    # -- dab construction
    def _make_dab(self, s: Surface, direction) -> Dab:
        b, v, rng = self.brush, self.view, self.rng
        r = self._radius(s.pos, s.tri, s.pressure)
        if b.size_jitter > 0:
            r *= 1 - b.size_jitter * rng.random()
        flow = b.flow
        if b.flow_jitter > 0:
            flow *= 1 - b.flow_jitter * rng.random()
        if b.pressure_flow:
            flow *= b.min_flow + (1 - b.min_flow) * float(np.clip(s.pressure, 0, 1))
        N = normalize(s.nrm)
        ref = v.right
        if b.follow_path and direction is not None and np.linalg.norm(direction) > 1e-12:
            ref = direction
        T = ref - N * np.dot(ref, N)
        if np.linalg.norm(T) < 1e-8:
            T = np.cross(N, [0, 1, 0] if abs(N[1]) < 0.9 else [1, 0, 0])
        T = normalize(T)
        B = np.cross(N, T)
        angle = math.radians(b.angle)
        if b.angle_jitter > 0:
            angle += b.angle_jitter * (rng.random() * 2 - 1) * math.pi
        hit = np.asarray(s.pos, float)
        if b.pos_jitter > 0:
            a = rng.random() * 2 * math.pi
            hit = hit + (T * math.cos(a) + B * math.sin(a)) * r * b.pos_jitter * rng.random()
        px = v.project(hit)
        if px is None:
            px = np.zeros(2)
        rpx = r / max(v.wpp(hit), 1e-12)
        cam_angle = angle
        if b.alignment == 0 and b.follow_path and direction is not None:
            p0 = v.project(hit - direction)
            if p0 is not None:
                d = px - p0
                if np.linalg.norm(d) > 1e-6:
                    cam_angle += math.atan2(d[1], d[0])
        topo = self.gm.mesh.topology
        uvs = topo.uv_scale(s.tri) if 0 <= s.tri < topo.n_tris else 1.0
        if v.uv_mapping is not None:
            if b.follow_path and direction is not None and np.linalg.norm(direction[:2]) > 1e-9:
                angle += math.atan2(direction[1], direction[0])
            return Dab(hit=hit, radius=r, frame=(T, B, N), rot=(math.cos(angle), math.sin(angle)),
                       hit_px=px, radius_px=rpx, hit_uv=hit[:2], radius_uv=r, flow=float(flow), occl=False)
        rot_a = cam_angle if b.alignment == 0 else angle
        return Dab(hit=hit, radius=r, frame=(T, B, N), rot=(math.cos(rot_a), math.sin(rot_a)),
                   hit_px=px, radius_px=rpx, hit_uv=np.asarray(s.uv, float), radius_uv=r / max(uvs, 1e-9),
                   flow=float(flow))

    def _dab(self, s: Surface, direction):
        d = self._make_dab(s, direction)
        copies = [d] + [Dab(**{**d.__dict__, "sym_inv": np.linalg.inv(S_), "occl": False}) for S_ in self.syms]
        view_index = self._record_view()
        for dab in copies:
            values = {key: (value.tolist() if isinstance(value, np.ndarray) else
                           [np.asarray(item).tolist() for item in value] if key == "frame" else value)
                      for key, value in dab.__dict__.items()}
            self.recorded_dabs.append({"view": view_index, "values": values})
        pt, b = self.painter, self.brush
        for dab in copies:
            if self.direct:
                if self.tool == TOOL_SMUDGE:
                    off = np.zeros(2) if self.last_px is None else -(d.hit_px - self.last_px) * b.smudge_strength * 4.0
                else:
                    off = self.clone_offset
                targets, sources = self._sample_targets()
                pt.dab_sample(self.gm, self.subset, targets, sources, b, self.view, dab, self.quick, off)
                self.region = "full"
            elif self.target == "layer":
                self._grow_region(pt.dab_paint(self.gm, self.subset, self.buffers, b, self.view, dab, self.quick,
                                               projection=self.tool == TOOL_PROJECTION))
            else:
                self._grow_region(pt.dab_mask(self.gm, self.subset, self.buffers[0], b, self.view, dab, self.quick))
        self.last_px = d.hit_px
        self.dabs += 1
        self.changed = True

    def _grow_region(self, rect):
        if self.region == "full":
            return
        if rect is None or not self.buffers:
            self.region = "full"
            return
        x, y, w, h = rect
        if w <= 0 or h <= 0:
            return
        sw, sh = self.buffers[0].size
        box = (x / sw, y / sh, (x + w) / sw, (y + h) / sh)
        old = self.region
        self.region = box if old is None else (min(old[0], box[0]), min(old[1], box[1]),
                                               max(old[2], box[2]), max(old[3], box[3]))

    def _sample_targets(self):
        clone = self.tool == TOOL_CLONE
        if self.target == "layer":
            keys = [channel.key for channel in paint_channels(self.brush)]
            return ([self.textures[k] for k in keys],
                    [self.snapshot[k] if clone else None for k in keys])
        return [self.textures], [self.snapshot["mask"] if clone else None]

    # -- merge into the target
    def apply(self):
        if not self.changed or self.direct:
            self.changed = False
            return
        b = self.brush
        if self.target == "layer":
            self.painter.apply_paint(self.textures, self.snapshot, self.buffers, b.stroke_opacity, self.erase)
        else:
            value = 0.0 if self.erase else float(self.mask_value)
            self.painter.apply_mask(self.textures, self.snapshot["mask"], self.buffers[0], b.stroke_opacity, value)
        self.changed = False

    def release(self, keep_snapshot=False):
        """Free stroke buffers. Returns the snapshot (for undo) unless released too."""
        self.painter.forget_textures(self.buffers)
        for t in self.buffers:
            t.release()
        self.buffers = []
        snap = self.snapshot
        if not keep_snapshot:
            for t in snap.values():
                t.release()
            snap = None
        self.snapshot = None
        return snap
