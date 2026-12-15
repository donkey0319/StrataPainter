"""Shell client for an explicitly launched, full-access desktop session."""
import json
from pathlib import Path
import re

from .live import add_output, output, read_json
from .mcp import connection, request_rpc


def add_control(commands):
    p = commands.add_parser("control", help="Start or drive a trusted desktop session",
                            description="Start a full-access desktop with start. Use list, list PREFIX, schema ID, or run.")
    p.add_argument("action", help="start, list, schema, run, or an action ID")
    p.add_argument("params", nargs="*", help="JSON, - for stdin, or key=value pairs")
    p.add_argument("--session", default="default", help="Local desktop name")
    add_output(p)


def arguments(action, params):
    if not params:
        return {}
    if len(params) == 1:
        if action in ("list", "schema", "find"):
            return {{"list": "prefix", "schema": "id", "find": "query"}[action]: params[0]}
        if params[0] == "-" or params[0].startswith(("{", "[")):
            return read_json(params[0])
    values = {}
    for pair in params:
        key, sep, raw = pair.partition("=")
        if not key or not sep or key in values:
            raise ValueError("Use unique key=value arguments or a JSON object")
        try:
            values[key] = json.loads(raw)
        except json.JSONDecodeError:
            values[key] = raw
    return values


def control(args):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", args.session):
        raise ValueError("Invalid session name")
    directory = Path.home() / ".strata" / "control" / args.session
    if args.action == "start":
        if args.params or args.png or args.quiet or args.get is not None:
            raise ValueError("Use control start [--session NAME]")
        from .desktop import start
        return start(directory)
    data = arguments(args.action, args.params)
    steps = data if args.action == "run" else [[args.action, data]]
    if not isinstance(steps, list) or not 1 <= len(steps) <= 64:
        raise ValueError('run takes 1..64 steps, e.g. ["layer.add_fill",["brush",{"flow":0.2}]]')
    calls = []
    for i, step in enumerate(steps, 1):
        if isinstance(step, str):
            step = [step]
        if (not isinstance(step, list) or len(step) not in (1, 2) or not isinstance(step[0], str)
                or (len(step) == 2 and not isinstance(step[1], dict))):
            raise ValueError(f"Invalid step {i}")
        if (step[0] in ("viewport", "preview", "ui.screen")) != (i == len(steps) and bool(args.png)):
            raise ValueError("End with viewport, preview or ui.screen exactly when using --png FILE")
        calls.append({"id": step[0], "args": step[1] if len(step) == 2 else {}})
    if args.png and args.png.exists():
        raise FileExistsError(f"File already exists: {args.png}")
    if len(json.dumps(calls, allow_nan=False)) > 1900000:
        raise ValueError("Control request too large")
    if not (directory / "session.json").is_file():
        raise RuntimeError(f"Run python -m strata control start --session {args.session} in another terminal")
    endpoint = connection(directory)
    if len(calls) > 1:
        request_rpc(*endpoint, "check", {"calls": calls})
    for i, call in enumerate(calls, 1):
        try:
            reply = request_rpc(*endpoint, "execute", call)
        except Exception as error:
            raise RuntimeError(f"Step {i} ({call['id']}), {i-1} confirmed: {error}") from error
    return output(args, reply, len(calls))
