"""Engine: undoable property edits (begin_edit / set_properties / commit_edit)."""
from __future__ import annotations

import copy
import os
from dataclasses import is_dataclass
from ..stack.layers import Brush, Layer, Effect, Projection, bind_anchor_references
from ..stack.channels import BY_KEY, N_CH
from ..project.transactions import EditTransaction, capture_properties, properties_equal
from ..material.materials import projection_changes, channel_settings


class EditMixin:
    @staticmethod
    def _property_contains(root, target, seen=None):
        if root is target:
            return True
        seen = set() if seen is None else seen
        if id(root) in seen:
            return False
        seen.add(id(root))
        if is_dataclass(root):
            return any(EditMixin._property_contains(getattr(root, name), target, seen)
                       for name in root.__dataclass_fields__
                       if name not in ("tex", "mask_tex", "uid", "pid", "children"))
        if isinstance(root, dict):
            return any(EditMixin._property_contains(value, target, seen) for value in root.values())
        if isinstance(root, (list, tuple)):
            return any(EditMixin._property_contains(value, target, seen) for value in root)
        return False

    def _property_owners(self, targets):
        owners = []
        for layer in self.all_layers_all_sets():
            if any(self._property_contains(layer, target) for target in targets):
                owners.append(layer)
        return owners

    def _validate_edit_target(self, target):
        if target is self or any(target is ts or target is ts.bake_settings for ts in self.sets):
            return
        if isinstance(target, Brush) or not self._property_owners([target]):
            raise ValueError("Property target does not belong to the open document")

    def _invalidate_properties(self, targets, owners=None):
        owners = self._property_owners(targets) if owners is None else owners
        for ts in self.sets:
            if any(target is self or target is ts or target is ts.bake_settings for target in targets):
                ts.dirty = True
                ts.paint_dirty = False
                if ts.comp is not None:
                    ts.comp.invalidate_cache()
                continue
            # Only the owners' top-level stacks changed: everything below the lowest
            # one composites exactly as before, so its accumulator snapshot stays valid.
            # (Anchors, which read lower layers, disable resuming inside composite().)
            roots = [i for i, top in enumerate(ts.layers)
                     if any(layer is owner for layer in top.walk() for owner in owners)]
            if roots:
                if ts.paint_dirty:
                    ts.dirty = True       # the pending stroke's root is not tracked here
                else:
                    ts.mark_dirty_from(roots[0])
                ts.paint_dirty = False

    def begin_edit(self, targets=None, label="Edit"):
        """Begin a continuous metadata edit. Commit once or cancel without history."""
        if self.edit_active:
            raise RuntimeError("An edit is already active; commit or cancel it first")
        self._finish_stroke()
        for ts in self.sets:
            bind_anchor_references(ts.layers)
        transaction = EditTransaction(label)
        if targets is not None:
            values = targets if isinstance(targets, (list, tuple)) else [targets]
            for target in values:
                self._validate_edit_target(target)
                transaction.touch(target)
        self._edit_before_serial = self._edit_serial
        self._edit_transaction = transaction
        return transaction

    def set_properties(self, target, **changes):
        """Undoable property assignment; joins an active continuous/multitarget edit."""
        self._validate_edit_target(target)
        if target is self and "export_settings" in changes:
            from ..output.exportsettings import validate as validate_export_settings
            changes["export_settings"] = validate_export_settings(changes["export_settings"])
        from ..stack.userchannels import validate as validate_channels, layer_values
        if target is self and ("user_channels" in changes or "shader_workflow" in changes):
            definitions = changes.get("user_channels", self.user_channels)
            workflow = changes.get("shader_workflow", self.shader_workflow)
            validate_channels(definitions, workflow)
            from ..stack.userchannels import validate_resolution
            for ts in self.sets:validate_resolution(definitions, ts.res)
            for layer in self.all_layers_all_sets():
                layer_values(layer.user_channels, definitions)
            if workflow["displacement_meters"]:
                from ..geometry.uvprep import meters_per_project_unit
                meters_per_project_unit(self.mesh)
                if any(ts.tiles is not None for ts in self.sets):
                    raise ValueError("Vertex displacement currently requires a single-tile material")
        if isinstance(target, Layer) and "user_channels" in changes:
            layer_values(changes["user_channels"], self.user_channels)
        if isinstance(target, Effect) and "params" in changes and changes["params"].get("user_channel"):
            if target.kind not in ("invert", "levels", "blur", "brightness_contrast", "graph"):
                raise ValueError("Unsupported scalar content effect")
            if changes["params"]["user_channel"] not in self.user_channels:
                raise ValueError("Effect references an undeclared user channel")
        if isinstance(target, Projection):
            changes = projection_changes(changes)
        elif isinstance(target, Layer) and "proj" in changes:
            value = changes["proj"]
            values = ({name: getattr(value, name) for name in Projection.__dataclass_fields__}
                      if isinstance(value, Projection) else value)
            if not isinstance(values, dict):
                raise ValueError("Expected projection property mapping")
            changes["proj"] = projection_changes(values)
        if isinstance(target,Layer) and "authored" in changes and changes["authored"] is not None:
            from ..stack.authored import validate
            if target.kind!="fill":raise ValueError("Authored objects require a fill-material layer")
            for ts in self.sets:
                if any(item is target for item in self._walk(ts.layers)):validate(changes["authored"],self.mesh,ts.tri_ids)
            if changes["authored"]["kind"]=="text" or changes["authored"].get("font"):
                from ..stack.authored import font_atlas
                font_atlas(changes["authored"],min(256,self.res))
            elif changes["authored"].get("alpha") and changes["authored"].get("alpha")!=(target.authored or {}).get("alpha"):
                self.resources.alpha(changes["authored"]["alpha"])
        if isinstance(target, Effect) and target.kind == "graph" and "params" in changes:
            from ..stack.graphs import validate
            validate(changes["params"].get("graph"))
            if type(changes["params"].get("channel", 0)) is not int or not 0 <= changes["params"].get("channel", 0) < N_CH:
                raise ValueError("Native graph content requires one channel")
        if isinstance(target,Projection):
            mode=changes.get("mode",target.mode);decal=changes.get("decal",target.decal)
            if decal and mode not in (0,2):raise ValueError("Decal placement requires UV or planar mapping")
            if mode not in (0,2) and any(layer.authored and layer.authored["kind"]=="text" and layer.proj is target for layer in self.all_layers_all_sets()):raise ValueError("Text placement requires UV or planar mapping")
        implicit = not self.edit_active
        if implicit:
            self.begin_edit(label="Edit " + type(target).__name__)
        try:
            changed = self._edit_transaction.apply(target, changes)
            if changed:
                self._invalidate_properties([target])
            if implicit:
                self.commit_edit()
            return changed
        except Exception:
            if implicit:
                self.cancel_edit()
            raise

    def set_property(self, target, name, value):
        return self.set_properties(target, **{name: value})

    def assign_fill_map(self, layer, key, path_or_none):
        """Assign and enable a decoded bitmap as one reversible document edit."""
        self._validate_edit_target(layer)
        if not isinstance(layer, Layer) or layer.kind != "fill":
            raise ValueError("Bitmap slots belong to fill layers")
        if key in self.user_channels:
            path = None if path_or_none in (None, "") else os.path.abspath(os.path.expanduser(os.fspath(path_or_none)))
            if path is not None:self.resources.texture(path, "data")
            maps = dict(layer.maps)
            settings = copy.deepcopy(layer.user_channels)
            if path is None:
                maps.pop(key, None)
            else:
                maps[key] = path
                settings[key] = dict(settings.get(key, {"value":self.user_channels[key]["default"],"blend":-1,"opacity":1.}), enabled=True)
            return self.set_properties(layer, maps=maps, user_channels=settings)
        if not isinstance(key, str) or key not in BY_KEY:
            raise ValueError("Unknown material channel: " + str(key))
        path = None if path_or_none in (None, "") else os.path.abspath(os.path.expanduser(os.fspath(path_or_none)))
        enabled = list(layer.enabled)
        if ((path is not None and (layer.maps or {}).get(key) == path and enabled[BY_KEY[key].index]) or
                (path is None and key not in (layer.maps or {}))):
            return False
        if path is not None:
            # Decode and upload before recording history, so unreadable images and
            # allocation errors leave the existing bitmap and redo branch intact.
            self.resources.texture(path, BY_KEY[key].resource_kind)
        maps = dict(layer.maps or {})
        if path is None:
            maps.pop(key, None)
        else:
            maps[key] = path
            enabled[BY_KEY[key].index] = True
        return self.set_properties(layer, maps=maps, enabled=enabled)

    def set_projection(self, layer, **changes):
        """Undoable numeric/direct-manipulation edit of a fill projection."""
        self._validate_edit_target(layer)
        if not isinstance(layer, Layer) or layer.kind != "fill":
            raise ValueError("Projection editing requires a fill layer")
        return self.set_properties(layer.proj, **projection_changes(changes))

    def set_channel_settings(self, layer, key, blend=None, opacity=None):
        """Set one channel's overrides while preserving the remaining channels."""
        self._validate_edit_target(layer)
        if isinstance(layer, Layer) and key in self.user_channels:
            values = {name:value for name,value in (("blend",blend),("opacity",opacity)) if value is not None}
            return self.set_user_channel(key, layer, **values)
        if not isinstance(layer, Layer) or key not in BY_KEY:
            raise ValueError("Expected a document layer and existing channel")
        values = channel_settings(blend, opacity)
        changes = {}
        if "blend" in values:
            modes = list(layer.chan_blend)
            modes[BY_KEY[key].index] = values["blend"]
            changes["chan_blend"] = modes
        if "opacity" in values:
            opacities = list(layer.chan_opacity)
            opacities[BY_KEY[key].index] = values["opacity"]
            changes["chan_opacity"] = opacities
        return self.set_properties(layer, **changes)

    def commit_edit(self):
        transaction = self._edit_transaction
        if transaction is None:
            return False
        self._edit_transaction = None
        if not transaction.changed:
            return False
        states = [(target, state) for target, state in transaction.before_states
                  if not properties_equal(state, capture_properties(target))]
        owners = self._property_owners([target for target, _ in states])
        self._push_undo(("properties", states, self._edit_before_serial, transaction.label, owners))
        self._invalidate_properties([target for target, _ in states], owners)
        return True

    def cancel_edit(self):
        transaction = self._edit_transaction
        if transaction is None:
            return False
        self._edit_transaction = None
        transaction.cancel()
        self._invalidate_properties([target for target, _ in transaction.before_states])
        return True
