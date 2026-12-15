"""Material-tile helpers: raster names, stroke operations, tile hit tests and allocation proxies."""

import json
from contextlib import contextmanager
import numpy as np
from ...paint.paintstore import PaintTextures
from ...stack.userchannels import descriptor
from ...project.journal import mesh_revision


def raster_name(pid, channel):
    return pid + ":" + channel


def snapshot_bytes(snapshot):
    meta, arrays = snapshot
    return len(json.dumps(meta, separators=(",", ":")).encode("utf-8")) + sum(array.nbytes for array in arrays.values())


def operation_from_stroke(material, stroke, owner):
    e = material.engine
    return {"version": 1, "brush": stroke.brush.to_dict(), "seed": stroke.seed,
            "coordinate_space": "uv" if stroke.view.uv_mapping is not None else "surface", "mesh_revision": mesh_revision(e.mesh),
            "color_identity": e.color.cache_id, "set_pid": material.ts.pid, "owner_pid": owner.pid,
            "target": stroke.target, "views": stroke.recorded_views, "samples": stroke.recorded_samples,
            "dabs": stroke.recorded_dabs, "source_revision": None, "clone_offset": [0., 0.]}


def dab_touches_tile(record, address, brush):
    values = record["values"]
    radius = values["radius_uv"]
    if brush.alpha:
        radius *= sum(abs(value) for value in values["rot"])
    center = np.asarray(values["hit_uv"])
    return np.all(center + radius >= address.to_list()) and np.all(center - radius <= np.array(address.to_list()) + 1)


def touches_tile(material, operation, record, address, brush):
    if operation["coordinate_space"] == "uv":
        return dab_touches_tile(record, address, brush)
    # The brush shader rejects points farther than three world radii. Use a
    # conservative world AABB, including transformed symmetry copies and seams.
    values = record["values"]
    center = (np.linalg.inv(np.asarray(values["sym_inv"])) @ np.append(values["hit"], 1.))[:3]
    lo, hi = material.world_bounds[address]
    radius = values["radius"] * 3.
    return np.all(center + radius >= lo) and np.all(center - radius <= hi)


@contextmanager
def unscissored(engine):
    scissor = engine.ctx.scissor
    engine.ctx.scissor = None
    try:
        yield
    finally:
        engine.ctx.scissor = scissor


@contextmanager
def tile_views(engine, operation, address, coverage=None):
    """Rebuild recorded camera occlusion from the whole mesh; restore current picks."""
    from ...stack.evaluation import _view
    previous, current = None, None
    def get(index):
        nonlocal previous, current
        if previous != index:
            current = _view(engine, operation["views"][index])
            current.tile_offset = tuple(address.to_list())
            if current.uv_mapping is not None:
                current.pick_pos = coverage or engine.gpu.white
            previous = index
        return current
    try:
        yield get
    finally:
        if operation["coordinate_space"] == "surface":
            engine.renderer.render_pick(engine.gm, engine._vp, *engine.view_size)


class _Recorder:
    def __init__(self, painter):
        self.gpu = painter.gpu
        self.forget_textures = painter.forget_textures

    def __getattr__(self, name):
        if name.startswith(("dab_", "apply_")):
            return lambda *args, **kwargs: None
        raise AttributeError(name)


class _LeasePaint(PaintTextures):
    def __init__(self, gpu, res, lease, pid):
        super().__init__(gpu, res, {name[len(pid)+1:]: texture for name, texture in lease.items()
                                  if name.startswith(pid + ":") and name != pid + ":mask"})
        self.lease, self.pid = lease, pid

    def __missing__(self, key):
        channel = descriptor(key)
        texture = self.lease.texture(raster_name(self.pid, key), (self.resolution,) * 2,
                                     channel.paint_components, channel.paint_dtype)
        self[key] = texture
        return texture


class _AllocationProxy:
    def __init__(self, gpu):
        self.original, self.created = gpu, []

    def __getattr__(self, name):
        return getattr(self.original, name)

    def texture(self, *args, **kwargs):
        texture = self.original.texture(*args, **kwargs)
        self.created.append(texture)
        return texture

    def rollback(self):
        self.original.release_scratch()
        for texture in self.created:
            texture.release()
