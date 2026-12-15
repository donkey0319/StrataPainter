"""App: builds the command registry that feeds menus, shortcuts and Ctrl+K."""
from __future__ import annotations

from ..stack.layers import GENERATORS
from ..paint.painter import TOOL_CLONE, TOOL_PAINT, TOOL_PROJECTION, TOOL_SMUDGE
from ..material.presets import MATERIALS, SMART_MATERIALS
from ..render.renderer import DISPLAY_MODES
from ..ui.commands import Registry
try:
    from imgui_bundle import portable_file_dialogs as pfd
except Exception:  # pragma: no cover
    pfd = None
from .common import W_ASSETS, W_KEYS, W_SETTINGS, DOCKED, FLOATING, VIEW_3D, VIEW_SPLIT, VIEW_2D, TOOL_FILL, CHANNEL_MODES, MESHMAP_MODES, NA


class CommandTableMixin:
    # ------------------------------------------------------------------ command registry
    def _build_commands(self):
        R = self.reg = Registry()
        e, b = self.engine, self.engine.brush
        has, lay_ok = self._has, self._lay_ok

        def can_undo():
            return True if e.undo_stack else "Nothing to undo."

        def can_redo():
            return True if e.redo_stack else "Nothing to redo."

        def na(why):
            return lambda: why

        def noop():
            pass

        def multi_sets():
            r = has()
            return r if r is not True else (True if len(e.sets) > 1 else "This project has a single texture set.")

        def has_stencil():
            r = has()
            return r if r is not True else (True if b.stencil else "No stencil loaded (Properties > Stencil).")

        def has_clip():
            r = has()
            return r if r is not True else (True if self.clipboard else "Nothing copied yet (Ctrl+C a layer first).")

        def has_content_clip():
            r = lay_ok()
            return r if r is not True else (True if self.content_clip else "No layer content copied yet (Ctrl+Shift+C).")

        def has_last():
            r = has()
            return r if r is not True else (True if self._last_hit is not None or self._last_uv_hit is not None else "Paint a stroke first.")

        def is_group():
            r = lay_ok()
            return r if r is not True else (True if e.layer.is_group else "Select a folder to ungroup.")

        # --- File (Painter defaults)
        R.add("file.new", "New Project...", "File", lambda: setattr(self, "open_new", True), ["Ctrl+N"])
        R.add("file.open", "Open Project...", "File", self._ask_open, ["Ctrl+O"])
        R.add("file.import_spp", "Import Substance Painter project (.spp)...", "File", self._ask_import_spp, [],
              tip="Mesh, every texture set with its layer stack, and the recorded paint strokes.")
        R.add("file.import_preset", "Import smart material / smart mask...", "File", self._ask_import_preset, [], has,
              tip="Add a Painter .spsm to the Layer Stack, or apply a .spmsk to the selected layer.")
        R.add("file.save", "Save", "File", lambda: self._save(background=True), ["Ctrl+S"], has)
        R.add("file.save_as", "Save As...", "File", lambda: self._save(save_as=True, background=True), ["Ctrl+Shift+S"], has)
        self.project_ui.register_commands(R)
        R.add("file.close", "Close Project", "File", lambda: setattr(self, "open_close", True), ["Ctrl+F4"], has)
        R.add("file.export", "Export Textures...", "File", lambda: setattr(self, "open_export", True),
              ["Ctrl+Shift+E", "Ctrl+E"], has)
        R.add("file.delivery", "Deliver mesh and materials...", "File", lambda:setattr(self.delivery_ui,"open",True), enabled=has)
        R.add("file.bake", "Bake Mesh Maps...", "File", self._open_bake, ["Ctrl+Shift+B"], has)
        R.add("file.quit", "Quit", "File", self._request_quit, ["Alt+F4"])
        R.add("edit.undo", "Undo", "Edit", e.undo, ["Ctrl+Z"], can_undo)
        R.add("edit.redo", "Redo", "Edit", e.redo, ["Ctrl+Y", "Ctrl+Shift+Z"], can_redo)
        R.add("edit.settings", "Settings...", "Edit", lambda: self._show_win(W_SETTINGS, True))

        # --- Modes
        R.add("mode.bake", "Baking", "Modes", lambda: self._set_workspace_mode("bake"), ["F8"], has,
              checked=lambda: self.workspace_mode == "bake")
        R.add("mode.paint", "Painting", "Modes", lambda: self._set_workspace_mode("paint"), ["F9"], has,
              checked=lambda: self.workspace_mode == "paint")

        # --- Tools
        R.add("tool.paint", "Paint", "Tools", lambda: self._set_tool(TOOL_PAINT), ["1"], has,
              checked=lambda: self._tool_is(TOOL_PAINT, 0), tip="Paint material channels onto the selected paint layer.")
        R.add("tool.erase", "Eraser", "Tools", lambda: self._set_tool(TOOL_PAINT, erase=True), ["2"], has,
              checked=lambda: self._tool_is(TOOL_PAINT, 1), tip="Erase paint (or mask) with the same brush.")
        R.add("tool.projection", "Projection", "Tools", lambda: self._set_tool(TOOL_PROJECTION), ["3"], has,
              checked=lambda: self._tool_is(TOOL_PROJECTION),
              tip="Paint an image projected from the screen. Place it with S + mouse.")
        R.add("tool.fill", "Polygon fill", "Tools", lambda: self._set_tool(TOOL_FILL), ["4"], has,
              checked=lambda: self._tool_is(TOOL_FILL), tip="Click to fill a triangle, polygon, UV island or mesh part.")
        R.add("tool.smudge", "Smudge", "Tools", lambda: self._set_tool(TOOL_SMUDGE), ["5"], has,
              checked=lambda: self._tool_is(TOOL_SMUDGE), tip="Drag existing paint around.")
        R.add("tool.clone", "Clone (relative source)", "Tools", lambda: self._set_tool(TOOL_CLONE), ["6"], has,
              checked=lambda: self._tool_is(TOOL_CLONE) and not self.clone_absolute,
              tip="V + click sets the source; the offset is kept between strokes.")
        R.add("tool.clone_abs", "Clone (absolute source)", "Tools", lambda: self._set_tool(TOOL_CLONE, absolute=True),
              ["Ctrl+6"], has, checked=lambda: self._tool_is(TOOL_CLONE) and self.clone_absolute,
              tip="Every stroke starts copying from the source point.")
        R.add("tool.toggle_erase", "Toggle Paint / Eraser", "Tools", lambda: self._set_mode(1 - b.mode), [], has)
        R.add("tool.pick", "Pick stroke material", "Tools", self._pick_material, ["P"], has,
              tip="Loads the material under the cursor into the brush.")
        R.add("tool.lazy", "Lazy mouse", "Tools", self._toggle_lazy, ["D"], has, checked=lambda: b.lazy > 0,
              tip="Smooths strokes: the brush trails the cursor.")
        R.add("tool.ignore_stencil", "Ignore stencil", "Tools",
              lambda: setattr(b, "stencil_enabled", not b.stencil_enabled), ["N"], has_stencil,
              checked=lambda: bool(b.stencil) and not b.stencil_enabled)
        R.add("tool.resume", "Resume previous stroke", "Tools",
              lambda: (setattr(self, "_resume", True), self.msg("The next stroke continues from where the last one ended.")),
              ["A"], has_last)
        R.add("tool.symmetry", "Symmetry", "Tools", self._toggle_symmetry, ["L"], has, checked=lambda: b.symmetry > 0)
        R.add("tool.target", "Paint the layer's mask", "Tools", lambda: self._set_target(1 - min(b.target, 1)), [], has,
              checked=lambda: b.target == 1,
              tip="Switch the brush between the layer content and its mask\n(same as clicking the mask thumbnail).")
        R.add("tool.mask_swap", "Invert mask paint (white / black)", "Tools",
              lambda: setattr(b, "mask_value", 1.0 - b.mask_value), ["X"], has)
        R.add("tool.size_down", "Brush size smaller", "Tools",
              lambda: self.bsize.scale(1 / 1.15), ["["], has, repeat=True)
        R.add("tool.size_up", "Brush size larger", "Tools",
              lambda: self.bsize.scale(1.15), ["]"], has, repeat=True)

        # --- Quick mask
        R.add("quick.edit", "Quick mask: edit / apply", "Quick mask", self._quick_edit_toggle, ["U"], has,
              checked=lambda: self.quick_edit)
        R.add("quick.clear", "Quick mask: clear", "Quick mask", self._quick_clear, ["Y"], has)
        R.add("quick.invert", "Quick mask: invert", "Quick mask", self._quick_invert, ["I"], has)
        R.add("quick.use", "Quick mask: limit painting", "Quick mask",
              lambda: setattr(e, "quick_mask_enabled", not e.quick_mask_enabled), [], has,
              checked=lambda: e.quick_mask_enabled)

        # --- Layers
        R.add("layer.add_paint", "Add paint layer", "Layer", lambda: self._add_layer("paint"), [], has)
        R.add("layer.add_fill", "Add fill layer", "Layer", lambda: self._add_layer("fill"), [], has)
        R.add("layer.add_group", "Add folder", "Layer", lambda: self._add_layer("group"), [], has)
        R.add("layer.copy", "Copy layer", "Layer", self._copy_layers, ["Ctrl+C"], lay_ok)
        R.add("layer.cut", "Cut layer", "Layer", lambda: self._copy_layers(cut=True), ["Ctrl+X"], lay_ok)
        R.add("layer.paste", "Paste layer", "Layer", self._paste_layers, ["Ctrl+V"], has_clip)
        R.add("layer.duplicate", "Duplicate layer", "Layer", lambda: e.duplicate_layer(layer=e.layer), ["Ctrl+D"], lay_ok)
        R.add("layer.delete", "Delete layer", "Layer", self._delete_selected, ["Delete"], lay_ok)
        R.add("layer.group", "Group layers into a folder", "Layer", self._group_selected, ["Ctrl+G"], lay_ok)
        R.add("layer.ungroup", "Ungroup folder", "Layer", lambda: e.ungroup(e.layer), [], is_group)
        R.add("layer.copy_content", "Copy layer content", "Layer", self._copy_content, ["Ctrl+Shift+C"], lay_ok)
        R.add("layer.paste_content", "Paste layer content", "Layer", self._paste_content, ["Ctrl+Shift+V"],
              has_content_clip)
        R.add("layer.up", "Move layer up", "Layer", lambda: self._nudge(+1), [], lambda: self._can_nudge(+1))
        R.add("layer.down", "Move layer down", "Layer", lambda: self._nudge(-1), [], lambda: self._can_nudge(-1))
        R.add("layer.mask_white", "Add white mask (shows everything)", "Layer", lambda: e.add_mask(1.0), [], lay_ok)
        R.add("layer.mask_black", "Add black mask (hides everything)", "Layer", lambda: e.add_mask(0.0), [], lay_ok)
        R.add("layer.mask_remove", "Remove painted mask", "Layer", e.remove_mask, [], self._mask_ok)
        R.add("layer.mask_toggle", "Disable / enable mask", "Layer", lambda: self._toggle_mask(e.layer), [], lay_ok,
              checked=lambda: e.layer is not None and not e.layer.mask_enabled)
        R.add("layer.clear", "Clear painting", "Layer", e.clear_paint, [],
              lambda: lay_ok() if lay_ok() is not True else (True if e.layer.kind == "paint" else "Only paint layers hold painting."))
        R.add("layer.select_up", "Select layer above", "Layer", lambda: self._select_step(+1), [], lay_ok)
        R.add("layer.select_down", "Select layer below", "Layer", lambda: self._select_step(-1), [], lay_ok)

        # --- Viewport (Painter defaults)
        for i, name in enumerate(DISPLAY_MODES):
            R.add(f"view.mode{i}", f"Show {name}", "Viewport",
                  lambda i=i: (setattr(e.renderer, "mode", i), setattr(e, "dirty", True)), [], has,
                  checked=lambda i=i: e.renderer.mode == i)
        R.add("view.material", "Display material", "Viewport",
              lambda: (setattr(e.renderer, "mode", 0), setattr(e, "dirty", True)), ["M"], has)
        R.add("view.next_channel", "Display next channel", "Viewport", lambda: self._cycle_display(CHANNEL_MODES, 1),
              ["C"], has)
        R.add("view.prev_channel", "Display previous channel", "Viewport",
              lambda: self._cycle_display(CHANNEL_MODES, -1), ["Shift+C"], has)
        R.add("view.next_map", "Display next mesh map", "Viewport", lambda: self._cycle_display(MESHMAP_MODES, 1),
              ["B"], has)
        R.add("view.prev_map", "Display previous mesh map", "Viewport", lambda: self._cycle_display(MESHMAP_MODES, -1),
              ["Shift+B"], has)
        R.add("view.split", "3D and 2D views", "Viewport", lambda: self._set_view(VIEW_SPLIT), ["F1"], has,
              checked=lambda: self.view_mode == VIEW_SPLIT)
        R.add("view.3d", "3D view only", "Viewport", lambda: self._set_view(VIEW_3D), ["F2"], has,
              checked=lambda: self.view_mode == VIEW_3D)
        R.add("view.2d", "2D view only", "Viewport", lambda: self._set_view(VIEW_2D), ["F3"], has,
              checked=lambda: self.view_mode == VIEW_2D)
        R.add("view.swap", "Swap 2D / 3D views", "Viewport", lambda: setattr(self, "view_swap", not self.view_swap),
              ["F4"], has, checked=lambda: self.view_swap)
        R.add("view.persp", "Perspective camera", "Viewport", lambda: setattr(e.camera, "ortho", False), ["F5"], has,
              checked=lambda: not e.camera.ortho)
        R.add("view.ortho", "Orthographic camera", "Viewport", lambda: setattr(e.camera, "ortho", True), ["F6"], has,
              checked=lambda: e.camera.ortho)
        R.add("view.frame", "Frame mesh", "Viewport", lambda: e.camera.frame(e.mesh.center, e.mesh.radius), ["F"], has)
        R.add("view.hide_ui", "Hide panels (maximise viewport)", "Viewport",
              lambda: setattr(self, "ui_hidden", not self.ui_hidden), ["Tab"], has, checked=lambda: self.ui_hidden)
        R.add("view.isolate", "Isolate texture set", "Viewport", lambda: setattr(self, "isolate", not self.isolate),
              ["Alt+Q"], multi_sets, checked=lambda: self.isolate)
        R.add("view.material_tiles", "Material tiles...", "Viewport", lambda: setattr(self.tiles_ui, "open", True), [], has)
        R.add("view.frame_uv_tiles", "Frame UV tiles", "Viewport", lambda: self.uv.fit_tiles(e, self._uv_input()[0].size), [], has)
        R.add("view.pause", "Pause engine computation", "Viewport",
              lambda: (setattr(self, "paused", not self.paused),
                       self.msg("Engine paused: the viewport stops updating (Shift+Esc resumes)." if self.paused
                                else "Engine resumed")), ["Shift+Escape"], has, checked=lambda: self.paused)
        R.add("view.reset_2d", "Reset 2D view", "Viewport",
              lambda: self.uv.fit_tiles(e, self._uv_input()[0].size) if e.ts.tiles is not None else self.uv.reset(), [], has)
        R.add("view.uv_wire", "UV wireframe", "Viewport", lambda: setattr(self.uv, "wire", not self.uv.wire), [], has,
              checked=lambda: self.uv.wire)

        # --- Painter shortcuts whose feature doesn't exist yet: listed (and rebindable) so they explain themselves
        manip = "There is no on-screen manipulator yet: hold S and drag (left rotate, middle move, right scale) " \
                "to place stencils and projection images."
        for cid, name, keys in (("manip.show", "Show / hide manipulator", ["Q"]),
                                ("manip.bigger", "Increase manipulator size", ["="]),
                                ("manip.smaller", "Decrease manipulator size", ["-"]),
                                ("manip.space", "Cycle manipulation spaces", ["T"]),
                                ("manip.translate", "Manipulator: translate", ["W"]),
                                ("manip.rotate", "Manipulator: rotate", ["E"]),
                                ("manip.scale", "Manipulator: scale", ["R"]),
                                ("manip.surface", "Manipulator: surface", ["Shift+W"]),
                                ("manip.warp", "Toggle warp edit mode", ["Shift+V"])):
            tool = {"manip.translate": "translate", "manip.rotate": "rotate", "manip.scale": "scale", "manip.show": None}
            if cid in tool:
                R.add(cid, name, "Projection", lambda selected=tool[cid]: self._projection_tool(selected), keys,
                      self._projection_eligible,
                      checked=lambda selected=tool[cid]: bool(self.material_ui.transform_tool) if selected is None else self.material_ui.transform_tool == selected)
            else:
                R.add(cid, name, NA, noop, keys, na(manip), in_palette=False)
        R.add("na.render", "Rendering mode (Iray)", NA, noop, ["F10"], na("Iray rendering isn't available in Strata yet."),
              in_palette=False)
        R.add("na.particles", "Paint / Eraser / Projection + particles", NA, noop, ["Ctrl+1", "Ctrl+2", "Ctrl+3"],
              na("Particle brushes aren't available in Strata yet."), in_palette=False)
        R.add("na.anim", "Toggle animation (particles)", NA, noop, ["Space"],
              na("Particle animation isn't available in Strata yet."), in_palette=False)
        R.add("na.excluded", "Hide / ignore excluded geometry", NA, noop, ["Alt+H"],
              na("Hiding excluded geometry isn't available in Strata yet."), in_palette=False)

        for w in DOCKED + FLOATING:
            R.add("win." + w, w, "Window", lambda w=w: self._show_win(w), [], checked=lambda w=w: self.show[w])
        R.add("win.reset", "Reset layout", "Window", self._reset_layout)
        R.add("win.palette", "Command palette", "Window", self.palette.request, ["Ctrl+K"], in_palette=False)
        R.add("help.shortcuts", "Shortcuts and mouse controls", "Help", lambda: self._show_win(W_KEYS, True))
        R.add("layer.channels", "Channels and shaders...", "Layer", lambda:setattr(self.channels_ui,"open",True))
        R.add("layer.authored", "Paths, ribbons and text...", "Layer", lambda:setattr(self.authored_ui,"open",True))
        R.add("assets.import_coverage", "Painter import coverage...", "Assets", lambda: setattr(self.import_ui,"open",True))
        R.add("assets.sp_rescan", "Rescan Substance Painter assets", "Assets",
              lambda: (self._scan_substance(), self.msg(f"Found {len(self.sp_items)} Substance assets")))
        R.add("assets.sp_folder", "Add Substance asset folder...", "Assets", self._add_sp_folder)
        R.add("assets.sp_tab", "Show Substance Painter assets", "Assets",
              lambda: (setattr(self, "asset_tab_request", "substance"), self._show_win(W_ASSETS, True)))

        for name in SMART_MATERIALS:
            R.add("smart." + name, f"Add smart material: {name}", "Assets", lambda n=name: self._add_smart(n), [], has)
        for name in MATERIALS:
            R.add("mat." + name, f"Use material: {name}", "Assets", lambda n=name: self._use_material(n), [], has)
            R.add("matfill." + name, f"Add fill layer: {name}", "Assets", lambda n=name: self._add_fill_material(n), [], has)
        for k in range(1, len(GENERATORS)):
            R.add(f"gen.{k}", f"Mask generator: {GENERATORS[k]}", "Assets", lambda k=k: self._apply_generator(k), [], lay_ok)
