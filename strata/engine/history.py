"""Engine: undo/redo history, memory budget and payload application."""
from __future__ import annotations

import copy
import json
from ..stack.layers import Effect
from ..project import deltas
from ..project.transactions import capture_properties, restore_properties
from .common import TextureSet


class HistoryMixin:
    def _snapshot_stack(self, ts: TextureSet | None = None):
        ts = ts or self.ts
        return ("stack", ts, self._tree(ts.layers), ts.selected, ts.focus, self._edit_serial)

    def _push_undo(self, entry, clear_redo=True, journal_stroke=False):
        if getattr(self, "_tile_stroke", None) is not None:
            self._finish_stroke()
            serial_index = {"properties": 2, "resources": 2, "color_profile": 2, "bakes": 2, "mask": 3, "delta": 3}.get(entry[0])
            if serial_index is not None:
                entry = tuple(self._edit_serial if index == serial_index else value for index, value in enumerate(entry))
        self.commit_edit()
        self.journal.remember(self._edit_serial)
        if not journal_stroke:
            if entry[0] == "tex":
                for target in {"mask" if key == "mask" else "layer" for key in entry[2]}:
                    self.journal.invalidate(entry[1], target)
            elif entry[0] == "mask":
                self.journal.invalidate(entry[1], "mask")
            elif entry[0] == "delta":
                self.journal.invalidate(entry[1], entry[4])
        length = {"stack": 5, "tex": 3, "quick": 3}.get(entry[0])
        if length is not None:
            entry = (*entry[:length], self._edit_serial)
        self._serial_counter = max(self._serial_counter, self._edit_serial, self._saved_serial) + 1
        self._edit_serial = self._serial_counter
        self.journal.remember(self._edit_serial)
        self.undo_stack.append(entry)
        if clear_redo:
            dropped, self.redo_stack = self.redo_stack, []
            for e in dropped:
                self._release_entry(e)
        while len(self.undo_stack) > self.history_limit or self.history_usage() > self.history_budget_bytes:
            if not self.undo_stack:
                break
            self.memory_notice = "Older undo steps were released to stay within the history budget."
            self._release_entry(self.undo_stack.pop(0))

    def history_usage(self):
        textures = {}
        cpu = 0
        def add(texture):
            if texture is not None:
                textures[id(texture)] = texture
        for entry in self.undo_stack + self.redo_stack:
            if entry[0] == "tile_pixels":
                cpu += entry[5]
            elif entry[0] == "tile_stack":
                cpu += entry[7]
            if entry[0] in ("tex", "quick"):
                for texture in entry[2].values():
                    add(texture)
            elif entry[0] == "delta":
                for _, texture in entry[2].values():
                    add(texture)
            elif entry[0] == "mask":
                add(entry[2][1])
            elif entry[0] == "resources":
                add(entry[1].get("env_tex"))
            elif entry[0] == "bakes":
                for _, maps, _ in entry[1]:
                    for texture in maps.maps().values():
                        add(texture)
            elif entry[0] in ("stack", "tile_stack"):
                for layer in self._tree_layers(entry[2]):
                    for texture in (layer.tex or {}).values():
                        add(texture)
                    add(layer.mask_tex)
                for effect in self._tree_effects(entry[2]):
                    add(effect.tex)
        for ts in self.sets:
            for layer in self._walk(ts.layers):
                for texture in list((layer.tex or {}).values()) + [layer.mask_tex] + [effect.tex for effect in layer.mask_effects]:
                    textures.pop(id(texture), None)
        return cpu + sum(deltas.texture_bytes(texture) for texture in textures.values())

    def configure_memory(self, resource_mib, history_mib, steps):
        if not (64 <= resource_mib <= 65536 and 1 <= history_mib <= resource_mib and 1 <= steps <= 256):
            raise ValueError("Invalid resource/history budget or history step count")
        self.gpu.memory.limit_bytes = int(resource_mib * 1024 ** 2)
        self.history_budget_bytes = int(history_mib * 1024 ** 2)
        self.history_limit = int(steps)
        while self.undo_stack and (len(self.undo_stack) + len(self.redo_stack) > self.history_limit or self.history_usage() > self.history_budget_bytes):
            self._release_entry(self.undo_stack.pop(0))
        while self.redo_stack and (len(self.redo_stack) > self.history_limit or self.history_usage() > self.history_budget_bytes):
            self._release_entry(self.redo_stack.pop(0))

    @staticmethod
    def _tree_layers(tree):
        for l, children, _, _ in tree:
            yield l
            yield from HistoryMixin._tree_layers(children)

    @staticmethod
    def _tree_effects(tree):
        for _, children, content, mask in tree:
            yield from content
            yield from mask
            yield from HistoryMixin._tree_effects(children)

    def _live_layers(self):
        live = set()
        for ts in self.sets:
            live |= {id(l) for l in self._walk(ts.layers)}
            live |= {id(e) for l in self._walk(ts.layers) for e in l.effects + l.mask_effects}
        for e in self.undo_stack + self.redo_stack:
            if e[0] in ("stack", "tile_stack"):
                live |= {id(l) for l in self._tree_layers(e[2])}
                live |= {id(effect) for effect in self._tree_effects(e[2])}
            elif e[0] in ("tex", "mask") or (e[0] == "delta" and e[4] != "quick"):
                live.add(id(e[1]))
            elif e[0] == "properties":
                live |= {id(l) for l in e[4]}
            elif e[0] == "resources":
                live |= {id(l) for l, _ in e[1]["layers"]}
        return live

    def _release_entry(self, e, force=False):
        if e[0] == "delta":
            for _, texture in e[2].values():
                texture.release()
        elif e[0] == "bakes":
            for _, bakes, _ in e[1]:
                bakes.release()
        elif e[0] == "resources":
            texture = e[1].get("env_tex")
            if texture is not None:
                texture.release()
        elif e[0] == "mask":
            if e[2][1] is not None:
                e[2][1].release()
        elif e[0] in ("tex", "quick"):
            for t in e[2].values():
                t.release()
        if not force:
            candidates = (list(self._tree_layers(e[2])) if e[0] in ("stack", "tile_stack") else
                          e[4] if e[0] == "properties" else
                          [l for l, _ in e[1]["layers"]] if e[0] == "resources" else
                          [e[1]] if e[0] in ("mask", "tex") or (e[0] == "delta" and e[4] != "quick") else [])
            live = self._live_layers()
            if e[0] in ("stack", "tile_stack"):
                candidates = list(candidates) + list(self._tree_effects(e[2]))
            for lay in candidates:
                if id(lay) not in live:
                    self._release_layer(lay)

    def _clear_history(self):
        dropped = self.undo_stack + self.redo_stack
        self.undo_stack, self.redo_stack = [], []
        for e in dropped:
            self._release_entry(e)

    def _apply(self, e):
        length = {"stack": 5, "tex": 3, "quick": 3}.get(e[0])
        before_serial = self._edit_serial
        self.journal.remember(before_serial)
        inverse = self._apply_payload(e)
        if length is not None:
            # Trailing metadata preserves legacy tuple indices and app-created entries.
            self._edit_serial = e[length] if len(e) > length else before_serial
            inverse = (*inverse[:length], before_serial)
        self.journal.restore(self._edit_serial)
        return inverse

    def _apply_payload(self, e):
        """Restore entry e, returning the inverse entry."""
        if e[0] == "tile_stack":
            from ..udim.materialtiles import snapshot_bytes
            ts = e[1]
            current = ts.tiles.snapshot()
            bindings = [(obj, copy.deepcopy(obj.params)) for obj, _ in e[8]]
            inverse = ("tile_stack", ts, self._tree(ts.layers), ts.selected, ts.focus,
                       self._edit_serial, current, snapshot_bytes(current) + len(json.dumps([state for _, state in bindings])), bindings)
            ts.tiles.replace(*e[6])
            for obj, params in e[8]:
                obj.params = copy.deepcopy(params)
            ts.layers = self._restore_tree(e[2])
            ts.selected, ts.focus, self._edit_serial = e[3], e[4], e[5]
            self._invalidate_properties([self])
            return inverse
        if e[0] == "tile_pixels":
            from ..udim.materialtiles import snapshot_bytes
            ts = e[1]
            snapshot = ts.tiles.snapshot()
            inverse = ("tile_pixels", ts, snapshot,
                       [(layer, layer.has_mask) for layer in self._walk(ts.layers)], self._edit_serial, snapshot_bytes(snapshot))
            ts.tiles.replace(*e[2])
            for layer, has_mask in e[3]:
                layer.has_mask = has_mask
            self._edit_serial = e[4]
            self.dirty = True
            return inverse
        if e[0] == "color_profile":
            inverse = ("color_profile", self.color.metadata()["settings"], self._edit_serial, e[3])
            self._restore_color_profile(e[1])
            self._edit_serial = e[2]
            return inverse
        if e[0] == "delta":
            inverse = {}
            try:
                for key, (rect, saved) in e[2].items():
                    texture = self._delta_texture(e[1], key, e[4])
                    inverse[key] = (rect, deltas.crop(self.gpu, texture, rect))
            except Exception:
                for _, texture in inverse.values():
                    texture.release()
                raise
            try:
                for key, (rect, saved) in e[2].items():
                    deltas.patch(self.gpu, self._delta_texture(e[1], key, e[4]), saved, rect)
            except Exception:
                for key, (rect, saved) in inverse.items():
                    deltas.patch(self.gpu, self._delta_texture(e[1], key, e[4]), saved, rect)
                    saved.release()
                raise
            for _, saved in e[2].values():
                saved.release()
            serial = self._edit_serial
            self._edit_serial = e[3]
            self._invalidate_properties([self] if e[4] == "quick" else [e[1]])
            return ("delta", e[1], inverse, serial, e[4])
        if e[0] == "bakes":
            inverse = ("bakes", [(ts, ts.bakes, ts.bake_settings) for ts, _, _ in e[1]], self._edit_serial, e[3])
            self._restore_bakes(e[1])
            self._edit_serial = e[2]
            return inverse
        if e[0] == "properties":
            inverse = ("properties", [(obj, capture_properties(obj)) for obj, _ in e[1]],
                       self._edit_serial, e[3], e[4])
            for obj, state in reversed(e[1]):
                restore_properties(obj, state)
            self._edit_serial = e[2]
            self._invalidate_properties([obj for obj, _ in e[1]], e[4])
            return inverse
        if e[0] == "resources":
            inverse = ("resources", self._resource_state(), self._edit_serial, e[3])
            self._restore_resource_state(e[1])
            self._edit_serial = e[2]
            return inverse
        if e[0] == "mask":
            lay, (enabled, texture), serial = e[1:]
            inverse = ("mask", lay, (lay.has_mask, lay.mask_tex), self._edit_serial)
            lay.has_mask, lay.mask_tex = enabled, texture
            self._edit_serial = serial
            self._invalidate_properties([lay])
            return inverse
        if e[0] == "stack":
            ts = e[1]
            inv = self._snapshot_stack(ts)
            ts.layers = self._restore_tree(e[2])
            ts.selected, ts.focus = e[3], e[4]
            self._invalidate_properties([self])
            return inv
        if e[0] == "quick":
            ts, saved = e[1], e[2]
            cur = {"quick": self.gpu.clone(ts.quick)}
            self.gpu.blit(saved["quick"], ts.quick)
            saved["quick"].release()
            self._invalidate_properties([ts])
            return ("quick", ts, cur)
        lay, saved = e[1], e[2]
        cur = {}
        for k, t in saved.items():
            dst = (lay.tex if isinstance(lay, Effect) else lay.mask_tex) if k == "mask" else lay.tex[k]
            cur[k] = self.gpu.clone(dst)
            self.gpu.blit(t, dst)
            t.release()
        self._invalidate_properties([lay])
        return ("tex", lay, cur)

    def undo(self):
        self.commit_edit()
        self._finish_stroke()
        if self.undo_stack:
            entry = self.undo_stack.pop()
            try:
                self.redo_stack.append(self._apply(entry))
            except Exception:
                self.undo_stack.append(entry)
                raise

    def redo(self):
        self.commit_edit()
        self._finish_stroke()
        if self.redo_stack:
            entry = self.redo_stack.pop()
            try:
                inverse = self._apply(entry)
            except Exception:
                self.redo_stack.append(entry)
                raise
            self.undo_stack.append(inverse)
