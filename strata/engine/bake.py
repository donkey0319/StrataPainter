"""Engine: baking, resolution changes, environment, color profile and mesh maps."""
from __future__ import annotations

import hashlib
import copy
import os
import moderngl
import numpy as np
from ..bake.baker import BakeSet, BakeSettings
from ..stack.compositor import Compositor
from ..stack.channels import N_CH
from ..geometry.mesh import Mesh, load_high_poly
from ..project.resources import BUILTIN_ALPHAS
from ..geometry import meshmap
from ..paint.paintstore import PaintTextures
from ..core.color import ColorPipeline
from ..project import projectio
from .common import TextureSet


class BakeMixin:
    def _bake(self, ts: TextureSet, progress=None):
        high = self._high_for(ts)
        cage = self._cage_for(ts)
        if ts.tiles is not None and (ts.bake_settings.ray_correction_pid or ts.bake_settings.distance_correction_pid):
            address = ts.tiles.addresses[0]
            with ts.tiles._geometry(address) as (_, gm), ts.tiles.store.lease(ts.pid, address) as lease:
                fields = self._corrections_for(ts, lease)
                ts.bake_settings.correction_hashes = self._hash_corrections(fields)
                result = self.baker.bake(gm, ts.res, progress=progress, subset=ts.key, settings=ts.bake_settings,
                                         high=high, cage=cage, **fields)
        else:
            fields = self._corrections_for(ts)
            ts.bake_settings.correction_hashes = self._hash_corrections(fields)
            result = self.baker.bake(self.gm, ts.res, progress=progress, subset=ts.key, settings=ts.bake_settings,
                                     high=high, cage=cage, **fields)
        result._source_hashes = [self._high_hashes.get(p) for p in ts.bake_settings.high_poly]
        try:
            for key, record in ts.bake_settings.external_maps.items():
                if record.get("set_pid") != ts.pid:
                    raise ValueError("External mesh map belongs to a different texture set")
                values, refreshed = meshmap.read_map(record["path"], key, ts.res, record["interpretation"])
                record.update(refreshed)
                _, attribute, dtype = meshmap.SLOTS[key]
                texture = self.gpu.texture((ts.res, ts.res), 4, values, dtype=dtype, filt=key != "id")
                old = getattr(result, attribute)
                setattr(result, attribute, texture)
                if old is not None:
                    old.release()
        except Exception:
            result.release()
            raise
        result._settings_snapshot = meshmap.settings_provenance(ts.bake_settings)
        return result

    def set_bake_correction(self, kind, layer=None):
        if kind not in ("ray", "distance"):
            raise ValueError("Correction kind must be ray or distance")
        if layer is not None and (not any(item is layer for item in self._walk(self.ts.layers)) or layer.kind != "paint" or
                                  layer.has_mask or layer.effects or layer.mask_effects):
            raise ValueError("Correction fields require this material's unmasked paint layer without effects")
        self.begin_edit([self.ts.bake_settings] + ([layer] if layer is not None else []), label="Bind bake correction")
        try:
            self.set_properties(self.ts.bake_settings, **{kind + "_correction_pid": layer.pid if layer is not None else ""})
            if layer is not None:
                self.set_properties(layer, enabled=[False] * N_CH, visible=True)
            self.commit_edit()
        except Exception:
            self.cancel_edit()
            raise

    def _corrections_for(self, ts, lease=None):
        fields = {}
        for kind, channel in (("ray", "N"), ("distance", "H")):
            pid = getattr(ts.bake_settings, kind + "_correction_pid")
            if not pid:
                continue
            owner = next((layer for layer in self._walk(ts.layers) if layer.pid == pid and layer.kind == "paint"), None)
            if owner is None:
                raise ValueError("Bake correction layer is missing; restore it or clear the correction binding")
            textures = getattr(ts, "_correction_textures", {}).get(pid, owner.tex)
            fields[kind + "_correction"] = (lease.get(pid + ":" + channel) if lease is not None else textures.get(channel))
        return fields

    @staticmethod
    def _hash_corrections(fields):
        result = {}
        for key, texture in fields.items():
            content = b"empty" if texture is None else (str((texture.size, texture.components, texture.dtype)).encode() + texture.read())
            result[key.removesuffix("_correction")] = hashlib.sha256(content).hexdigest()
        return result

    def _current_correction_hashes(self, ts):
        try:
            if ts.tiles is None:
                return self._hash_corrections(self._corrections_for(ts))
            with ts.tiles.store.lease(ts.pid, ts.tiles.addresses[0]) as lease:
                return self._hash_corrections(self._corrections_for(ts, lease))
        except ValueError:
            # Missing bound layers remain recoverable metadata; rebake reports
            # the missing owner, while save preserves the prior baked output.
            return {kind: hashlib.sha256(("missing:" + getattr(ts.bake_settings, kind + "_correction_pid")).encode()).hexdigest()
                    for kind in ("ray", "distance") if getattr(ts.bake_settings, kind + "_correction_pid")}

    def _cage_for(self, ts):
        path = ts.bake_settings.cage_path
        if not path:
            return None
        from ..bake.bakecontrol import validate_cage
        with open(path, "rb") as source:
            digest = hashlib.sha256(source.read()).hexdigest()
        from ..geometry.mesh import load_mesh
        cage = load_mesh(path, xform=self.mesh.extra.get("xform") or ([0., 0., 0.], 1.), light=True, require_uvs=False)
        validate_cage(self.mesh, cage)
        with open(path, "rb") as source:
            if hashlib.sha256(source.read()).hexdigest() != digest:
                raise ValueError("Cage changed while loading; retry the bake")
        ts.bake_settings.cage_hash = digest
        return cage

    def _high_for(self, ts: TextureSet):
        paths = list(ts.bake_settings.high_poly or [])
        meshes = []
        for p in paths:
            if p.startswith("<mesh:"):
                if p not in self.high_meshes:
                    raise ValueError("High-poly source was in memory in an earlier session; relink or clear it before rebaking")
                hm = self.high_meshes[p]
                self._high_hashes[p] = hashlib.sha256(hm.positions.tobytes() + hm.indices.tobytes()).hexdigest()
            else:
                try:
                    with open(p, "rb") as source:
                        digest = hashlib.sha256(source.read()).hexdigest()
                    if p not in self.high_meshes or self._high_hashes.get(p) != digest:
                        self.high_meshes[p] = load_high_poly(p, self.mesh)
                        self._high_hashes[p] = digest
                except Exception as e:
                    raise ValueError(f"High-poly source unavailable: {p}: {e}") from e
            meshes.append(self.high_meshes[p])
        return meshes or None

    def set_high_poly(self, sources, ts_index: int | None = None, all_sets=True, front=None, rear=None,
                      progress=None):
        """Bake normal/height (and AO, thickness, ID) from high-poly meshes. sources: file paths or
        Mesh objects already in this project's space (in-memory meshes get a synthetic key)."""
        paths = []
        for s in sources or []:
            if isinstance(s, Mesh):
                key = f"<mesh:{id(s)}>"
                self.high_meshes[key] = s
                paths.append(key)
            else:
                paths.append(s)
        targets = self.sets if all_sets else [self.sets[self.active if ts_index is None else ts_index]]
        settings = {}
        for ts in targets:
            staged = BakeSettings.from_dict(copy.deepcopy(ts.bake_settings.to_dict()))
            staged.high_poly = list(paths)
            if front is not None:
                staged.hp_front = float(front)
            if rear is not None:
                staged.hp_rear = float(rear)
            settings[ts.pid] = staged
        self.rebake(settings, all_sets=all_sets, ts_index=ts_index, progress=progress)

    def set_resolution(self, res: int, ts_index: int | None = None, rebake=True, progress=None):
        """Stage a set resize before publication; success clears GPU undo history.

        A failed allocation/bake leaves the live set and history untouched. With
        rebake=False, saved mesh maps are resampled rather than rebuilding sources.
        """
        index = self.active if ts_index is None else ts_index
        if isinstance(index, bool) or not isinstance(index, (int, np.integer)) or not 0 <= index < len(self.sets):
            raise ValueError("Invalid texture set")
        ts = self.sets[index]
        if isinstance(res, bool) or not isinstance(res, (int, np.integer)) or not 1 <= res <= 8192:
            raise ValueError("Texture resolution must be an integer between 1 and 8192")
        res = int(res)
        from ..stack.userchannels import validate_resolution
        validate_resolution(self.user_channels, res)
        if res == ts.res:
            return False
        if self._stroke is not None or getattr(self, "_tile_stroke", None) is not None:
            raise ValueError("Finish the current paint stroke before changing resolution")
        layers = list({id(lay): lay for lay in self._walk(ts.layers)}.values())
        shared = {id(lay) for lay in layers if any(other is not ts and any(candidate is lay for candidate in self._walk(other.layers))
                                                   for other in self.sets)}
        g = self.gpu
        staged = TextureSet(ts.name, ts.materials, ts.tri_ids, res, ts.key)
        staged.pid = ts.pid
        staged.layers = ts.layers
        staged.bake_settings = BakeSettings.from_dict(ts.bake_settings.to_dict())
        resized = []
        resized_effects = []
        evaluation_report = []

        def raster(owner, kind, original):
            from ..stack.evaluation import evaluate_raster
            return evaluate_raster(self, ts, owner, kind, original, res, allocations, evaluation_report)
        allocations = []
        staged_tiles = None

        def resample(texture, discrete=False):
            if not discrete:
                result = g.resample(texture, (res, res))
                allocations.append(result)
                return result
            # IDs, part numbers and coverage are categorical. Mipmap averages
            # would invent new identifiers when shrinking cached mesh maps.
            result = g.texture((res, res), texture.components, dtype=texture.dtype, filt=False)
            allocations.append(result)
            filtering = texture.filter
            try:
                texture.filter = (moderngl.NEAREST, moderngl.NEAREST)
                g.blit(texture, result)
            finally:
                texture.filter = filtering
            return result

        try:
            if ts.tiles is not None:
                staged_tiles = ts.tiles.resized(res)
                staged.tiles = staged_tiles
            for lay in layers:
                if id(lay) in shared:
                    continue  # keep the authored canonical raster; evaluate separately at the new set size
                textures = raster(lay, "layer", lay.tex) if lay.tex else None
                mask = raster(lay, "mask", lay.mask_tex) if lay.mask_tex is not None else None
                resized.append((lay, textures, mask))
                for effect in lay.mask_effects:
                    if effect.tex is not None:
                        resized_effects.append((effect, raster(effect, "mask", effect.tex)))
            if ts.quick is not None:
                staged.quick = resample(ts.quick)
            staged._correction_textures = {lay.pid: textures for lay, textures, _ in resized if textures is not None}
            if rebake:
                staged.bakes = self._bake(staged, progress)
            else:
                # Keep the actual bake-time provenance; resampling is not a new
                # high-poly bake and must not relabel stale cached source data.
                old = ts.bakes
                names = ("pos", "nrm", "curv", "ao", "cov", "thick", "id", "part",
                         "tangent", "normal_hp", "height_hp", "projection")
                textures = {name: resample(getattr(old, name), discrete=name in ("part", "id", "cov", "projection"))
                            if getattr(old, name) is not None else None
                            for name in names}
                staged.bakes = BakeSet(**textures, res=res,
                    settings=BakeSettings.from_dict(old.settings.to_dict()) if old.settings is not None else None,
                    hp_hits=old.hp_hits)
                for name in ("_source_hashes", "_settings_snapshot"):
                    if hasattr(old, name):
                        setattr(staged.bakes, name, copy.deepcopy(getattr(old, name)))
            staged.comp = Compositor(g, res, staged.bakes, self.mesh, self.resources)
        except Exception:
            if staged_tiles is not None:
                staged_tiles.close()
            if staged.comp is not None:
                staged.comp.release()
            if staged.bakes is not None and rebake:
                staged.bakes.release()
            for texture in allocations:
                texture.release()
            raise
        finally:
            if self.renderer.pick_pos is not None:
                self._render_pick()

        # Publish only after all dependent allocations have succeeded. Old-size
        # raster/tree history cannot safely be applied to the resized set.
        self.commit_edit()
        self._clear_history()
        for lay, textures, mask in resized:
            self.painter.forget(lay)
            if lay.tex:
                for texture in lay.tex.values():
                    texture.release()
            if lay.mask_tex is not None:
                lay.mask_tex.release()
            lay.tex = PaintTextures(self.gpu, res, textures) if textures is not None else None
            lay.mask_tex = mask
            if lay.raster_res is not None:
                lay.raster_res = res
        for effect, texture in resized_effects:
            self.painter.forget_textures([effect.tex])
            effect.tex.release()
            effect.tex = texture
        if ts.quick is not None:
            self.painter.forget_textures([ts.quick])
            ts.quick.release()
        old_comp, old_bakes = ts.comp, ts.bakes
        ts.res, ts.quick, ts.bakes, ts.comp = res, staged.quick, staged.bakes, staged.comp
        ts.bake_settings = staged.bake_settings
        if staged_tiles is not None:
            ts.tiles.close()
            ts.tiles = staged_tiles
        old_comp.release()
        old_bakes.release()
        retained = {id(texture) for lay, textures, mask in resized for texture in
                    [*(textures or {}).values(), mask] if texture is not None}
        retained.update(id(texture) for _, texture in resized_effects)
        retained.update(id(texture) for texture in [staged.quick, *staged.bakes.maps().values()] if texture is not None)
        for texture in {id(texture): texture for texture in allocations}.values():
            if id(texture) not in retained:
                self.painter.forget_textures([texture])
                texture.release()
        self.gpu.release_scratch()
        ts.dirty, ts.paint_dirty = True, False
        self.evaluation_report = evaluation_report
        self.mark_modified()
        return True

    def rebake(self, settings: BakeSettings | None = None, ts_index: int | None = None, progress=None,
               all_sets=False):
        """Re-run the mesh-map bakers (e.g. after changing BakeSettings)."""
        targets = self.sets if all_sets else [self.sets[self.active if ts_index is None else ts_index]]
        self._finish_stroke()
        staged = []
        cancelled = False
        try:
            for index, ts in enumerate(targets):
                source = settings.get(ts.pid, ts.bake_settings) if isinstance(settings, dict) else (settings or ts.bake_settings)
                stage = copy.copy(ts)
                stage.bake_settings = BakeSettings.from_dict(copy.deepcopy(source.to_dict()))
                def report(value, i=index):
                    nonlocal cancelled
                    if progress and progress((i + value) / len(targets)) is False:
                        cancelled = True
                if report:
                    report(0.)
                if cancelled:
                    raise RuntimeError("Bake cancelled; original maps and settings retained")
                result = self._bake(stage, report)
                staged.append((ts, result, stage.bake_settings))
                if cancelled:
                    raise RuntimeError("Bake cancelled; original maps and settings retained")
            if progress:
                if progress(1.) is False:
                    raise RuntimeError("Bake cancelled; original maps and settings retained")
        except Exception:
            for _, result, _ in staged:
                result.release()
            raise
        before = [(ts, ts.bakes, ts.bake_settings) for ts in targets]
        self._push_undo(("bakes", before, self._edit_serial, "Bake mesh maps"))
        self._restore_bakes(staged)

    def _restore_bakes(self, states):
        for ts, bakes, settings in states:
            ts.bakes, ts.bake_settings = bakes, settings
            ts.comp.bakes = bakes
            ts.comp.invalidate_cache()
            ts.dirty = True

    def set_environment(self, path):
        path = os.path.abspath(path) if path else None
        if path == self.renderer.env_path:
            return False
        before = self._resource_state()
        try:
            self.renderer.load_environment(path)
        except Exception:
            if before["env_tex"] is not None:
                before["env_tex"].release()
            raise
        self._push_undo(("resources", before, self._edit_serial, "Change environment"))
        return True

    def _restore_color_profile(self, settings):
        pipeline = ColorPipeline(settings)
        if pipeline.settings.mode != self.color.settings.mode:
            raise ValueError("Color mode changes require an explicit new project")
        self.color, self.resources.pipeline = pipeline, pipeline
        self.renderer.pipeline = pipeline
        self.resources.release()
        for ts in self.sets:
            ts.comp.pipeline = pipeline
            ts.comp.invalidate_cache()
            ts.dirty = True

    def set_resource_color_space(self, path, space):
        if not self.color.managed:
            raise ValueError("Resource color interpretation requires a managed project")
        if space not in (None, "srgb", "linear"):
            raise ValueError("Unknown color-resource interpretation")
        with open(path, "rb") as source:
            digest = hashlib.sha256(source.read()).hexdigest()
        before = self.color.metadata()["settings"]
        settings = copy.deepcopy(before)
        if space is None:
            settings["resource_spaces"].pop(digest, None)
        else:
            settings["resource_spaces"][digest] = space
        if settings == before:
            return False
        operations = [operation for ts in self.sets if ts.tiles is not None for operation in ts.tiles.operations]
        if getattr(self, "_tile_stroke", None) is not None:
            operations.append(self._tile_stroke.operation)
        paths = {owner[key] for operation in operations
                 for owner, key, role in projectio.resource_slots({"brush": operation["brush"]})
                 if not (role == "alpha" and owner[key] in BUILTIN_ALPHAS)}
        for frozen in paths:
            if os.path.isfile(frozen):
                with open(frozen, "rb") as source:
                    if hashlib.sha256(source.read()).hexdigest() == digest:
                        raise ValueError("This image is referenced by tiled native paint; reinterpret it before painting. Current pixels were preserved.")
        # Construct/validate before changing project state.
        ColorPipeline(settings)
        self._push_undo(("color_profile", before, self._edit_serial, "Color resource interpretation"))
        self._restore_color_profile(settings)
        return True

    def assign_mesh_map(self, key, path, interpretation="data", ts_index=None, set_pid=None):
        ts = self.sets[self.active if ts_index is None else ts_index]
        if set_pid is not None and set_pid != ts.pid:
            raise ValueError("Mesh-map target does not match the selected texture set")
        if path is None:
            if key not in ts.bake_settings.external_maps:
                return False
            settings = BakeSettings.from_dict(copy.deepcopy(ts.bake_settings.to_dict()))
            settings.external_maps.pop(key)
            self.rebake(settings, ts_index=self.sets.index(ts))
            return True
        values, record = meshmap.read_map(path, key, ts.res, interpretation)
        record["set_pid"] = ts.pid
        if ts.bake_settings.external_maps.get(key) == record:
            return False
        self._finish_stroke()
        textures = {}
        replacement = None
        try:
            for name, texture in ts.bakes.maps().items():
                if texture is not None:
                    textures[name] = self.gpu.clone(texture)
            _, attribute, dtype = meshmap.SLOTS[key]
            replacement = self.gpu.texture((ts.res, ts.res), 4, values, dtype=dtype, filt=key != "id")
            if key in textures:
                textures.pop(key).release()
            textures[key] = replacement
            staged = copy.copy(ts.bakes)
            for name, attr in {"position": "pos", "world_normal": "nrm", "curvature": "curv", "coverage": "cov",
                               "thickness": "thick", "normal": "normal_hp", "height": "height_hp",
                               "projection_diagnostics": "projection"}.items():
                setattr(staged, attr, textures.get(name))
            for name in ("ao", "id", "part", "tangent"):
                setattr(staged, name, textures.get(name))
            settings = BakeSettings.from_dict(copy.deepcopy(ts.bake_settings.to_dict()))
            settings.external_maps[key] = record
            staged.settings = settings
            staged._settings_snapshot = meshmap.settings_provenance(settings)
        except Exception:
            for texture in textures.values():
                texture.release()
            raise
        self._push_undo(("bakes", [(ts, ts.bakes, ts.bake_settings)], self._edit_serial, "Assign mesh map"))
        self._restore_bakes([(ts, staged, settings)])
        return True
