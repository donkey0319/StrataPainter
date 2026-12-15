"""App: Display, History, Log, Shortcuts and Settings panels."""
from __future__ import annotations

import os
import numpy as np
from imgui_bundle import imgui
from ..render.renderer import DISPLAY_MODES
from ..ui.commands import Chord, capturable_keys
from ..ui.theme import (ACCENT, ICON, TEXT_DIM, V2, V4,
                       WARN_COL)
try:
    from imgui_bundle import portable_file_dialogs as pfd
except Exception:  # pragma: no cover
    pfd = None
from .common import CONFIG_DIR, VIEW_3D, VIEW_SPLIT, VIEW_2D, NA, MOUSE_HELP, _tip, _ellipsize


class SecondaryPanelsMixin:
    # --- secondary panels -----------------------------------------------------
    def display_panel(self):
        eng, r = self.engine, self.engine.renderer
        self._flt = ""
        if self._section("Color workflow", ["Working space", "Display transform", "Tangent basis"]):
            if self._row("Working space"):
                imgui.text_wrapped("Linear Rec.709 (managed)" if eng.color.managed else "Legacy encoded RGB")
            if self._row("Display transform"):
                imgui.text_wrapped("sRGB / Un-tone-mapped" if eng.color.managed else "Legacy ACES-style curve")
            if self._row("Tangent basis"):
                basis = eng.mesh.extra.get("tangent_basis", {})
                imgui.text_wrapped(basis.get("name", "Legacy") + (" / Blender " + basis["version"] if basis.get("backend") == "Blender" else ""))
            self._end_section()
        if self._section("View", ["Display", "Layout", "Albedo threshold"]):
            before_mode = r.mode
            self.p_combo("Display", r, "mode", DISPLAY_MODES, dirty=False, tip="C cycles through the channels")
            if r.mode != before_mode:
                eng.dirty = True
            if r.mode == 23:
                self.p_slider("Albedo threshold", r, "albedo_threshold", 0, 255, dirty=False,
                              tip="sRGB code value. Magenta marks pixels whose largest Base Color component is below this threshold. Preview only.")
            if self._row("Layout", "F1 split, F2 3D, F3 2D"):
                mode = [VIEW_3D, VIEW_SPLIT, VIEW_2D].index(self.view_mode)
                v = self._seg("lay", ["3D", "3D + 2D", "2D"], mode, ["F2", "F1", "F3"],
                              (imgui.get_content_region_avail().x - 2) / 3)
                self.view_mode = [VIEW_3D, VIEW_SPLIT, VIEW_2D][v]
            self._end_section()
        if self._section("Lighting", ["Exposure", "Light rotation", "Baked AO", "Height AO", "Metal floor", "Histogram"]):
            if self._row("Environment"):
                if imgui.button("Load environment..."):
                    path = self._load_image("Environment image")
                    if path:
                        try:
                            eng.set_environment(path)
                        except Exception as error:
                            self.msg(f"Environment failed: {error}")
                if r.env_path:
                    imgui.text_wrapped(os.path.basename(r.env_path))
                    if imgui.button("Use studio environment"):
                        eng.set_environment(None)
            self.p_slider("Exposure", r, "exposure", 0.1, 4.0)
            self.p_slider("Light rotation", r, "env_rot", -3.1416, 3.1416, tip="Shift + Right drag in the viewport")
            self.p_slider("Emissive intensity", r, "emissive_intensity", 0., 20.)
            self.p_check("Alpha test", r, "alpha_test", dirty=False)
            if self._row("Baked AO", "Darken with the baked ambient occlusion"):
                ch, v = imgui.checkbox("##ao", r.use_ao)
                if ch:
                    r.use_ao = v
            if self._row("Height AO", "Preview occlusion from local height differences"):
                _,r.height_ao=imgui.slider_float("##heightAO",r.height_ao,0.,32.)
            if self._row("Metal floor", "Albedo validation marks metals below this linear peak in cyan"):
                _,r.metal_floor=imgui.slider_float("##metalFloor",r.metal_floor,0.,1.)
            if eng.ts and eng.ts.comp and self._row("Histogram"):
                channels = ["Color","Roughness","Metallic","Height","Opacity","Normal","Emissive"]
                changed,index=imgui.combo("##hist",getattr(self,"_hist_index",-1),channels)
                if changed:
                    self._hist_index=index
                if imgui.button("Refresh histogram") or changed:
                    index=max(index,0)
                    self._hist_index=index
                    key=("color","rmho","rmho","rmho","rmho","normal","emissive")[index]
                    tex=eng.ts.comp.channel_textures()[key]
                    dtype={"f1":np.uint8,"f2":np.float16,"f4":np.float32}[tex.dtype]
                    pixels=np.frombuffer(tex.read(),dtype).reshape(-1,tex.components)
                    samples=pixels[:,index-1] if key=="rmho" else pixels[:,:3]
                    self._hist_bins=np.histogram(samples,64,(0,255 if dtype==np.uint8 else 1))[0].astype(np.float32)
                if hasattr(self,"_hist_bins"):
                    imgui.plot_histogram("##bins",self._hist_bins,graph_size=V2(-1,65))
            self._end_section()
        if self._section("Camera", ["Frame"]):
            if self._row("Frame"):
                if imgui.button("Frame mesh  (F)", V2(-1, 0)):
                    eng.camera.frame(eng.mesh.center, eng.mesh.radius)
            self._end_section()

    def history_panel(self):
        eng = self.engine
        undo, redo = eng.undo_stack, eng.redo_stack

        def label(e):
            if e[0] == "stack":
                return f"{ICON.layers}  Layer stack change"
            if e[0] in ("properties", "resources", "bakes"):
                return f"{ICON.layers}  {e[3]}"
            if e[0] == "mask":
                return f"{ICON.paint}  Mask change on {e[1].name}"
            kind = "Mask paint" if "mask" in e[2] else "Paint"
            return f"{ICON.paint}  {kind} on {e[1].name}"

        imgui.text_disabled(f"Click a step to go back to it. Keeps {len(undo)} of max {eng.history_limit} steps.")
        imgui.text_disabled(f"History {eng.history_usage() / 1024**2:.1f} MiB / {eng.history_budget_bytes / 1024**2:.0f} MiB")
        target = None
        if imgui.selectable("Oldest kept state", len(undo) == 0)[0]:
            target = 0
        for k, e in enumerate(undo):
            if imgui.selectable(f"{label(e)}##u{k}", k == len(undo) - 1)[0]:
                target = k + 1
        for k, e in enumerate(reversed(redo)):
            imgui.push_style_color(imgui.Col_.text, V4(*TEXT_DIM, 1))
            if imgui.selectable(f"{label(e)}##r{k}", False)[0]:
                target = len(undo) + k + 1
            imgui.pop_style_color()
        if target is not None:
            while len(eng.undo_stack) > target:
                eng.undo()
            while len(eng.undo_stack) < target and eng.redo_stack:
                eng.redo()

    def log_panel(self):
        if imgui.small_button("Clear"):
            self.log.clear()
        imgui.begin_child("##logc")
        for t, m in self.log:
            imgui.text_disabled(t)
            imgui.same_line()
            imgui.text_wrapped(m)
        if imgui.get_scroll_y() >= imgui.get_scroll_max_y() - 4:
            imgui.set_scroll_here_y(1.0)
        imgui.end_child()

    def keys_panel(self):
        s = self.ui_scale
        imgui.set_next_item_width(-1)
        _, self.keys_filter = imgui.input_text_with_hint("##kf", f"{ICON.search}  Filter", self.keys_filter)
        f = self.keys_filter.lower().strip()
        imgui.begin_child("##keys")
        if imgui.collapsing_header("Mouse and viewport", imgui.TreeNodeFlags_.default_open):
            if imgui.begin_table("##mouse", 2, imgui.TableFlags_.row_bg):
                for a, b in MOUSE_HELP:
                    if f and f not in (a + b).lower():
                        continue
                    imgui.table_next_row()
                    imgui.table_next_column(); imgui.text(a)
                    imgui.table_next_column(); imgui.text_disabled(b)
                imgui.end_table()
        if imgui.collapsing_header("Commands (click a shortcut to change it)", imgui.TreeNodeFlags_.default_open):
            if self.rebind:
                imgui.text_colored(V4(*WARN_COL, 1), f"Press the new shortcut for '{self.reg[self.rebind].name}'. "
                                                     "Esc cancels, Backspace clears.")
            T = imgui.TableFlags_
            if imgui.begin_table("##cmds", 3, T.row_bg | T.sizing_stretch_prop):
                imgui.table_setup_column("cmd", imgui.TableColumnFlags_.width_stretch)
                imgui.table_setup_column("key", imgui.TableColumnFlags_.width_fixed, 150 * s)
                imgui.table_setup_column("reset", imgui.TableColumnFlags_.width_fixed, 50 * s)
                last_cat = None
                for cid in self.reg.order:
                    c = self.reg[cid]
                    if c.category == "Assets" or c.id.startswith("view.mode"):
                        continue
                    if f and f not in f"{c.category} {c.name} {self.reg.all_shortcuts(cid)}".lower():
                        continue
                    if c.category != last_cat:
                        imgui.table_next_row()
                        imgui.table_next_column()
                        imgui.text_colored(V4(*ACCENT, 1), c.category)
                        last_cat = c.category
                    imgui.table_next_row()
                    imgui.table_next_column()
                    imgui.align_text_to_frame_padding()
                    if c.category == NA:
                        imgui.text_disabled(c.name)
                        _tip(c.state()[1])
                    else:
                        imgui.text(c.name)
                    imgui.table_next_column()
                    sc = "press keys..." if self.rebind == cid else (self.reg.all_shortcuts(cid) or "-")
                    if imgui.button(f"{sc}##{cid}", V2(-1, 0)):
                        self.rebind = cid
                    imgui.table_next_column()
                    if cid in self.reg.overrides:
                        if imgui.small_button(f"Reset##{cid}"):
                            del self.reg.overrides[cid]
                            self._save_settings()
                imgui.end_table()
            if self.reg.overrides and imgui.button("Reset all shortcuts to default"):
                self.reg.overrides.clear()
                self._save_settings()
        imgui.end_child()

    def _capture_rebind(self, io):
        if imgui.is_key_pressed(imgui.Key.escape):
            self.rebind = None
            return
        if imgui.is_key_pressed(imgui.Key.backspace):
            self.reg.overrides[self.rebind] = []
            self.rebind = None
            self._save_settings()
            return
        for name, k in capturable_keys():
            if name == "Backspace":
                continue
            if imgui.is_key_pressed(k, False):
                chord = Chord(name, io.key_ctrl, io.key_shift, io.key_alt)
                for other in self.reg.conflicts(chord, self.rebind):
                    left = [str(c) for c in self.reg.bindings(other) if c != chord]
                    self.reg.overrides[other] = left
                    self.msg(f"{chord} was used by '{self.reg[other].name}'; removed it there.")
                self.reg.overrides[self.rebind] = [str(chord)]
                self.msg(f"'{self.reg[self.rebind].name}' is now {chord}")
                self.rebind = None
                self._save_settings()
                return

    def settings_panel(self):
        self._flt = ""
        self.project_ui.settings()
        self.memory_ui.draw()
        if self._section("Interface", ["UI scale"]):
            if self._row("UI scale", "Size of all text and controls. Defaults to your Windows display scaling."):
                pct = getattr(self, "_scale_edit", int(round(self.ui_scale * 100)))
                ch, pct = imgui.slider_int("##scale", pct, 75, 200, "%d%%")
                self._scale_edit = pct
                if imgui.is_item_deactivated_after_edit():
                    self._set_ui_scale(pct / 100.0)
                    del self._scale_edit
            self._end_section()
        if self._section("Layout", ["Panels"]):
            if self._row("Panels", "Drag panel tabs to rearrange; this puts them back."):
                if imgui.button("Reset layout", V2(-1, 0)):
                    self._reset_layout()
            self._end_section()
        if self._section("Substance Painter assets", ["Folders"]):
            if self._row("Folders", "Where Assets > Substance looks for .spsm / .spmsk files.\n"
                                    "Painter's own folders are found automatically."):
                if imgui.button("Add folder...", V2(-1, 0)):
                    self._add_sp_folder()
            extra = self.settings.get("substance_folders", [])
            for f in self.sp_folders:
                imgui.text_disabled(("  " if f not in extra else "+ ") + _ellipsize(f, imgui.get_content_region_avail().x - 40 * self.ui_scale))
                _tip(f)
            for i, f in enumerate(list(extra)):
                imgui.push_id(f"xf{i}")
                if imgui.small_button("Remove"):
                    extra.remove(f)
                    self._save_settings()
                    self._scan_substance()
                imgui.same_line()
                imgui.text(_ellipsize(f, imgui.get_content_region_avail().x))
                imgui.pop_id()
            imgui.text_disabled(f"{len(self.sp_items)} smart materials and masks found")
            self._end_section()
        imgui.text_disabled(f"Settings are stored in {CONFIG_DIR}")
