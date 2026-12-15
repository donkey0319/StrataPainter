"""Selectable Markdown and MicroTeX chat with original message offsets."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

import imgui_bundle
from imgui_bundle import imgui

from .chat_markdown import Markdown
from .theme import V2, chat_fonts, col32


def push_size(font, size):
    style = imgui.get_style()
    imgui.push_font(font, size / (style.font_scale_main * style.font_scale_dpi))


def render_math(source, size, display):
    """Render math only, without loading documents, defining macros or running TeX."""
    if not source or source.count("{") > 48 or source.count("{") != source.count("}"):
        return None
    if re.search(r"\\(?:input|include|def|new|renew|loop|rule|resize|scale|kern|hspace|vspace|raise|size|genfrac)", source):
        return None
    try:
        from imgui_bundle import imgui_microtex as tex
        if not tex.is_initialized():
            fonts = Path(imgui_bundle.__file__).parent / "assets/fonts/latex"
            tex.init(str(fonts / "latinmodern-math.clm1"), str(fonts / "latinmodern-math.otf"))
        style = tex.TexStyle.display if display else tex.TexStyle.text
        formula = tex.render(source, size * (1.35 if display else 1.2), 0xffffffff, style)
        if 0 < formula.width * formula.height <= 512 * 1024:
            return formula
    except (ImportError, AttributeError, RuntimeError, ValueError, OSError):
        pass
    return None


@dataclass
class Run:
    start: int
    end: int
    x: float
    width: float
    ascent: float
    height: float
    math: tuple | None = None
    y: float = 0
    font: object = None
    code: bool = False

    def measure(self, text, index):
        push_size(self.font, self.height)
        width = imgui.calc_text_size(text[self.start:index]).x
        imgui.pop_font()
        return width


class Flow:
    """A wrapped paragraph or table cell, with coordinates local to the cell."""
    def __init__(self, md, start, end, wrap, size, formula, bold=False):
        text = md.text
        self.start, self.end = start, end
        self.text = text
        self.rows = []
        self.width = self.height = x = 0
        row = []
        regular = imgui.get_font()

        def finish():
            nonlocal x, row
            ascent = max([size * .8] + [r.ascent for r in row])
            descent = max([size * .2] + [r.height - r.ascent for r in row])
            for run in row:
                run.y = self.height + ascent - run.ascent
            self.width = max(self.width, x)
            self.height += ascent + descent
            if row:
                self.rows.append((self.height, row))
            x, row = 0, []

        def plain(start, end, font, code):
            nonlocal x
            while start < end:
                if text[start] == "\n":
                    finish()
                    start += 1
                    continue
                if x and x + size * .5 > wrap:
                    finish()
                chunk = text[start:min(end, start + 512)].split("\n", 1)[0]
                count = max(1, font.calc_word_wrap_position_python(size, chunk, wrap - x))
                # A partial line after inline math can be too short for the
                # first word. Try it on an empty line before splitting it.
                if x and count < len(chunk) and chunk[count-1:count+1].isalnum():
                    finish()
                    start += len(chunk) - len(chunk.lstrip(" "))
                    continue
                part = chunk[:count]
                width = imgui.calc_text_size(part).x
                row.append(Run(start, start + len(part), x, width, size * .8, size, font=font, code=code))
                start += len(part)
                x += width
                if len(part) < len(chunk):
                    finish()
                    while start < end and text[start] == " ":
                        start += 1

        for a, b, style, token in md.spans(start, end):
            image = None
            code = token and text[a] == "`"
            if token and not code:
                display = text.startswith(("$$", r"\["), a)
                n = 1 if text[a] == "$" and not display else 2
                key = (text[a+n:b-n].strip(), size, display)
                image = formula(key)
            if image is None:
                if code and text.startswith("```", a):
                    if text[a:b].endswith("```") and b-a >= 6:
                        b -= 3
                    newline = text.find("\n", a+3, b)
                    a = newline+1 if newline >= 0 else a+3
                elif code:
                    a, b = a+1, b-1
                font = chat_fonts.get(style | (2 if bold else 0), regular)
                push_size(font, size)
                try:
                    plain(a, b, font, code)
                finally:
                    imgui.pop_font()
                continue
            scale = min(1, wrap / image.width)
            w, h = image.width * scale, image.height * scale
            if row and (display or x + w > wrap):
                finish()
            if display:
                self.height += size * .4
                x = (wrap - w) / 2
            row.append(Run(a, b, x, w, image.baseline_y * scale, h, key))
            x = wrap if display else x + w
            if display:
                finish()
                self.height += size * .4
        if row or not self.rows:
            finish()

    def offset(self, x, y):
        if y < 0:
            return self.start
        for bottom, row in self.rows:
            if y >= bottom:
                continue
            for run in row:
                if x > run.x + run.width:
                    continue
                if run.math:
                    return run.start if x < run.x + run.width / 2 else run.end
                lo, hi = run.start, run.end
                while lo < hi:
                    mid = (lo + hi) // 2
                    edge = run.measure(self.text, mid+1)
                    left = run.measure(self.text, mid)
                    if x - run.x < (edge + left) / 2:
                        hi = mid
                    else:
                        lo = mid + 1
                return lo
            return row[-1].end
        return self.end


class Layout:
    """Arrange flows, retaining a hit box for every selectable table cell."""

    def __init__(self, text, wrap, size, formula):
        self.text = text
        self.rows, self.boxes, self.decorations = [], [], []
        self.wrap = wrap
        self.width = self.height = 0
        md = Markdown(text)
        for block in md.blocks():
            if block.marker == "rule":
                self.decorations.append(("rule", 0, self.height + size*.5, wrap, 1))
                self.width = wrap
                self.height += size
                continue
            if block.align:
                if block.row == 0:
                    header = block.cells
                    if self.height:
                        self.height += size * .3
                if len(header) > 2 and wrap / len(header) < size * 5.1:
                    # Narrow panels show one header/value pair per line.
                    if block.header_only:
                        for label in header:
                            self.table_row(md, [label], (0,), wrap, size, formula, 0)
                    elif block.row:
                        for label, value in zip(header, block.cells):
                            self.table_row(md, [label, value], (0, 0), wrap, size, formula,
                                           block.row, stacked=True)
                        self.height += size * .4
                else:
                    self.table_row(md, block.cells, block.align, wrap, size, formula, block.row)
                continue
            a, b = block.cells[0]
            if a == b:
                self.height += size * .55
                continue
            marker = block.marker
            heading = marker.startswith("#")
            scale = (1.48, 1.32, 1.18, 1.12, 1.06, 1)[len(marker)-1] if heading else 1
            left = 0
            if heading and self.height:
                self.height += size * .25
            if marker and not heading:
                indent = min(block.indent * size * .47, wrap * .3)
                left = indent + size
                if marker[0].isdigit():
                    left = indent + imgui.calc_text_size(marker).x + size * .35
                self.decorations.append((marker, indent, self.height, size, 0))
                left = min(left, wrap * .7)
            flow = Flow(md, a, b, wrap-left, round(size*scale), formula, heading)
            if marker == ">":
                self.decorations[-1] = (marker, indent, self.height, flow.height, 0)
            self.place(flow, left, self.height, wrap, self.height + flow.height)
            self.width = max(self.width, left + flow.width)
            self.height += flow.height
            if heading:
                self.height += size * .38
            elif marker:
                self.height += size * .22

    def place(self, flow, x, y, right, bottom):
        self.boxes.append((right, bottom, y, flow))
        for _, runs in flow.rows:
            for r in runs:
                r.x += x
                r.y += y
        self.rows.extend(flow.rows)

    def table_row(self, md, cells, align, wrap, size, formula, row, stacked=False):
        width = wrap / len(cells)
        if width < size * 5:
            size = round(size * .88)
        pad = size * .35
        content = width - pad*2
        flows = [Flow(md, a, b, content, size, formula, row == 0 or (stacked and i == 0))
                 for i, (a, b) in enumerate(cells)]
        height = max(f.height for f in flows) + 2*pad
        for i, flow in enumerate(flows):
            kind = "head" if not row or (stacked and not i) else "odd" if row % 2 else "even"
            self.decorations.append((kind, i*width, self.height, width, height))
            dx = max(0, content-flow.width)*align[i]
            self.place(flow, i*width + pad + dx, self.height + pad,
                       (i+1)*width, self.height + height)
        self.width = wrap
        self.height += height

    def offset(self, x, y):
        x = min(x, self.wrap - .01)
        for right, bottom, top, flow in self.boxes:
            if y < bottom and x <= right:
                return flow.offset(x, y-top)
        return len(self.text)

    def selection(self, first, last):
        # Adjacent runs can share a pixel boundary with invisible Markdown
        # delimiters between them. Copy only the visible range at either edge.
        visible = [r for _, runs in self.rows for r in runs if first < r.end and last > r.start]
        if not visible:
            return ""
        start = max(first, min(r.start for r in visible))
        end = min(last, max(r.end for r in visible))
        return self.text[start:end]

    def decorate(self, draw, x, y):
        colors = {"head": (.25, .34, .46), "odd": (.14, .17, .21), "even": (.16, .19, .24)}
        accent = col32(.55, .81, 1)
        for kind, dx, dy, w, h in self.decorations:
            pos = V2(x+dx, y+dy)
            if kind in colors:
                end = V2(pos.x+w, pos.y+h)
                if imgui.is_rect_visible(pos, end):
                    draw.add_rect_filled(pos, end, col32(*colors[kind]))
                    draw.add_rect(pos, end, col32(.35, .41, .48))
            elif kind == "rule":
                draw.add_line(pos, V2(pos.x+w, pos.y), col32(.4, .46, .54))
            elif kind[0].isdigit():
                draw.add_text(pos, accent, kind)
            elif kind == ">":
                draw.add_rect_filled(pos, V2(pos.x+3, pos.y+w), accent)
            else:
                draw.add_circle_filled(V2(pos.x+w*.35, pos.y+w*.52), w*.15, accent)



class ChatText:
    def __init__(self):
        self.layouts = {}
        self.formulas = {}
        self.textures = {}
        self.selected = None
        self.anchor = self.caret = 0

    def clear(self):
        for texture in self.textures.values():
            texture.release()
        self.__init__()

    def begin(self, messages):
        if self.selected is not None and not any(m is self.selected for m in messages):
            self.selected = None
        # Purge old messages and zoom levels before issuing this frame's draw calls.
        if len(self.layouts) > len(messages) or len(self.formulas) > 64:
            live = {id(m) for m in messages}
            self.layouts = {k: v for k, v in self.layouts.items() if k in live}
            used = {r.math for _, layout in self.layouts.values() for _, row in layout.rows
                    for r in row if r.math}
            for key in self.formulas.keys() - used:
                del self.formulas[key]
                if key in self.textures:
                    self.textures.pop(key).release()
        io = imgui.get_io()
        if (self.selected and self.anchor != self.caret and imgui.is_window_focused()
                and not io.want_text_input and (io.key_ctrl or io.key_super)
                and imgui.is_key_pressed(imgui.Key.c, False)):
            first, last = sorted((self.anchor, self.caret))
            layout = self.layouts[id(self.selected)][1]
            imgui.set_clipboard_text(layout.selection(first, last))

    def formula(self, key):
        if key not in self.formulas:
            if len(self.formulas) >= 128:
                return None
            self.formulas[key] = render_math(*key)
        return self.formulas[key]

    def layout(self, message, wrap):
        size = imgui.get_font_size()
        key = (message["text"], wrap, size)
        previous = self.layouts.get(id(message))
        if previous is None or previous[0] != key:
            previous = key, Layout(*key, self.formula)
            self.layouts[id(message)] = previous
        return previous[1]

    def draw(self, layout, message, ctx, x, y):
        draw = imgui.get_window_draw_list()
        io = imgui.get_io()
        if imgui.is_item_hovered():
            imgui.set_mouse_cursor(imgui.MouseCursor_.text_input)
        if imgui.is_item_activated():
            self.selected = message
            self.anchor = self.caret = layout.offset(io.mouse_pos.x-x, io.mouse_pos.y-y)
        if imgui.is_item_active() and imgui.is_mouse_dragging(0, 0):
            self.caret = layout.offset(io.mouse_pos.x-x, io.mouse_pos.y-y)
            top = imgui.get_window_pos().y
            bottom = top + imgui.get_window_height()
            delta = min(0, io.mouse_pos.y - top) + max(0, io.mouse_pos.y - bottom)
            if delta:
                imgui.set_scroll_y(imgui.get_scroll_y() + max(-20, min(20, delta)))
        first, last = sorted((self.anchor, self.caret)) if self.selected is message else (0, 0)
        if imgui.is_item_clicked(imgui.MouseButton_.right):
            imgui.set_clipboard_text(layout.selection(first, last) if first != last else layout.text)
        layout.decorate(draw, x, y)
        for _, row in layout.rows:
            for r in row:
                pos = V2(x+r.x, y+r.y)
                end = V2(pos.x+r.width, pos.y+r.height)
                if not imgui.is_rect_visible(pos, end):
                    continue
                if first < r.end and last > r.start:
                    left = r.measure(layout.text, first) if first > r.start else 0
                    right = r.measure(layout.text, last) if last < r.end else r.width
                    draw.add_rect_filled(V2(pos.x+left, pos.y), V2(pos.x+right, end.y), col32(.15, .49, .8))
                if r.math:
                    if r.math not in self.textures:
                        f = self.formulas[r.math]
                        self.textures[r.math] = ctx.texture((f.width, f.height), 4, f.pixels_as_array().tobytes())
                    draw.add_image(imgui.ImTextureRef(self.textures[r.math].glo), pos, end)
                else:
                    color = col32(.57, .9, .85) if r.code else col32(.96, .97, 1)
                    draw.add_text(r.font, r.height, pos, color, layout.text[r.start:r.end])
