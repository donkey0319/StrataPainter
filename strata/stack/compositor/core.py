"""Compositor: owns the accumulation targets and shader programs; pass logic lives in the mixins."""
from __future__ import annotations

import moderngl
from ...render import shaders as S
from ...bake.baker import BakeSet
from ...render.gpu import GPU
from ..layers import Layer
from ...geometry.mesh import Mesh
from ...project.resources import Resources
from ..channels import CHANNEL_DESCRIPTORS, ACC_DTYPES, ACC_CLEAR
from .common import T_DTYPES
from .passes import StackPassMixin
from .content import ContentMixin
from .masks import MaskMixin
from .maskcache import MaskCacheMixin
from .blending import BlendMixin


class Compositor(StackPassMixin, ContentMixin, MaskMixin, MaskCacheMixin, BlendMixin):
    def __init__(self, gpu: GPU, res: int, bakes: BakeSet, mesh: Mesh, resources: Resources | None = None):
        self.gpu, self.res, self.bakes, self.mesh = gpu, res, bakes, mesh
        self.resources = resources or Resources(gpu)
        from ..userchannels import validate_resolution
        validate_resolution(self.resources.user_channels, res)
        self.pipeline = self.resources.pipeline
        self.acc_dtypes = ("f4", "f2", "f4", "f1") if self.pipeline.managed else ACC_DTYPES
        self.t_dtypes = ("f4", "f2", "f4", "f1", "f1") if self.pipeline.managed else T_DTYPES
        ctx = gpu.ctx
        r = (res, res)
        self.acc = [self._tex_set(self.acc_dtypes) for _ in range(2)]
        self.acc_fbo = [ctx.framebuffer(a) for a in self.acc]
        self.user_outputs = {}
        self.semantic_textures = []
        self._user_compositor = None
        self.cur = 0
        self.normal = gpu.texture(r, 4)
        self.nfbo = ctx.framebuffer([self.normal])
        self.T = [self._tex_set(self.t_dtypes)]
        self.T_fbo = [ctx.framebuffer(self.T[0])]
        self.TB = None                                    # blur copies of T, lazily
        self.masks = [gpu.texture(r, 1) for _ in range(2)]
        self.mask_fbo = [ctx.framebuffer([m]) for m in self.masks]
        self.mask_tmp = gpu.texture(r, 1)
        self.mask_preview = gpu.texture(r, 4, dtype="f1")
        self.mpfbo = ctx.framebuffer([self.mask_preview])
        self.anchors = {}                                 # effect pid -> current evaluation capture
        self._anchor_storage = {}                        # reusable GPU storage, never read directly
        self._mask_anchor_storage = {}
        self.anchor_diagnostics = []
        self._anchor_available_before = {}
        self._saves = []                                  # group save sets, one per depth
        self._cache = None                                # accumulator snapshot for partial re-composites
        self._cache_idx = None
        self._luts = {}
        self._mask_cache = {}                             # see maskcache.py
        self.clear_mask_cache()
        self.stats = {"layers": 0, "passes": 0}
        pipeline = self.pipeline
        class Programs:
            def fs_program(_, name, source):
                return gpu.fs_program(name + ("/managed" if pipeline.managed else ""), pipeline.working_shader(source))
            set = staticmethod(gpu.set)
        g = Programs()
        self.p_content = g.fs_program("content", S.CONTENT_FS)
        self.p_ceffect = g.fs_program("content_effect", S.CONTENT_EFFECT_FS)
        self.p_mbase = g.fs_program("mask_base", S.MASK_BASE_FS)
        self.p_meffect = g.fs_program("mask_effect", S.MASK_EFFECT_FS)
        self.p_blend = g.fs_program("blend", S.BLEND_FS)
        self.p_group = g.fs_program("group", S.GROUP_FS)
        self.p_copy = g.fs_program("copy4", S.COPY4_FS)
        self.p_normal = g.fs_program("nfromh", S.NORMAL_FROM_HEIGHT_FS)
        self.p_preview = g.fs_program("mask_preview", S.MASK_PREVIEW_FS)
        self._set_mesh_uniforms()

    def _set_mesh_uniforms(self):
        # Programs are shared by all compositors, including material thumbnails.
        # Mesh-dependent uniforms must follow the current evaluator, not whichever
        # mesh happened to create or last use the cached shader program.
        mesh, g = self.mesh, self.gpu
        lo, hi = mesh.bounds
        for p in (self.p_content, self.p_mbase, self.p_meffect):
            g.set(p, "u_meshSize", float(mesh.radius * 2))
            g.set(p, "u_bmin", tuple(map(float, lo)))
            g.set(p, "u_bmax", tuple(map(float, hi)))
            g.set(p, "u_center", tuple(map(float, mesh.center)))

    # ------------------------------------------------------------------ resources
    def _tex_set(self, dtypes):
        return [self.gpu.texture((self.res, self.res), 4, dtype=d) for d in dtypes]

    @property
    def color(self):
        return self.acc[self.cur][0]

    @property
    def rmh(self):
        """roughness, metallic, height, opacity"""
        return self.acc[self.cur][1]

    @property
    def emissive(self):
        return self.acc[self.cur][2]

    @property
    def normal_channel(self):
        return self.acc[self.cur][3]

    def _use(self, fbo):
        fbo.use()
        self.gpu.ctx.viewport = (0, 0, self.res, self.res)
        self.gpu.ctx.scissor = getattr(self, "_scissor", None)

    def _draw(self, prog):
        self.gpu.draw_quad(prog)
        self.stats["passes"] += 1

    def _bakes_units(self, start=16):
        b, w = self.bakes, self.gpu.white
        return {"u_pos": (start, b.pos), "u_nrm": (start + 1, b.nrm), "u_ao": (start + 2, b.ao),
                "u_curv": (start + 3, b.curv), "u_thick": (start + 4, b.thick or w),
                "u_id": (start + 5, b.id or w), "u_part": (start + 6, b.part or self.gpu.black),
                "u_hbake": (start + 7, b.height_hp or self.gpu.flat_normal)}

    def _copy_set(self, src, dst_fbo):
        p = self.p_copy
        self._use(dst_fbo)
        self.gpu.bind(p, {f"u_s{i}": (i, t) for i, t in enumerate(src)})
        self._draw(p)

    def _clear_acc(self, i):
        values = list(ACC_CLEAR)
        if self.pipeline.managed:
            values[0] = (*self.pipeline.working(values[0][:3]), values[0][3])
        if hasattr(self, "_scalar_default"):
            values[1] = (.6, 0., self._scalar_default, 1.)
        for t, v in zip(self.acc[i], values):
            self.gpu.fill(t, v)

    # ------------------------------------------------------------------ previews / reads
    def render_mask(self, lay: Layer):
        """Final mask of `lay` into mask_preview (white if it has none)."""
        self.gpu.ctx.disable(moderngl.BLEND)
        if lay.authored is not None or lay.proj.decal:
            from ..authored import evaluate
            with evaluate(self, lay) as shape:
                m = self._mask(lay, shape)
        else:
            m = self._mask(lay)
        p = self.p_preview
        self._use(self.mpfbo)
        self.gpu.bind(p, {"u_src": (0, m if m is not None else self.gpu.white)})
        self._draw(p)

    def sample(self, uv) -> dict:
        """Composited channel values at a UV coordinate (material picker)."""
        g = self.gpu
        accumulators = [g.read_texel(t, uv) for t in self.acc[self.cur]]
        result = {}
        for channel in CHANNEL_DESCRIPTORS:
            values = accumulators[channel.accumulator_index]
            components = channel.accumulator_components
            result[channel.attribute] = ([float(values[c]) for c in components]
                                         if channel.value_components > 1 else float(values[components[0]]))
        return result

    def channel_textures(self) -> dict:
        a = self.acc[self.cur]
        return {"color": a[0], "rmho": a[1], "emissive": a[2], "normal_channel": a[3], "normal": self.normal}

    def release(self):
        if self._user_compositor is not None:
            self._user_compositor.release()
            self._user_compositor = None
        for texture in self.user_outputs.values():
            texture.release()
        self.user_outputs.clear()
        for texture in self.semantic_textures:
            texture.release()
        self.semantic_textures.clear()
        objs = [self.normal, self.nfbo, self.mask_tmp, self.mask_preview, self.mpfbo]
        objs += self.masks + self.mask_fbo + self.acc_fbo + self.T_fbo
        for s in self.acc + self.T + ([self.TB] if self.TB else []):
            objs += s
        for s, f in self._saves + list(self._anchor_storage.values()) + ([self._cache] if self._cache else []):
            objs += s + [f]
        objs += list(self._luts.values())
        for texture, framebuffer in self._mask_anchor_storage.values():
            objs += [framebuffer, texture]
        self.clear_mask_cache()
        for o in objs:
            o.release()
