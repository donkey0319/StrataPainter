"""Register a stable stdio launcher. Only the UI may publish live access."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from .providers import find_agent, hidden_process_options
from .tools import specifications


def write_private(path, data):
    stream = tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8")
    temporary = Path(stream.name)
    try:
        with stream:
            json.dump(data, stream)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def register(provider, executable, directory):
    """Run off the UI thread. Never pass session data to configuration commands."""
    if getattr(sys, "frozen", False):
        raise RuntimeError("Connect requires Strata's Python source installation.")
    cli = find_agent(executable)
    if not cli or (os.name == "nt" and Path(cli).suffix.lower() != ".exe"):
        raise RuntimeError(f"Install {provider}'s native CLI or choose its executable under Settings.")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    write_private(directory / "tools.json", {"tools": specifications()})
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe":
        python = python.with_name("python.exe")
    command = str(python)
    args = ["-I", str(Path(__file__).resolve().with_name("mcp.py")), "--live", str(directory)]
    # Registrations made before the adapter moved to strata/ai/mcp.py are ours: replace them.
    legacy = ["-I", str(Path(__file__).resolve().parents[1] / "ai_mcp.py"), "--live", str(directory)]

    def run(*options):
        return subprocess.run([cli, "mcp", *options], cwd=directory, timeout=20,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", **hidden_process_options())

    conflict = RuntimeError(f"Another 'strata' server exists in {provider}. Remove or rename it there first.")
    if provider == "Codex":
        listing = run("list", "--json")
        if listing.returncode:
            raise RuntimeError("Could not read Codex MCP settings. Check the selected Codex CLI.")
        for entry in json.loads(listing.stdout):
            if entry["name"] == "strata":
                transport = entry["transport"]
                if transport.get("command") == command and transport.get("args") == legacy:
                    if run("remove", "strata").returncode:
                        raise conflict
                    break
                if transport.get("command") != command or transport.get("args") != args:
                    raise conflict
                if not entry["enabled"]:
                    raise RuntimeError("Enable the strata server in Codex MCP settings.")
                return False
        added = run("add", "strata", "--", command, *args)
    else:
        existing = run("get", "strata")
        if not existing.returncode:
            lines = {line.strip() for line in existing.stdout.splitlines()}
            if f"Command: {command}" in lines and "Args: " + " ".join(args) in lines:
                return False
            if not (f"Command: {command}" in lines and "Args: " + " ".join(legacy) in lines
                    and not run("remove", "--scope", "user", "strata").returncode):
                raise conflict
        config = json.dumps({"type": "stdio", "command": command, "args": args})
        added = run("add-json", "--scope", "user", "strata", config)
    if added.returncode:
        raise RuntimeError(f"Could not add strata to {provider}. Check CLI installation and settings permissions.")
    return True


def publish(directory, bridge):
    write_private(directory / "session.json", {"url": bridge.url, "token": bridge.token})


def revoke(directory, bridge):
    path = directory / "session.json"
    try:
        if json.loads(path.read_text(encoding="utf-8"))["token"] == bridge.token:
            path.unlink()
    except (OSError, ValueError, KeyError, TypeError):
        pass  # Bridge.close also invalidates the token.
