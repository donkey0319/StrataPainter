"""Engine: user channels, shader workflow and UDIM tile operations."""
from __future__ import annotations

import copy


class ChannelsMixin:
    @property
    def user_channels(self) -> dict:
        return self.resources.user_channels

    @user_channels.setter
    def user_channels(self, value: dict) -> None:
        self.resources.user_channels = value

    @property
    def shader_workflow(self) -> dict:
        return self.resources.shader_workflow

    @shader_workflow.setter
    def shader_workflow(self, value: dict) -> None:
        self.resources.shader_workflow = value

    def add_user_channel(self, name: str, default: float = 0., label: str | None = None) -> str:
        from ..stack.userchannels import validate
        key = name if name.startswith("user:") else "user:" + name
        if key in self.user_channels:
            raise ValueError("Channel already exists")
        definitions = dict(self.user_channels, **{key: {"label": label or key[5:], "default": default}})
        validate(definitions, self.shader_workflow)
        self.set_properties(self, user_channels=definitions)
        return key

    def set_user_channel(self, key, layer=None, **changes):
        from ..stack.userchannels import layer_values
        layer = layer or self.layer
        self._validate_edit_target(layer)
        if key not in self.user_channels:
            raise ValueError("Declare the user channel first")
        values = copy.deepcopy(layer.user_channels)
        setting = values.setdefault(key, {"value": self.user_channels[key]["default"], "enabled": True, "blend": -1, "opacity": 1.})
        setting.update(changes)
        layer_values(values, self.user_channels)
        return self.set_properties(layer, user_channels=values)

    def set_shader_workflow(self, **changes):
        value = dict(copy.deepcopy(self.shader_workflow), **changes)
        return self.set_properties(self, shader_workflow=value)

    def paint_user_channel(self, key=None, value=1.):
        from ..stack.userchannels import unit_value
        if key is not None and key not in self.user_channels:
            raise ValueError("Declare the user channel first")
        self.end_stroke()
        self.brush.user_channel, self.brush.user_value = key, unit_value(value)
        self.brush.target = 0
        if key is not None and self.layer is not None:
            self.set_user_channel(key, enabled=True)

    # ------------------------------------------------------------------ active texture set
    def enable_tiles(self, ts_index=None, resident_bytes=None):
        """Opt in a material to tiled raster ownership; UI dispatch is separate."""
        from ..udim.materialtiles import MaterialTiles
        if self.shader_workflow["displacement_meters"]:
            raise ValueError("Disable vertex displacement before enabling material tiles")
        self.commit_edit()
        self.end_stroke()
        ts = self.sets[self.active if ts_index is None else ts_index]
        if ts.tiles is not None:
            return ts.tiles
        if any(any(candidate is layer for candidate in self._walk(other.layers))
               for layer in self._walk(ts.layers) for other in self.sets if other is not ts):
            raise ValueError("Detach shared layer instances before enabling material tiles")
        staged = MaterialTiles(self, ts, resident_bytes)
        try:
            staged.import_legacy_base()
        except Exception:
            staged.close()
            raise
        ts.tiles = staged
        self.mark_modified()
        return staged

    def paint_tiles_uv(self, points, mapping, brush=None):
        """One undoable global-UV path, streamed through the active material's tiles."""
        if self.ts is None or self.ts.tiles is None:
            raise ValueError("Enable this material's tiles before painting a tiled UV path")
        self.commit_edit()
        self.end_stroke()
        return self.ts.tiles.paint_uv(points, mapping, brush)

    def evaluate_tile(self, address, ts_index=None, resolution=None):
        """Context manager yielding detached tile output; textures expire on exit."""
        from ..udim.tiles import TileAddress
        ts = self.sets[self.active if ts_index is None else ts_index]
        if ts.tiles is None:
            raise ValueError("Enable material tiles before evaluating a tile")
        return ts.tiles.evaluate(address if isinstance(address, TileAddress) else TileAddress(*address), resolution)

    def assign_tile_sequence(self, layer, channel, paths, ts_index=None):
        """Assign explicit UDIM/image paths; None removes the channel override."""
        ts = self.sets[self.active if ts_index is None else ts_index]
        if ts.tiles is None:
            raise ValueError("Enable material tiles before assigning an image sequence")
        self.commit_edit()
        self.end_stroke()
        return ts.tiles.assign_sequence(layer, channel, paths)
