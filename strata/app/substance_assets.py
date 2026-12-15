"""App: Substance asset scanning, thumbnails and .spp/.spsm imports."""
from __future__ import annotations

import os
import time
import traceback
import moderngl
import numpy as np
from ..stack.layers import _ids as _layer_ids
from ..substance import importer as sp_import
from ..substance import library as sp_library
try:
    from imgui_bundle import portable_file_dialogs as pfd
except Exception:  # pragma: no cover
    pfd = None


class SubstanceAssetsMixin:
    # ------------------------------------------------------------------ Substance Painter files
    def _scan_substance(self):
        try:
            self.sp_items, self.sp_folders = sp_library.scan(self.settings.get("substance_folders", []))
        except Exception as e:
            self.sp_items, self.sp_folders = [], []
            self.msg(f"Couldn't scan for Substance assets: {e}")

    def _sp_thumb(self, path):
        """GPU texture of a Painter shelf thumbnail, or None while it loads."""
        if path in self.sp_thumbs:
            return self.sp_thumbs[path]
        if self.sp_loader is None:
            self.sp_loader = sp_library.ThumbLoader()
        self.sp_loader.request(path)
        return None

    def _poll_thumbs(self):
        if self.sp_loader is None:
            return
        for path, img in self.sp_loader.poll():
            tex = None
            if img is not None:
                tex = self.ctx.texture((img.shape[1], img.shape[0]), 4, np.ascontiguousarray(img).tobytes())
                tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
            self.sp_thumbs[path] = tex

    def _sp_result(self, path):
        """Converted smart material / mask (cached per file)."""
        key = (path, os.path.getmtime(path) if os.path.exists(path) else 0)
        if key not in self.sp_cache:
            kind = sp_import.kind_of(path)
            self.sp_cache[key] = sp_import.load_smart_mask(path) if kind == "smart_mask" \
                else sp_import.load_smart_material(path)
        return self.sp_cache[key]

    def _log_notes(self, notes):
        for n in notes:
            self.log.append((time.strftime("%H:%M:%S"), "   - " + n))
        del self.log[:-300]

    def _add_sp_smart(self, path, index=None):
        try:
            res = self._sp_result(path)
        except Exception as e:
            traceback.print_exc()
            self.msg(f"Couldn't read {os.path.basename(path)}: {e}")
            return
        if not res.layers:
            self.msg(f"{res.name}: nothing Strata can show (see Log)")
            self._log_notes(res.notes)
            return
        import copy
        fresh = copy.copy(res)
        fresh.layers = [copy.deepcopy(il) for il in res.layers]     # every drop gets its own layers
        for il in fresh.layers:
            il.layer.uid = next(_layer_ids)
        def apply():
            self.engine.add_imported(fresh, index=index, progress=self.import_ui.progress, max_dabs=self.import_ui.max_dabs, per_layer=self.import_ui.per_layer)
            self.engine.brush.target = 0
            n = len(res.notes)
            self.msg(f"Added Substance smart material: {res.name}" + (f"  ({n} approximation{'s' if n > 1 else ''}, see Log)" if n else ""))
            self._log_notes(res.notes)
        self.import_ui.run(apply)

    def _apply_sp_mask(self, path, idx=None, replace=False):
        try:
            sm = self._sp_result(path)
        except Exception as e:
            traceback.print_exc()
            self.msg(f"Couldn't read {os.path.basename(path)}: {e}")
            return
        if sm.mask is None:
            self.msg(f"{sm.name}: no mask Strata can use (see Log)")
        else:
            def apply():
                if self.engine.apply_mask_state(sm.mask, idx, replace=replace, report=sm.report, progress=self.import_ui.progress, max_dabs=self.import_ui.max_dabs, per_layer=self.import_ui.per_layer):
                    self.msg(f"Applied Substance smart mask: {sm.name}")
            self.import_ui.run(apply)
        self._log_notes(sm.notes)

    def _begin_spp(self, path):
        try:
            self.spp_info = sp_import.inspect_project(path)
        except Exception as e:
            traceback.print_exc()
            self.msg(f"Couldn't read {os.path.basename(path)}: {e}")
            return
        self.spp_set = 0
        self.open_spp = True

    def _import_spp(self, info, set_index):
        def job():
            t = time.time()
            proj = sp_import.load_project(info.path, set_index)
            self.import_ui.cancelled=False
            dabs = self.engine.import_painter_project(proj, progress=self.import_ui.progress, max_dabs=self.import_ui.max_dabs, per_layer=self.import_ui.per_layer)
            self.project_path = None
            self.uv.reset()
            rep_ = self.engine.last_replay
            lines = list(proj.result.notes)
            if rep_ is not None and rep_.truncated:
                lines.insert(0, f"Very long paint history: replay paused at a saved checkpoint after {rep_.dabs} brush dabs")
            if rep_ is not None and rep_.skipped:
                lines.append(f"{rep_.skipped} strokes had missing camera data or no surface samples and were skipped")
            n_sets = len(self.engine.sets)
            n_layers = sum(len(list(self.engine.all_layers(ts))) for ts in self.engine.sets)
            summary = (f"{proj.name}: {n_sets} texture set{'s' if n_sets != 1 else ''}, {n_layers} layers, "
                       f"{dabs} brush dabs replayed, {time.time() - t:.1f}s")
            self.msg("Imported " + summary)
            self._log_notes(lines)
            self.report = (f"Imported {os.path.basename(info.path)}", summary, lines,
                           [l.name for l in self.engine.layers][::-1])
            self.open_report = True
        self._run_busy(f"Importing {os.path.basename(info.path)}...", job,
                       "Baking mesh maps and replaying paint strokes")

    def _ask_import_spp(self):
        if pfd is None:
            self.msg("File dialogs unavailable"); return
        r = pfd.open_file("Import Substance Painter project", "", ["Substance Painter project", "*.spp"]).result()
        if r:
            self._begin_spp(r[0])

    def _ask_import_preset(self):
        if pfd is None:
            self.msg("File dialogs unavailable"); return
        r = pfd.open_file("Import smart material or smart mask", "",
                          ["Substance smart materials and masks", "*.spsm *.spmsk"]).result()
        if r:
            self._on_drop(None, [r[0]])

    def _add_sp_folder(self):
        if pfd is None:
            self.msg("File dialogs unavailable"); return
        p = pfd.select_folder("Folder with Substance smart materials / masks", "").result()
        if p:
            folders = self.settings.setdefault("substance_folders", [])
            if p not in folders:
                folders.append(p)
                self._save_settings()
            self._scan_substance()
            self.msg(f"Added asset folder {p} ({len(self.sp_items)} Substance assets)")
