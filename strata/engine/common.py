"""Engine constants, TextureSet and geometry helpers shared by the engine mixins."""
from __future__ import annotations

import uuid
import moderngl
import numpy as np
from ..bake.baker import BakeSet, BakeSettings
from ..stack.compositor import Compositor
from ..stack.layers import Layer


UNDO_LIMIT = 24


SAVE_VERSION = 3  # projects containing independent mask paint require v4


class TextureSet:
    def __init__(self, name: str, materials: list, tri_ids: np.ndarray, res: int, key: str):
        self.name = name
        self.materials = list(materials)
        self.tri_ids = np.asarray(tri_ids, np.int64)
        self.res = int(res)
        self.key = key
        self.visible = True          # session-only 3D viewport visibility
        self.bakes: BakeSet | None = None
        self.comp: Compositor | None = None
        self.layers: list[Layer] = []
        self.selected = -1
        self.focus: Layer | None = None          # selected layer when it sits inside a group
        self.quick: moderngl.Texture | None = None
        self.bake_settings = BakeSettings()
        self.dirty = True
        self.paint_dirty = False
        self.description = ""
        self.pid = uuid.uuid4().hex
        self.tiles = None             # optional material-owned multi-tile raster state

    # `dirty = True` means the whole stack must be recomposited. mark_dirty_from(i)
    # records that only top-level layers i and above changed, so Engine.update may
    # resume from the compositor's accumulator snapshot taken at or below i.
    @property
    def dirty(self) -> bool:
        return self._dirty

    @dirty.setter
    def dirty(self, value) -> None:
        self._dirty = bool(value)
        self.dirty_from = 0 if self._dirty else None

    def mark_dirty_from(self, index: int) -> None:
        if index < 0:
            self.dirty = True
        elif self._dirty:
            self.dirty_from = min(self.dirty_from if self.dirty_from is not None else 0, index)
        else:
            self._dirty, self.dirty_from = True, index

    @property
    def tile_addresses(self):
        from ..udim.tiles import TileAddress
        return self.tiles.addresses if self.tiles is not None else (TileAddress(),)

    def release(self):
        if self.tiles is not None:
            self.tiles.close()
            self.tiles = None
        for o in (self.comp, self.bakes):
            if o is not None:
                o.release()
        if self.quick is not None:
            self.quick.release()
        self.comp = self.bakes = self.quick = None


def _point_in_poly(x, y, poly):
    inside = np.zeros(x.shape, bool)
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        cond = ((y1 > y) != (y2 > y)) & (x < (x2 - x1) * (y - y1) / (y2 - y1 + 1e-12) + x1)
        inside ^= cond
    return inside
