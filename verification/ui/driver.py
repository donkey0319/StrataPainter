"""Observe real ImGui items and feed input events to a hidden GLFW window."""

import ast
from contextlib import contextmanager, ExitStack
import json
from pathlib import Path
import sys
import time
import traceback
from unittest.mock import patch

import glfw
from imgui_bundle import imgui as ui
from PIL import Image

from strata.app.window import App
from strata.ui.assistant import Conversation
from strata.ai.auth import Account
from strata.ui.commands import Chord, _key_enum


ITEMS = set(
    """button small_button invisible_button image_button checkbox combo
slider_float slider_int drag_float drag_float2 drag_int color_edit3 color_edit4 input_text input_float3
input_text_with_hint input_text_multiline input_int input_float selectable
begin_tab_item collapsing_header menu_item begin_menu radio_button tree_node
begin_combo tab_item_button""".split()
)
WINDOWS = {"begin", "begin_popup_modal", "begin_popup", "begin_popup_context_item"}
ROOT = Path(__file__).resolve().parents[2]


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def inventory():
    sites = {}
    for package in ("app", "ui"):
        for path in sorted((ROOT / "strata" / package).glob("*.py")):
            source = path.read_text(encoding="utf-8")
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    name = node.func.attr
                    if (
                        name in ITEMS | WINDOWS
                        and ast.unparse(node.func.value) == "imgui"
                    ):
                        sites[f"{path.name}:{node.lineno}:{name}"] = ast.unparse(node)[
                            :140
                        ]
    return sites


class Driver:
    def __init__(self, out):
        self.out = out
        self.sites = inventory()
        self.controls, self.commands, self.results = {}, {}, []
        self.active_case = None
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
            site = f"{Path(frame.f_code.co_filename).name}:{frame.f_lineno}:{kind}"
            self.seen.add(site)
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
        require(self.app.reg.run(cid, self.app.msg), f"Command failed: {cid}")
        self.frames(4)

    @contextmanager
    def case(self, name, capture=False):
        start = time.monotonic()
        self.active_case = row = dict(name=name, passed=False, commands=[], clicks=[])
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

    def finish(self):
        a = self.app
        report = dict(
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
        )
        self.stack.close()
        a.assistant_ui.close()
        if a._save_executor:
            a._save_executor.shutdown()
        a._drain_gl_errors()
        a.impl.shutdown()
        a.tablet.close()
        glfw.terminate()
