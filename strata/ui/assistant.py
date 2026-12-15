"""Dockable agent chat, project-scoped history and main-thread tool dispatch."""
from __future__ import annotations

import base64
import hashlib
import io
from itertools import groupby
import json
from pathlib import Path
import queue
import sys
import threading
import time
import webbrowser

from imgui_bundle import imgui

from ..ai import connect as ai_connect
from ..ai.auth import Account, login_required
from ..ai.bridge import Bridge
from ..ai.providers import AgentRun
from ..ai.tools import StrataTools, capture_size
from .chat_text import ChatText
from .theme import ICON, V2, V4, col32


class Conversation:
    def __init__(self, app, config_dir, provider, number, paths, model, legacy, account):
        self.account = account
        self.provider, self.number = provider, number
        self.label = provider if number == 1 else f"{provider} {number}"
        self.title = ""
        self.chat_text = ChatText()
        self.welcome = {"role": self.label, "text": "What are you working on? I can inspect your view, suggest materials or edit your layers."}
        self.key = provider.split()[0].lower() + str(number)
        self.paths, self.model = paths, model
        self.unread = self.manual = self.reading = False
        self.app = app
        self.history_dir = Path(config_dir) / "ai_history"
        self.workspace_dir = Path(config_dir) / "ai_workspaces"
        self.external_dir = Path(config_dir) / "ai_external"
        self.connecting = self.external = None
        if not legacy:
            self.history_dir /= self.key
            self.workspace_dir /= self.key
        self.messages, self.sessions = [], {}
        self.prompt, self.status = "", ""
        self.tools = StrataTools(app.engine, self.capture, lambda path: setattr(app, "project_path", path))
        self.bridge, self.run = None, None
        self.document, self.scroll = None, False
        self.project_instance = None
        self.items = {}
        self.questions = []
        self.history_dirty = False

    def record(self, role, text):
        self.messages.append({"role": role, "text": text[:40000]})
        self.messages = self.messages[-100:]
        self.scroll = self.history_dirty = self.unread = True

    def log(self, text):
        self.record("Action", text)

    def save_history(self):
        if not self.document or not self.history_dirty:
            return
        try:
            self.history_dir.mkdir(parents=True, exist_ok=True)
            path = self.history_dir / (self.document + ".json")
            temporary = path.with_suffix(".tmp")
            messages = self.messages[-100:]
            while True:
                data = json.dumps({"messages": messages, "sessions": self.sessions}, ensure_ascii=False)
                if len(data.encode("utf-8")) <= 4 * 1024 * 1024 or not messages:
                    break
                messages = messages[1:]
            temporary.write_text(data, encoding="utf-8")
            temporary.replace(path)
            self.history_dirty = False
        except OSError as error:
            self.status = f"Could not save local chat history: {error}"

    def connection(self):
        if self.bridge is None:
            self.bridge = Bridge(self.tools, self.log)
        return self.bridge

    def connect_external(self):
        provider, executable = self.provider, self.paths[self.provider]
        directory = self.external_dir / ("codex" if provider == "Codex" else "claude")
        results = queue.SimpleQueue()
        self.connecting = results
        self.status = f"Setting up {provider}..."

        def setup():
            try:
                added = ai_connect.register(provider, executable, directory)
                results.put((provider, directory, added))
            except Exception as error:
                results.put(str(error))

        threading.Thread(target=setup, daemon=True, name="strata-ai-connect").start()

    def poll_connection(self):
        if self.connecting is None or self.connecting.empty():
            return
        self.scroll = True
        result = self.connecting.get()
        self.connecting = None
        if isinstance(result, str):
            self.status = result
            return
        provider, directory, added = result
        try:
            ai_connect.publish(directory, self.connection())
        except OSError as error:
            self.status = f"Could not share this project: {error}"
            return
        self.external = provider, directory
        start = f"Restart {provider} once. " if added else ""
        self.status = start + f'In {provider}, ask "Inspect my Strata project."'

    def stop(self):
        self.manual = False
        self.questions = []
        self.connecting = None  # Discard late setup results after Stop or project changes.
        if self.external:
            ai_connect.revoke(self.external[1], self.bridge)
            self.external = None
        if self.run:
            self.run.stop()
        if self.bridge:
            self.bridge.close()
            self.bridge = None
        self.status = "Stopped. Completed edits remain in native undo history."

    def close(self):
        self.chat_text.clear()
        self.stop()
        self.save_history()

    def tick(self):
        e = self.app.engine
        identity = ":".join(ts.pid for ts in e.sets)
        document = hashlib.sha256(identity.encode()).hexdigest() if identity else None
        instance = (id(e.mesh), id(e.sets))
        if document != self.document or instance != self.project_instance:
            self.chat_text.clear()
            self.save_history()
            self.stop()
            self.run = None
            self.document, self.messages, self.sessions, self.items = document, [], {}, {}
            self.project_instance, self.prompt = instance, ""
            self.unread = self.reading = False
            self.tools.allow_output = False
            self.status = ""
            if document:
                try:
                    path = self.history_dir / (document + ".json")
                    if path.stat().st_size > 5 * 1024 * 1024:
                        raise ValueError("History exceeds size limit")
                    history = json.loads(path.read_text(encoding="utf-8"))
                    self.messages = [{"role": str(m["role"]), "text": str(m["text"])[:40000]}
                                     for m in history.get("messages", [])[-100:]]
                    self.sessions = {k: v for k, v in history.get("sessions", {}).items()
                                     if k in ("Codex", "Claude Code") and isinstance(v, str)}
                except (OSError, ValueError, TypeError, KeyError, AttributeError):
                    pass
                self.scroll = True
        self.poll_connection()
        # Never commit an artist's half-finished slider gesture or brush stroke.
        gesture = (e.edit_active or e._stroke is not None or e._tile_stroke is not None
                   or getattr(self.app, "drag", None) is not None or self.app.pending
                   or getattr(self.app, "_property_edit_key", None) is not None)
        if self.bridge and not gesture:
            self.bridge.tick()
        if self.run:
            for _ in range(300):
                try:
                    event = self.run.events.get_nowait()
                except queue.Empty:
                    break
                kind, text = event["kind"], event["text"]
                if kind == "session":
                    self.sessions[self.run.provider] = text
                    self.history_dirty = True
                elif kind in ("delta", "final"):
                    item = event.get("item", "message")
                    if item not in self.items:
                        self.record(self.label, "")
                        self.items[item] = self.messages[-1]
                    message = self.items[item]
                    if kind == "final":
                        message["text"] = text[:40000]
                    else:
                        message["text"] = (message["text"] + text)[:40000]
                    self.history_dirty = self.unread = True
                    self.scroll = not self.reading
                elif kind == "error":
                    if login_required(text):
                        self.account.expired()
                        if not self.prompt:
                            self.prompt = self.run.prompt
                        # Claude can echo the same login failure as assistant text.
                        last = self.messages[-1] if self.messages else None
                        if last and last["role"] == self.label and login_required(last["text"]):
                            self.messages.pop()
                        text = f"Sign in to {self.provider}, then send your message again."
                    self.record("Error", text)
                    self.status = text
                elif kind == "notice":
                    self.log(text)
                elif kind == "question":
                    self.scroll = True
                    self.questions.append({**event, "answers": {}})
                    self.status = "The agent needs your response below."
                elif kind == "done":
                    if not any(m["role"] == "Error" for m in self.messages[-1:]):
                        self.status = text
                    self.run = None
                    self.questions = []
                    self.save_history()
                    break

    def send(self, prompt=None):
        text = (self.prompt if prompt is None else prompt).strip()
        if self.busy or not text or not self.document:
            return
        if self.account.state in ("required", "expired"):
            if prompt and not self.prompt:
                self.prompt = prompt
            self.account.start(self.paths[self.provider], login=True)
            return
        self.record("You", text)
        self.reading = False
        self.save_history()
        if prompt is None:
            self.prompt = ""
        self.items, self.status = {}, "Working..."
        self.run = AgentRun(self.provider, self.paths[self.provider], self.model.strip(), text,
                            self.connection(), self.sessions.get(self.provider),
                            self.workspace_dir / self.document / self.provider.replace(" ", "-"))

    def capture(self):
        """Render a fresh 3D view, rather than stale pixels or other chat windows."""
        from PIL import Image
        e, ctx = self.app.engine, self.app.ctx
        old_size, old_fbo, old_viewport = e.view_size, ctx.fbo, ctx.viewport
        width, height = capture_size(old_size)
        target = ctx.simple_framebuffer((width, height), components=3)
        try:
            target.use()
            target.clear(.08, .085, .09)
            e.update_view(width, height)
            target.use()
            e.render((0, 0, width, height))
            image = Image.frombytes("RGB", (width, height), target.read(components=3, alignment=1))
            image = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
            buffer = io.BytesIO()
            image.save(buffer, format="PNG")
            return base64.b64encode(buffer.getvalue()).decode("ascii")
        finally:
            try:
                e.update_view(*old_size)
            finally:
                old_fbo.use()
                ctx.viewport = old_viewport
                target.release()

    def external_config(self):
        if getattr(sys, "frozen", False):
            raise RuntimeError("MCP currently requires Strata's Python source installation")
        bridge = self.connection()
        return json.dumps({"mcpServers": {"strata": {
            "command": sys.executable,
            "args": [str(Path(__file__).resolve().parents[1] / "ai" / "mcp.py")],
            "env": {"STRATA_BRIDGE_URL": bridge.url, "STRATA_BRIDGE_TOKEN": bridge.token}}}}, indent=2)

    def answer(self, request, answers):
        if not self.run:
            return
        try:
            self.run.answer(request["request_id"], answers)
            self.questions.remove(request)
            self.status = "Working..."
        except (OSError, ValueError) as error:
            self.status = str(error)

    def draw_questions(self):
        if self.questions:
            request = self.questions[0]
            for question in request["questions"]:
                ident = question["id"]
                imgui.push_id(ident)
                imgui.text_wrapped(question["question"])
                for option in question.get("options") or []:
                    if imgui.radio_button(option["label"], request["answers"].get(ident) == option["label"]):
                        request["answers"][ident] = option["label"]
                    if imgui.is_item_hovered():
                        imgui.set_tooltip(option.get("description", ""))
                flags = imgui.InputTextFlags_.password if question.get("isSecret") else 0
                changed, value = imgui.input_text("Response", request["answers"].get(ident, ""), flags)
                if changed:
                    request["answers"][ident] = value
                imgui.pop_id()
            imgui.begin_disabled(any(not request["answers"].get(q["id"]) for q in request["questions"]))
            if imgui.button("Reply to agent"):
                self.answer(request, request["answers"])
            imgui.end_disabled()

    @property
    def busy(self):
        return self.run is not None or self.connecting is not None or self.account.state == "opening"

    @property
    def sharing(self):
        return self.external is not None or self.manual

    def draw_settings(self):
        imgui.text_unformatted(self.label)
        if self.account.state == "ready":
            imgui.text_colored(V4(.47, .88, .78, 1), "Signed in on this device")
        imgui.begin_disabled(self.account.job is not None or self.busy)
        if imgui.button("Sign in again" if self.account.state == "ready" else "Sign in"):
            self.account.start(self.paths[self.provider], login=True)
            imgui.close_current_popup()
        imgui.same_line()
        if imgui.button("Check login"):
            self.account.start(self.paths[self.provider])
        imgui.end_disabled()
        imgui.push_text_wrap_pos(imgui.get_cursor_pos_x() + 260 * self.app.ui_scale)
        imgui.text_wrapped("Sign-in opens your browser. Messages, project details and requested images go to the provider.")
        imgui.pop_text_wrap_pos()
        _, self.tools.allow_output = imgui.checkbox("Allow saving and export", self.tools.allow_output)
        imgui.begin_disabled(self.busy)
        imgui.set_next_item_width(180 * self.app.ui_scale)
        changed, self.paths[self.provider] = imgui.input_text("Executable", self.paths[self.provider])
        if changed:
            self.account.cancel()
            self.account.state = "unknown"
        imgui.set_next_item_width(180 * self.app.ui_scale)
        _, self.model = imgui.input_text("Model", self.model)
        imgui.text_disabled("Leave model blank for the default.")
        imgui.separator()
        if imgui.button("Copy external MCP connection"):
            try:
                imgui.set_clipboard_text(self.external_config())
                self.manual = True
                self.status = "Connection copied. Keep Strata open."
            except Exception as error:
                self.status = str(error)
        if imgui.button("New chat"):
            self.messages, self.sessions, self.items = [], {}, {}
            self.prompt, self.status = "", ""
            self.history_dirty = True
            self.save_history()
            imgui.close_current_popup()
        imgui.end_disabled()

    def bubble(self, message):
        role = message["role"]
        s = self.app.ui_scale
        width = imgui.get_content_region_avail().x
        pos = imgui.get_cursor_screen_pos()
        draw = imgui.get_window_draw_list()
        line = imgui.get_text_line_height()
        mine = role == "You"
        error = role == "Error"
        name = role
        accent = (.98, .73, .56) if self.provider == "Claude Code" else (.47, .88, .78)
        if error:
            accent = (1, .62, .59)
        pad = 11 * s
        wrap = max(48 * s, min(500 * s, width * .88 - pad * 2))
        layout = self.chat_text.layout(message, wrap)
        w = max(layout.width, imgui.calc_text_size(name).x) + pad * 2
        h = layout.height + pad * 2
        x = pos.x + (width - w if mine else 0)
        y = pos.y + line + 5 * s
        imgui.invisible_button("##message" + str(id(message)), V2(max(1, width), h + line + 12*s))
        if imgui.is_item_visible() or imgui.is_item_active():
            if mine:
                draw.add_text(V2(pos.x + width - imgui.calc_text_size(name).x, pos.y),
                              col32(.69, .81, 1), name)
            else:
                draw.add_circle_filled(V2(x + 5*s, pos.y + line/2), 4*s, col32(*accent))
                draw.add_text(V2(x + 15*s, pos.y), col32(*accent), name)
            bg = (.19, .34, .55) if mine else (.18, .205, .245)
            draw.add_rect_filled(V2(x, y), V2(x+w, y+h), col32(*bg), 10*s)
            self.chat_text.draw(layout, message, getattr(self.app, "ctx", None), x+pad, y+pad)

    def draw_chat(self):
        s = self.app.ui_scale
        imgui.push_style_var(imgui.StyleVar_.window_padding, V2(10*s, 12*s))
        imgui.push_style_color(imgui.Col_.child_bg, V4(.095, .11, .135, 1))
        height = max(70*s, imgui.get_content_region_avail().y - 116*s)
        imgui.begin_child("conversation", V2(0, height), imgui.ChildFlags_.always_use_window_padding)
        imgui.pop_style_color()
        imgui.pop_style_var()
        self.chat_text.begin(self.messages or [self.welcome])
        if not self.document:
            imgui.text_wrapped("Open a project to start chatting.")
        elif not self.messages:
            self.bubble(self.welcome)
        for tools, group in groupby(self.messages, lambda m: m["role"] == "Action"
                                    and m["text"].startswith("Completed: strata_")):
            if tools:
                actions = [m["text"].removeprefix("Completed: strata_").replace("_", " ") for m in group]
                label = "1 project action" if len(actions) == 1 else f"{len(actions)} project actions"
                imgui.text_colored(V4(.67, .73, .81, 1), ICON.log + "  " + label)
                if imgui.is_item_hovered():
                    imgui.set_tooltip("\n".join(actions))
            else:
                for message in group:
                    self.bubble(message)
        if self.questions:
            self.draw_questions()
        elif self.run:
            imgui.text_colored(V4(.6, .86, 1, 1), self.label + " is working" + "." * (1 + int(imgui.get_time()*3) % 3))
        elif self.status and self.status != "Ready" and not (self.messages and self.messages[-1]["text"] == self.status):
            imgui.text_wrapped(self.status[:500])
        if imgui.is_window_hovered() and imgui.get_io().mouse_wheel:
            self.reading = imgui.get_scroll_y() < imgui.get_scroll_max_y() - 2*s
        elif imgui.get_scroll_y() >= imgui.get_scroll_max_y() - 2*s:
            self.reading = False
        if self.scroll and (not self.reading or self.questions):
            imgui.set_scroll_here_y(1.0)
            self.scroll = False
        imgui.end_child()

        imgui.begin_disabled(not self.document)
        flags = (imgui.InputTextFlags_.word_wrap | imgui.InputTextFlags_.ctrl_enter_for_new_line
                 | imgui.InputTextFlags_.enter_returns_true)
        submit, self.prompt = imgui.input_text_multiline("##prompt", self.prompt, V2(-1, 66*s), flags)
        if not self.prompt and not imgui.is_item_active():
            pos = imgui.get_item_rect_min()
            imgui.get_window_draw_list().add_text(V2(pos.x + 9*s, pos.y + 7*s),
                                                  col32(.73, .77, .84), "Message " + self.label + "...")
        if imgui.is_item_hovered():
            imgui.set_tooltip("Enter to send   /   Ctrl+Enter for a new line")
        imgui.begin_disabled(self.busy)
        if imgui.button(ICON.eye + "  Inspect view"):
            self.send("Inspect the live project and capture its viewport. Describe the material and suggest useful next edits.")
        imgui.end_disabled()
        imgui.end_disabled()
        imgui.same_line()
        if self.run or self.connecting or self.sharing:
            if imgui.button("Stop"):
                self.stop()
            if self.busy:
                return
            imgui.same_line()
        imgui.set_cursor_pos_x(imgui.get_cursor_pos_x() + max(0, imgui.get_content_region_avail().x - 72*s))
        imgui.begin_disabled(self.busy or not self.prompt.strip() or not self.document)
        imgui.push_style_color(imgui.Col_.button, V4(.18, .4, .68, 1))
        imgui.push_style_color(imgui.Col_.button_hovered, V4(.22, .49, .8, 1))
        if imgui.button("Send", V2(72*s, 0)) or submit:
            self.send()
        imgui.pop_style_color(2)
        imgui.end_disabled()


class AssistantUI:
    """One panel, independent provider processes and a shared native project."""

    def __init__(self, app, config_dir):
        self.app, self.config_dir = app, config_dir
        settings = app.settings.get("ai", {})
        self.paths = {"Codex": settings.get("codex", "codex"), "Claude Code": settings.get("claude", "claude")}
        self.accounts = {provider: Account(provider) for provider in self.paths}
        self.legacy = settings.get("provider", "Codex")
        if self.legacy not in self.paths:
            self.legacy = "Codex"
        self.tabs = []
        self.renaming = None
        self.select = None
        for entry in settings.get("tabs", []):
            provider, number = entry.get("provider"), entry.get("number")
            if provider in self.paths and isinstance(number, int) and number > 0:
                tab = self.add(provider, number, entry.get("model", ""))
                if tab:
                    tab.title = str(entry.get("title", ""))[:40].replace("##", "")
        if not self.tabs:
            self.add(self.legacy, 1, settings.get("model", ""))
        self.active = next((t for t in self.tabs if t.key == settings.get("active")), self.tabs[0])
        self.select = self.active

    def add(self, provider, number=None, model=""):
        used = {t.number for t in self.tabs if t.provider == provider}
        if number in used:
            return
        if number is None:
            number = 1
            while number in used:
                number += 1
        tab = Conversation(self.app, self.config_dir, provider, number, self.paths, model,
                           provider == self.legacy and number == 1, self.accounts[provider])
        self.tabs.append(tab)
        self.select = tab
        return tab

    def settings(self):
        self.app.settings["ai"] = {
            "provider": self.legacy, "codex": self.paths["Codex"], "claude": self.paths["Claude Code"],
            "active": self.active.key,
            "tabs": [{"provider": t.provider, "number": t.number, "model": t.model,
                      "title": t.title} for t in self.tabs]}

    def close(self):
        self.settings()
        for account in self.accounts.values():
            account.cancel()
        for tab in self.tabs:
            tab.close()

    def tick(self):
        for account in self.accounts.values():
            account.poll()
        for tab in self.tabs:
            tab.tick()

    def draw(self):
        s = self.app.ui_scale
        imgui.push_style_var(imgui.StyleVar_.frame_rounding, 6*s)
        imgui.push_style_var(imgui.StyleVar_.child_rounding, 9*s)
        flags = imgui.TabBarFlags_.fitting_policy_scroll | imgui.TabBarFlags_.draw_selected_overline
        closed = rename = None
        if imgui.begin_tab_bar("agents", flags):
            if imgui.tab_item_button("+ Agent", imgui.TabItemFlags_.trailing):
                imgui.open_popup("add_agent")
            if imgui.begin_popup("add_agent"):
                for provider in self.paths:
                    if imgui.menu_item(provider, "", False)[0]:
                        self.add(provider)
                imgui.end_popup()
            for tab in self.tabs:
                mark = " !" if tab.questions else " ..." if tab.busy else " *" if tab.unread else ""
                select = imgui.TabItemFlags_.set_selected if self.select is tab else 0
                visible, opened = imgui.begin_tab_item((tab.title or tab.label) + mark + "###" + tab.key,
                                                      True if len(self.tabs) > 1 else None, select)
                if imgui.is_item_hovered():
                    imgui.set_tooltip(tab.label + "  /  Double-click or right-click to rename")
                    if imgui.is_mouse_double_clicked(0) or imgui.is_mouse_clicked(1):
                        rename = tab
                if opened is False:
                    closed = tab
                if visible:
                    self.active = tab
                    if self.select is tab:
                        self.select = None
                    tab.unread = False
                    self.draw_tab(tab)
                    imgui.end_tab_item()
            imgui.end_tab_bar()
        if rename:
            self.renaming, self.name_input = rename, rename.title or rename.label
            imgui.open_popup("Rename agent tab")
        if self.renaming:
            self.rename_popup()
        if closed:
            closed.close()
            self.tabs.remove(closed)
            if self.active is closed or self.select is closed:
                self.active = self.select = self.tabs[0]
        imgui.pop_style_var(2)
        self.settings()

    def rename_popup(self):
        tab = self.renaming
        if imgui.begin_popup("Rename agent tab"):
            imgui.text_unformatted("Rename " + tab.label)
            if imgui.is_window_appearing():
                imgui.set_keyboard_focus_here()
            flags = imgui.InputTextFlags_.enter_returns_true | imgui.InputTextFlags_.auto_select_all
            enter, self.name_input = imgui.input_text("##name", self.name_input, flags)
            if imgui.button("Rename") or enter:
                tab.title = self.name_input.strip()[:40].replace("##", "")
                imgui.close_current_popup()
            imgui.same_line()
            if imgui.button("Reset"):
                tab.title = ""
                imgui.close_current_popup()
            imgui.same_line()
            if imgui.button("Cancel") or imgui.is_key_pressed(imgui.Key.escape, False):
                imgui.close_current_popup()
            imgui.end_popup()
        if not imgui.is_popup_open("Rename agent tab"):
            self.renaming = None

    def draw_tab(self, tab):
        owner = next((t for t in self.tabs if t.provider == tab.provider and
                      (t.external or t.connecting)), None)
        if tab.sharing:
            imgui.text_colored(V4(.47, .88, .78, 1), "Sharing project")
        elif owner:
            imgui.text_disabled("Connecting..." if owner is tab else "Shared in " + owner.label)
        else:
            imgui.begin_disabled(tab.busy or not tab.document)
            if imgui.button("Connect external"):
                tab.connect_external()
                tab.scroll = True
            if imgui.is_item_hovered():
                imgui.set_tooltip(f"Add Strata to {tab.provider} and allow it to view and edit this project.")
            imgui.end_disabled()
        imgui.same_line()
        if imgui.button(ICON.undo + "##undo"):
            for other in self.tabs:
                other.stop()
            self.app.engine.undo()
        if imgui.is_item_hovered():
            imgui.set_tooltip("Stop all agents and undo the last project edit")
        imgui.same_line()
        compact = imgui.get_content_region_avail().x < 85 * self.app.ui_scale
        if imgui.button(ICON.gear + ("##settings" if compact else "  Settings")):
            imgui.open_popup("settings")
        if imgui.is_item_hovered():
            imgui.set_tooltip("Chat settings, file permissions and new chat")
        if imgui.begin_popup("settings"):
            tab.draw_settings()
            imgui.end_popup()
        self.draw_account(tab)
        tab.draw_chat()

    def draw_account(self, tab):
        account = tab.account
        executable = self.paths[tab.provider]
        if account.state == "unknown" and executable in ("codex", "claude"):
            account.start(executable)
        state = account.state
        if state == "ready":
            if time.monotonic() < account.confirm_until:
                imgui.text_colored(V4(.47, .88, .78, 1), f"Signed in to {tab.provider}.")
            return
        if state == "checking":
            imgui.text_disabled("Checking sign-in...")
        elif state == "opening":
            if imgui.button("Cancel"):
                account.cancel()
            imgui.same_line()
            imgui.text_wrapped("Continue in your browser.")
        elif state == "unsupported":
            imgui.text_wrapped("Sign-in requires the Python source installation.")
        elif state == "missing":
            imgui.text_wrapped(f"Install {tab.provider} or select its executable in Settings.")
            if imgui.button("Install guide"):
                url = ("https://developers.openai.com/codex/cli/" if tab.provider == "Codex"
                       else "https://code.claude.com/docs/en/setup")
                threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
            imgui.same_line()
            if imgui.button("Check again"):
                account.start(executable)
        else:
            if state == "failed":
                imgui.text_wrapped("Could not verify sign-in. Check your browser and connection, then retry.")
            if state == "expired":
                imgui.text_wrapped("Your session expired.")
            imgui.push_style_color(imgui.Col_.button, V4(.18, .4, .68, 1))
            imgui.push_style_color(imgui.Col_.button_hovered, V4(.22, .49, .8, 1))
            if imgui.button("Sign in to " + tab.provider, V2(-1, 0)):
                account.start(executable, login=True)
            imgui.pop_style_color(2)
