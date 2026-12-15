"""Selectable chat runs with source offsets for both text and MicroTeX formulas."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

import imgui_bundle
from imgui_bundle import imgui

from .theme import V2, col32


# Treat code as literal text and leave unfinished delimiters alone while streaming.
_MARKUP = re.compile(
    r"```[\s\S]*?(?:```|\Z)|`[^`\n]*`|"
    r"(?<!\\)(?:\$\$[\s\S]{1,1024}?(?<!\\)\$\$|"
    r"\\\[[\s\S]{1,1024}?\\\]|\\\([\s\S]{1,1024}?\\\)|"
    r"(?<!\$)\$(?![\s$])[^$\n]{1,1024}?(?<![\s\\])\$(?![\d$]))"
)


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


class Layout:
    def __init__(self, text, wrap, size, formula):
        self.text = text
        self.rows = []
        self.width = self.height = x = 0
        row = []
        font = imgui.get_font()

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

        def plain(start, end):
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
                row.append(Run(start, start + len(part), x, width, size * .8, size))
                start += len(part)
                x += width
                if len(part) < len(chunk):
                    finish()
                    while start < end and text[start] == " ":
                        start += 1

        cursor = 0
        for match in _MARKUP.finditer(text):
            token = match[0]
            if token.startswith("`"):
                continue
            display = token.startswith(("$$", r"\["))
            n = 1 if token.startswith("$") and not display else 2
            key = (token[n:-n].strip(), size, display)
            image = formula(key)
            if image is None:
                continue
            plain(cursor, match.start())
            scale = min(1, wrap / image.width)
            w, h = image.width * scale, image.height * scale
            if row and (display or x + w > wrap):
                finish()
            if display:
                self.height += size * .4
                x = (wrap - w) / 2
            row.append(Run(match.start(), match.end(), x, w, image.baseline_y * scale, h, key))
            x = wrap if display else x + w
            cursor = match.end()
            if display:
                finish()
                self.height += size * .4
                if text[cursor:cursor+1] == "\n":
                    cursor += 1
        plain(cursor, len(text))
        if row or not self.rows:
            finish()

    def offset(self, x, y):
        if y < 0:
            return 0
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
                    edge = imgui.calc_text_size(self.text[run.start:mid+1]).x
                    left = imgui.calc_text_size(self.text[run.start:mid]).x
                    if x - run.x < (edge + left) / 2:
                        hi = mid
                    else:
                        lo = mid + 1
                return lo
            return row[-1].end
        return len(self.text)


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
            imgui.set_clipboard_text(self.selected["text"][first:last])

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
            imgui.set_clipboard_text(layout.text[first:last] if first != last else layout.text)
        for _, row in layout.rows:
            for r in row:
                pos = V2(x+r.x, y+r.y)
                end = V2(pos.x+r.width, pos.y+r.height)
                if not imgui.is_rect_visible(pos, end):
                    continue
                if first < r.end and last > r.start:
                    left = imgui.calc_text_size(layout.text[r.start:first]).x if first > r.start else 0
                    right = imgui.calc_text_size(layout.text[r.start:last]).x if last < r.end else r.width
                    draw.add_rect_filled(V2(pos.x+left, pos.y), V2(pos.x+right, end.y), col32(.15, .49, .8))
                if r.math:
                    if r.math not in self.textures:
                        f = self.formulas[r.math]
                        self.textures[r.math] = ctx.texture((f.width, f.height), 4, f.pixels_as_array().tobytes())
                    draw.add_image(imgui.ImTextureRef(self.textures[r.math].glo), pos, end)
                else:
                    draw.add_text(pos, col32(.96, .97, 1), layout.text[r.start:r.end])
