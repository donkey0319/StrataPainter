"""MaterialTiles: layer duplication, previews, tile sequences, resizing and raster resets."""

import copy
import json
import os
import numpy as np
from ..tiles import TileAddress
from ..tilestore import TileStore
from ...stack.layers import Layer
from ...stack.channels import CHANNEL_DESCRIPTORS, BY_KEY
from ...stack.userchannels import descriptor
from .common import raster_name, snapshot_bytes, unscissored


class ManagementMixin:
    def duplicate_layer(self, layer):
        """Copy one subtree's definitions, backing and native replay atomically."""
        from ...stack.layers import bind_anchor_references, renew_persistent_ids
        e, ts = self.engine, self.ts
        found = e.find(layer, ts)
        if found is None:
            raise ValueError("Select a layer in this tiled material")
        target, index, parent = found
        # Resolve legacy anchor names on detached definitions, leaving the live
        # tree unchanged if validation or allocation fails.
        forest = [Layer.from_dict(root.to_dict()) for root in ts.layers]
        bind_anchor_references(forest)
        live_effects = {effect.pid: effect for root in ts.layers for item in root.walk()
                        for effect in item.effects + item.mask_effects}
        bindings = [(live_effects[effect.pid], copy.deepcopy(live_effects[effect.pid].params), copy.deepcopy(effect.params))
                    for root in forest for item in root.walk() for effect in item.mask_effects
                    if effect.kind == "anchor" and effect.params != live_effects[effect.pid].params]
        duplicate = next(item for root in forest for item in root.walk() if item.pid == layer.pid)
        objects = [obj for item in duplicate.walk() for obj in [item, *item.effects, *item.mask_effects]]
        old_ids = [obj.pid for obj in objects]
        renew_persistent_ids([duplicate])
        mapping = dict(zip(old_ids, [obj.pid for obj in objects]))
        duplicate.name = layer.name + " copy"
        before = self.snapshot()
        meta, arrays = copy.deepcopy(before[0]), dict(before[1])
        for backing in (meta["backing"], meta["base"]):
            for page in backing["pages"]:
                for record in list(page["textures"]):
                    owner, channel = record["name"].split(":", 1)
                    if owner not in mapping:
                        continue
                    copied = copy.deepcopy(record)
                    copied["name"] = raster_name(mapping[owner], channel)
                    copied["array"] = "duplicate_" + record["array"]
                    arrays[copied["array"]] = arrays[record["array"]]
                    page["textures"].append(copied)
        for operation in list(meta["operations"]):
            if operation["owner_pid"] in mapping:
                copied = copy.deepcopy(operation)
                copied["owner_pid"] = mapping[operation["owner_pid"]]
                meta["operations"].append(copied)
        for key in ("mask_defaults", "sequences"):
            for owner, value in list(meta[key].items()):
                if owner in mapping:
                    meta[key][mapping[owner]] = copy.deepcopy(value)
        entry = ("tile_stack", ts, e._tree(ts.layers), ts.selected, ts.focus,
                 e._edit_serial, before, snapshot_bytes(before) + len(json.dumps([old for _, old, _ in bindings])),
                 [(obj, old) for obj, old, _ in bindings])
        try:
            e._prepare(duplicate)
            self.replace(meta, arrays)
        except Exception:
            for item in duplicate.walk():
                e._release_layer(item, force=True)
            raise
        for obj, _, bound in bindings:
            obj.params = bound
        target.insert(index + 1, duplicate)
        ts.selected = e._root_index(duplicate, ts)
        ts.focus = duplicate if parent is not None else None
        e._push_undo(entry)
        e.dirty = True
        return duplicate

    def preview(self, address, channel=0, resolution=512):
        if self.preview_cache is None:
            from ..tilepreview import TilePreview
            self.preview_cache = TilePreview(self)
        return self.preview_cache.lease(address, channel, resolution)

    def cached_evaluation(self, address, resolution=None, refresh=True):
        if self.evaluation_cache is None:
            from ..tilecache import TileEvaluationCache
            self.evaluation_cache = TileEvaluationCache(self)
        return self.evaluation_cache.lease(address, resolution, refresh)

    def sequence_diagnostics(self):
        result = []
        for owner, channels in self.sequences.items():
            for channel, paths in channels.items():
                for address in self.addresses:
                    path = paths.get(str(address.udim))
                    if path is None or not os.path.isfile(path):
                        result.append({"owner_pid": owner, "channel": channel, "udim": address.udim,
                                       "path": path, "status": "unassigned" if path is None else "missing"})
        return result

    def assign_sequence(self, layer, channel, paths):
        """Explicit UDIM-to-file assignment; omissions remain visible diagnostics."""
        e = self.engine
        if not any(item is layer for item in e._walk(self.ts.layers)) or layer.kind != "fill" or (channel not in BY_KEY and channel not in e.user_channels):
            raise ValueError("Tile image sequences require this material's fill layer and a valid channel")
        assigned = None
        if paths is not None:
            if not isinstance(paths, dict):
                raise ValueError("Assign an explicit dictionary of integer UDIM numbers to image paths")
            assigned = {}
            for udim, path in paths.items():
                address = TileAddress.from_udim(udim)
                if address not in self.layout.pages or not isinstance(path, (str, os.PathLike)) or not os.fspath(path):
                    raise ValueError("Tile image assignment needs a covered address and an image path")
                path = os.path.abspath(os.path.expanduser(os.fspath(path)))
                if os.path.isfile(path):
                    e.resources.texture(path, descriptor(channel).resource_kind)
                assigned[str(udim)] = path
        before = self.snapshot()
        channels = self.sequences.setdefault(layer.pid, {})
        if assigned is None:
            channels.pop(channel, None)
            if not channels:
                self.sequences.pop(layer.pid, None)
        else:
            channels[channel] = assigned
        e._push_undo(("tile_pixels", self.ts, before, [(item, item.has_mask) for item in e._walk(self.ts.layers)],
                      e._edit_serial, snapshot_bytes(before)))
        e.dirty = True
        return self.sequence_diagnostics()

    def resized(self, resolution, addresses=None):
        with unscissored(self.engine):
            return self._resized(resolution, addresses)

    def _resized(self, resolution, addresses=None):
        """Stage from immutable imported pixels, then replay the global dab stream."""
        from ...stack.userchannels import validate_resolution
        validate_resolution(self.engine.user_channels, resolution)
        addresses = self.addresses if addresses is None else tuple(addresses)
        if any(address not in self.layout.pages for address in addresses):
            raise ValueError("Tile does not belong to this material")
        staged = type(self)(self.engine, self.ts, self.store.limit)
        staged.res = resolution
        staged.mask_defaults = dict(self.mask_defaults)
        staged.sequences = copy.deepcopy(self.sequences)
        try:
            meta, arrays = self.base.snapshot()
            staged.base.close()
            staged.base = TileStore.from_snapshot(self.engine.gpu, self.store.limit, meta, arrays,
                                                  forget=self.engine.painter.forget_textures)
            for set_pid, address in self.base.pages:
                if address not in addresses:
                    continue
                with staged.base.lease(set_pid, address) as source, staged.store.lease(set_pid, address) as target:
                    for name, texture in source.items():
                        output = target.texture(name, (resolution, resolution), texture.components, texture.dtype)
                        self.engine.gpu.blit(texture, output)
                staged.base.evict(set_pid, address)
                staged.store.evict(set_pid, address)
            operations = list(self.operations)
            active = getattr(self.engine, "_tile_stroke", None)
            if active is not None and active.material is self and active.changed:
                operations.append(active.operation)
            for operation in operations:
                staged._apply_operation(operation, addresses=addresses)
            staged.operations = copy.deepcopy(operations)
            return staged
        except Exception:
            staged.close()
            raise

    def reset_raster(self, owner, mask=False, value=0.):
        """Replace this owner's tile raster/base without allocating GPU textures."""
        e = self.engine
        if mask and (not isinstance(value, (int, float)) or not np.isfinite(value) or not 0 <= value <= 1):
            raise ValueError("Mask fill must be finite and between zero and one")
        before = self.snapshot()
        meta, arrays = copy.deepcopy(before[0]), before[1]
        flags = [(layer, layer.has_mask) for layer in e._walk(self.ts.layers)]
        names = {raster_name(owner.pid, "mask")} if mask else {raster_name(owner.pid, channel.key) for channel in list(CHANNEL_DESCRIPTORS) + [descriptor(key) for key in e.user_channels]}
        target = "mask" if mask else "layer"
        changed = False
        for backing in (meta["backing"], meta["base"]):
            for page in backing["pages"]:
                kept = [texture for texture in page["textures"] if texture["name"] not in names]
                changed |= len(kept) != len(page["textures"])
                page["textures"] = kept
        operations = [operation for operation in meta["operations"]
                      if operation["owner_pid"] != owner.pid or operation["target"] != target]
        changed |= len(operations) != len(meta["operations"])
        meta["operations"] = operations
        if mask:
            meta["mask_defaults"][owner.pid] = float(value)
            changed = True
        if not changed:
            return False
        self.replace(meta, arrays)
        if mask and isinstance(owner, Layer):
            owner.has_mask = True
        e._push_undo(("tile_pixels", self.ts, before, flags, e._edit_serial, snapshot_bytes(before)))
        e.dirty = True
        return True
