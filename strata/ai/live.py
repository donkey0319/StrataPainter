"""Compact command-line client for one shared Strata project."""
import base64
import json
from pathlib import Path
import sys

from .mcp import connection, request_rpc
from .tools import specifications, validate


def add_parser(commands):
    parser = commands.add_parser("live", help="Control a shared desktop project")
    parser.add_argument("action", help="list, schema, run, or a tool from list")
    parser.add_argument("input", nargs="?", help="tool name for schema, otherwise JSON or - for stdin")
    parser.add_argument("--provider", choices=("codex", "claude", "env"), default="codex",
                        help="Connect external session (default codex) or bridge environment")
    add_output(parser)


def add_output(parser):
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--get", help="Return one field of the last result, e.g. sets.0.name")
    output.add_argument("--quiet", action="store_true", help="Return only the completed step count")
    output.add_argument("--png", type=Path, help="Write capture to a new PNG file")


def read_json(raw):
    if raw == "-":
        data = sys.stdin.buffer.read(1024**2 + 1)
        if len(data) > 1024**2:
            raise ValueError("Live input exceeds 1 MiB")
        raw = data.decode("utf-8-sig")
    return {} if raw is None else json.loads(raw)


def read_steps(action, raw, tools):
    value = read_json(raw)
    steps = value if action == "run" else [[action, value]]
    if not isinstance(steps, list) or not 1 <= len(steps) <= 64:
        raise ValueError('run expects 1..64 steps like [["inspect"],["layer_add",{"kind":"fill"}]]')
    json.dumps(steps, allow_nan=False)
    calls = []
    for index, step in enumerate(steps, 1):
        if (not isinstance(step, list) or len(step) not in (1, 2)
                or not isinstance(step[0], str) or step[0] not in tools):
            raise ValueError(f"Invalid step {index}. See live list")
        tool = tools[step[0]]
        args = step[1] if len(step) == 2 else {}
        validate(args, tool["inputSchema"], f"step {index} ({step[0]})")
        if step[0] == "viewport" and index != len(steps):
            raise ValueError("viewport must be the last step")
        calls.append({"name": tool["name"], "arguments": args})
    return calls


def execute(args):
    tools = {t["name"].removeprefix("strata_"): t for t in specifications()}
    if args.action in ("list", "schema"):
        if args.png or args.get is not None or args.quiet:
            raise ValueError("Output options apply to live calls only")
        if args.action == "list" and args.input is None:
            return list(tools)
        if args.action == "schema" and args.input in tools:
            return tools[args.input]["inputSchema"]
        raise ValueError("Use live list or live schema TOOL")

    calls = read_steps(args.action, args.input, tools)
    if (calls[-1]["name"] == "strata_viewport") != bool(args.png):
        raise ValueError("Use --png FILE exactly when ending with viewport")
    if args.png and args.png.exists():
        raise FileExistsError(f"File already exists: {args.png}")
    directory = None if args.provider == "env" else Path.home() / ".strata" / "ai_external" / args.provider
    # Pin the session so a reconnect cannot redirect later edits into another project.
    endpoint = connection(directory)
    for index, call in enumerate(calls, 1):
        try:
            reply = request_rpc(*endpoint, "tools/call", call)
        except Exception as error:
            raise RuntimeError(f"Step {index} ({call['name']}), {index-1} confirmed: {error}") from error

    return output(args, reply, len(calls))


def output(args, reply, count):
    if args.quiet:
        return {"completed": count}
    try:
        content = reply["content"][0]
        if args.png:
            if content["type"] != "image" or content["mimeType"] != "image/png":
                raise ValueError("Expected a PNG")
            data = base64.b64decode(content["data"], validate=True)
            with args.png.open("xb") as target:
                target.write(data)
            return str(args.png)
        result = json.loads(content["text"])
        if args.get is not None:
            for key in args.get.split("."):
                if isinstance(result, list) and key.isdecimal():
                    result = result[int(key)]
                elif isinstance(result, dict):
                    result = result[key]
                else:
                    raise ValueError(f"Invalid field {key!r}")
        return result
    except Exception as error:
        raise RuntimeError(f"All {count} steps completed. Output failed: {error}") from error
