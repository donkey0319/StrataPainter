"""Painter constants, view/surface/dab records, symmetry and stencil math."""
from __future__ import annotations
import functools
import math
import re
from dataclasses import dataclass, field
import moderngl
import numpy as np
from ...stack.layers import Brush
from ...stack.channels import CHANNEL_DESCRIPTORS
from ...stack.userchannels import is_user


PAINT_BLEND = (moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA, moderngl.ONE, moderngl.ONE_MINUS_SRC_ALPHA)
ERASE_BLEND = (moderngl.ZERO, moderngl.ONE_MINUS_SRC_ALPHA, moderngl.ZERO, moderngl.ONE_MINUS_SRC_ALPHA)
COVER_BLEND = (moderngl.ONE, moderngl.ONE_MINUS_SRC_ALPHA)

TOOL_PAINT, TOOL_SMUDGE, TOOL_CLONE, TOOL_PROJECTION = range(4)
IDENTITY = np.eye(4)
_EYE3 = np.eye(3)
_W_ROW = np.array((0.0, 0.0, 0.0, 1.0))


def channel_shader(source, keys):
    """Compact MRT locations for authored channels; retain the established shader math."""
    # Called for every dab before the compiled-program cache lookup: memoise the text.
    return _channel_shader(source, tuple(keys))


@functools.lru_cache(maxsize=256)
def _channel_shader(source, keys):
    keys = ["H" if is_user(key) else key for key in keys]
    enabled = {channel.index: index for index, channel in enumerate(c for c in CHANNEL_DESCRIPTORS if c.key in keys)}
    for channel in CHANNEL_DESCRIPTORS:
        i = channel.index
        declaration = f"layout(location={i}) out vec4 o{i};"
        if i in enabled:
            source = source.replace(declaration, f"layout(location={enabled[i]}) out vec4 o{i};")
        else:
            source = source.replace(declaration, "")
            source = re.sub(rf"\bo{i}\s*=\s*[^;]*;", "", source)
    return source


@dataclass
class View:
    """What the brush needs to know about the camera for one stroke."""
    vp: np.ndarray            # view-projection, row-major
    size: tuple               # viewport pixels (w, h)
    campos: np.ndarray
    right: np.ndarray         # camera right vector (world)
    pick_pos: object          # textures from the renderer's pick pass
    pick_uv: object
    wpp: callable             # world_per_pixel(point) -> float
    uv_mapping: object = None # native 2D mapping; distances are UV units
    tile_offset: tuple = (0, 0) # global operation coordinates -> local raster coordinates

    def project(self, p):
        if self.uv_mapping is not None:
            return self.uv_mapping.pixel(np.asarray(p)[:2])
        c = self.vp @ np.append(np.asarray(p, float), 1.0)
        if c[3] <= 1e-9:
            return None
        s = c[:2] / c[3] * 0.5 + 0.5
        return s * np.asarray(self.size, float)


@dataclass
class Surface:
    pos: np.ndarray
    nrm: np.ndarray
    uv: np.ndarray
    tri: int = -1
    pressure: float = 1.0


@dataclass
class Dab:
    hit: np.ndarray
    radius: float
    frame: tuple              # T, B, N
    rot: tuple                # cos, sin
    hit_px: np.ndarray
    radius_px: float
    hit_uv: np.ndarray
    radius_uv: float
    flow: float
    sym_inv: np.ndarray = field(default_factory=lambda: np.eye(4))
    occl: bool = True


def symmetry_transforms(brush: Brush) -> list:
    """Object-space 4x4 transforms for the extra symmetric copies of each dab."""
    if brush.symmetry == 0:
        return []
    c = np.asarray(brush.sym_center, float)
    ax = int(brush.sym_axis) % 3
    T, Ti = np.eye(4), np.eye(4)
    T[:3, 3], Ti[:3, 3] = c, -c
    if brush.symmetry == 1:
        M = np.eye(4)
        M[ax, ax] = -1.0
        return [T @ M @ Ti]
    out = []
    n = max(int(brush.radial_count), 1)
    for k in range(1, n):
        a = 2 * math.pi * k / n
        R = np.eye(4)
        i, j = [(1, 2), (2, 0), (0, 1)][ax]
        R[i, i], R[i, j], R[j, i], R[j, j] = math.cos(a), -math.sin(a), math.sin(a), math.cos(a)
        out.append(T @ R @ Ti)
    return out


def stencil_matrix(xform, image_size, view_size) -> np.ndarray:
    """mat3 mapping viewport pixels -> stencil/projection image UV."""
    cx, cy, scale, rot = (list(xform) + [0.5, 0.5, 1.0, 0.0])[:4]
    vw, vh = view_size
    iw, ih = image_size
    aspect = iw / max(ih, 1)
    h = max(scale, 1e-4) * vh
    w = h * aspect
    a = math.radians(rot)
    c, s = math.cos(-a), math.sin(-a)
    Tc = np.array([[1, 0, -cx * vw], [0, 1, -cy * vh], [0, 0, 1]], float)
    R = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], float)
    Sc = np.array([[1 / w, 0, 0], [0, 1 / h, 0], [0, 0, 1]], float)
    Th = np.array([[1, 0, 0.5], [0, 1, 0.5], [0, 0, 1]], float)
    return Th @ Sc @ R @ Tc


def _mat3(m) -> bytes:
    return np.ascontiguousarray(np.asarray(m, np.float32).T).tobytes()
