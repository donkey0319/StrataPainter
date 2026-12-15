"""Opt-in desktop RPC. Never publish this capability to assistant/MCP clients."""
from inspect import signature
import json
import os

import glfw
import numpy as np

from .bridge import Bridge
from .connect import publish, revoke
from ..ui.desktop_control import Panel, command
from .operations import Operations, METHODS
from .painting import Painting
from .tools import StrataTools, specifications, validate
from ..output.extensions import builtins
from ..stack.layers import Layer, Effect


def json_value(value):
    if isinstance(value, (Layer, Effect)):
        return value.pid
    if isinstance(value, (np.ndarray, np.generic)):
        return value.tolist()
    raise TypeError(f"Unsupported response type {type(value).__name__}")


class Desktop:
    def __init__(self, app, draw):
        self.app, self.e = app, app.engine
        self.panel = panel = Panel(app, draw)
        self.ops = Operations(app)
        painting = Painting(self.e)
        self.batch = builtins()
        self.descriptions = self.batch.describe()
        self.native = {"engine." + name: getattr(self.e, name) for name in METHODS}
        self.live = StrataTools(self.e, app.assistant_ui.active.capture,
                                lambda path: setattr(app, "project_path", path))
        self.live.allow_output = True
        self.tools = {t["name"][7:]: t for t in specifications()}
        self.handlers = self.ops.handlers() | {
            "state": self.state, "schema": self.schema, "list": self.list, "find": self.find,
            "ui.screen": panel.screen, "ui.items": panel.items, "ui.input": panel.input,
            "ui.click": panel.click, "ui.bind": self.bind,
            "stroke": painting.stroke, "pick": painting.pick, "preview": painting.preview,
        }

    def ids(self):
        return sorted(set(self.app.reg.cmds) | set(self.handlers) | set(self.tools)
                      | set(self.native) | set(self.descriptions))

    def list(self, prefix=""):
        return [name for name in self.ids() if name.startswith(prefix)]

    def find(self, query):
        return [name for name in self.ids() if query.casefold() in
                (name + " " + (self.app.reg[name].name if name in self.app.reg.cmds else "")).casefold()]

    def schema(self, id):
        if id in self.app.reg.cmds:
            cmd = self.app.reg[id]
            ok, why = cmd.state()
            result = {"name": cmd.name, "enabled": ok, "keys": self.app.reg.all_shortcuts(id)}
            if why:
                result["reason"] = why
            if cmd.checked and ok:
                result["checked"] = bool(cmd.checked())
            return result
        if id in self.handlers or id in self.native:
            fn = self.handlers.get(id) or self.native[id]
            return str(signature(fn))
        if id in self.tools:
            return self.tools[id]["inputSchema"]
        if id in self.descriptions:
            return self.descriptions[id]
        raise ValueError(f"Unknown command {id}")

    def bind(self, id, keys):
        from ..ui.commands import Chord
        if id not in self.app.reg.cmds or not isinstance(keys, list):
            raise ValueError("Expected a command ID and a list of key chords")
        self.app.reg.overrides[id] = [str(Chord.parse(k)) for k in keys]
        return self.app.reg.all_shortcuts(id)

    def state(self):
        a, e = self.app, self.e
        return dict(path=a.project_path, modified=bool(e.sets and e.modified),
                    sets=len(e.sets), active=e.active if e.sets else None,
                    layer=e.layer.pid if e.layer else None, name=e.layer.name if e.layer else None,
                    undo=len(e.undo_stack), redo=len(e.redo_stack),
                    view=e.view_size, window=glfw.get_window_size(a.window),
                    busy=bool(a.pending or a._save_job), status=a.status)

    def check(self, id, args):
        if not isinstance(id, str) or not isinstance(args, dict):
            raise ValueError("Expected command ID and JSON object")
        if id in self.app.reg.cmds:
            signature(command).bind(self.app, id, **args)
        elif id in self.handlers:
            signature(self.handlers[id]).bind(**args)
        elif id in self.native:
            if "progress" in args:
                raise ValueError("Callbacks are not accepted")
            signature(self.native[id]).bind(**args)
        elif id in self.tools:
            validate(args, self.tools[id]["inputSchema"])
        else:
            self.batch.validate(id, args)

    def execute(self, id, args):
        self.check(id, args)
        a, e = self.app, self.e
        if id in ("list", "schema", "find", "state", "catalog"):
            return self.handlers[id](**args)
        if a.pending or a._save_job is not None:
            raise RuntimeError("Desktop busy. Check state before retrying")
        if id.startswith("ui.") and id in self.handlers:
            return self.handlers[id](**args)
        if (e.edit_active or e._stroke is not None or e._tile_stroke is not None
                or a.drag is not None or getattr(a, "_property_edit_key", None) is not None):
            raise RuntimeError("Finish the current gesture first")
        if id in a.reg.cmds:
            return command(a, id, **args)
        if not e.sets and id not in ("project.new", "project.load", "project.import", "inspect", "guide",
                                     "asset.list", "asset.register", "template.load", "template.save"):
            raise ValueError("Open a project first")
        if id in self.handlers:
            return self.handlers[id](**args)
        if id in self.native:
            return self.ops.native(self.native[id], args)
        if id == "guide" and args.get("topic", "overview") == "overview":
            return {"start": "state, stack ids=true, find WORD, schema ID, catalog",
                    "edit": "set key=value, properties, engine.*, transaction, stroke",
                    "batch": 'run - takes ["id",["id",{"arg":1}]]. Only last result printed. Use --get or --quiet.',
                    "help": "guide topic=AI_ASSISTANT"}
        if id in self.tools:
            return self.live.call("strata_" + id, args)
        if id == "material.select" and not 0 <= args["index"] < len(e.sets):
            raise ValueError("Invalid texture set index")
        if id == "layer.add":
            return self.ops.create(**args)
        if id in ("brush.uv_path", "brush.view_path"):
            previous = e.brush.to_dict()
            try:
                self.ops.brush(**args.get("brush", {}))
                return self.batch.execute(e, id, args)
            except Exception:
                e.brush.load_dict(previous)
                raise
        return self.batch.execute(e, id, args)


class DesktopBridge(Bridge):
    def dispatch(self, payload):
        json.dumps(payload, allow_nan=False)
        params = payload["params"]
        if payload["method"] == "check":
            for i, call in enumerate(params["calls"], 1):
                try:
                    self.tools.check(**call)
                except Exception as error:
                    raise ValueError(f"Invalid step {i}: {error}") from error
            return True
        if payload["method"] != "execute":
            raise ValueError("Unsupported desktop request")
        value = self.tools.execute(**params)
        if params["id"] == "viewport":
            return value
        if params["id"] in ("ui.screen", "preview"):
            return {"content": [{"type": "image", "mimeType": "image/png", "data": value}]}
        text = json.dumps(value, default=json_value, allow_nan=False, separators=(",", ":"))
        return {"content": [{"type": "text", "text": text}]}


def lock_session(stream):
    # An OS lock releases on crash, so stale credentials can be replaced safely.
    try:
        if os.name == "nt":
            import msvcrt
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        raise RuntimeError("Session already in use. Choose another --session") from error


def start(directory):
    from ..app.window import App

    class ControlledApp(App):
        def frame(self):
            # Execute at most one command between frames. Extra draws for panel
            # events call the base implementation without reentering the queue.
            self.control.tick(limit=1)
            super().frame()

    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (directory / "lock").open("a+b") as lock:
        lock_session(lock)
        app = ControlledApp()
        glfw.set_window_title(app.window, "Strata Painter | Full CLI control: " + directory.name)
        app.pending = None  # Start empty so a script can open or create a project.
        app.control = bridge = DesktopBridge(Desktop(app, lambda: App.frame(app)))
        try:
            publish(directory, bridge)
            app.msg("Full CLI control enabled: " + directory.name)
            app.run()
        finally:
            revoke(directory, bridge)
            bridge.close()
    return True
