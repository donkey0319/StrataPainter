"""App: docking layout and split view."""
from __future__ import annotations

import numpy as np
from imgui_bundle import imgui
from ..ui.theme import ACCENT, V2, col32
try:
    from imgui_bundle import portable_file_dialogs as pfd
except Exception:  # pragma: no cover
    pfd = None
from .common import W_ASSETS, W_TSL, W_LAYERS, W_TSS, W_PROPS, W_AI, VIEW_3D, VIEW_2D


class LayoutMixin:
    # ------------------------------------------------------------------ docking layout
    def dock_host(self, area, active=True):
        """Invisible window holding the dockspace. Returns the central (viewport) rect."""
        x, y, w, h = area
        imgui.set_next_window_pos(V2(x, y))
        imgui.set_next_window_size(V2(w, h))
        W = imgui.WindowFlags_
        flags = (W.no_title_bar | W.no_collapse | W.no_resize | W.no_move | W.no_bring_to_front_on_focus
                 | W.no_nav_focus | W.no_background | W.no_docking | W.no_saved_settings | W.no_scrollbar)
        if not active:
            flags |= W.no_inputs
        imgui.push_style_var(imgui.StyleVar_.window_padding, V2(0, 0))
        imgui.push_style_var(imgui.StyleVar_.window_border_size, 0.0)
        imgui.begin("##dock_host", None, flags)
        imgui.pop_style_var(2)
        self.dock_id = imgui.get_id("StrataDockspace")
        I = imgui.internal
        if active and (self.need_layout or I.dock_builder_get_node(self.dock_id) is None):
            self._build_layout(w, h)
            self.need_layout = False
            self._save_settings()
        D = imgui.DockNodeFlags_
        dflags = D.passthru_central_node | D.no_docking_over_central_node
        if not active:
            dflags |= D.keep_alive_only
        imgui.dock_space(self.dock_id, V2(0, 0), dflags)
        imgui.end()
        node = I.dock_builder_get_central_node(self.dock_id) if active else None
        if node is None:
            return area
        return (node.pos.x, node.pos.y, max(node.size.x, 1), max(node.size.y, 1))

    def _build_layout(self, w, h):
        I = imgui.internal
        s = self.ui_scale
        did = self.dock_id
        I.dock_builder_remove_node(did)
        I.dock_builder_add_node(did, I.DockNodeFlagsPrivate_.dock_space)
        I.dock_builder_set_node_size(did, V2(w, h))
        left_px = min(260 * s, w * 0.24)
        right_px = min(370 * s, (w - left_px) * 0.42)
        sp = I.dock_builder_split_node(did, imgui.Dir.left, left_px / w)
        left, rest = sp.id_at_dir, sp.id_at_opposite_dir
        sp = I.dock_builder_split_node(rest, imgui.Dir.right, right_px / max(w - left_px, 1))
        right = sp.id_at_dir                      # the other side is the viewport (central node)
        sp = I.dock_builder_split_node(right, imgui.Dir.up, min(0.14, 96 * s / h))
        tsl, rrest = sp.id_at_dir, sp.id_at_opposite_dir
        sp = I.dock_builder_split_node(rrest, imgui.Dir.up, 0.47)
        layers, props = sp.id_at_dir, sp.id_at_opposite_dir
        I.dock_builder_dock_window(W_ASSETS, left)
        I.dock_builder_dock_window(W_TSL, tsl)
        I.dock_builder_dock_window(W_LAYERS, layers)
        I.dock_builder_dock_window(W_TSS, layers)      # tabbed behind Layer Stack, as in Painter
        I.dock_builder_dock_window(W_PROPS, props)
        I.dock_builder_dock_window(W_AI, props)
        I.dock_builder_finish(did)
        self._focus_layers = 3

    def _split_view(self, vp):
        x, y, w, h = vp
        if self.view_mode == VIEW_3D:
            self.vp_rect, self.uv_rect = vp, (0, 0, 0, 0)
        elif self.view_mode == VIEW_2D:
            self.vp_rect, self.uv_rect = (x, y, 0, 0), vp
        else:
            # the divider between the views can be dragged; split_frac is the left view's share
            half = int(np.clip(round(w * self.split_frac), 60, max(w - 60, 61)))
            a, b = (x, y, half - 1, h), (x + half + 1, y, w - half - 1, h)
            self.vp_rect, self.uv_rect = (b, a) if self.view_swap else (a, b)      # F4 swaps the sides
            self._split_hit = (x + half, y, y + h, x, w)
            hot = self.drag == "split" or self._over_split()
            if hot:
                imgui.set_mouse_cursor(imgui.MouseCursor_.resize_ew)
            imgui.get_background_draw_list().add_rect_filled(
                V2(x + half - (2 if hot else 1), y), V2(x + half + (2 if hot else 1), y + h),
                col32(*ACCENT, 0.9) if hot else col32(0.2, 0.21, 0.23))
            return
        self._split_hit = None

    def _over_split(self):
        """Mouse over the 3D / 2D divider (a few pixels either side of it)."""
        if self._split_hit is None or self.drag:
            return False
        io = imgui.get_io()
        mx, my = io.mouse_pos
        sx, y0, y1 = self._split_hit[:3]
        return abs(mx - sx) <= 4 * self.ui_scale and y0 <= my < y1 and not io.want_capture_mouse
