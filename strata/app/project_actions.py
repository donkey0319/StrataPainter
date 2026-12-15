"""App: status messages, new/open/save, background saves, close and quit."""
from __future__ import annotations

import os
import re
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from queue import SimpleQueue
from types import SimpleNamespace
import glfw
from imgui_bundle import imgui
from ..project import projectio
from ..geometry.mesh import BUILTIN_MESHES
from ..ui.theme import V2
from ..substance import importer as sp_import
try:
    from imgui_bundle import portable_file_dialogs as pfd
except Exception:  # pragma: no cover
    pfd = None
from .common import MESH_EXTS


class ProjectActionsMixin:
    # ------------------------------------------------------------------ helpers
    def msg(self, text):
        self.status, self.status_t = text, time.time()
        self.log.append((time.strftime("%H:%M:%S"), text))
        del self.log[:-300]
        # Console output is secondary to the UI log. A successful save must not
        # crash because its path cannot be encoded by a Windows console, or the
        # launcher's output stream has been closed.
        try:
            print(text)
        except UnicodeEncodeError:
            encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
            try:
                print(str(text).encode(encoding, "backslashreplace").decode(encoding))
            except (OSError, ValueError):
                pass
        except (OSError, ValueError):
            pass

    def _run_busy(self, label, fn, detail="Baking AO and curvature on the GPU"):
        self.pending = (label, fn)
        self.busy_detail = detail
        self._pending_shown = 0

    def _new_project(self, mesh, res):
        self.workspace_mode = "paint"
        self._last_uv_hit = None
        self._finish_fill_projection(cancel=True)
        self._finish_property_edit()
        t = time.time()
        self.engine.new_project(mesh, res, color_settings={"mode": "managed" if self.new_color_mode else "legacy"},
                                tangent_basis="mikk" if self.new_tangent_basis else "legacy",
                                uv_settings={"method": "angle" if self.new_uv_method else "smart",
                                             "preserve_valid": not self.new_uv_regenerate, "padding_px": self.new_uv_padding,
                                             "angle_degrees": self.new_uv_angle, "rotate": self.new_uv_rotate,
                                             "resolution": int(res), "tile_count": self.new_uv_tiles} if self.new_auto_uv else None,
                                source_unit=[None, "m", "cm", "mm", "in", "ft"][self.new_unit])
        self.export_ui.restore()
        self.material_ui.transform_tool = None
        self.material_ui.transform_layer_pid = None
        self.project_path = None
        self.uv.reset()
        name = mesh if isinstance(mesh, str) else mesh.name
        self.msg(f"New project: {name} @ {res}px  (baked in {time.time() - t:.1f}s)")
        uv = self.engine.mesh.uvs
        if uv.min() < -1e-3 or uv.max() > 1.001:
            for ts in self.engine.sets:
                coordinates = uv[self.engine.mesh.indices[ts.tri_ids]]
                if ts.tiles is None and (coordinates.min() < -1e-3 or coordinates.max() > 1.001):
                    self.msg("This mesh has UVs outside 0-1. Supported UDIM pages can be painted after enabling material tiles.")
                    break

    def _on_drop(self, window, paths):
        if getattr(self, "_save_job", None) is not None:
            self.msg("Please wait for the project save to finish.")
            return
        if not paths:
            return
        p = paths[0]
        ext = os.path.splitext(p)[1].lower()
        if ext == ".strata" or re.search(r"\.strata\.bak[0-9]+$", p, re.IGNORECASE):
            self._request_open(p)
        elif ext in (".obj", ".fbx", ".gltf", ".glb"):
            self.new_path, self.new_mesh_idx = p, len(BUILTIN_MESHES)
            self.open_new = True
        elif ext in sp_import.PROJECT_EXTS:
            self._begin_spp(p)
        elif ext in sp_import.SMART_MATERIAL_EXTS:
            if self.engine.comp is None:
                self.msg("Open or create a project first, then drop the smart material.")
            else:
                self._add_sp_smart(p)
        elif ext in sp_import.SMART_MASK_EXTS:
            if self._lay_ok() is True:
                self._apply_sp_mask(p)
            else:
                self.msg("Select a layer first, then drop the smart mask on the window.")
        elif ext in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".tga", ".bmp", ".exr", ".hdr"):
            self.material_ui.import_resources(paths)
        else:
            self.msg(f"Can't open {os.path.basename(p)}: unsupported file type")

    def _open(self, path):
        self._finish_fill_projection(cancel=True)
        self._finish_property_edit()
        self.engine.load(path)
        self.export_ui.restore()
        self.workspace_mode = "paint"
        self._last_uv_hit = None
        self.material_ui.transform_tool = None
        self.material_ui.transform_layer_pid = None
        backup = re.search(r"\.bak[0-9]+$", os.fspath(path), re.IGNORECASE)
        self.project_path = os.fspath(path)[:backup.start()] if backup else path
        if backup:
            self.engine.mark_modified()
        self._release_clip()
        self.sel_uids, self._last_primary = set(), None
        self.project_ui.last_snapshot = None
        self.uv.reset()
        self.msg(f"{'Recovered backup' if backup else 'Opened'} {os.path.basename(path)}")
        for diagnostic in getattr(self.engine, "project_diagnostics", []):
            self.msg(str(diagnostic.get("message", diagnostic)))

    def _save(self, save_as=False, portable=False, background=False, on_success=None):
        if getattr(self, "_save_failure", None) is not None:
            self.msg("Please acknowledge the save error before trying again.")
            return False
        if getattr(self, "pending", None) is not None:
            self.msg("Please wait for the current project operation to finish.")
            return False
        if getattr(self, "_save_job", None) is not None:
            self.msg("A project save is already in progress.")
            return False
        path = self.project_path
        try:
            self._finish_fill_projection()
            self._finish_property_edit()
            if save_as or not path:
                if pfd is None:
                    raise RuntimeError("The system file dialog is unavailable.")
                path = None
                path = pfd.save_file("Save project", "untitled.strata", ["Strata project", "*.strata"]).result()
                if not path:
                    return False
                if not path.lower().endswith(".strata"):
                    path += ".strata"
            if background:
                snapshot = self.engine.prepare_save(path, portable)
                self._start_save_job(snapshot, portable=portable, on_success=on_success)
                return True
            self.engine.save(path, portable=portable, backups=self.project_ui.backups)
        except Exception as e:
            self._save_failure = (path, str(e) or type(e).__name__)
            self.msg(f"Save failed: {e}")
            return False
        self.project_path = path
        self._save_failure = None
        self.msg(f"Saved {'portable project ' if portable else ''}{path}")
        return True

    def _start_save_job(self, snapshot, portable=False, on_success=None, recovery=False):
        """Only immutable CPU archive data reaches the worker; GL stays on this thread."""
        if self._save_executor is None:
            self._save_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="strata-save")
        events = SimpleQueue()
        job = SimpleNamespace(snapshot=snapshot, events=events, phase="Preparing archive",
                              started=time.monotonic(), portable=portable, recovery=recovery,
                              on_success=on_success)
        job.future = self._save_executor.submit(projectio.atomic_write, snapshot.path, snapshot.meta,
            snapshot.arrays, snapshot.blobs, self.project_ui.backups, events.put)
        self._save_job = job
        self._save_failure = None
        self.msg("Saving recovery snapshot..." if recovery else "Saving project...")

    def _save_recovery(self, path, on_success):
        if self._save_job is not None or self._save_failure is not None:
            return False
        snapshot = self.engine.prepare_save(path, portable=True, commit=False)
        self._start_save_job(snapshot, on_success=on_success, recovery=True)
        return True

    def _poll_save(self):
        job = self._save_job
        if job is None:
            return
        while not job.events.empty():
            job.phase = job.events.get()
        if not job.future.done():
            return
        self._save_job = None
        try:
            job.future.result()
            if not job.recovery:
                if not self.engine.finish_save(job.snapshot):
                    self.msg("Project snapshot saved; newer changes remain unsaved.")
                    return
                self.project_path = job.snapshot.path
                self.msg(f"Saved {'portable project ' if job.portable else ''}{self.project_path}")
            if job.on_success is not None:
                job.on_success()
        except Exception as error:
            self._save_failure = (job.snapshot.path, str(error) or type(error).__name__)
            self.msg(f"Save failed: {error}")

    def _save_overlay(self, ww, wh):
        job = self._save_job
        if job is None:
            return
        imgui.set_next_window_pos(V2(ww / 2, wh / 2), 0, V2(0.5, 0.5))
        flags = imgui.WindowFlags_.no_decoration | imgui.WindowFlags_.always_auto_resize
        imgui.begin("##saving-project", None, flags)
        imgui.text("Saving recovery snapshot..." if job.recovery else "Saving project...")
        imgui.text(job.phase)
        imgui.text_disabled(f"{time.monotonic() - job.started:.0f}s elapsed - please keep Strata open")
        imgui.end()

    def _request_replacement(self, action):
        if getattr(self, "_save_job", None) is not None:
            self.msg("Please wait for the project save to finish.")
            return
        self._finish_fill_projection()
        self._finish_property_edit()
        self.engine.end_stroke()
        if self.engine.modified:
            self._project_replacement = action
        else:
            action()

    def _request_open(self, path):
        self._request_replacement(
            lambda: self._run_busy("Opening project...", lambda: self._open(path)))

    # ------------------------------------------------------------------ quitting
    def _on_close_request(self, window):
        """Window close button / Alt+F4 / File > Quit: when the project has unsaved changes, keep
        the window open and ask whether to save first (the "Unsaved Changes" dialog)."""
        if getattr(self, "_save_job", None) is not None:
            glfw.set_window_should_close(window, False)
            self.msg("Please wait for the project save to finish.")
            return
        if self._quit_ok:
            return
        try:
            unsaved = self.engine.modified
        except Exception:
            traceback.print_exc()
            unsaved = False
        if unsaved:
            glfw.set_window_should_close(window, False)
            self.open_quit = True

    def _request_quit(self):
        glfw.set_window_should_close(self.window, True)
        self._on_close_request(self.window)

    def _quit_now(self):
        self._quit_ok = True
        glfw.set_window_should_close(self.window, True)

    def _ask_open(self):
        if pfd is None:
            self.msg("File dialogs unavailable"); return
        r = pfd.open_file("Open project", "", ["Strata project and backups", "*.strata *.strata.bak*"]).result()
        if r:
            self._request_open(r[0])

    def _ask_mesh(self):
        if pfd is None:
            return ""
        r = pfd.open_file("Import mesh", "", ["Meshes", " ".join(MESH_EXTS)]).result()
        return r[0] if r else ""
