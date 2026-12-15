"""Material-owned tiled raster state and detached evaluation on the owning GL thread.

This module shares the material's editable definitions; only authored pixels and
derived evaluation have tile context. Interactive dispatch/UI are separate.
"""
from __future__ import annotations

from .common import raster_name, snapshot_bytes, operation_from_stroke, dab_touches_tile, touches_tile, unscissored, tile_views, _Recorder, _LeasePaint, _AllocationProxy
from .core import MaterialTiles

__all__ = ['raster_name', 'snapshot_bytes', 'operation_from_stroke', 'dab_touches_tile', 'touches_tile', 'unscissored', 'tile_views', '_Recorder', '_LeasePaint', '_AllocationProxy', 'MaterialTiles']
