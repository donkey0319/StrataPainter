"""App window: construction, settings, main loop and frame. Behaviour lives in the mixins listed in the class bases."""
from __future__ import annotations

import sys

import json
import os
import time
import traceback
import glfw
import moderngl
import numpy as np
from imgui_bundle import imgui
from imgui_bundle.python_backends.glfw_backend import GlfwRenderer
from ..engine import Engine
from ..output import exporter as texture_exporter
from ..stack.layers import GENERATORS
from ..material.presets import MATERIALS, SMART_MATERIALS, SMART_MASKS
from ..ui.commands import Palette
from ..ui.theme import (apply_theme,
                       load_fonts)
from ..ui.uvview import UVView
from ..ui.project import ProjectUI
from ..ui.material import MaterialUI
from ..ui.effects import EffectsUI
from ..ui.export import ExportUI
from ..ui.bake import BakeUI
from ..ui.imports import ImportUI
from ..ui.authored import AuthoredUI
from ..ui.channels import ChannelsUI
from ..ui.delivery import DeliveryUI
from ..stack import authored as authored_model
from ..ui.native import NativeUI
from ..ui.memory import MemoryUI
from ..ui.tiles import TilesUI
from ..ui.assistant import AssistantUI
from ..paint.tablet import TabletInput
try:
    from imgui_bundle import portable_file_dialogs as pfd
except Exception:  # pragma: no cover
    pfd = None
from .common import APP, CONFIG_DIR, LAYOUT_VERSION, W_KEYS, DOCKED, FLOATING, VIEW_SPLIT, BrushSize
from .project_actions import ProjectActionsMixin
from .substance_assets import SubstanceAssetsMixin
from .layer_actions import LayerActionsMixin
from .tool_actions import ToolActionsMixin
from .command_table import CommandTableMixin
from .viewport_render import ViewportRenderMixin
from .layout import LayoutMixin
from .widgets import WidgetsMixin
from .chrome import ChromeMixin
from .assets_panel import AssetsPanelMixin
from .layers_panel import LayersPanelMixin
from .properties_panel import PropertiesPanelMixin
from .secondary_panels import SecondaryPanelsMixin
from .viewport_overlay import ViewportOverlayMixin
from .uv_paint import UVPaintMixin
from .gizmo_cursor import GizmoCursorMixin
from .viewport_input import ViewportInputMixin
from .dialogs import DialogsMixin
from .export_dialog import ExportDialogMixin


class App(ProjectActionsMixin, SubstanceAssetsMixin, LayerActionsMixin, ToolActionsMixin, CommandTableMixin, ViewportRenderMixin, LayoutMixin, WidgetsMixin, ChromeMixin, AssetsPanelMixin, LayersPanelMixin, PropertiesPanelMixin, SecondaryPanelsMixin, ViewportOverlayMixin, UVPaintMixin, GizmoCursorMixin, ViewportInputMixin, DialogsMixin, ExportDialogMixin):
    def __init__(self, width=1600, height=960):
        if not glfw.init():
            raise RuntimeError("Could not initialise GLFW")
        glfw.window_hint(glfw.CONTEXT_VERSION_MAJOR, 3)
        glfw.window_hint(glfw.CONTEXT_VERSION_MINOR, 3)
        glfw.window_hint(glfw.OPENGL_PROFILE, glfw.OPENGL_CORE_PROFILE)
        glfw.window_hint(glfw.OPENGL_FORWARD_COMPAT, True)
        glfw.window_hint(glfw.SAMPLES, 4)
        self.window = glfw.create_window(width, height, APP, None, None)
        if not self.window:
            raise RuntimeError("Could not create an OpenGL 3.3 window")
        glfw.make_context_current(self.window)
        glfw.swap_interval(1)
        self.ctx = moderngl.create_context()
        try:
            self.ctx.enable_direct(0x809D)  # GL_MULTISAMPLE
        except Exception:
            pass

        self._load_settings()
        imgui.create_context()
        io = imgui.get_io()
        io.config_flags |= imgui.ConfigFlags_.docking_enable
        io.config_windows_move_from_title_bar_only = True
        self.ini_path = ""
        try:
            os.makedirs(CONFIG_DIR, exist_ok=True)
            self.ini_path = os.path.join(CONFIG_DIR, "layout.ini")
        except Exception:
            pass
        io.set_ini_filename(self.ini_path)
        self.need_layout = (self.settings.get("layout_version") != LAYOUT_VERSION
                            or not (self.ini_path and os.path.exists(self.ini_path)))

        load_fonts(15.0)
        apply_theme()
        scale = self.settings.get("ui_scale")
        if not scale:
            try:
                scale = glfw.get_window_content_scale(self.window)[0]   # follow Windows display scaling
            except Exception:
                scale = 1.0
        self.ui_scale = 1.0
        self._set_ui_scale(float(np.clip(scale, 0.75, 2.0)), save=False)
        self.impl = GlfwRenderer(self.window)
        # the Python GLFW backend ignores ImGui's cursor requests; _apply_cursor() does it instead,
        # so panel splitters, window edges and table columns show resize arrows
        imgui.get_io().backend_flags |= imgui.BackendFlags_.has_mouse_cursors
        self._glfw_cursors, self._cur_cursor = {}, None
        glfw.set_drop_callback(self.window, self._on_drop)
        glfw.set_window_close_callback(self.window, self._on_close_request)
        self.tablet = TabletInput()
        self.tablet.attach(self.window)

        self.engine = Engine(self.ctx)
        self.bsize = BrushSize(lambda: self.engine.brush)
        self.engine.brush.size_space = int(self.settings.get("brush_space", 1))     # World by default
        self.uv = UVView(self.engine.gpu)
        self.project_path = None
        self.status, self.status_t = "", 0.0
        self.log = []
        self.pending = None          # (label, callable) run after a 'working' frame is shown
        self._pending_shown = 0
        self.drag = None
        self.drag_start = None
        self.cursor = None
        self.vp_rect = (0, 0, 1, 1)  # 3D view, screen coords (x, y-down, w, h)
        self.uv_rect = (0, 0, 0, 0)  # 2D view
        self.fb_scale = (1.0, 1.0)
        self.fps = 0.0
        # panels / view state
        self.show = {w: True for w in DOCKED}
        self.show.update({w: False for w in FLOATING})
        self.show.update({k: v for k, v in self.settings.get("show", {}).items() if k in self.show})
        self.view_mode = int(self.settings.get("view_mode", VIEW_SPLIT))
        self.ui_hidden = False
        self.thumb = int(self.settings.get("thumb", 64))
        self.asset_query, self.asset_sel = "", None
        self.prop_filter, self._flt, self._sec_match = "", "", False
        self.sel_uids, self._last_primary, self._anchor = set(), None, -1
        self.renaming, self.rename_buf, self._rename_focus = None, "", False
        self.rebind, self.keys_filter = None, ""
        self.quick_open = False
        self._focus_layers = 0
        # tools and modes behind Painter's shortcuts
        self.poly_fill, self.fill_mode, self.clone_absolute = False, 2, False
        self.layer_channel = 0  # 0: all channels; 1..7: one channel's blend and opacity
        self.workspace_mode = "paint"
        self._hover_set = None
        self.lazy_last, self.sym_last = 25.0, 1
        self.quick_edit, self._prev_target = False, 0
        self.paused, self.isolate, self.view_swap = False, False, False
        self.split_frac = float(np.clip(self.settings.get("split_frac", 0.5), 0.15, 0.85))  # 3D/2D divider
        self._split_hit = None            # (x, y0, y1) of the divider while both views show
        self._gizmo = None                # [(axis, x, y, r)] clickable axis ends of the view gizmo
        self._wire_hl = None              # (mesh id, tri, mode, set) -> highlighted polygon-fill triangles
        self.clipboard, self.content_clip = [], None
        self._last_hit, self._resume = None, False
        self._last_uv_hit = None
        self.open_bake = self.open_close = False
        self._close_after_frame = False
        self.open_quit, self._quit_ok, self._close_unsaved = False, False, False
        self._project_replacement = None
        self._save_failure = None
        self.bake_settings, self.bake_all = None, True
        self._strip_btn_pos = {}
        self.dock_id = 0
        # dialogs
        self.open_new = False
        self.open_export = False
        self.open_help = False       # kept for scripts/tests: opens the Shortcuts window
        self.new_mesh_idx, self.new_res_idx, self.new_path = 0, 2, ""
        self.new_color_mode = self.new_tangent_basis = 0
        self.new_auto_uv = self.new_uv_regenerate = False
        self.new_uv_method = self.new_unit = 0
        self.new_uv_tiles = 1
        self.new_uv_padding, self.new_uv_info = 8, ""
        self.new_uv_angle, self.new_uv_rotate = 66., True
        self.export_preset, self.export_dir = 0, os.path.abspath("export")
        self.export_name, self.export_open_folder = "", True
        self.export_templates = ["Unreal Engine (Packed)"] + [
            n for n in texture_exporter.OUTPUT_TEMPLATES if n != "Unreal Engine (Packed)"]
        self.export_custom_template = None
        self.export_template_json = ""
        self.export_format, self.export_depth, self.export_size = "", "", None
        self.export_padding, self.export_dilation = "infinite", 16
        self.export_sets, self.export_set_identity = {}, None
        self.export_overrides = {}

        self.project_ui = ProjectUI(self, CONFIG_DIR, pfd)
        self.material_ui = MaterialUI(self)
        self.effects_ui = EffectsUI(self)
        self.export_ui = ExportUI(self)
        self.export_results = []
        self.export_results_requested = False
        self.bake_ui = BakeUI(self)
        self.import_ui = ImportUI(self)
        self.authored_ui = AuthoredUI(self)
        self.channels_ui = ChannelsUI(self)
        self.delivery_ui = DeliveryUI(self)
        self.native_ui = NativeUI(self)
        self.memory_ui = MemoryUI(self)
        self.tiles_ui = TilesUI(self)
        self.assistant_ui = AssistantUI(self, CONFIG_DIR)
        self._fill_projection_drag = None
        self.palette = Palette()
        self._assets = ([("smart", n) for n in SMART_MATERIALS] + [("mat", n) for n in MATERIALS]
                        + [("gen", k) for k in range(1, len(GENERATORS))] + [("recipe", n) for n in SMART_MASKS])
        self._recipe_cache = {}
        self._smart_cache = {n: SMART_MATERIALS[n]() for n in SMART_MATERIALS}
        # Substance Painter assets found on disk, and .spp import state
        self.sp_items, self.sp_folders = [], []
        self.sp_thumbs, self.sp_cache = {}, {}
        self.sp_loader = None
        self.sp_kind = 0                 # Assets > Substance: 0 smart materials, 1 smart masks
        self.spp_info, self.spp_set, self.open_spp = None, 0, False
        self.report, self.open_report = None, False
        self.busy_detail = ""
        self._save_job = None
        self._save_executor = None
        self._scan_substance()
        self._build_commands()
        self.reg.overrides = {k: list(v) for k, v in self.settings.get("keys", {}).items()}

        self._run_busy("Baking Rounded Cube...", lambda: self._new_project("Rounded Cube", 2048))

    # ------------------------------------------------------------------ settings
    def _load_settings(self):
        try:
            with open(os.path.join(CONFIG_DIR, "settings.json")) as f:
                self.settings = json.load(f)
        except Exception:
            self.settings = {}

    def _save_settings(self):
        self.settings.update({"ui_scale": self.ui_scale, "layout_version": LAYOUT_VERSION,
                              "show": self.show, "view_mode": self.view_mode, "thumb": self.thumb,
                              "split_frac": self.split_frac,
                              "keys": self.reg.overrides})
        try:
            os.makedirs(CONFIG_DIR, exist_ok=True)
            with open(os.path.join(CONFIG_DIR, "settings.json"), "w") as f:
                json.dump(self.settings, f, indent=1)
        except Exception:
            pass

    def _set_ui_scale(self, scale, save=True):
        scale = float(np.clip(scale, 0.75, 2.0))
        style = imgui.get_style()
        style.scale_all_sizes(scale / self.ui_scale)
        style.font_scale_main = scale
        self.ui_scale = scale
        if save:
            self._save_settings()

    # ------------------------------------------------------------------ main loop
    def run(self):
        last = time.time()
        try:
            while not glfw.window_should_close(self.window):
                glfw.poll_events()
                self.impl.process_inputs()
                now = time.time()
                self.fps = 0.9 * self.fps + 0.1 / max(now - last, 1e-4)
                last = now
                self.frame()
                glfw.swap_buffers(self.window)
                if self.pending and self._pending_shown >= 2:
                    label, fn = self.pending
                    self.pending = None
                    try:
                        fn()
                    except Exception as e:
                        traceback.print_exc()
                        self.msg(f"{label.rstrip('.')} failed: {e}")
                self.project_ui.tick()
        finally:
            self.assistant_ui.close()
            if self._save_executor is not None:
                self._save_executor.shutdown(wait=True)
        self._save_settings()
        try:
            if self.ini_path:
                imgui.save_ini_settings_to_disk(self.ini_path)
        except Exception:
            pass
        self._drain_gl_errors()
        try:
            self.impl.shutdown()
        except Exception:
            pass
        if hasattr(self, "material_previews"):
            self.material_previews.release()
        if hasattr(self, "brush_preview"):
            self.brush_preview.release(self.engine.painter)
        self.tablet.close()
        glfw.terminate()

    def frame(self):
        self._poll_save()
        if self._save_job is None:
            self.assistant_ui.tick()
        imgui.new_frame()
        imgui.begin_disabled(self._save_job is not None)
        ww, wh = glfw.get_window_size(self.window)
        fw, fh = glfw.get_framebuffer_size(self.window)
        self.fb_scale = (fw / max(ww, 1), fh / max(wh, 1))
        if self.open_help:
            self.show[W_KEYS], self.open_help = True, False
        has_project = self.engine.comp is not None
        self._sync_selection()

        menu_h = self.menu_bar()
        status_h = round(imgui.get_frame_height() + 6 * self.ui_scale)
        top, left, right = menu_h, 0, ww
        if has_project and not self.ui_hidden:
            top += self.toolbar(ww, top)
            left = self.tool_strip(top, wh - status_h)
            right = ww - self.dock_strip(ww, top, wh - status_h)
        area = (left, top, max(right - left, 1), max(wh - top - status_h, 1))
        central = self.dock_host(area, active=has_project and not self.ui_hidden)
        self._hover_set = None
        if has_project and not self.ui_hidden:
            self.panels(ww)
        vp = central if (has_project and not self.ui_hidden) else (0, menu_h, ww, max(wh - menu_h - status_h, 1))
        self._split_view(vp)
        if has_project:
            self.viewport_overlay(vp)
        elif not self.pending:
            self.welcome(vp)
        self.status_bar(ww, wh, status_h)
        self.dialogs()
        self.extra_dialogs()
        self._project_protection_dialogs()
        self.quick_brush()
        self.palette.draw(self.reg, self.msg, self.ui_scale)
        if getattr(self, "_property_edit_key", None) is not None and not imgui.is_any_item_active():
            self._finish_property_edit(cancel=imgui.is_key_pressed(imgui.Key.escape))
        imgui.end_disabled()
        self._save_overlay(ww, wh)
        if self.pending:
            self.busy_overlay(ww, wh)
            self._pending_shown += 1
        if not self.pending and self._save_job is None and not self._close_after_frame:
            self.shortcuts()
            if has_project:
                try:
                    self.viewport_input()
                except MemoryError as error:
                    self._memory_failure(error)

        self.ctx.screen.use()
        self.ctx.viewport = (0, 0, fw, fh)
        self.ctx.clear(0.08, 0.085, 0.09)
        if has_project and not getattr(self, "_memory_error", None):
            try:
                self._render_views(wh)
                self._authored_error=None
            except authored_model.AuthoredResourceError as error:
                if str(error)!=getattr(self,"_authored_error",None):self.msg(str(error))
                self._authored_error=str(error)
            except MemoryError as error:
                self._memory_failure(error)
        try:
            # Prepare tile thumbnails after shortcuts and viewport edits; their
            # texture leases must remain pinned until ImGui submits its draws.
            self.tiles_ui.draw()
            self.ctx.screen.use()
            self.ctx.viewport = (0, 0, fw, fh)
            imgui.render()
            self._apply_cursor()
            self._drain_gl_errors()
            self.impl.render(imgui.get_draw_data())
        finally:
            self.tiles_ui.finish_frame()
            if hasattr(self, "material_previews"):
                self.material_previews.finish_frame()
        # This frame's viewport and queued ImGui images still use project resources.
        if self._close_after_frame:
            self._close_after_frame = False
            self._close_project()

    def _memory_failure(self, error):
        self.engine.cancel_stroke()
        self.drag = None
        self._memory_error = str(error)
        self.msg(str(error) + "; adjust Memory and history settings to resume the preview.")

    _CURSOR_SHAPES = {   # ImGui cursor -> GLFW standard cursors to try (the first one this GLFW has wins)
        "text_input": ("IBEAM_CURSOR",),
        "resize_all": ("RESIZE_ALL_CURSOR", "CROSSHAIR_CURSOR"),
        "resize_ns": ("RESIZE_NS_CURSOR", "VRESIZE_CURSOR"),
        "resize_ew": ("RESIZE_EW_CURSOR", "HRESIZE_CURSOR"),
        "resize_nesw": ("RESIZE_NESW_CURSOR", "RESIZE_ALL_CURSOR", "CROSSHAIR_CURSOR"),
        "resize_nwse": ("RESIZE_NWSE_CURSOR", "RESIZE_ALL_CURSOR", "CROSSHAIR_CURSOR"),
        "hand": ("POINTING_HAND_CURSOR", "HAND_CURSOR"),
        "not_allowed": ("NOT_ALLOWED_CURSOR",),
    }


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--self-check":
        from .selfcheck import run

        sys.exit(run(sys.argv[2] if len(sys.argv) > 2 else None))
    app = App()
    if len(sys.argv) > 1 and sys.argv[1].lower().endswith(".strata"):
        path = sys.argv[1]
        app._run_busy("Opening project...", lambda: app._open(path))
    elif len(sys.argv) > 1 and sys.argv[1].lower().endswith(".spp"):
        app._begin_spp(sys.argv[1])
    app.run()


if __name__ == "__main__":
    main()
