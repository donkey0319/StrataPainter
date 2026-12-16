"""Run python -m verification.agent_budget: token-budget contracts of the embedded agents.

Every byte of the system prompt, tool schemas and tool results is re-sent to the model
on each request of a turn, so these limits guard the assistant's per-request cost.
CPU only: no GL, no provider login, no network.
"""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
from unittest.mock import patch

from strata.ai import providers, tools


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def check_prompt_and_schemas():
    require(len(tools.GUIDE) <= 1400, f"GUIDE grew to {len(tools.GUIDE)} chars")
    strict, sent = tools.specifications(), tools.published()
    size = len(json.dumps(sent))
    require(size <= 7000, f"published tool schemas grew to {size} chars")
    require([t["name"] for t in sent] == [t["name"] for t in strict], "published tools differ")
    text = json.dumps(sent)
    require("additionalProperties" not in text and "annotations" not in text, "bulk left in published schemas")
    for tool in strict:
        # Descriptions must not send the agent to read long documents for routine calls.
        require(not any(doc in tool["description"] for doc in tools.DOCS),
                tool["name"] + " points the agent at a document")
    smart = next(t for t in sent if t["name"] == "strata_smart_material")
    require(smart["inputSchema"]["properties"]["name"].get("enum"), "smart material names not in schema")
    catalog = len(json.dumps(tools.StrataTools.guide("catalog")))
    require(catalog <= 2500, f"catalog grew to {catalog} chars")
    # The server still validates the brush strictly although agents see a summary.
    brush = {"points": [[0.5, 0.5]], "brush": {"bogus": 1}}
    try:
        tools.validate(brush, next(t for t in strict if t["name"] == "strata_brush_view_path")["inputSchema"])
    except ValueError:
        pass
    else:
        raise AssertionError("unknown brush key accepted")
    w, h = tools.capture_size((1920, 1080))
    require(w <= 512 and h <= 512, "viewport capture larger than 512 px")


def check_results():
    def layer(pid, **extra):
        base = dict(pid=pid, name=pid, kind="fill", visible=True, opacity=1.0, color=[0.5, 0.5, 0.5],
                    rough=0.123456, metal=0.0, height=0.0, has_mask=False, effects=[], mask_effects=[],
                    children=[])
        return NS(**{**base, **extra})
    child = layer("c")
    group = layer("g", kind="group", children=[child], visible=False)
    ts = NS(pid="set", name="Default", res=1024, layers=[group])
    engine = NS(sets=[ts], ts=ts, layer=child)
    host = tools.StrataTools.__new__(tools.StrataTools)
    host.engine, host.allow_output = engine, False
    inspect = host.inspect()
    shown = inspect["sets"][0]["layers"][0]
    require(shown["visible"] is False and "opacity" not in shown, "inspect keeps defaults or drops changes")
    require(shown["children"][0]["rough"] == 0.123 and "children" not in shown["children"][0], "inspect not compact")
    require(inspect["selected_layer"] == "c", "selection missing")
    require(host.summary() == {"active_set": "set", "selected_layer": "c"}, "edit summary changed")
    require(json.loads(host.snapshot()) == inspect, "snapshot differs from inspect")
    require(host.snapshot(limit=10) == "", "oversized snapshot not dropped")


def check_commands():
    run = providers.AgentRun.__new__(providers.AgentRun)
    run.session, run.model = None, None
    claude = run.claude_command("claude")
    for flag in ("--system-prompt", "--disable-slash-commands", "--setting-sources", "--strict-mcp-config"):
        require(flag in claude, "claude command lacks " + flag)
    require("--append-system-prompt" not in claude and "--bare" not in claude, "claude keeps default prompt or loses login")
    require(claude[claude.index("--tools") + 1] == "", "claude built-in tools enabled")
    with tempfile.TemporaryDirectory() as home:
        Path(home, "config.toml").write_text(
            '[mcp_servers.node_repl]\ncommand = "x"\n[mcp_servers.strata]\ncommand = "y"\n'
            '[mcp_servers."a.b"]\ncommand = "z"\n[plugins."browser@openai-bundled"]\nenabled = true\n',
            encoding="utf-8")
        with patch.dict("os.environ", {"CODEX_HOME": home}):
            codex = " ".join(run.codex_command("codex"))
    require("mcp_servers.node_repl.enabled=false" in codex, "user MCP server not disabled for Codex")
    require("plugins.browser@openai-bundled.enabled=false" in codex, "user plugin not disabled for Codex")
    require("mcp_servers.strata.enabled" not in codex and "a.b" not in codex, "strata or dotted name disabled")
    require('web_search="disabled"' in codex, "Codex web search enabled")
    require(providers.codex_user_extras(Path(tempfile.gettempdir()) / "missing-codex-home") == {}, "missing config")


def main():
    check_prompt_and_schemas()
    check_results()
    check_commands()
    print("agent budget: ok")


if __name__ == "__main__":
    main()
