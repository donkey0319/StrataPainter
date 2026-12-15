"""App-local input and discovery for panel controls without registry IDs."""
from contextlib import contextmanager, ExitStack
from types import SimpleNamespace

import glfw
from imgui_bundle import imgui, portable_file_dialogs as pfd
from ..ai.painting import png
from .commands import Chord, _key_enum


@contextmanager
def temporary(module, name, replacement):
    old = getattr(module, name)
    setattr(module, name, replacement)
    try:
        yield
    finally:
        setattr(module, name, old)


@contextmanager
def dialogs(paths):
    """Answer only pickers opened synchronously by this request."""
    if paths is None:
        yield
        return
    if isinstance(paths, str):
        paths = [paths]
    if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
        raise ValueError("paths must be a path or array of paths")
    def picker(multiple):
        def choose(*args, **kwargs):
            return SimpleNamespace(result=lambda: paths if multiple else next(iter(paths), ""))
        return choose
    with ExitStack() as stack:
        for name in ("open_file", "save_file", "select_folder"):
            stack.enter_context(temporary(pfd, name, picker(name == "open_file")))
        yield


def command(app, cid, paths=None):
    entry = app.reg[cid]
    ok, why = entry.state()
    if not ok:
        raise ValueError(why or f"{cid} disabled")
    with dialogs(paths):
        if not app.reg.run(cid, app.msg):
            raise RuntimeError(app.status or f"{cid} failed")
    return True


CONTROLS = {name for name in dir(imgui) if name.endswith("button") or name.startswith(
    ("input_", "drag_", "slider_", "v_slider_", "checkbox", "color_edit", "color_picker"))}
CONTROLS.update(("combo", "begin_combo", "list_box", "begin_list_box", "selectable",
                 "begin_tab_item", "collapsing_header", "menu_item", "menu_item_simple",
                 "begin_menu", "tree_node", "tree_node_ex"))


class Panel:
    def __init__(self, app, draw):
        self.app, self.draw = app, draw

    def screen(self):
        self.draw()
        size = glfw.get_framebuffer_size(self.app.window)
        return png(self.app.ctx.screen, size)

    def items(self, query="", window="", detail=False):
        rows = []
        def observe(name, original):
            def widget(*args, **kw):
                result = original(*args, **kw)
                label = str(args[0] if args else kw.get("label", ""))
                win = imgui.internal.get_current_window()
                if (not win.skip_items and query.casefold() in label.casefold()
                        and window.casefold() in win.name.casefold() and imgui.is_item_visible()):
                    lo, hi = imgui.get_item_rect_min(), imgui.get_item_rect_max()
                    row = [label, win.name, round((lo.x + hi.x)/2), round((lo.y + hi.y)/2)]
                    if detail:
                        row.extend([name, [round(n) for n in (lo.x, lo.y, hi.x, hi.y)]])
                        if name == "combo" and len(args) >= 3:
                            row.append(args[2])
                    rows.append(row)
                return result
            return widget
        # Only observe one frame on demand. Normal rendering has no instrumentation.
        with ExitStack() as stack:
            for name in CONTROLS:
                if hasattr(imgui, name):
                    stack.enter_context(temporary(imgui, name, observe(name, getattr(imgui, name))))
            self.draw()
        return rows

    def click(self, label, window="", button=0, paths=None):
        matches = [row for row in self.items(label, window) if row[0] == label]
        if len(matches) != 1:
            raise ValueError(f"Found {len(matches)} matches. Use ui.items and ui.input for coordinates")
        return self.input([["click", *matches[0][2:], button]], paths)

    def input(self, events, paths=None):
        """Each event is [kind,...]. Always release synthetic input on return."""
        if not isinstance(events, list) or not 1 <= len(events) <= 256:
            raise ValueError("Expected 1..256 events")
        io = imgui.get_io()
        keys, buttons = set(), set()
        def key(code, down):
            io.add_key_event(code, down)
            (keys.add if down else keys.discard)(code)
        def button(code, down):
            if type(code) is not int or not 0 <= code < 5:
                raise ValueError("Expected button 0..4")
            io.add_mouse_button_event(code, down)
            (buttons.add if down else buttons.discard)(code)
        def move(x, y):
            io.add_mouse_pos_event(x, y)
            self.draw()
        def click(x, y, code=0):
            move(x, y)
            button(code, True)
            self.draw()
            button(code, False)
        def chord(value):
            c = Chord.parse(value)
            codes = [getattr(imgui.Key, "mod_" + k) for k in ("ctrl","alt","shift") if getattr(c, k)]
            codes.append(_key_enum(c.key))
            for code in codes:
                key(code, True)
            self.draw()
            for code in reversed(codes):
                key(code, False)
        def hold(name, down):
            mod = name.lower()
            code = getattr(imgui.Key, "mod_" + mod) if mod in ("ctrl","alt","shift","super") else _key_enum(name)
            key(code, down)
        handlers = {"click": click, "move": io.add_mouse_pos_event, "button": button,
                    "wheel": io.add_mouse_wheel_event, "text": io.add_input_characters_utf8,
                    "key": chord, "hold": hold,
                    "frame": lambda: None}
        with dialogs(paths):
            try:
                for kind, *args in events:
                    handlers[kind](*args)
                    self.draw()
            finally:
                for code in list(keys):
                    key(code, False)
                for code in list(buttons):
                    button(code, False)
                self.draw()
        return len(events)
