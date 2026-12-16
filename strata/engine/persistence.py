"""Engine: save, load, autosave and project restore."""
from __future__ import annotations

import hashlib
import copy
import json
import os
from types import SimpleNamespace
import numpy as np
from ..bake.baker import BakeSet, BakeSettings
from ..stack.compositor import Compositor
from ..render.gpu import GPUMesh
from ..stack.layers import Brush, Layer, Projection, bind_anchor_references
from ..stack.channels import CHANNEL_DESCRIPTORS
from ..geometry.mesh import Mesh
from ..paint.painter import Painter
from ..render.renderer import Camera, Renderer
from ..project.resources import Resources, BUILTIN_ALPHAS
from ..geometry import meshmap
from ..core.color import ColorPipeline
from ..project.journal import Journal
from ..project import projectio
from .common import SAVE_VERSION, TextureSet

# Saved bake-cache array dtype per texture dtype (lossless, no conversion on reopen).
BAKE_ARRAY_DTYPES = {"f1": np.uint8, "f2": np.float16, "f4": np.float32}


class PersistenceMixin:
    # ------------------------------------------------------------------ save / load
    # ------------------------------------------------------------------ unsaved changes
    def _signature(self) -> str:
        """Fingerprint of everything a save writes that the user edits: texture sets, their
        resolution and bake settings, and every layer's settings (UI-only state such as which
        folders are expanded is ignored). Pixel edits are tracked by _edit_serial instead."""
        def strip(d):
            d.pop("expanded", None)
            d.pop("raster_res", None)
            for c in d.get("children", []):
                strip(c)
            return d
        state = {"mesh": id(self.mesh), "normal_strength": self.normal_strength,
                 "sets": [{"name": ts.name, "res": ts.res, "bake": ts.bake_settings.to_dict(),
                           "description": getattr(ts, "description", ""),
                           "layers": [strip(l.to_dict()) for l in ts.layers]} for ts in self.sets]}
        state["user_channels"] = self.user_channels
        state["shader_workflow"] = self.shader_workflow
        state["export_settings"] = self.export_settings
        if self.import_state:
            state["import_replay"]={k:v for k,v in self.import_state.items() if k!="tasks"}
        if self.color.managed:
            state["color"] = self.color.metadata()
        return hashlib.md5(json.dumps(state, sort_keys=True, default=str).encode()).hexdigest()

    def mark_saved(self):
        """Record the current state as saved (called by new_project, load and save)."""
        self._saved_serial = self._edit_serial
        self._saved_sig = self._signature() if self.mesh is not None else None

    def mark_modified(self):
        """Mark recovered/imported content as requiring a user save."""
        self._serial_counter = max(self._serial_counter, self._edit_serial, self._saved_serial) + 1
        self._edit_serial = self._serial_counter

    @property
    def modified(self) -> bool:
        """True when the project has changes since it was created, opened or last saved.
        Computed on demand (serialises the layer settings): call it when needed, not every frame."""
        if self.mesh is None or not self.sets:
            return False
        if self._stroke is not None or getattr(self, "_tile_stroke", None) is not None or self._edit_serial != self._saved_serial:
            return True
        return self._signature() != self._saved_sig

    def _project_snapshot(self, path, portable=False):
        if self.mesh is None or not self.sets:
            raise ValueError("There is no project to save")
        self._finish_stroke()
        for ts in self.sets:
            if ts.bake_settings.ray_correction_pid or ts.bake_settings.distance_correction_pid:
                ts.bake_settings.correction_hashes = self._current_correction_hashes(ts)
        arrays = {}
        m = self.mesh
        for k in ("positions", "normals", "uvs", "indices", "tangents", "curvature", "parts", "colors",
                  "tri_material"):
            arrays["mesh_" + k] = getattr(m, k)
        seen = {}
        sets = []

        def ser(lay, prefix):
            if id(lay) in seen:
                return {"instance": seen[id(lay)]}
            seen[id(lay)] = prefix
            d = lay.to_dict()
            d["_id"] = prefix
            if lay.tex:
                from ..stack.userchannels import descriptor
                for channel in (descriptor(key) for key in lay.tex):
                    if channel.key in lay.tex:
                        arrays[f"{prefix}_{channel.key}"] = self.gpu.read_as(lay.tex[channel.key],
                                                                             channel.paint_dtype)
            if lay.mask_tex is not None:
                arrays[f"{prefix}_mask"] = self.gpu.read_as(lay.mask_tex, np.float16)
            for effect in lay.mask_effects:
                if effect.kind == "paint" and effect.tex is not None:
                    arrays[f"effect_{effect.pid}"] = self.gpu.read_as(effect.tex, np.float16)
            d["children"] = [ser(c, f"{prefix}c{i}") for i, c in enumerate(lay.children)]
            return d

        for si, ts in enumerate(self.sets):
            bind_anchor_references(ts.layers)
            sd = {"name": ts.name, "pid": ts.pid, "materials": ts.materials, "res": ts.res,
                         "selected": ts.selected, "bake": ts.bake_settings.to_dict(),
                         "description": ts.description,
                         "layers": [ser(l, f"S{si}L{i}") for i, l in enumerate(ts.layers)]}
            cache = {}
            for name, texture in ts.bakes.maps().items():
                if texture is not None:
                    key = f"bake{si}_{name}"
                    # Stored in the texture's own format: exact, and half (f2) or a
                    # quarter (f1) of a float32 copy to read back, hash, deflate and reopen.
                    arrays[key] = self.gpu.read_as(texture, BAKE_ARRAY_DTYPES[texture.dtype])
                    cache[name] = {"array": key, "dtype": texture.dtype}
            for record, digest in zip(cache.values(),
                                      projectio.archivecodec.sha256_many(arrays[r["array"]] for r in cache.values())):
                record["sha256"] = digest
            sd["cache"] = {"maps": cache, "hp_hits": float(ts.bakes.hp_hits),
                           "source_hashes": list(getattr(ts.bakes, "_source_hashes", [])),
                           "baked_settings": copy.deepcopy(getattr(ts.bakes, "_settings_snapshot", {}))}
            sets.append(sd)
            if ts.tiles is not None:
                tile_meta, tile_arrays = ts.tiles.snapshot()
                for backing in (tile_meta["backing"], tile_meta["base"]):
                    for page in backing["pages"]:
                        for texture in page["textures"]:
                            name = texture["array"]
                            member = f"tile_set{si}_" + name
                            arrays[member] = tile_arrays[name]
                            texture["array"] = member
                sd["tiles"] = tile_meta
        meta = {"version": SAVE_VERSION, "mesh_name": m.name, "material_names": m.material_names,
                "part_names": m.part_names, "mesh_extra": copy.deepcopy(m.extra),
                "res": self.res, "selected": self.selected,
                "active": self.active, "normal_strength": self.normal_strength, "sets": sets,
                "brush": self.brush.to_dict(), "camera": self.camera.to_dict(),
                "environment": self.renderer.env_path,
                "display": {key: getattr(self.renderer, key) for key in
                            ("exposure", "env_rot", "emissive_intensity", "alpha_test", "use_ao")}}
        if meta["brush"].get("user_channel") not in self.user_channels:
            meta["brush"]["user_channel"] = None
        if self.export_settings:
            meta["export_settings"] = copy.deepcopy(self.export_settings)
        if any(e.kind == "paint" for ts in self.sets for l in self._walk(ts.layers) for e in l.mask_effects):
            meta["version"] = 4
        if any(layer.raster_res is not None and layer.raster_res != ts.res for ts in self.sets for layer in self._walk(ts.layers)):
            meta["version"] = 5
        if self.color.managed:
            meta["version"], meta["color"] = 6, self.color.metadata()
        if self.journal.nodes:
            meta["version"], meta["journal"] = 7, self.journal.snapshot(arrays)
        if any(layer.proj.repeat_meters for ts in self.sets for layer in self._walk(ts.layers)):
            meta["version"] = 8
        if any(ts.tiles is not None for ts in self.sets):
            meta["version"] = 9
        from ..bake.bakecontrol import DEFAULTS
        if any(any(key in sd["bake"] for key in DEFAULTS) for sd in meta["sets"]):
            meta["version"] = 10
        if self.import_reports or self.import_state or any(effect.kind=="graph" for layer in self.all_layers_all_sets() for effect in layer.effects+layer.mask_effects):
            meta["version"] = 11
            meta["imports"] = {"reports":copy.deepcopy(self.import_reports),"continuation":copy.deepcopy(self.import_state)}
        if any(layer.authored is not None or layer.proj.interior is not None or layer.proj.warp is not None or layer.proj.decal or
               any(isinstance(effect.params.get("proj"),Projection) and (effect.params["proj"].interior is not None or effect.params["proj"].warp is not None or effect.params["proj"].decal) for effect in layer.mask_effects)
               for layer in self.all_layers_all_sets()):meta["version"]=12
        from ..stack.userchannels import DEFAULT_WORKFLOW
        if self.user_channels or self.shader_workflow != DEFAULT_WORKFLOW:
            meta["version"] = 13
            meta["user_channels"] = copy.deepcopy(self.user_channels)
            meta["shader_workflow"] = copy.deepcopy(self.shader_workflow)
        if self.export_settings:
            meta["version"] = 14
        if any(effect.kind in ("mask_anchor", "bevel", "outline", "distort", "tiles", "scratches", "highpass") or
               (effect.kind == "generator" and (effect.params.get("micro_normal") or effect.params.get("height_pid")))
               for layer in self.all_layers_all_sets() for effect in layer.mask_effects):
            meta["version"] = 15
        if any(effect.kind == "mask_anchor" and effect.params.get("capture", 0) == 1
               for layer in self.all_layers_all_sets() for effect in layer.mask_effects):
            meta["version"] = 16
        meta, blobs, records, diagnostics = projectio.package_resources(
            meta, path, portable, self.project_resources, BUILTIN_ALPHAS)
        for sd in meta["sets"]:
            sd["cache"]["provenance"] = projectio.bake_fingerprint(meta, arrays, sd)
        projectio.validate(meta, arrays)
        return meta, arrays, blobs, records, diagnostics

    def prepare_save(self, path, portable=False, commit=True):
        """Capture owned CPU data on the GL thread for a synchronous or queued save."""
        if commit:
            self.commit_edit()
        meta, arrays, blobs, records, diagnostics = self._project_snapshot(path, portable)
        # Mesh arrays may otherwise alias editable project geometry.
        arrays = {key: value.copy() if key.startswith("mesh_") else value for key, value in arrays.items()}
        return SimpleNamespace(path=os.path.abspath(path), meta=meta, arrays=arrays, blobs=blobs,
                               records=records, diagnostics=diagnostics, mesh=self.mesh,
                               serial=self._edit_serial, signature=self._signature())

    def finish_save(self, snapshot):
        """Publish successful save state on the owning thread; never clear newer edits."""
        if (self.mesh is not snapshot.mesh or self._edit_serial != snapshot.serial
                or self._signature() != snapshot.signature):
            return False
        self.project_path = snapshot.path
        self.project_resources, self.project_diagnostics = snapshot.records, snapshot.diagnostics
        self.mark_saved()
        return True

    def save(self, path, portable=False, backups=0):
        """Atomically save a project; portable embeds its external dependencies."""
        snapshot = self.prepare_save(path, portable)
        projectio.atomic_write(snapshot.path, snapshot.meta, snapshot.arrays, snapshot.blobs, backups)
        self.finish_save(snapshot)

    def autosave(self, path, backups=3):
        """Write a portable recovery snapshot without clearing the user's modified state."""
        meta, arrays, blobs, _, _ = self._project_snapshot(path, portable=True)
        projectio.atomic_write(path, meta, arrays, blobs, backups)
        return os.path.abspath(path)

    def load(self, path, progress=None):
        """Restore staged CPU/GPU state; failures leave the current project intact."""
        original, data, blobs = projectio.read_archive(path)
        meta, records, diagnostics, temp = projectio.resolve_resources(original, blobs, path, BUILTIN_ALPHAS)
        stage = object.__new__(type(self))
        stage.__dict__ = self.__dict__.copy()
        stage.sets, stage.undo_stack, stage.redo_stack = [], [], []
        stage._edit_transaction = None
        stage._tile_stroke = None
        stage.gm, stage.mesh, stage._stroke, stage._stroke_layer = None, None, None, None
        stage.high_meshes = {}
        stage._high_hashes = {}
        stage.resources = Resources(self.gpu)
        stage.painter = Painter(self.gpu, stage.resources)
        stage.camera, stage.brush = Camera(), Brush()
        stage.renderer = SimpleNamespace(gpu=self.gpu, env_path=None, env_tex=None)
        stage._loading_layers = []
        stage.project_resources, stage.project_diagnostics = records, diagnostics
        stage._project_tempdir = temp
        try:
            stage._restore_project(meta, original, data, progress, journal_validated=True)
            scene = self.renderer.program_for(stage.color)
        except Exception:
            for layer in stage._loading_layers:
                stage._release_layer(layer)
            stage._release_project()
            stage.resources.release()
            if stage.renderer.env_tex is not None:
                stage.renderer.env_tex.release()
            if temp is not None:
                temp.cleanup()
            raise
        self._adopt_project_stage(stage, scene, path)

    def _adopt_project_stage(self, stage, scene, path=None):
        """Publish a fully restored/evaluated project on the owning GL thread."""
        old_temp = self._project_tempdir
        renderer, brush = self.renderer, self.brush
        self._release_project()
        self.resources.release()
        if renderer.env_tex is not None:
            renderer.env_tex.release()
        for key, value in stage.__dict__.items():
            if key not in ("renderer", "brush", "_loading_layers"):
                self.__dict__[key] = value
        brush.load_dict(stage.brush.to_dict())
        self.brush, self.renderer = brush, renderer
        for ts in self.sets:
            if ts.tiles is not None:
                ts.tiles.engine = self
        renderer.env_tex, renderer.env_path = stage.renderer.env_tex, stage.renderer.env_path
        renderer.pipeline, renderer.scene = self.color, scene
        for key in ("exposure", "env_rot", "emissive_intensity", "alpha_test", "use_ao"):
            setattr(renderer, key, getattr(stage.renderer, key))
        self.project_path = os.path.abspath(path) if path else None
        self.clone_source, self.clone_offset, self._last_pick = None, None, None
        self.clone_uv_source = self.clone_uv_offset = None
        if old_temp is not None:
            old_temp.cleanup()
        self.dirty = True
        self.mark_saved()

    def _restore_project(self, meta, original, data, progress=None, journal_validated=False):
        """journal_validated: read_archive already validated this metadata's journal operations."""
        from ..stack.userchannels import DEFAULT_WORKFLOW
        self.export_settings = copy.deepcopy(meta.get("export_settings", {}))
        self.user_channels = copy.deepcopy(meta.get("user_channels", {}))
        self.shader_workflow = copy.deepcopy(meta.get("shader_workflow", DEFAULT_WORKFLOW))
        self.import_reports=copy.deepcopy(meta.get("imports",{}).get("reports",[]))
        self.import_state=copy.deepcopy(meta.get("imports",{}).get("continuation"))
        self.last_replay=None
        if self.import_state:
            from ..substance.apply import ReplayStats
            self.last_replay=ReplayStats()
            self.last_replay.dabs,self.last_replay.skipped=self.import_state["dabs"],self.import_state["skipped"]
            self.last_replay.truncated=self.import_state["status"]!="complete"
        self.reimport_checkpoint = meta.get("mesh_extra", {}).get("reimport", {}).get("checkpoint")
        self.journal = Journal.load(meta.get("journal"), data, operations_validated=journal_validated)
        color = meta.get("color")
        self.color = ColorPipeline(color["settings"] if color else None)
        if color and color.get("config_id") != self.color.config_id:
            raise ValueError("Managed color configuration differs from the saved project; use its matching OCIO runtime")
        self.resources.pipeline = self.color
        self.renderer.pipeline = self.color
        extra = {k: data["mesh_" + k] for k in ("parts", "colors", "tri_material") if "mesh_" + k in data}
        mesh = Mesh(meta["mesh_name"], *(data["mesh_" + k] for k in ("positions", "normals", "uvs", "indices")),
                    tangents=data["mesh_tangents"], curvature=data["mesh_curvature"],
                    material_names=meta.get("material_names"), part_names=meta.get("part_names"),
                    **extra).finalize()
        if any(sd.get("tiles") is not None for sd in meta["sets"]):
            # Tile journals fingerprint exact source arrays. Re-normalizing saved
            # float32 normals can change one bit on every reopen; retain the
            # validated authored values rather than silently changing provenance.
            mesh.normals = np.ascontiguousarray(data["mesh_normals"], np.float32)
        mesh.extra.update(meta.get("mesh_extra", {}))
        self.mesh, self.gm = mesh, GPUMesh(self.gpu, mesh)
        missing_ids = {r["id"] for r in self.project_resources if r["status"] in ("missing", "changed")}
        for index, sd in enumerate(meta["sets"]):
            materials = sd.get("materials")
            if materials is None:
                materials = [index] if len(meta["sets"]) > 1 else list(np.unique(mesh.tri_material))
            tris = np.nonzero(np.isin(mesh.tri_material, materials))[0]
            if meta.get("version", 1) < 2:
                tris = np.arange(len(mesh.indices))
            ts = TextureSet(sd["name"], materials, tris, sd["res"], f"ts{index}")
            ts.pid = sd.get("pid", ts.pid)
            ts.bake_settings = BakeSettings.from_dict(sd.get("bake"))
            self.sets.append(ts)
            self.gm.add_subset(ts.key, tris)
            cached = sd.get("cache", {})
            recorded = original["sets"][index]
            valid = cached.get("provenance") == projectio.bake_fingerprint(original, data, recorded)
            source_refs = recorded.get("bake", {}).get("high_poly", [])
            affected = any((p.startswith("resource:") and p[9:] in missing_ids) or p.startswith("<mesh:") or
                           (not p.startswith(("resource:", "<mesh:")) and
                            not os.path.isfile(sd.get("bake", {}).get("high_poly", [])[j]))
                           for j, p in enumerate(source_refs))
            source_hashes = cached.get("source_hashes", [])
            stale = any(p.startswith("resource:") and j < len(source_hashes) and p[9:] != source_hashes[j]
                        for j, p in enumerate(source_refs))
            cage_ref = recorded.get("bake", {}).get("cage_path", "")
            if cage_ref:
                affected |= ((cage_ref.startswith("resource:") and cage_ref[9:] in missing_ids) or
                             not os.path.isfile(ts.bake_settings.cage_path))
                cage_hash = recorded.get("bake", {}).get("cage_hash", "")
                stale |= bool(cage_hash and cage_ref.startswith("resource:") and cage_ref[9:] != cage_hash)
            current_settings = meshmap.settings_provenance(ts.bake_settings)
            stale_settings = bool(cached.get("baked_settings")) and cached["baked_settings"] != current_settings
            if valid and cached.get("maps"):
                textures = {}
                try:
                    for name, info in cached["maps"].items():
                        arr = data[info["array"]]
                        textures[name] = self.gpu.texture((ts.res, ts.res), arr.shape[2], arr,
                            dtype=info["dtype"], filt=name not in ("coverage", "part", "projection_diagnostics"))
                    ts.bakes = BakeSet(textures["position"], textures["world_normal"], textures["curvature"],
                        textures["ao"], textures["coverage"], ts.res, thick=textures.get("thickness"),
                        id=textures.get("id"), part=textures.get("part"), settings=ts.bake_settings,
                        tangent=textures.get("tangent"), normal_hp=textures.get("normal"),
                        height_hp=textures.get("height"), hp_hits=cached.get("hp_hits", 0.0),
                        projection=textures.get("projection_diagnostics"))
                    ts.bakes._source_hashes = list(source_hashes)
                    ts.bakes._settings_snapshot = copy.deepcopy(cached.get("baked_settings", current_settings))
                except Exception:
                    for texture in textures.values():
                        texture.release()
                    raise
                if affected:
                    self.project_diagnostics.append({"code": "bake_cache_source_unavailable", "severity": "warning",
                        "message": f"{ts.name}: retained saved bake; source missing or changed. Relink before rebaking."})
                elif stale or stale_settings:
                    self.project_diagnostics.append({"code": "bake_cache_source_changed", "severity": "warning",
                        "message": f"{ts.name}: source or settings changed since baking; retained saved bake. Re-bake explicitly to update."})
            else:
                if cached.get("maps"):
                    self.project_diagnostics.append({"code": "bake_cache_invalid", "severity": "warning",
                        "message": f"{ts.name}: bake cache provenance changed; rebuilding from available sources."})
                if affected:
                    raise ValueError(f"{ts.name}: high-poly source unavailable and no valid bake cache")
                ts.bakes = self._bake(ts)
            ts.comp = Compositor(self.gpu, ts.res, ts.bakes, mesh, self.resources)
            if progress:
                progress((index + 1) / len(meta["sets"]))
        self.active = 0
        by_id = {}

        def build(d, ts):
            if "instance" in d:
                return by_id[d["instance"]]
            lay = Layer.from_dict({k: v for k, v in d.items() if k != "children"})
            self._loading_layers.append(lay)
            pid = d.get("_id")
            by_id[pid] = lay
            # Register the layer immediately so stage cleanup owns partial uploads.
            lay.children = [build(c, ts) for c in d.get("children", [])]
            if lay.kind == "paint":
                self._alloc_paint(lay, lay.raster_res or ts.res)
                from ..stack.userchannels import descriptor
                for channel in list(CHANNEL_DESCRIPTORS) + [descriptor(key) for key in self.user_channels]:
                    key = f"{pid}_{channel.key}"
                    if key in data:
                        lay.tex[channel.key].write(data[key].astype(np.dtype(channel.paint_dtype)).tobytes())
            if f"{pid}_mask" in data:
                self._alloc_mask(lay, 1.0, lay.raster_res or ts.res)
                lay.mask_tex.write(data[f"{pid}_mask"].astype(np.float16).tobytes())
            for effect in lay.mask_effects:
                if effect.kind == "paint":
                    if lay.raster_res is None:
                        lay.raster_res = ts.res
                    effect.tex = self.gpu.texture((lay.raster_res or ts.res,) * 2, 1)
                    effect.tex.write(data[f"effect_{effect.pid}"].astype(np.float16).tobytes())
            return lay

        for sd, ts in zip(meta["sets"], self.sets):
            for d in sd["layers"]:
                ts.layers.append(build(d, ts))
            ts.selected = min(sd.get("selected", 0), len(ts.layers) - 1)
            ts.description = sd.get("description", "")
            if sd.get("tiles") is not None:
                from ..udim.materialtiles import MaterialTiles
                source = SimpleNamespace(**{key: data["mesh_" + key] for key in
                                         ("positions", "normals", "uvs", "indices", "tangents", "curvature", "parts", "colors", "tri_material")})
                ts.tiles = MaterialTiles.from_snapshot(self, ts, sd["tiles"], data, source_mesh=source)
            diagnostics = bind_anchor_references(ts.layers)
            for diagnostic in diagnostics:
                self.project_diagnostics.append({"code": "anchor_reference", "severity": "warning",
                                                 "message": str(diagnostic)})
        self.active = min(meta.get("active", 0), len(self.sets) - 1)
        self.normal_strength = meta.get("normal_strength", 1.0)
        for key, default in {"exposure": 1., "env_rot": 0., "emissive_intensity": 1., "alpha_test": False, "use_ao": True}.items():
            setattr(self.renderer, key, meta.get("display", {}).get(key, default))
        if meta.get("brush"):
            self.brush.load_dict(meta["brush"])
        if meta.get("camera"):
            self.camera.load_dict(meta["camera"])
        if meta.get("environment"):
            try:
                Renderer.load_environment(self.renderer, meta["environment"])
            except Exception as e:
                self.project_diagnostics.append({"code": "environment_unavailable", "severity": "warning",
                                                "message": f"Environment unavailable: {e}"})
        self.dirty = True
