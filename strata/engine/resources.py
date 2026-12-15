"""Engine: project resource state and relinking."""
from __future__ import annotations

import hashlib
import copy
import os
from types import SimpleNamespace
import moderngl
from ..geometry.mesh import load_high_poly
from ..render.renderer import Renderer
from ..geometry import meshmap
from ..project import projectio


class ResourcesMixin:
    def _resource_state(self):
        """Owned undo snapshot; only the environment needs a private GPU copy."""
        texture = self.renderer.env_tex
        saved_texture = self.gpu.clone(texture) if texture is not None else None
        if saved_texture is not None:
            saved_texture.repeat_x, saved_texture.repeat_y = True, False
            saved_texture.build_mipmaps()
            saved_texture.filter = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR)
        layers = list(self.all_layers_all_sets())
        return {"layers": [(lay, dict(lay.maps)) for lay in layers],
                "effects": [(effect, effect.params.get("map")) for lay in layers
                            for effect in lay.effects + lay.mask_effects if effect.kind in ("fill", "distort", "tiles")],
                "sets": [(ts, list(ts.bake_settings.high_poly)) for ts in self.sets],
                "mesh_maps": [(ts, copy.deepcopy(ts.bake_settings.external_maps)) for ts in self.sets],
                "cages": [(ts, ts.bake_settings.cage_path, ts.bake_settings.cage_hash) for ts in self.sets],
                "tile_sequences": [(ts, copy.deepcopy(ts.tiles.sequences)) for ts in self.sets if ts.tiles is not None],
                "brush": {"alpha": self.brush.alpha, "stencil": self.brush.stencil,
                          "maps": dict(self.brush.maps),
                          "proj_maps": dict(self.brush.proj_maps)},
                "authored": [(layer,copy.deepcopy(layer.authored)) for layer in layers if layer.authored is not None],
                "import_state": copy.deepcopy(self.import_state),
                "records": copy.deepcopy(self.project_resources),
                "diagnostics": copy.deepcopy(self.project_diagnostics),
                "env_path": self.renderer.env_path, "env_tex": saved_texture}

    def _restore_resource_state(self, state):
        for layer, maps in state["layers"]:
            layer.maps = dict(maps)
        for effect, path in state["effects"]:
            if path is None:
                effect.params.pop("map", None)
            else:
                effect.params["map"] = path
        for ts, paths in state["sets"]:
            ts.bake_settings.high_poly = list(paths)
        for ts, path, digest in state.get("cages", []):
            ts.bake_settings.cage_path, ts.bake_settings.cage_hash = path, digest
        for ts, maps in state.get("mesh_maps", []):
            ts.bake_settings.external_maps = copy.deepcopy(maps)
        for ts, sequences in state.get("tile_sequences", []):
            ts.tiles.sequences = copy.deepcopy(sequences)
        self.brush.alpha, self.brush.stencil = state["brush"]["alpha"], state["brush"]["stencil"]
        self.brush.maps = dict(state["brush"].get("maps", {}))
        self.brush.proj_maps = dict(state["brush"]["proj_maps"])
        for layer,authored in state.get("authored",[]):layer.authored=copy.deepcopy(authored)
        self.import_state=copy.deepcopy(state.get("import_state",self.import_state))
        self.project_resources = copy.deepcopy(state["records"])
        self.project_diagnostics = copy.deepcopy(state["diagnostics"])
        if self.renderer.env_tex is not None:
            self.renderer.env_tex.release()
        self.renderer.env_path, self.renderer.env_tex = state["env_path"], state["env_tex"]
        self.resources.release()
        self.high_meshes, self._high_hashes = {}, {}
        self._invalidate_properties([self])

    def relink_resources(self, mapping):
        """Validate replacements first, then update known project paths and mark modified.

        Keys can be resource IDs, original source paths or current resolved paths.
        Existing saved bakes are retained; rebaking remains an explicit operation.
        """
        self.commit_edit()
        replacements = {}
        updates = []
        matched_records = []
        unmatched = set(mapping)
        for record in self.project_resources:
            matches = [k for k in (record["id"], record.get("source"), record.get("resolved")) if k in mapping]
            unmatched.difference_update(matches)
            replacement = mapping[matches[0]] if matches else None
            if replacement is None:
                continue
            target = os.path.abspath(os.path.expanduser(replacement))
            if not os.path.isfile(target):
                raise ValueError(f"Replacement resource does not exist: {target}")
            with open(target, "rb") as stream:
                digest = hashlib.sha256(stream.read()).hexdigest()
            if any(role not in ("high_poly", "cage", "font") for role in record.get("roles", [])):
                from ..core.imageio import read_image
                read_image(target)  # decode before changing any references
            if "high_poly" in record.get("roles", []):
                load_high_poly(target, self.mesh)
            if "font" in record.get("roles",[]):
                from PIL import ImageFont
                ImageFont.truetype(target,16)
            if "cage" in record.get("roles", []):
                from ..geometry.mesh import load_mesh
                from ..bake.bakecontrol import validate_cage
                validate_cage(self.mesh, load_mesh(target, xform=self.mesh.extra.get("xform") or ([0., 0., 0.], 1.),
                                                   light=True, require_uvs=False))
            if "mesh_map" in record.get("roles", []):
                for ts in self.sets:
                    for key, item in ts.bake_settings.external_maps.items():
                        if item["path"] == record.get("resolved"):
                            meshmap.read_map(target, key, ts.res, item["interpretation"])
            proposed = dict(record, id=digest, resolved=target, source=target, sha256=digest,
                            status="available", embedded=False, member=None, size=os.path.getsize(target))
            matched_records.append(record)
            if proposed == record:
                continue
            replacements[record["resolved"]] = target
            updates.append((record, target, proposed))
        if unmatched:
            raise ValueError("Unknown project resource: " + ", ".join(map(str, unmatched)))
        if not updates:
            return [dict(record) for record in matched_records]
        environment = None
        if self.renderer.env_path in replacements:
            environment = SimpleNamespace(gpu=self.gpu, env_path=None, env_tex=None, pipeline=self.color)
            Renderer.load_environment(environment, replacements[self.renderer.env_path])
        try:
            before = self._resource_state()
        except Exception:
            if environment is not None and environment.env_tex is not None:
                environment.env_tex.release()
            raise
        self._push_undo(("resources", before, self._edit_serial, "Relink resources"))
        def rewrite_layer(layer):
            layer.maps = {k: replacements.get(v, v) for k, v in layer.maps.items()}
            for effect in layer.effects + layer.mask_effects:
                if effect.kind in ("fill", "distort", "tiles") and effect.params.get("map") in replacements:
                    effect.params["map"] = replacements[effect.params["map"]]
        for layer in self.all_layers_all_sets():
            rewrite_layer(layer)
            if layer.authored:
                for key in ("font","alpha","start_image","end_image","corner_image"):
                    if layer.authored.get(key) in replacements:layer.authored[key]=replacements[layer.authored[key]]
        for ts in self.sets:
            ts.bake_settings.high_poly = [replacements.get(p, p) for p in ts.bake_settings.high_poly]
            if ts.bake_settings.cage_path in replacements:
                ts.bake_settings.cage_path = replacements[ts.bake_settings.cage_path]
                with open(ts.bake_settings.cage_path, "rb") as source:
                    ts.bake_settings.cage_hash = hashlib.sha256(source.read()).hexdigest()
            if ts.tiles is not None:
                for channels in ts.tiles.sequences.values():
                    for paths in channels.values():
                        for udim, path in paths.items():
                            paths[udim] = replacements.get(path, path)
            for record in ts.bake_settings.external_maps.values():
                record["path"] = replacements.get(record["path"], record["path"])
        for owner,key,_ in projectio.resource_slots({"imports":{"continuation":self.import_state}}):
            owner[key]=replacements.get(owner[key],owner[key])
        for attr in ("alpha", "stencil"):
            setattr(self.brush, attr, replacements.get(getattr(self.brush, attr), getattr(self.brush, attr)))
        self.brush.maps = {k: replacements.get(v, v) for k, v in self.brush.maps.items()}
        self.brush.proj_maps = {k: replacements.get(v, v) for k, v in self.brush.proj_maps.items()}
        if environment is not None:
            if self.renderer.env_tex is not None:
                self.renderer.env_tex.release()
            self.renderer.env_path, self.renderer.env_tex = environment.env_path, environment.env_tex
        ids = {r["id"] for r, _, _ in updates}
        for record, target, proposed in updates:
            record.update(proposed)
        self.resources.release()
        self.high_meshes = {}
        self._high_hashes = {}
        self.project_diagnostics = [d for d in self.project_diagnostics if d.get("resource_id") not in ids]
        self.dirty = True
        self._invalidate_properties([self])
        return [dict(record) for record in matched_records]

    def all_layers_all_sets(self):
        seen = set()
        for ts in self.sets:
            for layer in self._walk(ts.layers):
                if id(layer) not in seen:
                    seen.add(id(layer))
                    yield layer
