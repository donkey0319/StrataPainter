"""App: Assets panel and asset thumbnails."""
from __future__ import annotations

import numpy as np
from imgui_bundle import imgui
from ..stack.layers import GENERATORS
from ..material.presets import MATERIALS, SMART_MASKS
from ..material.materialpreview import MaterialPreviews
from ..material.presets import fill as preset_fill
from ..ui.theme import ACCENT, ICON, V2, col32
try:
    from imgui_bundle import portable_file_dialogs as pfd
except Exception:  # pragma: no cover
    pfd = None
from .common import GEN_INFO, _tip, _ellipsize


class AssetsPanelMixin:
    # --- Assets ---------------------------------------------------------------
    def assets_panel(self):
        s = self.ui_scale
        tabs = [("Smart", "smart", "Smart materials: ready-made layer stacks"),
                ("Masks", "recipe", "Editable smart masks"),
                ("Materials", "mat", "Single materials"),
                ("Generators", "gen", "Mask generators driven by the baked mesh maps"),
                ("Native", "native", "Portable native materials, masks, brushes and export templates"),
                ("Substance", "substance", "Smart materials and smart masks from Substance 3D Painter\n"
                                           "(your shelf and Painter's starter assets)")]
        kind = getattr(self, "asset_tab", "smart")
        req, self.asset_tab_request = getattr(self, "asset_tab_request", None), None
        if imgui.begin_tab_bar("##asset_tabs", imgui.TabBarFlags_.fitting_policy_shrink):
            for label, k, tip in tabs:
                flags = imgui.TabItemFlags_.set_selected if req == k else 0
                if imgui.begin_tab_item(label, None, flags)[0]:
                    kind = k
                    imgui.end_tab_item()
                _tip(tip)
            imgui.end_tab_bar()
        self.asset_tab = kind
        imgui.set_next_item_width(-70 * s)
        _, self.asset_query = imgui.input_text_with_hint("##asearch", f"{ICON.search}  Search", self.asset_query)
        imgui.same_line()
        imgui.set_next_item_width(-1)
        ch, t = imgui.slider_int("##thumb", self.thumb, 40, 140, "")
        if ch:
            self.thumb = t
        if imgui.is_item_deactivated_after_edit():
            self._save_settings()
        _tip("Thumbnail size")
        if kind == "substance":
            self._substance_assets()
            return
        if kind == "native":
            self.native_ui.draw()
            return
        hint = {"recipe": "Double-click or drop on a layer to append mask effects.",
                "smart": "Double-click or drag onto the Layer Stack.",
                "mat": "Click: use for brush / selected fill.  Double-click or drag: new fill layer.",
                "gen": "Double-click, or drag onto a layer, to drive its mask."}[kind]
        imgui.push_text_wrap_pos(0)
        imgui.text_disabled(hint)
        imgui.pop_text_wrap_pos()
        imgui.begin_child("##grid")
        q = self.asset_query.lower().strip()
        items = []
        for gi, (k, key) in enumerate(self._assets):
            if k != kind:
                continue
            label = GENERATORS[key] if k == "gen" else key
            if q and q not in label.lower():
                continue
            items.append((gi, k, key, label))
        t = self.thumb * s
        sp = imgui.get_style().item_spacing.x
        cols = max(1, int((imgui.get_content_region_avail().x + sp) // (t + sp)))
        for n, (gi, k, key, label) in enumerate(items):
            if n % cols:
                imgui.same_line()
            self._asset_tile(gi, k, key, label, t)
        if not items:
            imgui.text_disabled("Nothing matches.")
        imgui.end_child()

    def _substance_assets(self):
        """Assets > Substance: Painter smart materials / masks found on disk, with their thumbnails."""
        s = self.ui_scale
        self._poll_thumbs()
        n_mat = sum(1 for i in self.sp_items if i.kind == "smart_material")
        n_msk = len(self.sp_items) - n_mat
        half = max((imgui.get_content_region_avail().x - 1) / 2, 40 * s)
        self.sp_kind = self._seg("##spkind", [f"Smart materials ({n_mat})", f"Smart masks ({n_msk})"], self.sp_kind,
                                 ["Painter layer presets: double-click or drag onto the Layer Stack",
                                  "Painter mask presets: double-click to apply to the selected layer,\n"
                                  "or drag onto a layer"], width=half)
        if self._icon_btn(ICON.open, "Add a folder with .spsm / .spmsk files"):
            self._add_sp_folder()
        imgui.same_line()
        if self._icon_btn(ICON.refresh, "Rescan folders"):
            self._scan_substance()
        imgui.same_line()
        imgui.push_text_wrap_pos(0)
        imgui.text_disabled("Approximated: Painter's procedural textures become Strata generators and noise.")
        imgui.pop_text_wrap_pos()
        want = "smart_material" if self.sp_kind == 0 else "smart_mask"
        q = self.asset_query.lower().strip()
        items = [(i, it) for i, it in enumerate(self.sp_items) if it.kind == want
                 and (not q or q in it.name.lower() or q in it.category.lower() or q in it.source.lower())]
        imgui.begin_child("##spgrid")
        if not self.sp_items:
            imgui.push_text_wrap_pos(0)
            imgui.text_disabled("No Substance Painter smart materials or masks were found. Painter's starter "
                                "assets and your shelf are picked up automatically when Painter is installed; "
                                "otherwise add a folder, or drag a .spsm / .spmsk / .spp file onto the window.")
            imgui.pop_text_wrap_pos()
            if imgui.button("Add folder...", V2(-1, 0)):
                self._add_sp_folder()
            if imgui.button("Import a file...", V2(-1, 0)):
                self._ask_import_preset()
        t = self.thumb * s
        sp = imgui.get_style().item_spacing.x
        cols = max(1, int((imgui.get_content_region_avail().x + sp) // (t + sp)))
        last_cat = None
        n = 0
        for idx, it in items:
            cat = f"{it.source} / {it.category}" if it.category else it.source
            if cat != last_cat:
                if n:
                    imgui.new_line()
                imgui.text_disabled(cat)
                last_cat, n = cat, 0
            if n % cols:
                imgui.same_line()
            self._sp_tile(idx, it, t)
            n += 1
        if self.sp_items and not items:
            imgui.text_disabled("Nothing matches.")
        imgui.end_child()

    def _sp_tile(self, idx, it, t):
        imgui.push_id(f"sp{idx}")
        p = imgui.get_cursor_screen_pos()
        th = imgui.get_text_line_height()
        clicked = imgui.invisible_button("##tile", V2(t, t + th + 4))
        hovered = imgui.is_item_hovered()
        dbl = hovered and imgui.is_mouse_double_clicked(0)
        dl = imgui.get_window_draw_list()
        sel = self.asset_sel == ("sp", idx)
        dl.add_rect_filled(p, V2(p.x + t, p.y + t), col32(0.2, 0.21, 0.23) if hovered else col32(0.155, 0.16, 0.17), 4)
        # draw the thumbnail once the tile is on screen (lazy loading)
        tex = self._sp_thumb(it.path) if imgui.is_item_visible() else self.sp_thumbs.get(it.path)
        if tex is not None:
            dl.add_image(imgui.ImTextureRef(tex.glo), V2(p.x + 2, p.y + 2), V2(p.x + t - 2, p.y + t - 2))
        else:
            self._ball(dl, p.x + t / 2, p.y + t / 2, t * 0.3, (0.35, 0.36, 0.38), 0.6, 0.0)
        if it.kind == "smart_mask":
            dl.add_text(V2(p.x + 5, p.y + 3), col32(1, 1, 1, 0.8), "mask")
        if sel or hovered:
            dl.add_rect(p, V2(p.x + t, p.y + t), col32(*ACCENT, 1.0 if sel else 0.6), rounding=4, thickness=2)
        name = _ellipsize(it.name, t)
        tw = imgui.calc_text_size(name).x
        dl.add_text(V2(p.x + (t - tw) / 2, p.y + t + 2), imgui.get_color_u32(imgui.Col_.text), name)
        if imgui.begin_drag_drop_source():
            imgui.set_drag_drop_payload_py_id("STRATA_SP", idx)
            imgui.text(it.name)
            imgui.text_disabled("Drop on the Layer Stack" if it.kind == "smart_material" else "Drop on a layer")
            imgui.end_drag_drop_source()
        if clicked:
            self.asset_sel = ("sp", idx)
        if dbl:
            if self.engine.comp is None:
                self.msg("Open or create a project first.")
            elif it.kind == "smart_material":
                self._add_sp_smart(it.path)
            elif self._lay_ok() is True:
                self._apply_sp_mask(it.path)
            else:
                self.msg("Select a layer first, then apply the smart mask to it.")
        if hovered and imgui.begin_item_tooltip():
            imgui.text(it.name)
            imgui.text_disabled(("Smart material" if it.kind == "smart_material" else "Smart mask")
                                + (f"  -  {it.category}" if it.category else "") + f"  -  {it.source}")
            cached = next((v for k, v in self.sp_cache.items() if k[0] == it.path), None)
            if cached is not None and it.kind == "smart_material":
                imgui.text_disabled("Layers: " + ", ".join(il.layer.name for il in cached.layers))
            imgui.text_disabled(it.path)
            imgui.end_tooltip()
        imgui.pop_id()

    def _asset_tile(self, gi, kind, key, label, t):
        imgui.push_id(f"asset{gi}")
        p = imgui.get_cursor_screen_pos()
        th = imgui.get_text_line_height()
        clicked = imgui.invisible_button("##tile", V2(t, t + th + 4))
        hovered = imgui.is_item_hovered()
        dbl = hovered and imgui.is_mouse_double_clicked(0)
        dl = imgui.get_window_draw_list()
        sel = self.asset_sel == gi
        bg = col32(0.2, 0.21, 0.23) if hovered else col32(0.155, 0.16, 0.17)
        dl.add_rect_filled(p, V2(p.x + t, p.y + t), bg, 4)
        self._draw_asset_thumb(dl, kind, key, p, t)
        if sel or hovered:
            dl.add_rect(p, V2(p.x + t, p.y + t), col32(*ACCENT, 1.0 if sel else 0.6), rounding=4, thickness=2)
        name = _ellipsize(label, t)
        tw = imgui.calc_text_size(name).x
        dl.add_text(V2(p.x + (t - tw) / 2, p.y + t + 2), imgui.get_color_u32(imgui.Col_.text), name)
        if imgui.begin_drag_drop_source():
            imgui.set_drag_drop_payload_py_id("STRATA_ASSET", gi)
            imgui.text(label)
            imgui.text_disabled("Drop on the Layer Stack")
            imgui.end_drag_drop_source()
        if clicked:
            self.asset_sel = gi
            if kind == "mat":
                self._use_material(key)
        if dbl:
            if kind == "mat":
                self._add_fill_material(key)
            elif kind == "smart":
                self._add_smart(key)
            elif kind == "recipe" and self._lay_ok() is True:
                self._append_recipe(self.engine.layer,key)
            elif self._lay_ok() is True:
                self._apply_generator(key)
            else:
                self.msg("Select a layer first, then apply a mask generator to it.")
        if hovered and imgui.begin_item_tooltip():
            imgui.text(label)
            if kind == "smart":
                imgui.text_disabled("Layers: " + ", ".join(l.name for l in self._smart_cache[key]))
            elif kind == "mat":
                c, r, m = MATERIALS[key]
                imgui.text_disabled(f"Roughness {r:.2f}   Metallic {m:.0f}")
            else:
                imgui.text_disabled(GEN_INFO.get(key, ""))
            imgui.end_tooltip()
        imgui.pop_id()

    def _append_recipe(self, layer, key):
        from ..material.library import apply_smart_mask
        self._finish_property_edit()
        apply_smart_mask(self.engine,layer,key)

    def _sphere_preview(self, dl, layers, p, t, token=None):
        if not hasattr(self, "material_previews"):
            self.material_previews = MaterialPreviews(self.engine)
        try:
            texture = self.material_previews.texture(layers, token)
            dl.add_image(imgui.ImTextureRef(texture.glo), p, V2(p.x + t, p.y + t), V2(0, 1), V2(1, 0))
        except Exception as error:
            message = f"Material preview failed: {error}"
            if message != getattr(self, "_material_preview_error", None):
                self.msg(message)
                self._material_preview_error = message

    def _ball(self, dl, cx, cy, r, col, rough=0.5, metal=0.0):
        # Also used for the placeholder while a Substance thumbnail loads.
        layers = lambda: [preset_fill("Preview", "Steel", color=list(col), rough=rough, metal=metal, seed=0.0)]
        self._sphere_preview(dl, layers, V2(cx - r / 0.72, cy - r / 0.72), r * 2 / 0.72,
                             token=("ball", tuple(col), rough, metal))

    def _draw_asset_thumb(self, dl, kind, key, p, t):
        if kind == "mat":
            self._sphere_preview(dl, lambda: [preset_fill(key, key, seed=0.0)], p, t, token=("mat", key))
        elif kind == "recipe":
            if key not in self._recipe_cache:
                preview = preset_fill(key,"Ceramic",mask_effects=SMART_MASKS[key](),seed=0.)
                self._recipe_cache[key]=[preset_fill("Base","Rubber",seed=0.),preview]
            self._sphere_preview(dl,self._recipe_cache[key],p,t,token=("recipe",key))
        elif kind == "smart":
            self._sphere_preview(dl, self._smart_cache[key], p, t, token=("smart", key))
        else:
            m = t * 0.14
            a, b = V2(p.x + m, p.y + m), V2(p.x + t - m, p.y + t - m)
            W, K = col32(0.92, 0.92, 0.92), col32(0.06, 0.06, 0.06)
            G = col32(0.5, 0.5, 0.5)
            if key == 1:      # edge wear: bright rim
                dl.add_rect_filled(a, b, K, 3)
                dl.add_rect(a, b, W, rounding=3, thickness=t * 0.06)
            elif key == 2:    # dirt: dark corners
                dl.add_rect_filled_multi_color(a, b, K, G, K, W)
            elif key in (3, 5):
                dl.add_rect_filled_multi_color(a, b, W, W, K, K)
            elif key == 4:    # upward facing
                mid = V2(b.x, (a.y + b.y) / 2)
                dl.add_rect_filled(a, mid, W)
                dl.add_rect_filled_multi_color(V2(a.x, mid.y), b, G, G, K, K)
            else:             # noise
                rng = np.random.default_rng(key)
                n = 6
                cs = (b.x - a.x) / n
                for i in range(n):
                    for j in range(n):
                        v = float(rng.uniform(0.05, 0.95))
                        dl.add_rect_filled(V2(a.x + i * cs, a.y + j * cs), V2(a.x + (i + 1) * cs, a.y + (j + 1) * cs),
                                           col32(v, v, v))
