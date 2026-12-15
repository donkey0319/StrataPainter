"""App: view modes, tools, quick mask, workspace modes and window toggles."""
from __future__ import annotations

from imgui_bundle import imgui
from ..bake.baker import BakeSettings
from ..stack.layers import SYMMETRY
from ..paint.painter import TOOL_CLONE, TOOL_PROJECTION, TOOL_SMUDGE
from ..render.renderer import DISPLAY_MODES
from ..ui.theme import ICON
try:
    from imgui_bundle import portable_file_dialogs as pfd
except Exception:  # pragma: no cover
    pfd = None
from .common import W_PROPS, DOCKED, TOOL_FILL


class ToolActionsMixin:
    def _set_view(self, mode):
        if self.drag in ("paint", "uvpaint"):
            self.engine.end_stroke()
            self.drag = None
        self.view_mode = mode

    def _cycle_display(self, modes=None, step=1):
        r = self.engine.renderer
        modes = modes or list(range(len(DISPLAY_MODES)))
        i = modes.index(r.mode) if r.mode in modes else (-1 if step > 0 else 0)
        r.mode = modes[(i + step) % len(modes)]
        self.engine.dirty = True
        self.msg(f"Display: {DISPLAY_MODES[r.mode]}")

    # -- tools and modes
    def _set_tool(self, tool, erase=False, absolute=False):
        self.engine.end_stroke()
        self.drag = None
        self._finish_fill_projection(cancel=True)
        self.material_ui.transform_tool = self.material_ui.transform_layer_pid = None
        b = self.engine.brush
        self.poly_fill = tool == TOOL_FILL
        if tool != TOOL_FILL:
            b.tool = tool
        b.mode = 1 if erase else 0
        if tool == TOOL_CLONE:
            self.clone_absolute = absolute
            if self.engine.clone_source is None:
                self.msg("Clone: hold V and click to set the source, then paint.")
        if tool == TOOL_PROJECTION and not b.proj_maps:
            self.msg("Projection: load an image in Properties > Projection, place it with S + mouse, then paint.")

    def _tool_is(self, tool, mode=None):
        b = self.engine.brush
        if tool == TOOL_FILL:
            return self.poly_fill
        return not self.poly_fill and b.tool == tool and (mode is None or b.mode == mode)

    def _tool_label(self):
        b = self.engine.brush
        if self.poly_fill:
            return ICON.polyfill, "Polygon fill" + (" (erase)" if b.mode else "")
        if b.tool == TOOL_SMUDGE:
            return ICON.smudge, "Smudge"
        if b.tool == TOOL_CLONE:
            return ICON.clone, "Clone" + (" (absolute)" if self.clone_absolute else "")
        if b.tool == TOOL_PROJECTION:
            return ICON.image, "Projection"
        return (ICON.erase, "Eraser") if b.mode else (ICON.paint, "Paint")

    def _toggle_lazy(self):
        b = self.engine.brush
        if b.lazy > 0:
            self.lazy_last, b.lazy = b.lazy, 0.0
        else:
            b.lazy = self.lazy_last or 25.0
        self.msg(f"Lazy mouse {'on (%.0f px)' % b.lazy if b.lazy else 'off'}  (D)")

    def _toggle_symmetry(self):
        b = self.engine.brush
        if b.symmetry:
            self.sym_last, b.symmetry = b.symmetry, 0
        else:
            b.symmetry = self.sym_last or 1
        axis = "XYZ"[int(b.sym_axis) % 3]
        self.msg(f"Symmetry {SYMMETRY[b.symmetry].lower()}" + (f" on {axis}" if b.symmetry else "") + "  (L)")

    def _pick_material(self):
        if not self._over(self.vp_rect):
            self.msg("Hover the mesh in the 3D view, then press P to pick the material under the cursor.")
            return
        try:
            vals = self.engine.pick_material(*self._mouse_vp())
        except (ValueError, OSError) as error:
            self.msg("Material pick failed: " + str(error))
            return
        self.msg("Picked the material under the cursor into the brush." if vals else "Nothing under the cursor to pick.")

    def _quick_edit_toggle(self):
        e, b = self.engine, self.engine.brush
        if self.quick_edit:
            self.quick_edit = False
            b.target = self._prev_target
            e.quick_mask_enabled = True
            e.dirty = True
            self.msg("Quick mask on: painting is limited to its white areas.  I inverts, Y clears, U edits.")
        else:
            e.ensure_quick_mask(1.0)
            self._prev_target, b.target = (b.target if b.target != 2 else 0), 2
            b.mask_value = 0.0
            self.quick_edit = True
            self.msg("Editing the quick mask: paint black to protect areas (X swaps), U when done.")

    def _quick_clear(self):
        e = self.engine
        q = e.ensure_quick_mask(1.0)
        e._push_undo(("quick", e.ts, {"quick": e.gpu.clone(q)}))
        e.clear_quick_mask(1.0)
        e.dirty = True
        self.msg("Quick mask cleared")

    def _quick_invert(self):
        e = self.engine
        q = e.ensure_quick_mask(1.0)
        e._push_undo(("quick", e.ts, {"quick": e.gpu.clone(q)}))
        e.gpu.write(q, 1.0 - e.gpu.read(q))
        e.dirty = True
        self.msg("Quick mask inverted")

    def _open_bake(self):
        ts = self.engine.ts
        self.bake_settings = BakeSettings.from_dict(ts.bake_settings.to_dict())
        self.open_bake = True

    def _set_workspace_mode(self, mode):
        self._finish_fill_projection(cancel=True)
        self.engine.end_stroke()
        self.drag = None
        self._finish_property_edit()
        if mode == "bake":
            self.bake_ui.prepare()
        self.workspace_mode = mode
        self._show_win(W_PROPS, True)
        self.msg("Baking mode: configure maps and corrections in Properties; F9 returns to painting."
                 if mode == "bake" else "Painting mode")

    def _projection_eligible(self):
        layer = self.engine.layer
        if layer is None or layer.kind != "fill" or self.engine.brush.target != 0:
            return "Select fill-layer content to transform its projection."
        return True if layer.maps or layer.authored is not None else "Assign a bitmap or surface object to the fill layer first."

    def _projection_tool(self, tool=None):
        self._finish_fill_projection(cancel=True)
        self._finish_property_edit()
        current = self.material_ui.transform_tool
        chosen = tool if tool else (None if current else getattr(self, "_last_projection_tool", "translate"))
        self.material_ui.transform_tool = chosen
        self.material_ui.transform_layer_pid = self.engine.layer.pid if chosen else None
        if chosen:
            self._last_projection_tool = chosen
        self.msg((chosen.title() + " projection: drag in a viewport; Q finishes; Escape cancels the drag.")
                 if chosen else "Projection transform finished")

    def _close_project(self):
        self.workspace_mode = "paint"
        self._last_uv_hit = None
        self._finish_fill_projection(cancel=True)
        self.material_ui.transform_tool = None
        self.material_ui.transform_layer_pid = None
        e = self.engine
        self._release_clip()
        e._release_project()
        e.mesh = None
        self.project_path = None
        self.sel_uids, self._last_primary = set(), None
        self.quick_edit = self.isolate = self.paused = False
        self._last_hit = None
        self.msg("Project closed")

    def _show_win(self, name, on=None):
        self.show[name] = (not self.show[name]) if on is None else on
        if self.show[name] and name in DOCKED:
            imgui.set_window_focus(name)

    def _reset_layout(self):
        self.need_layout = True
        for w in DOCKED:
            self.show[w] = True
        self.msg("Layout reset to default")
