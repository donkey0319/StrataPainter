"""App: buttons, segmented controls and property-grid widgets."""
from __future__ import annotations

import copy
from imgui_bundle import imgui
from ..stack.layers import CHANNELS
from ..ui.theme import (ACCENT, SEL_BG, SEL_BG_HI, TEXT_DIM, V2, V4,
                       col32)
try:
    from imgui_bundle import portable_file_dialogs as pfd
except Exception:  # pragma: no cover
    pfd = None
from .common import _tip


class WidgetsMixin:
    # ------------------------------------------------------------------ widgets
    def _icon_btn(self, icon, tip, enabled=True, active=False, size=None, sid=None):
        if size is None:
            fh = imgui.get_frame_height()
            size = V2(fh * 1.15, fh)
        imgui.push_id(sid or tip)
        if active:
            imgui.push_style_color(imgui.Col_.button, V4(*SEL_BG, 1.0))
            imgui.push_style_color(imgui.Col_.button_hovered, V4(*SEL_BG_HI, 1.0))
        if not enabled:
            imgui.begin_disabled()
        clicked = imgui.button(icon, size)
        if not enabled:
            imgui.end_disabled()
        if active:
            imgui.pop_style_color(2)
        _tip(tip)
        imgui.pop_id()
        return clicked and enabled

    def _cmd_btn(self, icon, cid, active=None, size=None, label=None):
        c = self.reg[cid]
        ok, why = c.state()
        sc = self.reg.all_shortcuts(cid)
        tip = c.name + (f"   ({sc})" if sc else "") + (f"\n{c.tip}" if c.tip else "") + (f"\n\n{why}" if not ok else "")
        if active is None and c.checked is not None:
            active = c.checked()
        text = icon if label is None else f"{icon}  {label}"
        if size is None and label is not None:
            size = V2(0, 0)
        if self._icon_btn(text, tip, ok, bool(active), size, sid=cid):
            self.reg.run(cid, self.msg)

    def _seg(self, sid, options, current, tips=None, width=0.0):
        """Segmented control. Returns the chosen index."""
        new = current
        imgui.push_id(sid)
        for i, text in enumerate(options):
            if i:
                imgui.same_line(0, 1)
            on = i == current
            if on:
                imgui.push_style_color(imgui.Col_.button, V4(*SEL_BG, 1.0))
                imgui.push_style_color(imgui.Col_.button_hovered, V4(*SEL_BG_HI, 1.0))
            if imgui.button(text, V2(width, 0)):
                new = i
            if on:
                imgui.pop_style_color(2)
            if tips:
                _tip(tips[i])
        imgui.pop_id()
        return new

    def _sep_v(self):
        imgui.same_line(0, 10 * self.ui_scale)
        p = imgui.get_cursor_screen_pos()
        h = imgui.get_frame_height()
        imgui.get_window_draw_list().add_line(V2(p.x, p.y + 2), V2(p.x, p.y + h - 2), col32(0.3, 0.31, 0.33), 1.0)
        imgui.dummy(V2(1, h))
        imgui.same_line(0, 10 * self.ui_scale)

    # property grid: label column + widget column, filtered by the panel's search box
    def _section(self, title, labels, default_open=True):
        f = self._flt
        title_hit = bool(f) and f in title.lower()
        if f and not title_hit and not any(f in l.lower() for l in labels):
            return False
        if f:
            imgui.set_next_item_open(True, imgui.Cond_.always)
        elif default_open:
            imgui.set_next_item_open(True, imgui.Cond_.once)
        if not imgui.collapsing_header(title):
            return False
        self._sec_match = title_hit
        T = imgui.TableFlags_
        imgui.begin_table("##t_" + title, 2, T.sizing_stretch_prop | T.pad_outer_x)
        imgui.table_setup_column("label", imgui.TableColumnFlags_.width_fixed, 104 * self.ui_scale)
        imgui.table_setup_column("value", imgui.TableColumnFlags_.width_stretch)
        return True

    def _end_section(self):
        imgui.end_table()
        imgui.spacing()

    def _row(self, label, tip=""):
        f = self._flt
        if f and not self._sec_match and f not in label.lower():
            return False
        imgui.table_next_row()
        imgui.table_set_column_index(0)
        imgui.align_text_to_frame_padding()
        if f and f in label.lower():
            imgui.text_colored(V4(*ACCENT, 1), label)
        else:
            imgui.text(label)
        _tip(tip)
        imgui.table_set_column_index(1)
        imgui.set_next_item_width(-1)
        return True

    def _finish_property_edit(self, cancel=False):
        if getattr(self, "_property_edit_key", None) is not None:
            if self.engine.edit_active:
                (self.engine.cancel_edit if cancel else self.engine.commit_edit)()
            self._property_edit_key = None

    def _edit_value(self, label, obj, attr, value, changed, multi=False, continuous=False, element=None):
        """One document transaction per gesture, including multi-layer controls."""
        eng = self.engine
        targets = self._sel_layers() if multi else [obj]
        if not any(target is obj for target in targets):
            targets = [obj] + targets
        targets = list({id(target): target for target in targets}.values())
        key = (id(obj), attr, label, element)
        active = imgui.is_item_active() if continuous else False
        deactivated = imgui.is_item_deactivated() if continuous else False
        if changed:
            if getattr(self, "_property_edit_key", None) not in (None, key):
                self._finish_property_edit()
            if not eng.edit_active:
                eng.begin_edit(targets, label=label)
            for target in targets:
                updated = copy.deepcopy(value)
                if element is not None:
                    updated = list(getattr(target, attr))
                    updated[element] = value
                eng.set_property(target, attr, updated)
            if continuous:
                self._property_edit_key = key
            else:
                eng.commit_edit()
        if continuous and getattr(self, "_property_edit_key", None) == key:
            if imgui.is_key_pressed(imgui.Key.escape):
                self._finish_property_edit(cancel=True)
            elif deactivated or (changed and not active):
                self._finish_property_edit()

    def _edit_properties(self, label, changes):
        """Commit a discrete compound action using the same engine edit contract."""
        self._finish_property_edit()
        self.engine.begin_edit([obj for obj, _ in changes], label=label)
        try:
            for obj, values in changes:
                self.engine.set_properties(obj, **values)
            return self.engine.commit_edit()
        except Exception:
            self.engine.cancel_edit()
            raise

    def p_slider(self, label, obj, attr, lo=0.0, hi=1.0, fmt="%.2f", dirty=False, log=False, tip="", multi=False, in_row=False):
        if not in_row and not self._row(label, tip):
            return
        flags = imgui.SliderFlags_.logarithmic if log else 0
        ch, v = imgui.slider_float("##" + label, float(getattr(obj, attr)), lo, hi, fmt, flags)
        if dirty:
            self._edit_value(label, obj, attr, v, ch, multi=multi, continuous=True)
        _tip(tip + ("\n" if tip else "") + "Ctrl+click to type a value.")
        if ch and not dirty:
            setattr(obj, attr, v)
            if multi:
                for l in self._sel_layers():
                    setattr(l, attr, v)

    def p_combo(self, label, obj, attr, items, dirty=True, tip="", multi=False):
        if not self._row(label, tip):
            return
        ch, v = imgui.combo("##" + label, int(getattr(obj, attr)), items)
        if dirty:
            self._edit_value(label, obj, attr, v, ch, multi=multi)
        elif ch:
            setattr(obj, attr, v)
            if multi:
                for l in self._sel_layers():
                    setattr(l, attr, v)

    def p_color(self, label, obj, attr, dirty=False, tip="", in_row=False):
        if not in_row and not self._row(label, tip):
            return
        ch, c = imgui.color_edit3("##" + label, list(getattr(obj, attr)), imgui.ColorEditFlags_.no_inputs)
        if dirty:
            self._edit_value(label, obj, attr, list(c), ch, continuous=True)
        elif ch:
            setattr(obj, attr, list(c))

    def p_check(self, label, obj, attr, dirty=True, tip=""):
        if not self._row(label, tip):
            return
        ch, v = imgui.checkbox("##" + label, bool(getattr(obj, attr)))
        if dirty:
            self._edit_value(label, obj, attr, v, ch)
        elif ch:
            setattr(obj, attr, v)

    def p_channels(self, label, obj, dirty, multi=False, tip=""):
        if not self._row(label, tip):
            return
        en = list(obj.enabled)
        w = (imgui.get_content_region_avail().x - 3) / 4
        for i, name in enumerate(CHANNELS):
            if i % 4:
                imgui.same_line(0, 1)
            on = bool(en[i])
            if on:
                imgui.push_style_color(imgui.Col_.button, V4(*SEL_BG, 1.0))
            else:
                imgui.push_style_color(imgui.Col_.text, V4(*TEXT_DIM, 1))
            if imgui.button(f"{name}##ch{i}", V2(w, 0)):
                en[i] = not on
                if dirty:
                    changes = []
                    targets = self._sel_layers() if multi else [obj]
                    if not any(target is obj for target in targets):
                        targets = [obj] + targets
                    for target in targets:
                        enabled = list(target.enabled)
                        enabled[i] = en[i]
                        changes.append((target, {"enabled": enabled}))
                    self._edit_properties("Toggle " + name, changes)
                else:
                    obj.enabled = list(en)
            imgui.pop_style_color()
            _tip(f"{name} channel {'on' if on else 'off'}: click to toggle")
