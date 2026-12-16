# AI Assistant

Open **Window > AI Assistant**. The panel docks beside Properties and can be
dragged into its own window. It operates the project currently open in Strata.
This integration uses the Python source installation; frozen builds are not
qualified and reject embedded-agent/MCP startup with an explanatory message.
No extra Python dependencies or model training are required.

## Chat with multiple agents

Choose **+ Agent** to open Codex or Claude Code, including another tab for the
same provider. Press **Enter** to send or **Ctrl+Enter** for a line break.
Double-click or right-click a tab to rename it. **Reset** restores its provider
label. Names persist across restarts and leave the agent session unchanged.

Drag within a message to select text. Press **Ctrl+C** or **Cmd+C** to copy.
Right-click copies the selection or the entire message if nothing is selected.
Hover over an action count to see tool names.

Chat renders Markdown headings (`#` through `######`), bold and italic text,
bullets, numbered lists, quotes, dividers, inline and fenced code, and pipe
tables with a separator row. Wide tables switch to labeled values in narrow
panels. Copying a whole message preserves the original Markdown.

Use `$...$` or `\(...\)` for inline LaTeX math and `$$...$$` or `\[...\]` for
display equations. MicroTeX renders math locally. A selected formula copies
as its original source. Code spans, fenced code and incomplete math stay literal.
This supports math expressions up to 1,024 characters, not full TeX documents.

Each tab has its own conversation, draft, model, file permissions and Stop
control. Tabs can work in parallel on the **same live project**. Edits from
different tabs can interleave. The marks `...`, `*` and `!` indicate work in
progress, unread activity and a question, respectively.

Closing a tab stops that agent. Adding the same agent again reopens the
first vacant numbered conversation. Use **Settings > New chat** to clear
its history. Open tabs return on startup. Drafts last until you close the
tab, change projects or quit.

## Sign in on this device

Choose **+ Agent** and select Codex or Claude Code. Strata checks the installed
agent's login when you open its tab. If the agent is missing, use **Install
guide**, then **Check again**. Click **Sign in** and complete the provider's
browser prompt. Strata checks the result automatically. **Settings** also
offers **Check login** and **Sign in again**. Cancel stops the local sign-in
attempt. It does not sign out an existing account.

All tabs for one provider use its local CLI login. Repeat sign-in once on each
new machine if needed. Passwords, browser login URLs and provider tokens stay
out of Strata settings, chat history and project files. If a request fails
because the login expired, sign in again and resend it. Strata preserves an
existing draft and never automatically repeats project edits.

## Use an external chat

1. Open a project and choose **Window > AI Assistant**.
2. Select your installed, signed-in **Codex** or **Claude Code** agent.
3. Click **Connect external** in that tab.
   Restart the external agent once if prompted. In its chat, ask
   “Inspect my Strata project and describe the current layers.”

The button registers a user-wide MCP server named `strata` through the CLI.
Any chat using that registration can inspect and edit the shared project.
Requested project data and renders may go to the provider. File output starts
disabled. **Stop** ends sharing. After opening another project or restarting
Strata, click Connect again. Only one tab per provider can use automatic external sharing at a time.
The panel indicates when sharing is enabled, even if the agent is idle.

Strata checks PATH, the home folder's `.local/bin`, and the Windows Codex
desktop package. If needed, set **Settings > Executable**. If you already
configured a different `strata` server, remove or rename it in your agent's
settings before connecting. A registration that still points at this checkout's
old `strata/ai_mcp.py` adapter is replaced automatically. To uninstall, stop sharing and remove the
`strata` server there. Repeat setup if the Python or source location changes.

The registration contains the interpreter and adapter paths and the location
of a per-agent directory under `~/.strata/ai_external/`. A cached tool list
allows discovery with Strata closed. Live calls read temporary credentials
from that directory each time. Stop, project changes and normal exit revoke
the credentials. Treat the session file as private.

## Desktop CLI

Run `python -m strata control start` in the source environment for a dedicated
empty desktop. Leave it running and use another terminal for commands. Add
`--session NAME` to both sides for separate windows. **Only start this mode
for trusted agents.** It grants local clients with the session file full
desktop control, including file reads, saves, exports, settings, project
changes and app input. It stays enabled across projects until the window
exits. Keep `~/.strata/control/NAME/session.json` private. Normal launch and
the scoped assistant connections below do not enable this server.

```powershell
python -m strata control project.new "mesh=Rounded Cube" resolution=512
python -m strata control find projection
python -m strata control schema engine.set_projection
'["layer.add_fill",["set",{"name":"Steel","metal":1,"rough":0.3}],"layer.mask_white"]' | python -m strata control run - --quiet
python -m strata control stack
python -m strata control state --get layer
python -m strata control camera axis=+z
python -m strata control preview channel=roughness size=256 --png rough.png
python -m strata control project.save path=steel.strata
python -m strata control file.quit
```

Use `list PREFIX`, `find WORD`, `schema ID` and `catalog key=...` for targeted
discovery. All registered commands use their original IDs, shortcuts and
enabled checks. Disabled placeholders report their reason. Native actions
take `key=value` pairs (JSON values or bare strings), a JSON object or
`-` for UTF-8 stdin. Relative app paths use the host working directory.
Use absolute paths when the client runs elsewhere.

| Goal | Actions |
|---|---|
| Project and assets | `project.new/load/close/save/import/reimport`, `asset.list/register/import/apply/save`, `mesh.export`, `bake`. Reimport stages a report unless `commit=true`. Save changes before replacement or explicitly pass `discard=true`. |
| Edit | `stack ids=true`, `layer.info`, `layer.multi`, `set`, `properties`, `material.fill`, `effect.add`, `engine.*`. Layer arguments take active-set persistent IDs or `selected`. Use `layer.select pid=...` across sets. Effect arguments use effect IDs. |
| Paint | `brush`, `camera`, `display`, `uv`, `pick`, `fill`, `stroke`, `tiles.paint`. Stroke points are `[x,y,pressure?]` with optional null breaks. View coordinates use 0..1 from top left. Use `space=uv` for UV points. Native engine pixel arguments use bottom left. |
| Inspect or deliver | `state`, `read`, `inspect`, `textures.plan`, `textures.export`, `delivery.glb`, `delivery.blender`. Use `--png NEW_FILE` with `viewport` for 3D, `preview` for a single-tile channel or `ui.screen` for the entire app, including visible chat. |

`run` accepts up to 64 action IDs or `[ID, arguments]` pairs. It checks names
and signatures first and returns only the last result. Use `--get field.0`
or `--quiet` to limit output. Execution stops on error. Completed operations
remain undoable individually where supported. For one reversible property
edit use `transaction` with `edits` containing `properties` argument objects.
Other clients and user edits can interleave. Inspect state before retrying.

For panel-only controls, `ui.items query=... window=...` returns visible
`[label,window,x,y]` rows. Use `ui.click label=...` or `ui.input` with an
`events` array of `["click",x,y,button]`, `["move",x,y]`, `["button",0,true]`,
`["wheel",dx,dy]`, `["key","Ctrl+Z"]`, `["hold","Alt",true]`, `["text","..."]`
or `["frame"]`. Positions are logical window pixels from top left. Held
input releases at request end. For synchronous file pickers supply `paths`
with the triggering command or input. Registry and UI success means dispatch.
Check `state` for queued work, status and results. Prefer direct project and
export actions to avoid dialogs. OS windows and provider login are external.

## Live CLI

External shell agents can use the shared project after **Connect external**.
Run from the source checkout with the project Python. The default session is
Codex. Add `--provider claude` for Claude Code or `--provider env` for the
bridge environment described below. Keep credentials out of command lines.
The built-in chat continues to use MCP.

```powershell
python -m strata live list
python -m strata live schema layer_configure
python -m strata live inspect --get selected_layer
'[["layer_add",{"kind":"fill","name":"Steel"}],["layer_configure",{"values":{"metal":1,"rough":0.3}}],["inspect"]]' | python -m strata live run - --get selected_layer
python -m strata live viewport --png steel.png
```

`list` and `schema TOOL` work offline. Each tool accepts a JSON object as
one argument or `-` for UTF-8 stdin (1 MiB maximum). `run` checks the input
schemas of 1–64 `[tool, arguments]` steps before sending any. Omit empty
arguments. Steps share one session and stop on error. Other edits can
interleave. Use explicit persistent IDs for existing targets. Inspect before
retrying because earlier steps can remain applied. Undo works per operation.

Only the final result reaches stdout as compact JSON. Use `--get sets.0.name`
for one field or `--quiet` for the completed count. End with `viewport` and
`--png FILE` to write a new local image instead of printing image data.
Project saves and texture exports require the panel's file output permission.
Failures exit 2 with details on stderr. The separate `batch` command creates
its own engine for jobs such as project creation and loading.

## Use the built-in chat

Select **Codex** or **Claude Code**. Under **Settings**, set the executable's
full path if automatic detection fails. Windows
requires a native `.exe`, rather than a `.cmd`/`.bat` wrapper. Leave Model blank
to use the agent's default, or enter a model available to that account.

Type a request and press **Send**, for example:

> Inspect this project, add an editable rusty steel material, and check the result.

**Inspect view** asks the agent to inspect the live layer stack and request a
fresh render from the current 3D camera. Images are returned as MCP image content,
not filesystem paths. The capture does not include the chat panel or other apps.

The adapter uses the CLI's authentication; Strata neither copies login tokens nor
assumes a consumer subscription includes third-party use. Account eligibility,
provider terms, usage limits and billing remain with the provider. Codex uses
the local App Server's stdio protocol. Claude Code uses its noninteractive
stream-JSON interface and a Strata-only MCP configuration, with built-in tools
disabled. Codex runs in a dedicated project workspace with a read-only
sandbox and Strata operating instructions; existing global/managed Codex policy
still applies. This adapter is not a general sandbox for every provider tool.

### Token budget

Each model request re-sends the system prompt, every tool schema and the turn so
far, so the embedded chat keeps all three small. Strata's short `GUIDE` replaces
the CLI's own coding instructions (Claude `--system-prompt`, Codex
`baseInstructions`). Claude also runs with `--setting-sources project,local` and
`--disable-slash-commands`, so the user's plugins, hooks and skill list are not
sent; the CLI login still works (`--bare` would drop OAuth). Codex disables web
search, apps, and the user's other MCP servers and plugins from
`~/.codex/config.toml` for the run (names containing dots cannot be addressed and stay on).
Agents receive `published()` schemas: the brush object is summarized and
`additionalProperties` dropped, while the server still validates the strict
`specifications()`. Smart-material names are an enum, so no catalog call is needed.
Tool descriptions never send the agent to long docs. `strata_inspect` omits
default values; edits return only `{active_set, selected_layer}`. Each message
carries a compact `[Strata project]` snapshot (up to 6,000 chars; omitted when larger)
so the agent can skip its first inspect; chat history stores only the typed text.
Viewport images are 512 px wide. `python -m verification.agent_budget` guards these limits.
Codex user-input/tool-permission questions appear in the panel. Codex's MCP
tool-call approvals (`mcpServer/elicitation/request`) are accepted only for the
`strata` server's form requests, since the bridge enforces Strata's own limits;
other servers, URL elicitations and shell/file approvals are declined and reported.

Messages, requested project details and viewport images are sent to the selected
provider. Each tab retains at most 100 messages locally, with bounded per-message
text and a 4 MiB serialized history limit. Older entries are discarded as needed.
History and provider session IDs live under `~/.strata/ai_history/`, keyed by the
project's persistent texture-set IDs. Portable save/reopen retains those IDs;
a newly created project starts a separate conversation. The agent service/CLI
can also retain its own conversation history according to its configuration.
Stable per-project working directories live under `~/.strata/ai_workspaces/`;
these keep CLI conversation resume independent of the source and asset folders.
**Settings > New chat** clears the tab's conversation and resume references for this project;
it does not delete provider-side history. History is separate from `.strata`
archives and is not included in portable delivery.

## Operations and recovery

The 16 exposed tools cover project inspection, documentation/catalog lookup,
viewport capture, layer creation/selection/material values, texture-set
selection, built-in smart materials, masks, selected native effects, deterministic
UV paths, view paths, native undo/redo, portable save and texture export.
`strata_brush_view_path` takes `[x,y]` points in 0..1 of the latest
`strata_viewport` image (origin top-left) and paints a native 3D stroke through
the live camera, so marks land where the agent sees them. It picks at the capture
size (`strata.ai.tools.capture_size`); keep the two in sync. Agents should prefer it over
UV paths for anything placed by appearance, since UV layout says nothing about
which face is visible. Their JSON schemas
are generated by `strata.ai.tools.specifications()` and checked before execution.
Tool metadata distinguishes read-only operations from edits and file output.

Layer edits use persistent IDs and native property validation/undo. The initial
interface exposes bounded material properties and a subset of brush/effect
parameters. `strata_guide(topic="catalog")` returns available presets and the
default parameters of each agent-supported effect. The broader engine documentation may
describe operations that have not yet been exposed as agent tools.

File output starts disabled when opening or switching projects. Enable **Settings > Allow saving
and export** when the agent should write files. A successful project save becomes
the desktop's current save destination. Other source import, project replacement,
arbitrary Python execution and automatic extension loading are not tool actions.

**Stop** disconnects the current tab's bridge, terminates its agent process tree,
and cancels queued operations. It also disconnects external agents using the
copied connection. Operations already completed remain in native history.
The **Undo** arrow stops all tabs and undoes the latest native project operation.
A whole natural-language request can contain several undo steps; there is no
whole-request atomic rollback. Bake/render/native save operations already running
on the graphics thread finish before the UI can handle Stop.

The UI defers requests while an artist's property gesture, brush stroke, drag or
busy operation is active. Switching/closing projects revokes the old connection,
cancels its queue, and loads the corresponding local history. Agents should inspect
again at each new request; users can change the document between tool calls.

## Manual setup for other products

Under **Settings**, press **Copy external MCP connection**. Add that JSON to the
external agent's MCP server settings, using its documented configuration format.
The JSON contains the current interpreter, stdio adapter path and ephemeral
loopback connection credentials. Keep Strata open and treat the copied connection
as access to the open project. Stop, project changes and application exit revoke
it. Copy a new connection after reconnecting. Codex's TOML configuration requires
translating the same command, args and env fields into an `[mcp_servers.strata]`
table; it does not consume a Claude-style `mcpServers` JSON block directly.

The adapter can also be started as `python -m strata.ai.mcp`, with
`STRATA_BRIDGE_URL` and `STRATA_BRIDGE_TOKEN` supplied in its environment. It
implements MCP initialization, ping, tool discovery and tool calls over
newline-delimited stdio JSON-RPC. Guide/catalog content is exposed as a tool.
It is a deliberately small MCP implementation, without resources/subscriptions,
remote hosting, OAuth, or background MCP tasks.

Any product capable of running a local stdio MCP server can use these Strata
tools. An MCP connection does not embed that product's chat or reuse its account
inside Strata. Muse and other products require checking their supported interfaces;
there is no universal consumer-account connector. New embedded providers can be
added as streaming adapters in `ai/providers.py`, using the same Strata tool server.

## Implementation contract

- `ai/tools.py`: UI-independent tool schemas, checks, native engine dispatch and
  allowlisted documentation. No arbitrary evaluation or attribute dispatch.
- `ai/bridge.py`: authenticated `127.0.0.1` HTTP RPC with an ephemeral token,
  bounded request bodies/queue, denied browser-origin requests and cancellation.
  Only UI-thread `tick()` executes engine commands. Timed-out queued requests
  are cancelled rather than applied later.
- `ai/mcp.py`: stdlib-only stdio client of that bridge. No GPU/UI imports, proxy
  forwarding or HTTP redirects. Tool failures use MCP's `isError` result.
- `ai/connect.py`: registers the user-wide `strata` MCP server through the agent
  CLI and publishes/revokes per-agent session credentials.
- `ai/auth.py`: machine-local provider sign-in and login checks; only exit codes
  reach the UI.
- `ai/providers.py`: native subprocess adapters, streamed messages, session resume,
  error reporting, hidden Windows processes and process-tree termination. Bridge
  credentials reach child processes through their environment, not command args.
- `ui/assistant.py`: docking UI, history, connection ownership, main-thread polling,
  fresh offscreen rendering and provider questions.
- `ui/chat_markdown.py` and `ui/chat_text.py`: Markdown/LaTeX parsing and the
  selectable chat text layout with MicroTeX math.

No project schema or renderer changes are required. Core engine and batch behavior
continue through the existing extension API. Packaging support,
other-platform runtime and broader visual/artistic quality remain separate gates.

Provider protocol references: [Codex App Server](https://learn.chatgpt.com/docs/app-server),
[Codex MCP](https://learn.chatgpt.com/docs/extend/mcp),
[Claude Code programmatic interface](https://code.claude.com/docs/en/headless).
