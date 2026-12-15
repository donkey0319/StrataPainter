"""Observe real ImGui items and feed input events to a hidden GLFW window."""

import ast
from contextlib import contextmanager, ExitStack
import json
import os
from pathlib import Path
import sys
import time
import traceback
from unittest.mock import patch

import glfw
from imgui_bundle import imgui as ui
from PIL import Image

from strata.app.window import App
from strata.app.common import NA
from strata.ui.assistant import Conversation
from strata.ai.auth import Account
from strata.ai.desktop import Desktop
from strata.ui.commands import Chord, _key_enum


# Include every scalar/vector variant offered by the installed binding.
ITEMS = {
    name
    for name in dir(ui)
    if name.endswith("button")
    or name.startswith(
        (
            "input_",
            "drag_",
            "slider_",
            "v_slider_",
            "checkbox",
            "color_edit",
            "color_picker",
        )
    )
} | {
    "combo",
    "begin_combo",
    "list_box",
    "begin_list_box",
    "selectable",
    "begin_tab_item",
    "collapsing_header",
    "menu_item",
    "menu_item_simple",
    "begin_menu",
    "tree_node",
    "tree_node_ex",
}
WINDOWS = {"begin"} | {name for name in dir(ui) if name.startswith("begin_popup")}
ROOT = Path(__file__).resolve().parents[2]


def fixture_font():
    """Arial on Windows (keeps local evidence stable), else a TTF shipped with imgui_bundle."""
    import imgui_bundle

    arial = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "arial.ttf"
    if arial.is_file():
        return arial
    return Path(imgui_bundle.__file__).parent / "assets" / "fonts" / "Roboto" / "Roboto-Regular.ttf"


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def site_id(path, line, kind):
    return f"{Path(path).relative_to(ROOT).as_posix()}:{line}:{kind}"


def inventory():
    sites = {}
    for package in ("app", "ui"):
        for path in sorted((ROOT / "strata" / package).rglob("*.py")):
            source = path.read_text(encoding="utf-8")
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    name = node.func.attr
                    if (
                        name in ITEMS | WINDOWS
                        and ast.unparse(node.func.value) == "imgui"
                    ):
                        sites[site_id(path, node.lineno, name)] = ast.unparse(node)[
                            :140
                        ]
    return sites


class Driver:
    def __init__(self, out):
        self.out = out
        self.sites = inventory()
        self.site_cases = {}
        self.site_keys = {}
        self.controls, self.commands, self.results = {}, {}, []
        self.active_case = None
        self.scroll_target = None
        self.submitted = []
        self.observed_windows = set()
        self.seen, self.windows, self.items = set(), {}, []
        self.failures = 0
        self.stack = ExitStack()
        require(glfw.init(), "GLFW unavailable")
        glfw.window_hint(glfw.VISIBLE, glfw.FALSE)
        glfw.window_hint(glfw.DECORATED, glfw.FALSE)
        self.stack.enter_context(patch.object(App, "_scan_substance", lambda app: None))
        self.stack.enter_context(
            patch.object(
                Account,
                "start",
                lambda account, *args, **kw: setattr(account, "state", "ready"),
            )
        )
        self.send = self.stack.enter_context(
            patch.object(Conversation, "send", autospec=True)
        )
        self.connect = self.stack.enter_context(
            patch.object(Conversation, "connect_external", autospec=True)
        )
        self.stack.enter_context(patch("webbrowser.open", return_value=False))
        self.app = a = App(1600, 960)
        self.desktop = Desktop(a, a.frame)
        require(set(a.reg.cmds) <= set(self.desktop.ids()), "Missing desktop commands")
        glfw.swap_interval(0)
        a.pending = None
        a.new_res_idx = 0
        a.export_dir = str(out / "maps")
        a.export_open_folder = False
        a._set_ui_scale(1.0, save=False)
        self.io = ui.get_io()
        self.io.config_input_trickle_event_queue = False
        for kind in ITEMS | WINDOWS:
            if hasattr(ui, kind):
                self.stack.enter_context(
                    patch.object(ui, kind, self.observe(kind, getattr(ui, kind)))
                )
        for cid, cmd in a.reg.cmds.items():
            self.commands[cid] = dict(name=cmd.name, keys=cmd.keys, states=[], calls=0)
            cmd.run = self.track(cid, cmd.run)
        self.frames(3)

    def track(self, cid, run):
        def call():
            result = run()
            self.commands[cid]["calls"] += 1
            if self.active_case is not None:
                self.active_case["commands"].append(cid)
            return result

        return call

    def observe(self, kind, original):
        def widget(*args, **kwargs):
            frame = sys._getframe(1)
            location = (frame.f_code.co_filename, frame.f_lineno, kind)
            if location not in self.site_keys:
                self.site_keys[location] = site_id(*location)
            site = self.site_keys[location]
            self.seen.add(site)
            if self.active_case:
                self.site_cases.setdefault(site, set()).add(self.active_case["name"])
            result = original(*args, **kwargs)
            value = result[0] if isinstance(result, tuple) else result
            label = str(args[0] if args else kwargs.get("label", ""))
            if kind in WINDOWS:
                if value:
                    pos, size = ui.get_window_pos(), ui.get_window_size()
                    self.windows[label] = [pos.x, pos.y, size.x, size.y]
                    self.observed_windows.add(label)
                return result
            window = ui.internal.get_current_window()
            if window.skip_items:
                return result
            lo, hi = ui.get_item_rect_min(), ui.get_item_rect_max()
            self.submitted.append((label, window.name))
            if self.scroll_target == (label, window.name):
                ui.set_scroll_here_y(0.5)
            key = f"{window.name}/{label}@{site}#{ui.get_item_id()}"
            data = self.controls.setdefault(key, dict(visible=False, changed=False))
            visible = ui.is_item_visible()
            data["visible"] |= visible
            if visible and ui.is_item_clicked() and self.active_case is not None:
                self.active_case["clicks"].append(key)
                data["clicked"] = True
            if kind == "combo" and len(args) >= 3:
                data["options"] = list(args[2])
                if value:
                    data.setdefault("selected", []).append(result[1])
            if kind not in {
                "begin_tab_item",
                "collapsing_header",
                "begin_menu",
                "tree_node",
                "begin_combo",
            }:
                data["changed"] |= bool(value)
            if visible:
                self.items.append((label, window.name, (lo.x, lo.y, hi.x, hi.y)))
            return result

        return widget

    def states(self):
        for cid, c in self.app.reg.cmds.items():
            ok, reason = c.state()
            state = "enabled" if ok else reason or "disabled without explanation"
            if state not in self.commands[cid]["states"]:
                self.commands[cid]["states"].append(state)
            if c.checked:
                c.checked()

    def frames(self, count=1):
        a = self.app
        for _ in range(count):
            glfw.poll_events()
            self.io.display_size = glfw.get_window_size(a.window)
            self.io.delta_time = 1 / 60
            self.items.clear()
            self.submitted.clear()
            self.windows.clear()
            a.frame()
            if a.pending and a._pending_shown >= 2:
                _, job = a.pending
                a.pending = None
                job()
            require(not getattr(a, "_memory_error", None), "Renderer memory failure")

    def screenshot(self, name):
        w, h = glfw.get_framebuffer_size(self.app.window)
        pixels = self.app.ctx.screen.read(
            viewport=(0, 0, w, h), components=3, alignment=1
        )
        im = Image.frombytes("RGB", (w, h), pixels).transpose(
            Image.Transpose.FLIP_TOP_BOTTOM
        )
        im.save(self.out / (name + ".png"))
        return im

    def window(self, name):
        require(name in self.windows, f"{name} absent; visible: {list(self.windows)}")
        x, y, w, h = self.windows[name]
        sw, sh = self.io.display_size
        require(
            w > 20
            and h > 12
            and x < sw - 20
            and y < sh - 12
            and x + w > 20
            and y + h > 12,
            f"{name} unusable: {self.windows[name]}",
        )

    def point(self, label, window="", fraction=0.5):
        matches = [
            rect for text, win, rect in self.items if text == label and window in win
        ]
        require(len(matches) == 1, f"{window}/{label} found {len(matches)} times")
        x, y, r, b = matches[0]
        return x + (r - x) * fraction, (y + b) / 2

    def move(self, x, y):
        self.io.add_mouse_pos_event(x, y)
        self.frames()

    def drag(self, start, end=None, button=0):
        self.move(*start)
        self.io.add_mouse_button_event(button, True)
        self.frames()
        if end:
            for i in range(1, 6):
                self.move(*(x + (y - x) * i / 5 for x, y in zip(start, end)))
        self.io.add_mouse_button_event(button, False)
        self.frames(3)

    def click(self, label, window="", fraction=0.5):
        self.drag(self.point(label, window, fraction))

    def reveal(self, label, window=""):
        targets = [
            item for item in self.submitted if item[0] == label and window in item[1]
        ]
        require(len(targets) == 1, f"{window}/{label} submitted {len(targets)} times")
        self.scroll_target = targets[0]
        try:
            self.frames(2)
        finally:
            self.scroll_target = None
        self.frames(2)
        self.point(label, window)

    def press(self, label, window="", fraction=0.5):
        self.reveal(label, window)
        self.click(label, window, fraction)

    def matching(self, part, window=""):
        matches = [
            text for text, win in self.submitted if part in text and window in win
        ]
        require(len(matches) == 1, f"{part} matched {matches}")
        return matches[0]

    def select_next(self, label, window=""):
        original = self.io.config_flags
        try:
            self.io.config_flags |= ui.ConfigFlags_.nav_enable_keyboard
            self.click(label, window, 0.2)
            require(
                any(
                    w.active and w.name.startswith("##Combo_")
                    for w in ui.get_current_context().windows
                ),
                f"{label} combo did not stay open",
            )
            self.key("Down")
            self.key("Enter")
        finally:
            self.io.config_flags = original

    def select_display(self, index):
        self.click("##disp", "##vp_overlay")
        popup = ui.internal.find_window_by_name("##Combo_00")
        require(popup is not None and popup.active, "Display combo not open")
        style = ui.get_style()
        # ImGui's combo rows are internal, so derive their centers from the live popup.
        line = ui.get_text_line_height_with_spacing()
        x = popup.pos.x + popup.size.x / 2
        y = popup.pos.y + style.window_padding.y + line * (index + 0.5) - popup.scroll.y
        require(
            popup.pos.y < y < popup.pos.y + popup.size.y, "Option outside visible combo"
        )
        self.drag((x, y))

    def key(self, chord):
        c = Chord.parse(chord)
        keys = [
            getattr(ui.Key, "mod_" + m)
            for m in ("ctrl", "shift", "alt")
            if getattr(c, m)
        ]
        keys.append(_key_enum(c.key))
        for down in (True, False):
            for k in keys:
                self.io.add_key_event(k, down)
            self.frames(2)

    def command(self, cid):
        c = self.app.reg[cid]
        require(c.state()[0], f"{cid}: {c.state()[1]}")
        require(self.desktop.execute(cid, {}), f"Command failed: {cid}")
        self.frames(4)

    @contextmanager
    def case(self, name, capture=False):
        start = time.monotonic()
        caller = sys._getframe(1)
        # contextlib enters the generator on behalf of the scenario.
        source = caller.f_back.f_code if caller.f_back else caller.f_code
        self.active_case = row = dict(
            name=name,
            scenario=f"{Path(source.co_filename).name}:{source.co_name}",
            passed=False,
            commands=[],
            clicks=[],
        )
        try:
            yield
            if capture:
                self.screenshot(name)
            row["passed"] = True
        except AssertionError:
            row["error"] = traceback.format_exc()
            self.failures += 1
            print("FAIL", name, row["error"].splitlines()[-1], flush=True)
            self.screenshot(name + "-failure")
            self.key("Escape")
        except Exception as error:
            row["error"] = traceback.format_exc()
            self.failures += 1
            print("ERROR", name, str(error), flush=True)
            raise
        finally:
            row["seconds"] = round(time.monotonic() - start, 3)
            self.results.append(row)
            self.active_case = None

    def check_coverage(self):
        # A new UI branch or command must have a reachable scenario in a full run.
        missing = sorted(self.sites.keys() - self.seen)
        uncalled = [
            cid
            for cid, entry in self.commands.items()
            if not entry["calls"] and self.app.reg[cid].category != NA
        ]
        with self.case("ui-inventory"):
            require(
                not missing and not uncalled,
                f"Unvisited UI sites: {missing}; untested commands: {uncalled}",
            )

    def finish(self):
        a = self.app
        report = dict(
            site_count=len(self.sites),
            visited_count=len(self.sites.keys() & self.seen),
            site_cases={k: sorted(self.site_cases.get(k, ())) for k in self.sites},
            results=self.results,
            commands=self.commands,
            controls=self.controls,
            windows=sorted(self.observed_windows),
            failed=[r["name"] for r in self.results if not r["passed"]],
            not_interacted=[
                k
                for k, v in self.controls.items()
                if not (v.get("clicked") or v["changed"])
            ],
            unselected_options={
                k: [
                    opt
                    for i, opt in enumerate(v["options"])
                    if i not in v.get("selected", [])
                ]
                for k, v in self.controls.items()
                if "options" in v
            },
            unseen_sites={k: v for k, v in self.sites.items() if k not in self.seen},
            uncalled=[k for k, v in self.commands.items() if not v["calls"]],
        )
        (self.out / "report.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        print(
            len(self.results),
            "cases,",
            self.failures,
            "failed,",
            len(report["uncalled"]),
            "uncalled commands",
            f"({report['visited_count']}/{report['site_count']} UI sites visited)",
        )
        self.stack.close()
        a.assistant_ui.close()
        if a._save_executor:
            a._save_executor.shutdown()
        a._drain_gl_errors()
        a.impl.shutdown()
        a.tablet.close()
        glfw.terminate()
