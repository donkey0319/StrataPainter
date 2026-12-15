"""MaterialTiles: per-material UDIM tile pages, snapshots and replacement. Editing and evaluation live in the mixins."""

import copy
import numpy as np
from ..tiles import TileAddress, partition
from ..tilestore import TileStore
from ...project.journal import mesh_revision, validate_operation
from .common import raster_name
from .management import ManagementMixin
from .painting import PaintingMixin
from .evaluation import EvaluationMixin


class MaterialTiles(ManagementMixin, PaintingMixin, EvaluationMixin):
    def __init__(self, engine, ts, resident_bytes=None):
        self.engine, self.ts = engine, ts
        self.layout = partition(engine.mesh, ts.materials)
        if not self.layout.pages:
            raise ValueError("This material has no nondegenerate supported tile coverage")
        self.res = ts.res
        self.world_bounds = {}
        for address, page in self.layout.pages.items():
            points = engine.mesh.positions[engine.mesh.indices[page.source_triangles]].reshape(-1, 3)
            self.world_bounds[address] = (points.min(axis=0), points.max(axis=0))
        self.store = TileStore(engine.gpu, engine.gpu.memory.limit_bytes if resident_bytes is None else resident_bytes,
                               forget=engine.painter.forget_textures)
        self.base = TileStore(engine.gpu, self.store.limit, forget=engine.painter.forget_textures)
        self.operations, self.mask_defaults = [], {}
        self.sequences = {}
        self.preview_cache = None
        self.evaluation_cache = None
        self.raster_revision = 0

    @property
    def addresses(self):
        return tuple(self.layout.pages)

    def import_legacy_base(self):
        """Only tile (0,0) inherits existing legacy paint; other tiles start unpainted."""
        if TileAddress() not in self.layout.pages:
            return
        base_sources = {}
        with self.store.lease(self.ts.pid) as lease:
            for layer in self.engine._walk(self.ts.layers):
                sources = [(raster_name(layer.pid, key), texture) for key, texture in (layer.tex or {}).items()]
                if layer.mask_tex is not None:
                    sources.append((raster_name(layer.pid, "mask"), layer.mask_tex))
                sources.extend((raster_name(effect.pid, "mask"), effect.tex)
                               for effect in layer.mask_effects if effect.tex is not None)
                for name, source in sources:
                    base_sources[name] = source
                    texture = lease.texture(name, (self.res, self.res), source.components, source.dtype)
                    if source.size == (self.res, self.res):
                        self.engine.gpu.blit(source, texture)
                    else:
                        resized = self.engine.gpu.resample(source, (self.res, self.res))
                        try:
                            self.engine.gpu.blit(resized, texture)
                        finally:
                            resized.release()
        self.store.evict(self.ts.pid, TileAddress())
        self.base.capture(self.ts.pid, TileAddress(), base_sources)

    def close(self):
        stores = [self.store, self.base] + [cache.store for cache in (self.evaluation_cache, self.preview_cache) if cache is not None]
        if any(page.pins for store in stores for page in store.pages.values()):
            raise RuntimeError("Release material tile leases before replacing their storage")
        if self.evaluation_cache is not None:
            self.evaluation_cache.close()
            self.evaluation_cache = None
        if self.preview_cache is not None:
            self.preview_cache.close()
            self.preview_cache = None
        self.store.close()
        self.base.close()

    def snapshot(self):
        meta, arrays = self.store.snapshot()
        base_meta, base_arrays = self.base.snapshot()
        for page in base_meta["pages"]:
            for texture in page["textures"]:
                key = texture["array"]
                texture["array"] = "base_" + key
                arrays[texture["array"]] = base_arrays[key]
        return {"version": 1, "addresses": [address.to_list() for address in self.addresses], "res": self.res,
                "mesh_revision": mesh_revision(self.engine.mesh),
                "backing": meta, "base": base_meta, "operations": copy.deepcopy(self.operations),
                "mask_defaults": dict(self.mask_defaults), "sequences": copy.deepcopy(self.sequences)}, arrays

    @classmethod
    def from_snapshot(cls, engine, ts, meta, arrays, source_mesh=None, resident_bytes=None):
        from ..tiles import validate_material_tiles
        validate_material_tiles(meta, arrays, source_mesh or engine.mesh, ts.pid, ts.materials, ts.res)
        if (not isinstance(meta, dict) or meta.get("version") != 1 or meta.get("res") != ts.res
                or not isinstance(meta.get("operations"), list) or not isinstance(meta.get("mask_defaults"), dict)):
            raise ValueError("Invalid material tile payload")
        result = cls(engine, ts, resident_bytes)
        if meta.get("addresses") != [address.to_list() for address in result.addresses]:
            raise ValueError("Tile addresses differ from the material's mesh coverage")
        backing = TileStore.from_snapshot(engine.gpu, result.store.limit, meta["backing"], arrays,
                                          forget=engine.painter.forget_textures)
        if any(set_pid != ts.pid or address not in result.layout.pages for set_pid, address in backing.pages):
            backing.close()
            raise ValueError("Tile backing belongs to a different material or address")
        for operation in meta["operations"]:
            validate_operation(operation)
            if (operation["set_pid"] != ts.pid or not isinstance(operation.get("owner_pid"), str)
                    or operation.get("mesh_revision") != meta["mesh_revision"]):
                backing.close()
                raise ValueError("Tile operation has invalid material/mesh provenance")
        defaults = meta["mask_defaults"]
        if any(not isinstance(key, str) or not isinstance(value, (int, float)) or not np.isfinite(value)
               or not 0 <= value <= 1 for key, value in defaults.items()):
            backing.close()
            raise ValueError("Invalid tile mask default")
        result.store.close()
        result.base.close()
        result.base = TileStore.from_snapshot(engine.gpu, backing.limit, meta["base"], arrays,
                                              forget=engine.painter.forget_textures)
        result.store, result.operations, result.mask_defaults = backing, copy.deepcopy(meta["operations"]), dict(defaults)
        result.sequences = copy.deepcopy(meta.get("sequences", {}))
        return result

    def replace(self, meta, arrays):
        staged = type(self).from_snapshot(self.engine, self.ts, meta, arrays, resident_bytes=self.store.limit)
        self.close()
        self.store, self.base = staged.store, staged.base
        self.operations, self.mask_defaults = staged.operations, staged.mask_defaults
        self.sequences = staged.sequences
        self.raster_revision += 1
