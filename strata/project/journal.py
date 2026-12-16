"""Versioned native paint provenance, separate from disposable GPU undo snapshots."""
import hashlib
import os
from pathlib import Path
from ..stack.userchannels import is_user
import threading
import uuid
import zlib
from collections import OrderedDict
import numpy as np

from ..core.parallel import pmap
from .archivecodec import tree_copy

VERSION = 1


def checkpoint_values(pixels):
    size = int(np.prod(pixels["shape"], dtype=np.int64)) * 2
    decoder = zlib.decompressobj()
    content = decoder.decompress(pixels["data"], size + 1)
    if len(content) != size or not decoder.eof or decoder.unused_data:
        raise ValueError("Invalid or oversized native paint checkpoint")
    values = np.frombuffer(content, np.float16).reshape(pixels["shape"])
    # Half floats are non-finite exactly when all five exponent bits are set.
    if (np.frombuffer(content, np.uint16) & 0x7C00).max(initial=0) == 0x7C00:
        raise ValueError("Non-finite paint checkpoint")
    return values


_VALID_CHECKPOINTS: OrderedDict = OrderedDict()
_VALID_LOCK = threading.Lock()


def check_checkpoint(pixels):
    """Validate checkpoint bytes once per process: identical compressed bytes and
    shape always give the same verdict, and a save/open cycle checks each up to 3x."""
    key = (tuple(pixels["shape"]), hashlib.blake2b(pixels["data"], digest_size=20).digest())
    with _VALID_LOCK:
        if key in _VALID_CHECKPOINTS:
            _VALID_CHECKPOINTS.move_to_end(key)
            return
    checkpoint_values(pixels)
    with _VALID_LOCK:
        _VALID_CHECKPOINTS[key] = True
        while len(_VALID_CHECKPOINTS) > 4096:
            _VALID_CHECKPOINTS.popitem(last=False)


def validate_operation(op):
    if (not isinstance(op, dict) or op.get("version") != VERSION or not isinstance(op.get("brush"), dict)
            or op.get("coordinate_space") not in ("uv", "surface") or op.get("target") not in ("layer", "mask")
            or type(op.get("seed")) is not int or not isinstance(op.get("samples"), list)
            or not isinstance(op.get("views"), list) or not op["views"] or not isinstance(op.get("dabs"), list)
            or any(not isinstance(op.get(key), str) for key in ("set_pid", "mesh_revision", "color_identity"))):
        raise ValueError("Invalid native operation provenance")
    from ..stack.userchannels import unit_value
    if op["brush"].get("user_channel") is not None:
        if not is_user(op["brush"]["user_channel"]):raise ValueError("Invalid user paint channel")
        unit_value(op["brush"].get("user_value",1.))
    for view in op["views"]:
        for key, shape in (("vp", (4, 4)), ("size", (2,)), ("campos", (3,)), ("right", (3,))):
            values = np.asarray(view.get(key), dtype=float)
            if values.shape != shape or not np.isfinite(values).all():
                raise ValueError("Invalid native operation view")
        if any(type(n) is not int or not 1 <= n <= 32768 for n in view["size"]):
            raise ValueError("Invalid operation viewport dimensions")
        if view.get("uv_mapping") is not None:
            from ..paint.viewinput import UVMapping
            UVMapping(**view["uv_mapping"])
    for sample in op["samples"]:
        if sample.get("event") not in ("start", "feed", "break") or not np.isfinite(sample.get("seconds", -1)) or sample["seconds"] < 0:
            raise ValueError("Invalid native pressure/time sample")
        if sample["event"] != "break" and not np.isfinite(sample.get("pressure", np.nan)):
            raise ValueError("Invalid native pressure sample")
    shapes = {"hit": (3,), "frame": (3, 3), "rot": (2,), "hit_px": (2,), "hit_uv": (2,), "sym_inv": (4, 4)}
    fields = set(shapes) | {"radius", "radius_px", "radius_uv", "flow", "occl"}
    dabs = op["dabs"]
    for record in dabs:
        if (not isinstance(record, dict) or type(record.get("view")) is not int
                or not 0 <= record["view"] < len(op["views"])):
            raise ValueError("Invalid native dab view")
        values = record.get("values", {})
        if not isinstance(values, dict) or set(values) != fields:
            raise ValueError("Invalid native dab fields")
    if not dabs:
        return
    # One array per field across all dabs: the same checks as per-dab arrays,
    # without thousands of tiny NumPy calls on a long stroke.
    for key, shape in shapes.items():
        try:
            array = np.asarray([record["values"][key] for record in dabs], dtype=float)
        except (TypeError, ValueError):
            raise ValueError("Invalid native dab geometry") from None
        if array.shape != (len(dabs),) + shape or not np.isfinite(array).all():
            raise ValueError("Invalid native dab geometry")
    for key in ("radius", "radius_px", "radius_uv", "flow"):
        try:
            array = np.asarray([record["values"][key] for record in dabs], dtype=float)
        except (TypeError, ValueError):
            raise ValueError("Invalid native dab values") from None
        if array.shape != (len(dabs),) or not np.isfinite(array).all() or (array < 0).any():
            raise ValueError("Invalid native dab values")


_CONSTANT_STREAMS = {}


def _compress(raw, texel_bytes):
    """zlib.compress(raw, 1), reusing the stream for repeated constant buffers
    (a new layer's first checkpoint is one value repeated over every texel)."""
    view = {8: np.uint64, 4: np.uint32, 2: np.uint16}.get(texel_bytes)
    if view is None or not raw or len(raw) % texel_bytes:
        return zlib.compress(raw, 1)
    texels = np.frombuffer(raw, view)
    if not (texels == texels[0]).all():
        return zlib.compress(raw, 1)
    key = (len(raw), bytes(raw[:texel_bytes]))
    data = _CONSTANT_STREAMS.get(key)
    if data is None:
        data = zlib.compress(raw, 1)
        if len(_CONSTANT_STREAMS) >= 16:
            _CONSTANT_STREAMS.pop(next(iter(_CONSTANT_STREAMS)))
        _CONSTANT_STREAMS[key] = data
    return data


_REVISION_ARRAYS = ("positions", "normals", "uvs", "indices", "tangents", "tri_material")


def mesh_revision(mesh):
    # Mesh arrays are replaced, never edited in place: reuse the digest while
    # the same array objects are attached instead of rehashing every stroke.
    arrays = tuple(getattr(mesh, name) for name in _REVISION_ARRAYS)
    cached = getattr(mesh, "__dict__", {}).get("_revision_cache")
    if cached is not None and len(cached[0]) == len(arrays) and all(a is b for a, b in zip(cached[0], arrays)):
        return cached[1]
    digest = hashlib.sha256()
    for array in arrays:
        digest.update(np.ascontiguousarray(array).tobytes())
    result = digest.hexdigest()
    if hasattr(mesh, "__dict__"):
        mesh.__dict__["_revision_cache"] = (arrays, result)
    return result


def freeze_brush(brush):
    """Content-address images before the first dab, so later file edits cannot rewrite it."""
    from ..stack.layers import Brush
    from .projectio import resource_slots
    from ..paint.alphas import BUILTIN_ALPHAS
    data = brush.to_dict()
    root = Path(os.environ.get("STRATA_RESOURCE_CACHE", str(Path.home() / ".strata" / "cache"))) / "journal"
    for owner, key, role in resource_slots({"brush": data}):
        path = owner[key]
        if path.startswith(("builtin:", "bake:")) or (role == "alpha" and path in BUILTIN_ALPHAS):
            continue
        content = Path(path).read_bytes()
        suffix = Path(path).suffix.lower()
        if not suffix[1:].isalnum() or len(suffix) > 12:
            raise ValueError("Paint resource needs a supported image extension")
        destination = root / (hashlib.sha256(content).hexdigest() + suffix)
        root.mkdir(parents=True, exist_ok=True)
        if not destination.is_file() or destination.read_bytes() != content:
            destination.write_bytes(content)
        owner[key] = str(destination)
    result = Brush()
    result.load_dict(data)
    return result


class Journal:
    def __init__(self):
        self.nodes, self.heads, self.states = {}, {}, {}

    @staticmethod
    def key(owner, target):
        return owner.pid + ":" + target

    def remember(self, serial):
        self.states[serial] = dict(self.heads)

    def restore(self, serial):
        self.heads = dict(self.states.get(serial, {}))

    def invalidate(self, owner, target):
        self.heads.pop(self.key(owner, target), None)

    def checkpoint(self, engine, owner, target, textures, reason, operation=None):
        key = self.key(owner, target)
        pixels = {}
        for channel, texture in textures.items():
            if texture.dtype == "f2":
                # Half-float storage reads back exactly; skip the float32 round trip.
                raw = engine.gpu.read_bytes(texture, "f2")
                shape = [texture.size[1], texture.size[0], texture.components]
            else:
                values = engine.gpu.read(texture).astype("float16")
                raw, shape = values.tobytes(), list(values.shape)
            pixels[channel] = {"shape": shape, "data": _compress(raw, 2 * shape[2])}
        uid = uuid.uuid4().hex
        self.nodes[uid] = {"parent": self.heads.get(key), "key": key, "kind": "checkpoint", "reason": reason,
                           "pixels": pixels, "operation": operation}
        self.heads[key] = uid
        return uid

    def begin(self, engine, stroke, owner):
        if stroke.target == "quick":
            return
        key = self.key(owner, stroke.target)
        textures = dict(stroke.textures) if stroke.target == "layer" else {"mask": stroke.textures}
        if key not in self.heads:
            self.checkpoint(engine, owner, stroke.target, textures, "Legacy/imported or externally edited raster base")
        stroke.journal_key = key
        stroke.mesh_revision = mesh_revision(engine.mesh)
        stroke.color_identity = engine.color.cache_id
        stroke.set_pid = engine.ts.pid

    def finish(self, engine, stroke, owner):
        key = getattr(stroke, "journal_key", None)
        if key is None:
            return
        operation = {"version": VERSION, "brush": stroke.brush.to_dict(), "seed": stroke.seed,
                     "coordinate_space": "uv" if stroke.view.uv_mapping is not None else "surface",
                     "mesh_revision": stroke.mesh_revision, "color_identity": stroke.color_identity,
                     "set_pid": stroke.set_pid, "target": stroke.target, "views": stroke.recorded_views,
                     "samples": stroke.recorded_samples, "dabs": stroke.recorded_dabs,
                     "source_revision": self.heads.get(key), "clone_offset": stroke.clone_offset.tolist()}
        reason = ("Clone/smudge result and source revision retained as raster checkpoint" if stroke.direct else
                  "Quick-mask dependency retained as raster checkpoint" if stroke.quick is not None else
                  "Baked-map projection dependency retained as raster checkpoint" if any(
                      str(path).startswith("bake:") for path in stroke.brush.proj_maps.values()) else None)
        if reason:
            textures = dict(stroke.textures) if stroke.target == "layer" else {"mask": stroke.textures}
            self.checkpoint(engine, owner, stroke.target, textures, reason, operation)
        else:
            uid = uuid.uuid4().hex
            self.nodes[uid] = {"parent": self.heads.get(key), "key": key, "kind": "stroke", "operation": operation}
            self.heads[key] = uid

    def chain(self, key):
        nodes, uid, seen = [], self.heads.get(key), set()
        while uid:
            if uid in seen or uid not in self.nodes:
                raise ValueError("Invalid journal ancestry")
            seen.add(uid)
            node = self.nodes[uid]
            if node["key"] != key:
                raise ValueError("Journal target changed within a chain")
            nodes.append(node)
            if node["kind"] == "checkpoint":
                break
            uid = node.get("parent")
        return list(reversed(nodes))

    def snapshot(self, arrays):
        reachable = set()
        for head in self.heads.values():
            while head and head not in reachable:
                reachable.add(head)
                head = self.nodes[head].get("parent")
        # Redo history is session-only. Persist only the active native branches.
        nodes = {uid: tree_copy(self.nodes[uid]) for uid in self.nodes if uid in reachable}
        for uid, node in nodes.items():
            for channel, pixels in node.get("pixels", {}).items():
                name = "journal_" + uid + "_" + channel
                arrays[name] = np.frombuffer(pixels.pop("data"), np.uint8)
                pixels["array"] = name
        return {"version": VERSION, "nodes": nodes, "heads": dict(self.heads)}

    @classmethod
    def load(cls, meta, arrays, check_only=False, operations_validated=False):
        """Validate and build a journal. `check_only` skips the deep copy for callers
        that discard the result: its nodes then share operations with `meta`.
        `operations_validated` skips re-checking operation provenance that the
        caller already validated in this same metadata (a project just read by
        projectio.read_archive); structure, checkpoints and ancestry are still checked."""
        result = cls()
        if not meta:
            return result
        if meta.get("version") != VERSION or not isinstance(meta.get("nodes"), dict) or not isinstance(meta.get("heads"), dict):
            raise ValueError("Unsupported native paint journal")
        if check_only:
            nodes = {uid: dict(node, pixels={k: dict(v) for k, v in node.get("pixels", {}).items()})
                     if isinstance(node, dict) and isinstance(node.get("pixels", {}), dict) else node
                     for uid, node in meta["nodes"].items()}
        else:
            nodes = tree_copy(meta["nodes"])
        result.nodes, result.heads = nodes, dict(meta["heads"])
        checkpoints = []
        for uid, node in result.nodes.items():
            if node.get("kind") not in ("checkpoint", "stroke") or not isinstance(node.get("key"), str):
                raise ValueError("Invalid native paint node")
            if node.get("operation") is not None:
                if not operations_validated:
                    validate_operation(node["operation"])
            elif node["kind"] == "stroke":
                raise ValueError("Native stroke has no operation")
            for channel, pixels in node.get("pixels", {}).items():
                if channel not in ("C", "R", "M", "H", "N", "E", "O", "mask") and not is_user(channel):
                    raise ValueError("Invalid checkpoint channel")
                shape = pixels.get("shape")
                if (not isinstance(shape, list) or len(shape) != 3 or any(type(n) is not int or n < 1 for n in shape)
                        or max(shape[:2]) > 32768 or shape[2] > 4):
                    raise ValueError("Invalid paint checkpoint dimensions")
                pixels["data"] = arrays[pixels.pop("array")].tobytes()
                checkpoints.append(pixels)
        pmap(check_checkpoint, checkpoints)
        validated = set()
        for uid in result.nodes:
            seen, ancestor = set(), uid
            while ancestor:
                if ancestor in validated:
                    break
                if ancestor in seen or ancestor not in result.nodes:
                    raise ValueError("Invalid native journal ancestry")
                seen.add(ancestor)
                ancestor = result.nodes[ancestor].get("parent")
            validated.update(seen)
        for key in result.heads:
            result.chain(key)
        return result


def view_record(view):
    mapping = view.uv_mapping
    return {"vp": np.asarray(view.vp).tolist(), "size": list(view.size), "campos": np.asarray(view.campos).tolist(),
            "right": np.asarray(view.right).tolist(), "uv_mapping": None if mapping is None else
            {"size": list(mapping.size), "zoom": mapping.zoom, "center": list(mapping.center)}}
