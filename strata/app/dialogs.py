"""App: modal dialogs and project protection prompts."""
from __future__ import annotations

import copy
import os
import traceback
from imgui_bundle import imgui
from ..core.system import open_in_file_manager
from ..output import exporter as texture_exporter
from ..bake.baker import BakeSettings
from ..geometry.mesh import BUILTIN_MESHES, load_mesh
from ..ui.theme import V2, primary_button
try:
    from imgui_bundle import portable_file_dialogs as pfd
except Exception:  # pragma: no cover
    pfd = None
from .common import RESOLUTIONS, _tip


class DialogsMixin:
    # ------------------------------------------------------------------ dialogs
    def extra_dialogs(self):
        self.authored_ui.draw()
        self.channels_ui.draw()
        self.delivery_ui.draw()
        self.import_ui.draw()
        self.project_ui.dialogs()
        s = self.ui_scale
        e = self.engine
        center = imgui.get_main_viewport().get_center()
        auto = imgui.WindowFlags_.always_auto_resize
        if self.open_bake:
            imgui.open_popup("Bake Mesh Maps")
            self.open_bake = False
        if self.open_close:
            imgui.open_popup("Close Project")
            self.open_close = False
            self._close_unsaved = e.modified
        if self.open_quit:
            imgui.open_popup("Unsaved Changes")
            self.open_quit = False
        imgui.set_next_window_pos(center, imgui.Cond_.appearing, V2(0.5, 0.5))
        if imgui.begin_popup_modal("Bake Mesh Maps", None, auto)[0]:
            bs = self.bake_settings
            imgui.text_disabled(f"Texture set: {e.ts.name}  ({e.ts.res} px).  Bakes AO, curvature, thickness, ID, "
                                "position and normal maps.")
            samples = [32, 64, 96, 192, 256]
            iw = 220 * s
            imgui.set_next_item_width(iw)
            idx = min(range(len(samples)), key=lambda i: abs(samples[i] - bs.ao_samples))
            ch, idx = imgui.combo("AO samples", idx, [f"{n}  ({'draft' if n < 96 else 'default' if n == 96 else 'high'})"
                                                     for n in samples])
            bs.ao_samples = samples[idx]
            imgui.set_next_item_width(iw)
            _, bs.ao_spread = imgui.slider_float("AO spread", float(bs.ao_spread), 10, 90, "%.0f deg")
            imgui.set_next_item_width(iw)
            _, bs.ao_max_distance = imgui.slider_float("AO max distance", float(bs.ao_max_distance), 0, 1,
                                                       "%.2f" if bs.ao_max_distance else "unlimited")
            _, bs.ground_plane = imgui.checkbox("Ground plane (AO)", bool(bs.ground_plane))
            imgui.set_next_item_width(iw)
            _, bs.thickness_max_distance = imgui.slider_float("Thickness distance", float(bs.thickness_max_distance),
                                                              0.05, 1.0, "%.2f")
            _, bs.curv_from_normal = imgui.checkbox("Add normal-map detail to curvature", bool(bs.curv_from_normal))
            imgui.set_next_item_width(iw)
            _, bs.dilation = imgui.slider_int("Dilation (px)", int(bs.dilation), 0, 64)
            self.bake_ui.source_controls(bs)
            if len(e.sets) > 1:
                _, self.bake_all = imgui.checkbox("Bake every texture set", self.bake_all)
            if primary_button("Bake", V2(120 * s, 0)):
                settings = BakeSettings.from_dict(copy.deepcopy(bs.to_dict()))
                all_sets = bool(self.bake_all and len(e.sets) > 1)
                def job():
                    self.bake_ui.run(settings, all_sets)
                self._run_busy("Baking mesh maps...", job)
                imgui.close_current_popup()
            imgui.same_line()
            if imgui.button("Cancel", V2(120 * s, 0)) or imgui.is_key_pressed(imgui.Key.escape):
                imgui.close_current_popup()
            imgui.end_popup()

        imgui.set_next_window_pos(center, imgui.Cond_.appearing, V2(0.5, 0.5))
        if imgui.begin_popup_modal("Close Project", None, auto)[0]:
            imgui.text("Close the current project?")
            if self._close_unsaved:
                imgui.text_disabled("Changes since the last save will be lost unless you save.")
            if primary_button("Save and close", V2(130 * s, 0)):
                self._save(background=True, on_success=self._close_project)
                imgui.close_current_popup()
            imgui.same_line()
            if imgui.button("Close", V2(100 * s, 0)):
                self._close_after_frame = True
                imgui.close_current_popup()
            imgui.same_line()
            if imgui.button("Cancel", V2(100 * s, 0)) or imgui.is_key_pressed(imgui.Key.escape):
                imgui.close_current_popup()
            imgui.end_popup()

        imgui.set_next_window_pos(center, imgui.Cond_.appearing, V2(0.5, 0.5))
        if imgui.begin_popup_modal("Unsaved Changes", None, auto)[0]:
            name = os.path.basename(self.project_path) if self.project_path else "this project"
            imgui.text(f"Save changes to {name} before closing?")
            imgui.text_disabled("Your changes will be lost if you don't save them.")
            imgui.spacing()
            if primary_button("Save", V2(110 * s, 0)) or imgui.is_key_pressed(imgui.Key.enter):
                imgui.close_current_popup()
                self._save(background=True, on_success=self._quit_now)
            _tip("Save the project, then quit. Cancelling the file dialog keeps Strata open.")
            imgui.same_line()
            if imgui.button("Don't Save", V2(110 * s, 0)):
                imgui.close_current_popup()
                self._quit_now()
            _tip("Quit and discard the unsaved changes.")
            imgui.same_line()
            if imgui.button("Cancel", V2(110 * s, 0)) or imgui.is_key_pressed(imgui.Key.escape):
                imgui.close_current_popup()
            _tip("Keep working.")
            imgui.end_popup()

    def _project_protection_dialogs(self):
        center = imgui.get_main_viewport().get_center()
        auto = imgui.WindowFlags_.always_auto_resize
        popup_flags = imgui.PopupFlags_.any_popup_id | imgui.PopupFlags_.any_popup_level
        if (self._project_replacement is not None and self._save_failure is None
                and not imgui.is_popup_open("", popup_flags)):
            imgui.open_popup("Replace Project")
        imgui.set_next_window_pos(center, imgui.Cond_.appearing, V2(0.5, 0.5))
        if imgui.begin_popup_modal("Replace Project", None, auto)[0]:
            imgui.text("Save your changes before switching projects?")
            save = primary_button("Save and Continue")
            imgui.same_line()
            discard = imgui.button("Discard Changes")
            imgui.same_line()
            cancel = imgui.button("Cancel") or imgui.is_key_pressed(imgui.Key.escape)
            action = self._project_replacement
            if save or discard or cancel:
                self._project_replacement = None
                imgui.close_current_popup()
                if discard:
                    action()
                elif save:
                    self._save(background=True, on_success=action)
            imgui.end_popup()

        if self._save_failure is not None and not imgui.is_popup_open("", popup_flags):
            imgui.open_popup("Project Save Failed")
        imgui.set_next_window_pos(center, imgui.Cond_.appearing, V2(0.5, 0.5))
        if imgui.begin_popup_modal("Project Save Failed", None, auto)[0]:
            path, error = self._save_failure
            imgui.push_text_wrap_pos(460 * self.ui_scale)
            imgui.text_wrapped("Strata couldn't save the project. Your current work is still open.")
            if path:
                imgui.text_wrapped(str(path))
            imgui.text_wrapped(error)
            imgui.pop_text_wrap_pos()
            if imgui.button("OK") or imgui.is_key_pressed(imgui.Key.escape):
                self._save_failure = None
                imgui.close_current_popup()
            imgui.end_popup()

    def dialogs(self):
        s = self.ui_scale
        center = imgui.get_main_viewport().get_center()
        if self.open_new:
            imgui.open_popup("New Project")
            self.open_new = False
        if self.open_export and self.engine.comp is None:
            self.open_export = False
            self.msg("Nothing to export yet: create or open a project first.")
        if self.open_spp:
            imgui.open_popup("Import Substance Painter Project")
            self.open_spp = False
        if self.open_report:
            imgui.open_popup("Import Report")
            self.open_report = False
        if self.open_export:
            imgui.open_popup("Export Textures")
            self.open_export = False
            if not self.export_name and self.engine.mesh is not None:
                self.export_name = self.engine.mesh.name
        auto = imgui.WindowFlags_.always_auto_resize

        imgui.set_next_window_pos(center, imgui.Cond_.appearing, V2(0.5, 0.5))
        if imgui.begin_popup_modal("New Project", None, auto)[0]:
            names = list(BUILTIN_MESHES) + ["From file..."]
            imgui.set_next_item_width(260 * s)
            ch, self.new_mesh_idx = imgui.combo("Mesh", self.new_mesh_idx, names)
            from_file = self.new_mesh_idx == len(BUILTIN_MESHES)
            if from_file:
                imgui.set_next_item_width(260 * s)
                _, self.new_path = imgui.input_text("Path", self.new_path)
                imgui.same_line()
                if imgui.button("Browse"):
                    p = self._ask_mesh()
                    if p:
                        self.new_path = p
                imgui.text_disabled("OBJ works out of the box. FBX/glTF need: pip install assimp-py")
            imgui.set_next_item_width(260 * s)
            _, self.new_res_idx = imgui.combo("Document resolution", self.new_res_idx, [str(r) for r in RESOLUTIONS])
            _, self.new_color_mode = imgui.combo("Color workflow", self.new_color_mode, ["Legacy", "Managed linear (OpenColorIO)"])
            _, self.new_tangent_basis = imgui.combo("Tangent basis", self.new_tangent_basis, ["Legacy", "MikkTSpace (external Blender)"])
            _, self.new_unit = imgui.combo("Source units", self.new_unit, ["Unspecified", "Meters", "Centimeters", "Millimeters", "Inches", "Feet"])
            _, self.new_auto_uv = imgui.checkbox("Prepare missing UVs (Blender)", self.new_auto_uv)
            if self.new_auto_uv:
                _, self.new_uv_regenerate = imgui.checkbox("Regenerate valid UVs too", self.new_uv_regenerate)
                _, self.new_uv_method = imgui.combo("Unwrap method", self.new_uv_method, ["Smart project / angle seams", "Angle based / dihedral seams"])
                _, self.new_uv_padding = imgui.slider_int("UV padding (pixels)", self.new_uv_padding, 0, 32)
                _, self.new_uv_angle = imgui.slider_float("UV seam angle", self.new_uv_angle, 1., 89., "%.1f deg")
                _, self.new_uv_rotate = imgui.checkbox("Allow UV island rotation", self.new_uv_rotate)
                _, self.new_uv_tiles = imgui.slider_int("UV tile budget per material", self.new_uv_tiles, 1, 64)
                imgui.text_wrapped("Angle-seam charts are distributed across up to this many UDIM tiles. Valid UVs stay fixed; generated multi-tile materials enable tiled painting automatically.")
            if from_file and self.new_path and imgui.button("Inspect UV availability"):
                def inspect_uvs():
                    from ..geometry.uvprep import uv_status
                    candidate = load_mesh(self.new_path, require_uvs=False)
                    valid = uv_status(candidate)
                    self.new_uv_info = f"{int(valid.sum())} valid / {int((~valid).sum())} missing or degenerate UV triangles; {len(candidate.material_names)} materials"
                self._run_busy("Inspecting UV availability...", inspect_uvs)
            if self.new_uv_info:
                imgui.text_wrapped(self.new_uv_info)
            imgui.text_wrapped("Existing projects retain their saved workflow. Managed pickers use sRGB colors; scalar maps and normals are data.")
            imgui.text_disabled("Mesh maps (AO, curvature, position, normal) are baked automatically.")
            ok = not from_file or bool(self.new_path)
            if not ok:
                imgui.begin_disabled()
            if primary_button("OK", V2(120 * s, 0)):
                res = RESOLUTIONS[self.new_res_idx]
                if from_file:
                    path = self.new_path

                    def job():
                        self._new_project(load_mesh(path, require_uvs=not self.new_auto_uv), res)
                    self._request_replacement(
                        lambda: self._run_busy(f"Loading {os.path.basename(path)}...", job))
                else:
                    name = names[self.new_mesh_idx]
                    self._request_replacement(
                        lambda: self._run_busy(f"Baking {name}...", lambda: self._new_project(name, res)))
                imgui.close_current_popup()
            if not ok:
                imgui.end_disabled()
                _tip("Choose a mesh file first.")
            imgui.same_line()
            if imgui.button("Cancel", V2(120 * s, 0)) or imgui.is_key_pressed(imgui.Key.escape):
                imgui.close_current_popup()
            imgui.end_popup()

        imgui.set_next_window_pos(center, imgui.Cond_.appearing, V2(0.5, 0.5))
        if imgui.begin_popup_modal("Import Substance Painter Project", None, auto)[0]:
            info = self.spp_info
            imgui.text(os.path.basename(info.path))
            imgui.text_disabled(f"Saved with Substance 3D Painter {info.version or '(unknown version)'}")
            imgui.spacing()
            sets = info.texture_sets
            if len(sets) > 1:
                imgui.text("Texture sets")
                _tip("Every texture set is imported. The one you select opens first.")
            if imgui.begin_table("##sets", 4, imgui.TableFlags_.row_bg | imgui.TableFlags_.borders_outer):
                for h in ("Texture set", "Resolution", "Layers", "Strokes"):
                    imgui.table_setup_column(h)
                imgui.table_headers_row()
                for ts in sets:
                    imgui.table_next_row()
                    imgui.table_next_column()
                    if imgui.selectable(f"{ts.name}##ts{ts.index}", self.spp_set == ts.index,
                                        imgui.SelectableFlags_.span_all_columns | imgui.SelectableFlags_.no_auto_close_popups)[0]:
                        self.spp_set = ts.index
                    imgui.table_next_column(); imgui.text(f"{ts.resolution}")
                    imgui.table_next_column(); imgui.text(f"{ts.layer_count}")
                    imgui.table_next_column(); imgui.text(f"{ts.stroke_count}")
                imgui.end_table()
            imgui.push_text_wrap_pos(420 * s)
            imgui.text_disabled("Brings in the mesh, the layer stack and the recorded paint strokes, which are "
                                "replayed with Strata's brush. Painter's procedural materials, filters and "
                                "generators are approximated with Strata's own. A report lists what changed.")
            imgui.pop_text_wrap_pos()
            self.import_ui.budgets()
            if primary_button("Import", V2(120 * s, 0)):
                set_index = self.spp_set
                self._request_replacement(lambda: self._import_spp(info, set_index))
                imgui.close_current_popup()
            imgui.same_line()
            if imgui.button("Cancel", V2(120 * s, 0)) or imgui.is_key_pressed(imgui.Key.escape):
                imgui.close_current_popup()
            imgui.end_popup()

        imgui.set_next_window_pos(center, imgui.Cond_.appearing, V2(0.5, 0.5))
        if imgui.begin_popup_modal("Import Report", None, auto)[0]:
            title, summary, lines, layer_names = self.report
            imgui.text(title)
            imgui.text_disabled(summary)
            imgui.spacing()
            if layer_names:
                imgui.text("Layers (top first)")
                imgui.begin_child("##replayers", V2(460 * s, min(len(layer_names), 8) * imgui.get_text_line_height_with_spacing() + 8 * s), imgui.ChildFlags_.borders)
                for n in layer_names:
                    imgui.text(n)
                imgui.end_child()
            imgui.text("Approximations" if lines else "Nothing had to be approximated.")
            if lines:
                imgui.begin_child("##repnotes", V2(460 * s, min(len(lines), 10) * imgui.get_text_line_height_with_spacing() * 1.4 + 8 * s), imgui.ChildFlags_.borders)
                for n in lines:
                    imgui.bullet()
                    imgui.same_line()
                    imgui.text_wrapped(n)
                imgui.end_child()
            imgui.text_disabled("Also in Window > Log.")
            if imgui.button("Close", V2(120 * s, 0)) or imgui.is_key_pressed(imgui.Key.escape):
                imgui.close_current_popup()
            imgui.end_popup()

        imgui.set_next_window_pos(center, imgui.Cond_.appearing, V2(0.5, 0.5))
        imgui.set_next_window_pos(center, imgui.Cond_.always, V2(.5, .5))
        screen = imgui.get_main_viewport().size
        imgui.set_next_window_size_constraints(V2(240, 0), V2(max(screen.x - 24, 240), max(screen.y - 24, 240)))
        if imgui.begin_popup_modal("Export Textures", None, auto)[0]:
            screen = imgui.get_main_viewport().size
            export_width = min(880 * s, max(screen.x - 80 * s, 220))
            body_budget = max(screen.y - 220 * s, 160)
            options_height = min(390 * s, body_budget * .65)
            preview_height = min(150 * s, body_budget * .22)
            if imgui.begin_tab_bar("##export-tabs"):
                if imgui.begin_tab_item("Export settings")[0]:
                    imgui.begin_child("##export-options", V2(export_width, options_height), imgui.ChildFlags_.borders)
                    self._export_options()
                    imgui.end_child()
                    imgui.end_tab_item()
                if imgui.begin_tab_item("Output templates")[0]:
                    imgui.begin_child("##visual-template", V2(export_width, options_height), imgui.ChildFlags_.borders)
                    self.export_ui.draw()
                    imgui.end_child()
                    imgui.end_tab_item()
                flags = imgui.TabItemFlags_.set_selected if self.export_results_requested else 0
                if imgui.begin_tab_item("List of exports", None, flags)[0]:
                    self.export_results_requested = False
                    imgui.begin_child("##export-results", V2(export_width, options_height), imgui.ChildFlags_.borders)
                    for result in self.export_results:
                        imgui.text_wrapped(result)
                    if not self.export_results:
                        imgui.text_disabled("No textures exported in this session.")
                    imgui.end_child()
                    imgui.end_tab_item()
                imgui.end_tab_bar()
            manifest, problem = None, None
            try:
                manifest = self._export_manifest()
            except Exception as ex:
                problem = str(ex)
            imgui.spacing()
            imgui.text("Files that will be written")
            imgui.begin_child("##export-preview", V2(export_width, preview_height), imgui.ChildFlags_.borders)
            if manifest and imgui.begin_table("##files", 2, imgui.TableFlags_.row_bg | imgui.TableFlags_.borders_outer):
                for fn, what in self._export_files(manifest):
                    imgui.table_next_row()
                    imgui.table_next_column(); imgui.text(fn)
                    imgui.table_next_column(); imgui.text_disabled(what)
                imgui.end_table()
            if problem:
                imgui.text_wrapped(problem)
            imgui.end_child()
            imgui.text_wrapped("Larger outputs regenerate procedural fills and supported native paint. Legacy/imported raster bases and clone/smudge checkpoints are resampled.")
            _, self.export_open_folder = imgui.checkbox("Open the folder when done", self.export_open_folder)
            imgui.begin_disabled(manifest is None)
            if primary_button("Export", V2(120 * s, 0)):
                try:
                    settings = self.export_ui.snapshot()
                    files = texture_exporter.write_export_manifest(self.engine, manifest)
                    self._edit_properties("Save export settings", [(self.engine, {"export_settings": settings})])
                    self.export_results = ["Written: " + str(path) for path in files]
                    self.export_results_requested = True
                    self.msg(f"Exported {len(files)} maps to {self.export_dir}")
                    if self.export_open_folder:
                        try:
                            open_in_file_manager(self.export_dir)
                        except OSError as error:
                            self.msg(f"Exported, but could not open the folder: {error}")
                except Exception as e:
                    traceback.print_exc()
                    self.export_results = ["Export failed: " + str(e)]
                    self.export_results_requested = True
                    self.msg(f"Export failed: {e}")
            imgui.end_disabled()
            imgui.same_line()
            imgui.begin_disabled(manifest is None)
            if imgui.button("Save settings"):
                self.export_ui.save_settings()
            imgui.end_disabled()
            imgui.same_line()
            if imgui.button("Cancel", V2(120 * s, 0)) or imgui.is_key_pressed(imgui.Key.escape):
                imgui.close_current_popup()
            imgui.end_popup()
