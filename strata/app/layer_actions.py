"""App: layer actions, selection, clipboard, grouping and fill/smart materials."""
from __future__ import annotations

import copy
import numpy as np
from imgui_bundle import imgui
from ..stack.channels import CHANNEL_DESCRIPTORS
from ..stack.layers import GENERATORS
from ..material.presets import MATERIALS, SMART_MATERIALS
try:
    from imgui_bundle import portable_file_dialogs as pfd
except Exception:  # pragma: no cover
    pfd = None
from .common import CONTENT_FIELDS


class LayerActionsMixin:
    # ------------------------------------------------------------------ actions
    def _has(self):
        return True if self.engine.comp is not None else "No project is open."

    def _lay_ok(self):
        if self.engine.comp is None:
            return "No project is open."
        return True if self.engine.layer is not None else "Select a layer in the Layer Stack first."

    def _mask_ok(self):
        r = self._lay_ok()
        if r is not True:
            return r
        return True if self.engine.layer.has_mask else "This layer has no painted mask."

    def _set_mode(self, m):
        self.engine.brush.mode = m

    def _set_target(self, t):
        self.engine.end_stroke()
        self.drag = None
        self.engine.brush.target = t
        if t == 1:
            self.engine.set_mask_paint_target(None)

    def _insert_point(self):
        """(parent, index) just above the selected layer, inside its folder if it is in one."""
        eng = self.engine
        lay = eng.layer
        f = eng.find(lay) if lay is not None else None
        if not f:
            return None, len(eng.layers)
        _, i, parent = f
        return parent, i + 1

    def _add_layer(self, kind):
        parent, idx = self._insert_point()
        self.engine.add_layer(kind, index=idx, parent=parent)
        if kind != "group":
            self.engine.brush.target = 0

    def _delete_selected(self):
        eng = self.engine
        sel = self._top_selected()
        if len(sel) <= 1:
            if eng.layer is not None:
                eng.delete_layer(layer=eng.layer)
            return
        eng._push_undo(eng._snapshot_stack())        # one undo step for the whole selection
        for l in sel:
            f = eng.find(l)
            if f:
                f[0].remove(l)
        eng.ts.focus = None
        eng.ts.selected = min(max(eng.ts.selected, 0), len(eng.layers) - 1)
        eng.dirty = True

    def _drop_layer_on(self, src, dst, placement="auto"):
        """Layer drag-and-drop: onto a folder = into it, onto a layer = just above it, None = bottom."""
        eng = self.engine
        moved = self._top_selected() if src.uid in self.sel_uids else [src]
        if any(layer is dst for layer in moved):
            return
        if dst is not None and any(any(l is dst for l in layer.walk()) for layer in moved):
            self.msg("A folder can't be moved into itself.")
            return
        if dst is None:
            parent, index = None, 0
        elif dst.is_group and placement in ("auto", "inside"):
            parent, index = dst, len(dst.children)
            dst.expanded = True
        else:
            lst, i, parent = eng.find(dst)
            index = i if placement == "below" else i + 1
        eng.move_layers_to(moved, parent, index)
        primary = src if any(layer is src for layer in moved) else moved[-1]
        eng.select(primary)
        self.sel_uids = {layer.uid for layer in moved}
        self._last_primary = primary.uid
        eng.dirty = True

    def _nudge(self, delta):
        eng = self.engine
        lay = eng.layer
        lst, i, parent = eng.find(lay)
        j = i + delta
        if 0 <= j < len(lst):
            eng.move_layer_to(lay, parent, j)
            eng.select(lay)

    def _can_nudge(self, delta):
        r = self._lay_ok()
        if r is not True:
            return r
        lst, i, _ = self.engine.find(self.engine.layer)
        if 0 <= i + delta < len(lst):
            return True
        return "Already at the top." if delta > 0 else "Already at the bottom."

    def _flat(self):
        """Visible layer rows, top of the stack first: (layer, depth, parent)."""
        out = []

        def rec(lst, depth, parent):
            for lay in reversed(lst):
                out.append((lay, depth, parent))
                if lay.is_group and lay.expanded:
                    rec(lay.children, depth + 1, lay)
        rec(self.engine.layers, 0, None)
        return out

    def _select_step(self, step):
        rows = [r[0] for r in self._flat()]
        lay = self.engine.layer
        if not rows:
            return
        i = next((k for k, l in enumerate(rows) if l is lay), 0)
        self.engine.select(rows[int(np.clip(i - step, 0, len(rows) - 1))])

    def _top_selected(self):
        """Selected layers, minus those already inside a selected folder (stack order, bottom first)."""
        sel = self._sel_layers()
        return [l for l in sel if not any(o is not l and o.is_group and any(c is l for c in o.walk()) for o in sel)]

    # -- clipboard (Painter: Ctrl+C / X / V, Ctrl+Shift+C / V for the content)
    def _release_clip(self):
        for lay in self.clipboard:
            for l in lay.walk():
                self.engine._release_layer(l)
        self.clipboard = []

    def _copy_layers(self, cut=False):
        eng = self.engine
        sel = self._top_selected()
        if not sel:
            return
        self._release_clip()
        self.clipboard = eng.clone_layers(sel)
        for c, l in zip(self.clipboard, sel):
            c.name = l.name
        if cut:
            self._delete_selected()
        self.msg(f"{'Cut' if cut else 'Copied'} {len(sel)} layer{'s' if len(sel) > 1 else ''}")

    def _paste_layers(self):
        eng = self.engine
        parent, idx = self._insert_point()
        eng._push_undo(eng._snapshot_stack())
        last = None
        clones = eng.clone_layers(self.clipboard)
        for j, (l, c) in enumerate(zip(self.clipboard, clones)):
            c.name = l.name
            last = eng.add_layer(layer=c, index=idx + j, parent=parent, record=False)
        if last is not None:
            eng.select(last)
        self.msg(f"Pasted {len(self.clipboard)} layer{'s' if len(self.clipboard) > 1 else ''}")

    def _copy_content(self):
        eng = self.engine
        lay = eng.layer
        if lay.kind == "group":
            self.msg("Folders have no content of their own to copy.")
            return
        if self.content_clip and self.content_clip[0] == "paint":
            for t in self.content_clip[1].values():
                t.release()
        if lay.kind == "paint":
            self.content_clip = ("paint", {k: eng.gpu.clone(t) for k, t in lay.tex.items()})
        else:
            self.content_clip = ("fill", {k: copy.deepcopy(getattr(lay, k)) for k in CONTENT_FIELDS})
        self.msg(f"Copied the content of '{lay.name}'")

    def _paste_content(self):
        eng = self.engine
        lay = eng.layer
        kind, data = self.content_clip
        if lay.kind != kind:
            self.msg(f"The copied content comes from a {kind} layer: select a {kind} layer to paste it into.")
            return
        if kind == "paint":
            eng._push_undo(("tex", lay, {k: eng.gpu.clone(t) for k, t in lay.tex.items()}))
            for k, t in data.items():
                if k in lay.tex:
                    eng.gpu.blit(t, lay.tex[k])
        else:
            self._edit_properties("Paste layer content", [(lay, copy.deepcopy(data))])
        eng.dirty = True
        self.msg(f"Pasted content into '{lay.name}'")

    def _group_selected(self):
        eng = self.engine
        sel = self._top_selected()
        if not sel:
            return
        grp = eng.group_layers(sel, "Folder")
        eng.select(grp)
        self.sel_uids = {grp.uid}
        self.msg(f"Grouped {len(sel)} layer{'s' if len(sel) > 1 else ''} into a folder")

    def _toggle_mask(self, lay):
        self._edit_properties("Toggle layer mask", [(lay, {"mask_enabled": not lay.mask_enabled})])
        self.msg(f"Mask of '{lay.name}' {'enabled' if lay.mask_enabled else 'disabled'}  (Shift+click the mask)")

    def _use_material(self, name):
        """Click a material: set the selected fill layer's material, otherwise the brush's."""
        eng = self.engine
        col, r, m = MATERIALS[name]
        lay = eng.layer
        if lay is not None and lay.kind == "fill" and eng.brush.target == 0:
            self._edit_properties("Apply material " + name, [
                (l, {"color": list(col), "rough": r, "metal": m})
                for l in self._sel_layers() if l.kind == "fill"])
            self.msg(f"Fill material set to {name}")
        else:
            eng.brush.color, eng.brush.rough, eng.brush.metal = list(col), r, m
            self.msg(f"Brush material set to {name}")

    def _add_fill_material(self, name, index=None, parent=None):
        eng = self.engine
        col, r, m = MATERIALS[name]
        if index is None:
            parent, index = self._insert_point()
        lay = eng.add_layer("fill", name=name, index=index, parent=parent)
        lay.color, lay.rough, lay.metal = list(col), r, m
        eng.brush.target = 0
        eng.dirty = True

    def _add_smart(self, name, index=None, parent=None):
        eng = self.engine
        if name in ("Painted Steel Damage","Paintable Hole"):
            try:eng.add_smart_material(name,index=index,parent=parent)
            except ValueError as error:
                self.msg(str(error))
                return
        elif index is None:
            eng.add_smart_material(name)
        else:
            eng._push_undo(eng._snapshot_stack())
            for j, lay in enumerate(SMART_MATERIALS[name]()):
                eng.add_layer(layer=lay, index=index + j, parent=parent, record=False)
        self.msg(f"Added smart material: {name}")

    def _apply_generator(self, kind, layer=None):
        eng = self.engine
        if layer is not None and not any(l is layer for l in self._sel_layers()):
            eng.select(layer)
            self._sync_selection()
        self._edit_properties("Apply mask generator", [
            (l.gen, {"kind": kind}) for l in self._sel_layers() or [eng.layer]])
        self.msg(f"Mask generator: {GENERATORS[kind]}")

    # ------------------------------------------------------------------ selection
    def _sel_layers(self):
        return [l for l in self.engine.all_layers() if l.uid in self.sel_uids]

    def _sync_selection(self):
        eng = self.engine
        prim = eng.layer
        if (self.material_ui.transform_tool and
                (prim is None or prim.pid != self.material_ui.transform_layer_pid or (not prim.maps and prim.authored is None))):
            self._finish_fill_projection(cancel=True)
            self.material_ui.transform_tool = None
        if prim is None:
            self.sel_uids, self._last_primary = set(), None
            return
        if prim.uid != self._last_primary:
            self.sel_uids = {prim.uid}
            rows = [r[0] for r in self._flat()]
            self._anchor = next((k for k, l in enumerate(rows) if l is prim), -1)
        self.sel_uids &= {l.uid for l in eng.all_layers()}
        self.sel_uids.add(prim.uid)
        self._last_primary = prim.uid

    def _click_layer(self, lay, target=None, rows=None):
        """Select a layer row (Ctrl toggles, Shift selects a range of visible rows)."""
        eng = self.engine
        io = imgui.get_io()
        rows = rows if rows is not None else [r[0] for r in self._flat()]
        i = next((k for k, l in enumerate(rows) if l is lay), -1)
        if io.key_ctrl and target is None:
            if lay.uid in self.sel_uids and len(self.sel_uids) > 1:
                self.sel_uids.discard(lay.uid)
                if lay is eng.layer:
                    eng.select(next(l for l in rows if l.uid in self.sel_uids))
            else:
                self.sel_uids.add(lay.uid)
                eng.select(lay)
        elif io.key_shift and target is None and 0 <= self._anchor < len(rows) and i >= 0:
            a, b = sorted((self._anchor, i))
            self.sel_uids = {rows[j].uid for j in range(a, b + 1)}
            eng.select(lay)
        else:
            self.sel_uids = {lay.uid}
            eng.select(lay)
            self._anchor = i
        self._last_primary = eng.layer.uid if eng.layer is not None else None
        if target is not None:
            eng.brush.target = target
            if target == 1:
                eng.set_mask_paint_target(None)
        eng.dirty = True

    def _editing_context(self):
        """Shared target breadcrumb; display inspection never determines paint writes."""
        eng, b = self.engine, self.engine.brush
        if eng.ts is None:
            return "No project"
        parts = [eng.ts.name]
        if b.target == 2:
            parts.append("Quick mask")
        elif eng.layer is not None:
            parts += [eng.layer.name, "Mask" if b.target == 1 else "Content"]
            effect = eng.active_mask_paint() if b.target == 1 else None
            if effect is not None:
                parts.append(effect.name)
        else:
            parts.append("No layer selected")
        return " > ".join(parts)

    def _writing_channels(self):
        b = self.engine.brush
        if b.target:
            return "Grayscale"
        if b.user_channel:
            return b.user_channel
        return ", ".join(c.value_label or c.label for c in CHANNEL_DESCRIPTORS if b.enabled[c.index]) or "None"
