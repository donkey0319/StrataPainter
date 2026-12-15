"""JSON adapters for trusted desktop operations. All calls run on the GL thread."""
from dataclasses import asdict, fields
from pathlib import Path

from ..bake.baker import BakeSettings
from ..geometry.mesh import BUILTIN_MESHES, load_mesh
from ..material import library
from ..output import exporter
from ..render.renderer import DISPLAY_MODES
from ..stack.layers import Brush, MaskGen, GENERATORS, BLEND_MODES, PROJECTIONS, CONTENT_EFFECTS, MASK_EFFECTS, EFFECT_DEFAULTS
from .tools import BRUSH, VALUES, validate

# Only complete native operations. Do not expose lifecycle internals, resource
# handles, callbacks, raw attribute access or a gesture spanning RPC requests.
METHODS = """
add_authored_path add_text set_authored duplicate_as_outline set_path_point
add_smart_material delete_layer duplicate_layer move_layer move_layer_to move_layers_to
group_layers ungroup instance_layer add_mask remove_mask fill_mask clear_paint
set_geometry_mask copy_effect move_effect remove_effect set_mask_paint_target
fill_paint_effect ensure_quick_mask clear_quick_mask set_channel_settings
set_projection assign_fill_map set_user_channel paint_user_channel enable_tiles
assign_tile_sequence set_bake_correction set_high_poly assign_mesh_map
set_resource_color_space relink_resources set_environment configure_memory
history_usage continue_import discard_import_continuation autosave
pick_info pick_uv pick_material select_triangles select_triangles_rect
polygon_fill set_clone_source set_uv_clone_source paint_path can_paint uv_tool_reason
""".split()


def checked_values(current, changes):
    for key, value in changes.items():
        if key not in current:
            raise ValueError(f"Unknown setting {key}")
        old = current[key]
        if old is None or isinstance(old, str):
            valid = value is None or isinstance(value, str)
        elif isinstance(old, list):
            valid = isinstance(value, list) and len(old) == len(value) and all(
                type(v) is bool if type(o) is bool else type(v) in (float, int)
                for o, v in zip(old, value))
        elif type(old) is float:
            valid = type(value) in (float, int)
        else:
            valid = type(value) is type(old)
        if not valid:
            raise ValueError(f"Invalid setting {key}")


def bake_settings(changes, base=None):
    values = asdict(base or BakeSettings())
    checked_values(values, {k:v for k,v in changes.items() if k != "high_poly"})
    if "high_poly" in changes and (not isinstance(changes["high_poly"],list) or
                                   not all(isinstance(p, str) for p in changes["high_poly"])):
        raise ValueError("Expected high_poly paths")
    return BakeSettings.from_dict(values | changes)


class Operations:
    def __init__(self, app):
        self.app, self.e = app, app.engine

    def handlers(self):
        return {
            "project.new": self.new, "project.load": self.load, "project.close": self.close,
            "project.save": self.save, "project.import": self.import_project,
            "project.reimport": self.reimport, "mesh.export": self.mesh,
            "asset.import": self.import_asset, "bake": self.bake,
            "camera": self.camera, "brush": self.brush, "display": self.display,
            "uv": self.uv, "properties": self.properties, "layer.info": self.info,
            "layer.multi": self.multi, "effect.add": self.effect,
            "layer.create": self.create, "tiles.paint": self.paint_tiles,
            "read": self.read, "catalog": self.catalog, "set": self.set_layer,
            "stack": self.stack, "material.visible": self.visibility, "fill": self.fill,
            "asset.list": library.list_library, "asset.save": self.save_asset,
            "asset.apply": self.apply_asset, "asset.register": self.register,
            "textures.export": self.export, "template.save": exporter.save_template,
            "template.load": exporter.load_template, "textures.plan": self.plan,
            "textures.settings": self.app.export_ui.snapshot,
            "asset.images": self.app.material_ui.resource_paths,
            "material.fill": self.material_fill, "layer.configure": self.configure,
            "transaction": self.transaction,
        }

    def layer(self, pid=None):
        if pid is None or pid == "selected":
            if self.e.layer is None:
                raise ValueError("Select a layer first")
            return self.e.layer
        for layer in self.e.all_layers():
            if layer.pid == pid:
                return layer
        raise ValueError(f"Unknown layer in active set: {pid}")

    def find_effect(self, pid, layer):
        for item in layer.effects + layer.mask_effects:
            if item.pid == pid:
                return item
        raise ValueError("Unknown effect on target layer")

    def native(self, method, args):
        values = dict(args)
        if method.__name__ == "assign_tile_sequence" and values.get("paths") is not None:
            values["paths"] = {int(k): v for k,v in values["paths"].items()}
        for key in ("layer", "grp", "parent"):
            if key in values and values[key] is not None:
                values[key] = self.layer(values[key])
        if values.get("parent") and values["parent"].kind != "group":
            raise ValueError("Parent must be a group")
        if "layers" in values:
            values["layers"] = [self.layer(pid) for pid in values["layers"]]
            if len({item.pid for item in values["layers"]}) != len(values["layers"]):
                raise ValueError("Duplicate layer")
            if method.__name__ == "group_layers" and len({
                    id(self.e.find(layer)[0]) for layer in values["layers"]}) != 1:
                raise ValueError("Group requires sibling layers")
        if values.get("index") is not None and type(values["index"]) is not int:
            raise ValueError("Expected an integer insertion index")
        if method.__name__ == "move_layer_to" and (values.get("index") or 0) < 0:
            raise ValueError("Invalid insertion index")
        if values.get("effect") is not None:
            values["effect"] = self.find_effect(values["effect"], values.get("layer") or self.layer())
        if values.get("ts_index") is not None and not 0 <= values["ts_index"] < len(self.e.sets):
            raise ValueError("Invalid texture set index")
        result = method(**values)
        if method.__name__ == "enable_tiles":
            return [asdict(a) for a in result.addresses]
        if method.__name__ == "ensure_quick_mask":
            return True
        return result

    def guard(self, discard):
        if self.e.sets and self.e.modified and discard is not True:
            raise ValueError("Save changes first or explicitly pass discard=true")

    def reset(self):
        a = self.app
        a._release_clip()
        a.sel_uids, a._last_primary = set(), None
        a.project_path = a.project_ui.last_snapshot = None
        a.workspace_mode, a._last_uv_hit = "paint", None
        a.material_ui.transform_tool = a.material_ui.transform_layer_pid = None
        a.export_ui.restore()
        a.uv.reset()

    def new(self, mesh="Canister", resolution=256, ao_samples=16, discard=False,
            source_unit=None, tangent_basis="legacy", uv_settings=None, color_settings=None,
            split_materials=True, resolutions=None, bake=None, with_default_layer=True):
        self.guard(discard)
        for size in (resolution, *(resolutions or {}).values()):
            if type(size) is not int or not 16 <= size <= 8192:
                raise ValueError("Expected resolution 16..8192")
        if type(ao_samples) is not int or not 0 <= ao_samples <= 4096:
            raise ValueError("Invalid AO sample count")
        source = mesh if mesh in BUILTIN_MESHES else load_mesh(mesh)
        self.e.new_project(source, res=resolution, ao_samples=ao_samples, source_unit=source_unit,
                           tangent_basis=tangent_basis, uv_settings=uv_settings, color_settings=color_settings,
                           split_materials=split_materials, resolutions=resolutions,
                           bake_settings=bake_settings(bake) if bake else None, with_default_layer=with_default_layer)
        self.reset()
        return self.e.ts.pid

    def load(self, path, discard=False):
        self.guard(discard)
        self.app._open(str(Path(path).resolve()))
        return self.e.ts.pid

    def close(self, discard=False):
        self.guard(discard)
        self.app._close_project()

    def save(self, path, portable=True, backups=0):
        path = str(Path(path).resolve())
        self.e.save(path, portable=portable, backups=backups)
        self.app.project_path = path
        return path

    def import_project(self, path, texture_set=None, discard=False, ao_samples=96, max_dabs=150000, per_layer=40000):
        from ..substance.importer import load_project
        self.guard(discard)
        result = self.e.import_painter_project(load_project(path, texture_set), ao_samples=ao_samples,
                                               max_dabs=max_dabs, per_layer=per_layer)
        self.reset()
        return result

    def reimport(self, path, mapping=None, max_distance=None, commit=False):
        from ..geometry.reimport import prepare
        revision = prepare(self.e, path, mapping, max_distance)
        try:
            return revision.commit() if commit is True else revision.report
        finally:
            revision.cancel()

    def mesh(self, path, coordinates="normalized"):
        exporter.export_mesh(self.e, path, coordinates=coordinates)
        return path

    def import_asset(self, path, replace=False):
        from ..substance import importer
        from copy import deepcopy
        ext = Path(path).suffix.lower()
        if ext in importer.SMART_MATERIAL_EXTS:
            return self.e.add_imported(deepcopy(self.app._sp_result(path)))
        if ext in importer.SMART_MASK_EXTS:
            item = self.app._sp_result(path)
            return self.e.apply_mask_state(item.mask, replace=replace, report=item.report)
        if not self.app.material_ui.import_resources([path]):
            raise ValueError(self.app.status)
        return path

    def material_fill(self, name="Fill layer", material=None, maps=None, **values):
        for key, value in values.items():
            if key == "name" or key not in VALUES["properties"]:
                raise ValueError(f"Use properties for {key}")
            validate(value, VALUES["properties"][key], key)
        if maps is not None and not all(isinstance(v, str) for v in maps.values()):
            raise ValueError("Expected channel paths")
        return self.e.add_fill_layer(name=name, material=material, maps=maps, **values)

    def register(self, kind, path):
        if library.KINDS[kind]:
            return library.import_native(path, kind)
        return library.import_resource(path, kind)

    def save_asset(self, kind, name, path=None):
        if kind == "smart_materials":
            return library.save_smart_material(self.e, self.app._top_selected() or self.e.layers, path, name)
        if kind == "smart_masks":
            return library.save_smart_mask(self.e, self.layer(), path, name)
        if kind == "brushes":
            return library.save_brush_preset(self.e.brush, path, name)
        if kind == "templates":
            path = path or library._default_path(kind, name)
            exporter.save_template(self.app._export_template(), path)
            return path
        raise ValueError("Expected smart_materials, smart_masks, brushes or templates")

    def apply_asset(self, kind, path, pid=None, replace=False):
        if kind not in self.app.native_ui.KINDS:
            raise ValueError("Unknown native asset kind")
        self.app.native_ui.apply(kind, path, self.layer(pid) if pid else None, replace)

    def export(self, folder, template="$workflow", size=None, file_format=None, depth=None,
               padding="infinite", dilation=exporter.PAD, texture_sets=None, project=None,
               shader_json=False, overrides=None):
        if template == "$workflow":
            template = exporter.workflow_template(self.e)
        return exporter.export_textures(self.e, folder, template, file_format, depth, size, padding,
                                        dilation, texture_sets, project, shader_json, overrides)

    def plan(self, folder, template="$workflow", **options):
        if template == "$workflow":
            template = exporter.workflow_template(self.e)
        return [asdict(entry) for entry in exporter.build_export_manifest(
            self.e, folder, template, **options).entries]

    def bake(self, settings=None, ts_index=None, all_sets=False):
        sets = self.e.sets if all_sets else [self.e.sets[self.e.active if ts_index is None else ts_index]]
        configs = {ts.pid: bake_settings(settings or {}, ts.bake_settings) for ts in sets}
        return self.e.rebake(configs, ts_index=ts_index, all_sets=all_sets)

    def camera(self, axis=None, **changes):
        cam = self.e.camera
        checked_values(cam.to_dict(), changes)
        if not 0 < changes.get("fov", cam.fov) < 180 or changes.get("dist", cam.dist) <= 0:
            raise ValueError("Invalid camera distance or field of view")
        if axis is not None:
            if axis not in ("+x","-x","+y","-y","+z","-z"):
                raise ValueError("Expected a signed axis")
            cam.snap_to_axis(axis)
        cam.load_dict(changes)
        return cam.to_dict()

    def brush(self, **changes):
        b = self.e.brush
        checked_values(Brush().to_dict(), changes)
        for key, value in changes.items():
            if key in BRUSH["properties"] and key != "target":
                validate(value, BRUSH["properties"][key], key)
        for key, count in dict(target=3, tool=4, alignment=4, symmetry=3, sym_axis=3,
                               proj_tiling=4, stencil_tiling=4).items():
            if key in changes and not 0 <= changes[key] < count:
                raise ValueError(f"Invalid {key}")
        for key in ("maps", "proj_maps"):
            if not all(isinstance(v, str) for v in changes.get(key, {}).values()):
                raise ValueError("Expected channel paths")
        if not 1 <= changes.get("radial_count", 4) <= 128 or changes.get("size_obj", 1) <= 0:
            raise ValueError("Invalid brush size or radial count")
        if changes.get("user_channel") and changes["user_channel"] not in self.e.user_channels:
            raise ValueError("Unknown user channel")
        b.load_dict(changes)
        return changes or b.to_dict()

    def display(self, **changes):
        r = self.e.renderer
        names = "env_rot exposure use_ao height_ao metal_floor mode albedo_threshold emissive_intensity alpha_test env_blur"
        current = {k: getattr(r, k) for k in names.split()}
        checked_values(current, changes)
        if not 0 <= changes.get("mode", 0) < len(DISPLAY_MODES):
            raise ValueError("Unknown display mode")
        for key, value in changes.items():
            setattr(r, key, value)
        return current | changes

    def uv(self, **changes):
        uv = self.app.uv
        current = {k: getattr(uv, k) for k in ("zoom", "center", "rotation", "wire")}
        checked_values(current, changes)
        if not uv.min_zoom <= changes.get("zoom", uv.zoom) <= 32:
            raise ValueError("Invalid UV zoom")
        for key, value in changes.items():
            setattr(uv, key, value)
        return current | changes

    def properties(self, values, target="layer", pid=None, effect=None):
        e = self.e
        targets = {"engine": e, "set": e.ts, "bake": e.ts.bake_settings}
        if target not in targets:
            layer = self.layer(pid)
            targets.update(layer=layer, generator=layer.gen, projection=layer.proj)
            if effect is not None:
                item = self.find_effect(effect, layer)
                targets["effect"] = item
                if "gen" in item.params:
                    targets["effect_generator"] = item.params["gen"]
        if target not in targets:
            raise ValueError("Unknown property target or missing effect ID")
        if target in ("generator", "effect_generator"):
            checked_values(asdict(MaskGen()), values)
            if values.get("kind",0) not in range(len(GENERATORS)) or values.get("axis",0) not in range(3):
                raise ValueError("Invalid generator kind or axis")
        if target == "bake":
            bake_settings(values, e.ts.bake_settings)
        if target == "effect":
            for key, spec in (("enabled",{"type":"boolean"}), ("name",{"type":"string"}),
                              ("blend",VALUES["properties"]["blend"]), ("opacity",VALUES["properties"]["opacity"])):
                if key in values:
                    validate(values[key], spec, key)
        if target == "layer":
            if "has_mask" in values:
                raise ValueError("Use the mask commands for raster changes")
            for key, value in values.items():
                if key in VALUES["properties"]:
                    validate(value, VALUES["properties"][key], key)
        if target == "effect" and "params" in values:
            from ..stack.layers import Effect
            item = targets[target]
            params = Effect(kind=item.kind, params=item.params | values["params"]).params
            values = dict(values, params=params)
        return e.set_properties(targets[target], **values)

    def set_layer(self, pid=None, **values):
        return self.properties(values, pid=pid)

    def configure(self, values, pid=None):
        return self.properties(values, pid=pid)

    def transaction(self, edits, label="CLI edit"):
        if not isinstance(edits, list) or not 1 <= len(edits) <= 256:
            raise ValueError("Expected 1..256 property edits")
        self.e.begin_edit(label=label)
        try:
            for edit in edits:
                self.properties(**edit)
            return self.e.commit_edit()
        except Exception:
            self.e.cancel_edit()
            raise

    def stack(self, ids=False):
        result = []
        def walk(layers, depth):
            for layer in layers:
                row = [depth, layer.kind, layer.name]
                if ids:
                    row.append(layer.pid)
                result.append(row)
                walk(layer.children, depth+1)
        walk(self.e.layers, 0)
        return result

    def visibility(self, index, visible):
        if type(visible) is not bool or not 0 <= index < len(self.e.sets):
            raise ValueError("Expected a set index and visible=true/false")
        self.e.sets[index].visible = visible

    def fill(self, x, y, mode=0, angle_deg=1., erase=False, target=None, mask_value=None):
        if not (0 <= x <= 1 and 0 <= y <= 1 and mode in range(5)):
            raise ValueError("Expected normalized coordinates and mode 0..4")
        w, h = self.e.view_size
        tris = self.e.select_triangles(x*(w-1), (1-y)*(h-1), mode, angle_deg)
        return self.e.polygon_fill(tris, erase, target, mask_value)

    def info(self, pid=None):
        return self.layer(pid).to_dict()

    def multi(self, layers):
        items = [self.layer(pid) for pid in layers]
        if not items:
            raise ValueError("Select at least one layer")
        self.e.select(items[0])
        self.app._sync_selection()
        self.app.sel_uids = {item.uid for item in items}
        return len(items)

    def create(self, kind="paint", name=None, index=None, parent=None):
        if kind not in ("paint", "fill", "group"):
            raise ValueError("Invalid layer kind")
        if name is not None and not isinstance(name, str):
            raise ValueError("Expected a layer name")
        siblings = self.layer(parent).children if parent is not None else self.e.layers
        if index is not None and (type(index) is not int or not 0 <= index <= len(siblings)):
            raise ValueError("Invalid index")
        return self.native(self.e.add_layer, dict(kind=kind, name=name, index=index, parent=parent))

    def effect(self, kind, pid=None, mask=None, index=None, blend=0, opacity=1., params=None):
        if (type(blend) is not int or not 0 <= blend <= 31 or not 0 <= opacity <= 1
                or (index is not None and type(index) is not int)
                or (mask is not None and type(mask) is not bool)):
            raise ValueError("Invalid effect placement, blend or opacity")
        values = dict(params or {})
        if "gen" in values:
            values["gen"] = MaskGen(**values["gen"])
        return self.e.add_effect(kind, self.layer(pid), mask, index, blend, opacity, **values)

    def paint_tiles(self, points, size=(512,512), zoom=1., center=(.5,.5), rotation=0.):
        from ..paint.viewinput import UVMapping
        return self.e.paint_tiles_uv(points, UVMapping(size, zoom, center, rotation))

    def read(self, key):
        e = self.e
        if key == "bake":
            return asdict(e.ts.bake_settings)
        if key == "tiles":
            return [asdict(a) for a in e.ts.tile_addresses]
        allowed = "user_channels shader_workflow export_settings normal_strength project_resources project_diagnostics import_reports import_state evaluation_report view_size"
        if key not in allowed.split():
            raise ValueError("Choose bake tiles " + allowed)
        return getattr(e, key, None)

    def catalog(self, key=None):
        from ..material.presets import SMART_MATERIALS, MATERIALS, SMART_MASKS
        choices = dict(mesh=list(BUILTIN_MESHES), material=list(MATERIALS), smart=list(SMART_MATERIALS),
                       mask=MASK_EFFECTS, content=CONTENT_EFFECTS, display=DISPLAY_MODES,
                       generator=GENERATORS, defaults=EFFECT_DEFAULTS, blend=BLEND_MODES, projection=PROJECTIONS,
                       brush=[f.name for f in fields(Brush)], smart_masks=list(SMART_MASKS),
                       library=list(library.KINDS), templates=list(exporter.OUTPUT_TEMPLATES))
        if key is None:
            return list(choices)
        return choices[key]
