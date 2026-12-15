"""Engine: project creation and release."""
from __future__ import annotations

import copy
from types import SimpleNamespace
import numpy as np
from ..bake.baker import BakeSettings
from ..stack.compositor import Compositor
from ..render.gpu import GPUMesh
from ..geometry.mesh import BUILTIN_MESHES, Mesh
from ..render.renderer import Renderer
from ..core.color import ColorPipeline
from ..project.journal import Journal
from .common import TextureSet


class LifecycleMixin:
    # ------------------------------------------------------------------ project
    def new_project(self, mesh: Mesh | str, res: int = 2048, ao_samples: int = 96, progress=None,
                    with_default_layer=True, bake_settings: BakeSettings | None = None,
                    split_materials=True, resolutions: dict | None = None, color_settings=None, tangent_basis="legacy",
                    uv_settings=None, source_unit=None):
        color = ColorPipeline(color_settings)
        scene = self.renderer.program_for(color)
        environment = None
        if isinstance(mesh, str):
            mesh = BUILTIN_MESHES[mesh]()
        if uv_settings is not None or source_unit is not None:
            from ..geometry.uvprep import prepare_mesh
            mesh = prepare_mesh(mesh, uv_settings, source_unit)
        if tangent_basis not in ("legacy", "mikk"):
            raise ValueError("Unknown tangent basis")
        if tangent_basis == "mikk":
            from ..geometry.tangents import mikk_mesh
            mesh = mikk_mesh(mesh)
        if self.renderer.env_path and color.managed != self.color.managed:
            environment = SimpleNamespace(gpu=self.gpu, env_tex=None, env_path=None, pipeline=color)
            Renderer.load_environment(environment, self.renderer.env_path)
        if mesh is not self.mesh:
            self.high_meshes = {}
            self._high_hashes = {}
        self._release_project()
        self.resources.release()
        from ..stack.userchannels import DEFAULT_WORKFLOW
        self.user_channels = {}
        self.shader_workflow = copy.deepcopy(DEFAULT_WORKFLOW)
        self.brush.user_channel = None
        self.color, self.resources.pipeline = color, color
        self.renderer.scene, self.renderer.pipeline = scene, color
        if environment is not None:
            if self.renderer.env_tex is not None:
                self.renderer.env_tex.release()
            self.renderer.env_tex, self.renderer.env_path = environment.env_tex, environment.env_path
        self.clone_uv_source = self.clone_uv_offset = None
        # Brushes and the display environment intentionally carry into new projects.
        # Retain their extracted dependencies rather than deleting live file paths.
        retained = {self.brush.alpha, self.brush.stencil, self.renderer.env_path}
        retained.update(self.brush.maps.values())
        retained.update(self.brush.proj_maps.values())
        self.project_resources = [r for r in self.project_resources if r.get("resolved") in retained]
        retained_ids = {r["id"] for r in self.project_resources}
        self.project_diagnostics = [d for d in self.project_diagnostics if d.get("resource_id") in retained_ids]
        if self._project_tempdir is not None and not any(r.get("embedded") for r in self.project_resources):
            self._project_tempdir.cleanup()
            self._project_tempdir = None
        self.project_path = None
        self.mesh = mesh
        self.gm = GPUMesh(self.gpu, mesh)
        mats = np.asarray(mesh.tri_material) if split_materials else np.zeros(len(mesh.indices), np.int32)
        groups = [(int(m), np.nonzero(mats == m)[0]) for m in np.unique(mats)]
        self.sets = []
        for k, (m, tris) in enumerate(groups):
            name = mesh.material_names[m] if split_materials and m < len(mesh.material_names) else "Default"
            r = int((resolutions or {}).get(name, res))
            ts = TextureSet(name, [m], tris, r, f"ts{k}")
            if bake_settings is not None:
                ts.bake_settings = BakeSettings.from_dict(bake_settings.to_dict())
            ts.bake_settings.ao_samples = int(ao_samples)
            self.gm.add_subset(ts.key, tris)
            self.sets.append(ts)
        n = len(self.sets)
        for i, ts in enumerate(self.sets):
            prog = (lambda f, i=i: progress((i + f) / n)) if progress else None
            ts.bakes = self._bake(ts, prog)
            ts.comp = Compositor(self.gpu, ts.res, ts.bakes, mesh, self.resources)
        self.active = 0
        self.camera.frame(mesh.center, mesh.radius)
        self.undo_stack.clear(); self.redo_stack.clear()
        if with_default_layer:
            for i in range(len(self.sets)):
                self.active = i
                self.add_layer("paint", record=False)
            self.active = 0
        preparation = mesh.extra.get("uv_preparation", {})
        if preparation.get("settings", {}).get("tile_count", 1) > 1:
            from ..udim.tiles import partition, TileAddress
            for i, ts in enumerate(self.sets):
                if any(address != TileAddress() for address in partition(mesh, ts.materials).pages):
                    self.enable_tiles(i)
        self.dirty = True
        self.mark_saved()

    def _release_project(self):
        self.cancel_edit()
        self._cancel_stroke()
        doomed = {}
        for ts in self.sets:
            doomed.update({id(l): l for l in self._walk(ts.layers)})
            doomed.update({id(f): f for l in self._walk(ts.layers) for f in l.effects + l.mask_effects})
        for e in self.undo_stack + self.redo_stack:
            if e[0] in ("stack", "tile_stack"):
                doomed.update({id(l): l for l in self._tree_layers(e[2])})
                doomed.update({id(f): f for f in self._tree_effects(e[2])})
            elif e[0] in ("tex", "mask") or (e[0] == "delta" and e[4] != "quick"):
                doomed[id(e[1])] = e[1]
            elif e[0] == "properties":
                doomed.update({id(l): l for l in e[4]})
            elif e[0] == "resources":
                doomed.update({id(l): l for l, _ in e[1]["layers"]})
            self._release_entry(e, force=True)
        for lay in doomed.values():
            self._release_layer(lay, force=True)
        self.mask_paint_target = None
        self.reimport_checkpoint = None
        self.import_state, self.import_reports, self.last_replay = None, [], None
        self.export_settings = {}
        self.journal = Journal()
        self.undo_stack, self.redo_stack = [], []
        for ts in self.sets:
            ts.release()
        self.sets = []
        if self.gm is not None:
            self.gm.release()
            self.gm = None
        self.painter.release()
        self.gpu.release_scratch()
