"""Engine: layer, mask and effect operations."""
from __future__ import annotations

from ..stack.layers import (Layer, MaskGen, Effect, group as make_group,
                     MASK_EFFECTS, CONTENT_EFFECTS, bind_anchor_references, renew_persistent_ids)
from ..stack.channels import BY_KEY, N_CH
from ..material.presets import SMART_MATERIALS
from ..paint.paintstore import PaintTextures


class LayerOpsMixin:
    # ------------------------------------------------------------------ layer operations
    def add_layer(self, kind="paint", name=None, layer: Layer | None = None, index=None, record=True,
                  parent: Layer | None = None):
        """Insert a new (or given) layer. index counts within `parent`'s children (or the top level)."""
        if layer is not None:
            from ..stack.authored import validate
            from ..stack.userchannels import layer_values
            for item in layer.walk():
                layer_values(item.user_channels, self.user_channels)
                if item.authored is not None:validate(item.authored,self.mesh,self.ts.tri_ids)
        if record:
            self._push_undo(self._snapshot_stack())
        if layer is None:
            default = {"paint": "Paint layer", "fill": "Fill layer", "group": "Folder"}.get(kind, "Layer")
            layer = make_group(name or default) if kind == "group" else Layer(name=name or default, kind=kind)
            if kind == "group":
                layer.enabled = [True] * N_CH
        self._prepare(layer)
        target = parent.children if parent is not None else self.ts.layers
        idx = len(target) if index is None else index
        target.insert(idx, layer)
        if parent is None:
            self.ts.selected, self.ts.focus = idx, None
        else:
            self.select(layer)
        self.dirty = True
        return layer

    def add_fill_layer(self, name="Fill layer", material=None, maps=None, **kw) -> Layer:
        """Fill layer with optional per-channel image maps {"C": path, "R": path, ...}."""
        lay = Layer(name=name, kind="fill", maps=dict(maps or {}), **kw)
        if material:
            from ..material.presets import MATERIALS
            col, r, m = MATERIALS[material]
            lay.color, lay.rough, lay.metal = list(col), r, m
        if maps:
            for k in maps:
                if k in BY_KEY:
                    lay.enabled[BY_KEY[k].index] = True
                elif k in self.user_channels:
                    lay.user_channels[k] = {"value":self.user_channels[k]["default"],"enabled":True,"blend":-1,"opacity":1.}
        return self.add_layer(layer=lay)

    def add_smart_material(self, name: str, as_group=False, index=None, parent=None):
        if name in ("Painted Steel Damage","Paintable Hole"):
            if self.ts.tiles is not None:
                raise ValueError("Damage paint requires a single tile")
            layers = SMART_MATERIALS[name]()
            source = next(l for l in layers if any(f.kind=="paint" for f in l.mask_effects))
            paint = next(f for f in source.mask_effects if f.kind=="paint")
            source.raster_res = self.res
            paint.tex = self.gpu.texture((self.res,self.res),1)
            self.gpu.fill(paint.tex,(0.,)*4)
            group = make_group(name, children=layers)
            group.enabled = [True]*N_CH
            self.add_layer(layer=group,index=index,parent=parent)
            self.select(source)
            self.set_mask_paint_target(paint)
            return group
        self._push_undo(self._snapshot_stack())
        # land under a selected paint layer, so the user's painting stays on top
        sel = self.ts.layers[self.selected] if 0 <= self.selected < len(self.ts.layers) else None
        idx = 0 if sel is None else (self.selected if sel.kind == "paint" else self.selected + 1)
        new = SMART_MATERIALS[name]()
        if as_group:
            grp = make_group(name, children=new)
            grp.enabled = [True] * N_CH
            self.add_layer(layer=grp, index=idx, record=False)
        else:
            for i, lay in enumerate(new):
                self.add_layer(layer=lay, index=idx + i, record=False)
        if sel is not None and sel.kind == "paint":
            self.ts.selected = self.ts.layers.index(sel)   # keep painting where you were

    def delete_layer(self, idx=None, layer: Layer | None = None):
        if layer is not None and self._root_index(layer) >= 0 and layer not in self.ts.layers:
            self._push_undo(self._snapshot_stack())
            lst, i, parent = self.find(layer, self.ts)
            lst.pop(i)
            self.ts.focus = parent
            self.dirty = True
            return
        if layer is not None:
            idx = self.ts.layers.index(layer)
        idx = self.selected if idx is None else idx
        if not (0 <= idx < len(self.layers)):
            return
        self._push_undo(self._snapshot_stack())
        self.layers.pop(idx)            # GPU data stays alive in the undo entry
        self.ts.selected = min(idx, len(self.layers) - 1)
        self.ts.focus = None
        self.dirty = True

    def clone_layers(self, layers):
        for layer in layers:
            self._require_legacy_rasters(layer)
        for ts in self.sets:
            bind_anchor_references(ts.layers)
        cloned = [Layer.from_dict(src.to_dict()) for src in layers]
        renew_persistent_ids(cloned)
        for src, dst in zip(layers, cloned):
            for s, d in zip(src.walk(), dst.walk()):
                if s.tex:
                    d.tex = PaintTextures(self.gpu, self.res, {k: (self.gpu.clone(t) if t.size == (self.res, self.res) else
                                 self.gpu.resample(t, (self.res, self.res))) for k, t in s.tex.items()})
                if s.mask_tex is not None:
                    d.mask_tex = (self.gpu.clone(s.mask_tex) if s.mask_tex.size == (self.res, self.res) else
                                  self.gpu.resample(s.mask_tex, (self.res, self.res)))
                for source, dest in zip(s.mask_effects, d.mask_effects):
                    if source.tex is not None:
                        dest.tex = (self.gpu.clone(source.tex) if source.tex.size == (self.res, self.res) else
                                    self.gpu.resample(source.tex, (self.res, self.res)))
                if d.raster_res is not None:
                    d.raster_res = self.res
        return cloned

    def _clone_layer(self, src: Layer) -> Layer:
        return self.clone_layers([src])[0]

    def duplicate_layer(self, idx=None, layer: Layer | None = None):
        if layer is None:
            idx = self.selected if idx is None else idx
            if not (0 <= idx < len(self.layers)):
                return
            layer = self.layers[idx]
        if self.ts.tiles is not None:
            self.commit_edit()
            self._finish_stroke()
            return self.ts.tiles.duplicate_layer(layer)
        lst, i, parent = self.find(layer, self.ts)
        lay = self._clone_layer(layer)
        lay.name = layer.name + " copy"
        return self.add_layer(layer=lay, index=i + 1, parent=parent)

    def move_layer(self, idx, delta):
        j = idx + delta
        if 0 <= idx < len(self.layers) and 0 <= j < len(self.layers):
            self._push_undo(self._snapshot_stack())
            self.layers[idx], self.layers[j] = self.layers[j], self.layers[idx]
            self.ts.selected, self.ts.focus = j, None
            self.dirty = True

    def move_layer_to(self, layer: Layer, parent: Layer | None, index: int | None = None):
        """Move a layer anywhere in the tree (into a group, out of it, reorder)."""
        if parent is not None and any(l is parent for l in layer.walk()):
            raise ValueError("can't move a group into itself")
        self._push_undo(self._snapshot_stack())
        lst, i, _ = self.find(layer, self.ts)
        lst.pop(i)
        target = parent.children if parent is not None else self.ts.layers
        target.insert(len(target) if index is None else min(index, len(target)), layer)
        self.select(layer)
        self.dirty = True

    def move_layers_to(self, layers, parent=None, index=None):
        """Move an ordered forest in one undo step; index refers to the original target list."""
        self._finish_stroke()
        self.commit_edit()
        active = self.all_layers()
        requested = {id(layer) for layer in layers}
        if any(identity not in {id(layer) for layer in active} for identity in requested):
            raise ValueError("Moved layers must belong to the active texture set")
        roots = [layer for layer in active if id(layer) in requested and not any(
            other is not layer and id(other) in requested and any(child is layer for child in other.walk())
            for other in active)]
        if not roots:
            return False
        if parent is not None and (not parent.is_group or not any(layer is parent for layer in active)):
            raise ValueError("Destination must be a folder in the active texture set")
        if parent is not None and any(any(child is parent for child in layer.walk()) for layer in roots):
            raise ValueError("A folder cannot be moved inside itself or a descendant")
        target = parent.children if parent is not None else self.layers
        if index is not None and (type(index) is not int or not 0 <= index <= len(target)):
            raise ValueError("Invalid layer insertion position")
        insertion = len(target) if index is None else index
        moved = {id(layer) for layer in roots}
        insertion -= sum(id(layer) in moved for layer in target[:insertion])
        lists = {id(target): (target, [layer for layer in target if id(layer) not in moved])}
        for layer in roots:
            source, _, _ = self.find(layer)
            lists[id(source)] = (source, [item for item in source if id(item) not in moved])
        replacement = lists[id(target)][1]
        replacement[insertion:insertion] = roots
        if all(len(original) == len(updated) and all(a is b for a, b in zip(original, updated))
               for original, updated in lists.values()):
            return False
        self._push_undo(self._snapshot_stack())
        for original, updated in lists.values():
            original[:] = updated
        self.select(roots[-1])
        self.dirty = True
        return True

    def group_layers(self, layers: list, name="Folder") -> Layer:
        """Wrap sibling layers in a new group placed where the topmost one was."""
        if not layers:
            return None
        self._push_undo(self._snapshot_stack())
        lst, _, parent = self.find(layers[0], self.ts)
        idxs = sorted(lst.index(l) for l in layers if l in lst)
        members = [lst[i] for i in idxs]
        for i in reversed(idxs):
            lst.pop(i)
        grp = make_group(name, children=members)
        grp.enabled = [True] * N_CH
        lst.insert(idxs[0], grp)
        if parent is None:
            self.ts.selected, self.ts.focus = idxs[0], None
        else:
            self.select(grp)
        self.dirty = True
        return grp

    def ungroup(self, grp: Layer):
        if not grp.is_group:
            return
        self._push_undo(self._snapshot_stack())
        lst, i, parent = self.find(grp, self.ts)
        lst.pop(i)
        for k, c in enumerate(grp.children):
            lst.insert(i + k, c)
        grp.children = []
        self.dirty = True

    def instance_layer(self, layer: Layer, ts_index: int, index=None):
        """Share a layer (or group) with another texture set: edits show up in both."""
        ts = self.sets[ts_index]
        from ..stack.authored import validate
        for item in layer.walk():
            if item.authored is not None:validate(item.authored,self.mesh,ts.tri_ids)
        self._require_legacy_rasters(layer)
        if ts.tiles is not None:
            raise ValueError("Cross-material layer instances are not integrated with material tiles yet")
        for item in layer.walk():
            textures = list((item.tex or {}).values()) + ([item.mask_tex] if item.mask_tex is not None else [])
            textures += [effect.tex for effect in item.mask_effects if effect.tex is not None]
            if item.raster_res is None and textures:
                item.raster_res = textures[0].size[0]
        if any(existing is layer for existing in self._walk(ts.layers)):
            return
        self._push_undo(self._snapshot_stack(ts))
        ts.layers.insert(len(ts.layers) if index is None else index, layer)
        ts.dirty = True

    def _material_tiles_for(self, owner):
        for ts in self.sets:
            if ts.tiles is not None and any(owner is layer or any(item is owner for item in layer.mask_effects + layer.effects)
                                            for layer in self._walk(ts.layers)):
                return ts.tiles
        return None

    def _require_legacy_rasters(self, owner):
        if self._material_tiles_for(owner) is not None:
            raise ValueError("This raster edit is not integrated with material tiles yet; tile pixels were preserved")

    def add_mask(self, value=1.0, idx=None, layer: Layer | None = None):
        lay = layer or (self.layer if idx is None else self.layers[idx])
        tiles = self._material_tiles_for(lay)
        if tiles is not None:
            self.commit_edit()
            self.end_stroke()
            return tiles.reset_raster(lay, mask=True, value=value)
        resolutions = {ts.res for ts in self.sets if any(item is lay for item in self._walk(ts.layers))}
        self.commit_edit()
        old = (lay.has_mask, lay.mask_tex)
        resolution = lay.raster_res or (self.res if self.res in resolutions else min(resolutions, default=self.res))
        texture = self.gpu.texture((resolution,) * 2, 1)
        self.gpu.fill(texture, (value, value, value, 1))
        self._push_undo(("mask", lay, old, self._edit_serial))
        lay.mask_tex = texture
        lay.raster_res = resolution
        lay.has_mask = True
        self._invalidate_properties([lay])

    def remove_mask(self, idx=None, layer: Layer | None = None):
        lay = layer or (self.layer if idx is None else self.layers[idx])
        self.set_property(lay, "has_mask", False)

    def fill_mask(self, value, idx=None, layer: Layer | None = None):
        lay = layer or (self.layer if idx is None else self.layers[idx])
        tiles = self._material_tiles_for(lay)
        if tiles is not None:
            self.commit_edit()
            self.end_stroke()
            return tiles.reset_raster(lay, mask=True, value=value)
        if lay.mask_tex is None:
            self.add_mask(value, layer=lay)
            return
        self._push_undo(("tex", lay, {"mask": self.gpu.clone(lay.mask_tex)}))
        self.gpu.fill(lay.mask_tex, (value, value, value, 1))
        self.dirty = True

    def clear_paint(self, idx=None, layer: Layer | None = None):
        lay = layer or (self.layer if idx is None else self.layers[idx])
        if lay.kind != "paint":
            return
        tiles = self._material_tiles_for(lay)
        if tiles is not None:
            self.commit_edit()
            self.end_stroke()
            return tiles.reset_raster(lay)
        if not len(lay.tex):
            return
        self._push_undo(("tex", lay, {k: self.gpu.clone(t) for k, t in lay.tex.items()}))
        for t in lay.tex.values():
            self.gpu.fill(t, (0, 0, 0, 0))
        self.dirty = True

    def set_geometry_mask(self, parts, layer: Layer | None = None):
        """Restrict a layer to mesh parts (list of part ids), or None for the whole mesh."""
        lay = layer or self.layer
        self.set_property(lay, "part_mask", None if parts is None else sorted(int(p) for p in parts))

    # ------------------------------------------------------------------ effects
    def add_effect(self, effect: str, layer: Layer | None = None, mask: bool | None = None, index=None,
                   blend=0, opacity=1.0, **params) -> Effect:
        """Add an effect to a layer's mask stack (mask=True) or content stack (mask=False).
        effect: one of layers.MASK_EFFECTS / CONTENT_EFFECTS. Generator params can be given as
        gen=MaskGen(...) or flat (kind=, level=, softness=, ...)."""
        kind = effect
        lay = layer or self.layer
        self._finish_stroke()
        if mask is None:
            mask = kind in MASK_EFFECTS and kind not in ("hsl", "brightness_contrast")
        if params.get("user_channel"):
            if mask or params["user_channel"] not in self.user_channels or kind not in ("invert", "levels", "blur", "brightness_contrast", "graph"):
                raise ValueError("User-channel effects require a declared scalar content target")
        if kind == "generator" and "gen" not in params:
            gen_fields = {k: params.pop(k) for k in list(params) if k in MaskGen.__dataclass_fields__}
            params["gen"] = MaskGen(**gen_fields) if gen_fields else MaskGen(kind=1)
        allowed = MASK_EFFECTS if mask else CONTENT_EFFECTS
        if kind not in allowed:
            raise ValueError(f"'{kind}' is not a {'mask' if mask else 'content'} effect")
        resolutions = {ts.res for ts in self.sets if any(item is lay for item in self._walk(ts.layers))}
        e = Effect(kind=kind, blend=blend, opacity=opacity, params=params)
        if kind == "paint":
            resolution = lay.raster_res or (self.res if self.res in resolutions else min(resolutions, default=self.res))
            e.tex = self.gpu.texture((resolution, resolution), 1)
            self.gpu.fill(e.tex, (float(e.params.get("initial", 0)),) * 4)
        self._push_undo(self._snapshot_stack())
        lst = lay.mask_effects if mask else lay.effects
        lst.insert(len(lst) if index is None else index, e)
        if kind == "paint":
            lay.raster_res = resolution
        self.dirty = True
        return e

    def copy_effect(self, effect, layer=None):
        lay = layer or self.layer
        for ts in self.sets:
            bind_anchor_references(ts.layers)
        stack = next((s for s in (lay.effects, lay.mask_effects) if any(e is effect for e in s)), None)
        if stack is None:
            raise ValueError("Effect does not belong to the layer")
        copied = Effect.from_dict(effect.to_dict())
        renew_persistent_ids(Layer("Copy", effects=[copied]))
        if effect.tex is not None:
            copied.tex = self.gpu.clone(effect.tex)
        self._push_undo(self._snapshot_stack())
        stack.insert(stack.index(effect) + 1, copied)
        self._invalidate_properties([lay])
        return copied

    def set_mask_paint_target(self, effect=None):
        self._finish_stroke()
        if effect is not None and (effect.kind != "paint" or not any(e is effect for e in self.layer.mask_effects)):
            raise ValueError("Select a paint effect on the active layer")
        self.mask_paint_target = effect
        self.brush.target = 1

    def active_mask_paint(self):
        effect = getattr(self, "mask_paint_target", None)
        return effect if self.layer and any(e is effect for e in self.layer.mask_effects) else None

    def fill_paint_effect(self, effect, value=0):
        self._validate_edit_target(effect)
        if effect.kind != "paint" or effect.tex is None:
            raise ValueError("Expected a mask paint effect")
        tiles = self._material_tiles_for(effect)
        if tiles is not None:
            self.commit_edit()
            self.end_stroke()
            return tiles.reset_raster(effect, mask=True, value=value)
        self._push_undo(("tex", effect, {"mask": self.gpu.clone(effect.tex)}))
        self.gpu.fill(effect.tex, (float(value),) * 4)
        self._invalidate_properties([effect])

    def remove_effect(self, effect: Effect, layer: Layer | None = None):
        self._finish_stroke()
        lay = layer or self.layer
        if not any(effect in lst for lst in (lay.effects, lay.mask_effects)):
            return
        self._push_undo(self._snapshot_stack())
        for lst in (lay.effects, lay.mask_effects):
            if effect in lst:
                lst.remove(effect)
        self.dirty = True

    def move_effect(self, effect: Effect, delta: int, layer: Layer | None = None):
        self._finish_stroke()
        lay = layer or self.layer
        for lst in (lay.effects, lay.mask_effects):
            if effect in lst:
                i = lst.index(effect)
                j = i + delta
                if 0 <= j < len(lst):
                    self._push_undo(self._snapshot_stack())
                    lst[i], lst[j] = lst[j], lst[i]
                    self.dirty = True
                return
