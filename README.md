# kasm-use

Let an AI agent see and operate Kasm Workspaces through MCP, using **container desktops
(KasmVNC) or RDP desktops (Guacamole)**. This public fork of
[rchurro/kasm-use](https://github.com/rchurro/kasm-use) adds RDP, file transfers,
bidirectional text clipboard, selectable tools and reusable client skills. MIT licensed.

The agent can start a workspace, take screenshots, click/type/drag/scroll, exchange files
and text, and destroy its session. The owner can watch or take over in the Kasm dashboard.
Nothing is baked into container workspaces. RDP file transfer needs Kasm Desktop Service.

- [Quick start and configuration](#quick-start)
- [All tools and arguments](#tools)
- [Enable or disable tools](#enable-or-disable-tools)
- [Client skills and workflow prompts](#client-skills-and-workflow-prompts)
- [Files and clipboard](#files-and-clipboard)
- [Start, stop and session ownership](#start-stop-and-session-ownership)
- [Docker MCP Toolkit](docs/docker-mcp-toolkit.md)
- [Security, compatibility and troubleshooting](#security-and-compatibility)
- [Publishing and development](#publishing-and-development)

## Quick start

Requirements: Kasm 1.19 (tested with 1.19.0), a dedicated automation user, its UUID, and an
API key with **Images View**, **User**, **Users Auth Session**, **Sessions View** and
**Sessions Delete**. Grant that user access to the intended workspaces. Kasm API keys are
server-wide; the dedicated user does not limit the key's authority. This server restricts
operations to sessions it started in its own process.

Public Docker image: `ghcr.io/claytonraymond2004/kasm-use:latest`, for `linux/arm64` and
`linux/amd64`. Prefer pinning an image digest after validation. Chromium for RDP is included.
The upstream PyPI package does **not** contain this fork's additions.

Create a private environment file outside the checkout and shared transfer folder:

```dotenv
KASM_API_URL=https://kasm.example.com
KASM_API_KEY=replace-locally
KASM_API_KEY_SECRET=replace-locally
KASM_USER_ID=automation-user-uuid
KASM_VERIFY_TLS=true
KASM_ENABLED_TOOLS=inventory,sessions,desktop
```

Protect the file (`chmod 600`) and enter real values locally. Do not paste secrets into
chat or commit them. Docker MCP Toolkit users should use its secret store instead; see
[the Toolkit recipe and setup](docs/docker-mcp-toolkit.md).

For a client that launches MCP over stdio, the executable and arguments are:

```sh
docker run --rm -i --env-file /absolute/private/kasm.env \
  -e KASM_USE_TRANSPORT=stdio \
  --mount type=bind,src=/absolute/shared-transfer-folder,dst=/transfer \
  ghcr.io/claytonraymond2004/kasm-use:latest
```

Configure the client to run `docker` with those arguments as an array, and keep one MCP
connection for the task. This deployment lets the client start the server automatically.
For strict manual control, start an HTTP service yourself instead:

```sh
# Add KASM_USE_TOKEN=<a locally generated random token> to the private env file first.
docker run --rm --name kasm-use -p 127.0.0.1:8000:8000 \
  --env-file /absolute/private/kasm.env \
  --mount type=bind,src=/absolute/shared-transfer-folder,dst=/transfer \
  ghcr.io/claytonraymond2004/kasm-use:latest
```

Connect the client to `http://127.0.0.1:8000/mcp` with
`Authorization: Bearer <KASM_USE_TOKEN>`. The gateway-based Toolkit setup has its own
endpoint/token; do not confuse it with direct server HTTP. `GET /healthz` is an
unauthenticated liveness check reporting version and enabled-tool count.
No restart policy is installed by these examples. Stop with `docker stop kasm-use`
after the agent has destroyed its remote sessions.

Source installation: `pip install .` from this checkout, then
`python -m playwright install chromium` for RDP. Run `kasm-use` for stdio or
`kasm-use --transport http --host 127.0.0.1 --port 8000`. Python 3.10+ is supported.
A Linux source install may also need Playwright's browser system dependencies.

| Environment variable | Meaning/default |
| --- | --- |
| `KASM_API_URL` | Required Kasm HTTPS origin |
| `KASM_API_KEY`, `KASM_API_KEY_SECRET` | Required API credentials |
| `KASM_USER_ID` | Required automation user's UUID |
| `KASM_VERIFY_TLS` | `true`; prefer trusted certificates |
| `KASM_ENABLED_TOOLS` | `all`; allowlist of tool/group names, or `none` |
| `KASM_TRANSFER_DIR` | `/transfer`; the only local file-transfer directory |
| `KASM_USE_TRANSPORT` | `stdio` for source CLI; Docker defaults to `http` |
| `KASM_USE_HOST`, `KASM_USE_PORT` | Source HTTP defaults `127.0.0.1:8000`; Docker listens on `0.0.0.0:8000` inside the container |
| `KASM_USE_TOKEN` | Required bearer token for direct HTTP mode |

CLI `--transport`, `--host`, `--port` and `--enabled-tools` override their environment defaults.

## Tools

`session_id` is optional on session tools and otherwise selects the most recently started
session. **Pass it explicitly when working with multiple desktops.** Only the current
process's sessions are accepted. Clients may prefix these names with the MCP connection name.

| Tool | Arguments other than optional `session_id` | Result/use |
| --- | --- | --- |
| `kasm_list` | none (no session ID) | Workspace inventory and this process's sessions; inventory alone does not prove launch permission |
| `kasm_start` | `workspace` (exact name recommended; no session ID) | Starts a desktop and returns its ID; may return a still-starting session |
| `kasm_look` | `wait_seconds` (default 2) | Live PNG screenshot; use before coordinates and after actions |
| `kasm_click` | required `x`, `y`; `button=left/right/middle`, `double` | Click in the latest screenshot's coordinate space |
| `kasm_drag` | required `from_x`, `from_y`, `to_x`, `to_y`; `button` | Drag with button held |
| `kasm_type` | required `text`; `press_enter` | Type into the focused field; owner handles credentials |
| `kasm_key` | required `keys` | Shortcut such as `ctrl+l`, `ctrl+v`, `Return`, `Tab`, `Escape` |
| `kasm_scroll` | `direction`, `amount` (1–30, default 5), `x`, `y` | Scroll; RDP supports vertical scrolling only |
| `kasm_stop` | none | Destroy an owned remote session and close its local connections |
| `kasm_capabilities` | none | Backend, workspace transfer routes/policy, limits and enabled tool names |
| `kasm_upload` | required `local_file`; `filename` | Upload a flat local filename; optional remote name |
| `kasm_downloads` | `path` (relative folder) | List workspace Downloads |
| `kasm_download` | required `remote_path`, `local_file` | Download to a new flat local filename |
| `kasm_clipboard_set` | required `text` | Send text to workspace clipboard; does not paste |
| `kasm_clipboard_get` | none | Read the latest text copied in the workspace |

The MCP `tools/list` response supplies authoritative JSON schemas for the enabled tools.
For the full catalog, groups and effective selection without Kasm credentials:

```sh
kasm-use --list-tools
kasm-use --enabled-tools inventory,sessions,desktop --list-tools
# Docker equivalent:
docker run --rm --entrypoint kasm-use ghcr.io/claytonraymond2004/kasm-use:latest --list-tools
```

## Enable or disable tools

Set `KASM_ENABLED_TOOLS` before startup, or pass `--enabled-tools` to the executable.
Both accept individual names or these comma-separated groups:

| Group | Tools |
| --- | --- |
| `inventory` | `kasm_list`, `kasm_capabilities` |
| `sessions` | `kasm_start`, `kasm_stop` |
| `view` | `kasm_look` |
| `input` | click, drag, type, key, scroll |
| `desktop` | `view` + `input` |
| `clipboard-read` | `kasm_clipboard_get` |
| `clipboard-write` | `kasm_clipboard_set` |
| `clipboard` | both clipboard directions |
| `upload` | `kasm_upload` |
| `download` | `kasm_downloads`, `kasm_download` |
| `files` | `upload` + `download` |

Examples:

```dotenv
# Desktop use, no clipboard or file tools:
KASM_ENABLED_TOOLS=inventory,sessions,desktop
# Add only uploads and reading copied text:
KASM_ENABLED_TOOLS=inventory,sessions,desktop,upload,clipboard-read
# Inventory only (cannot create/adopt a desktop):
KASM_ENABLED_TOOLS=inventory
# Explicitly disable everything:
KASM_ENABLED_TOOLS=none
```

Unset means `all` for compatibility. Empty strings, unknown names and `none` combined
with other selectors fail startup. Enabling `kasm_start` requires `kasm_stop` for cleanup.
Other dependencies are explicit: clipboard workflows generally need view/input to copy or
paste, and no new process can inspect a desktop it did not start.

**Disabled tools are omitted from discovery and rejected at dispatch**, even if a client
remembers a name. The same selection applies to the Hermes plugin. There is no MCP tool
that lets an agent grant itself more capabilities. Policy is fixed for the running process:
finish sessions, stop, change configuration, restart, and reconnect clients. Client-side
allowlists can further narrow availability but cannot re-enable a server-disabled tool.

These are feature controls, not a sandbox or data-loss prevention policy. Desktop input can
still interact with applications and visible information. Skills instruct agents to respect
operator restrictions rather than bypassing them through another channel.

The optional local maintainer helper offers `tools list`, `tools enable <names/groups>`,
`tools disable <names/groups>` and `tools set <names/groups>` while stopped. It synchronizes
server policy, Toolkit gateway selection and Codex's allowlist. See that deployment's README;
the helper is separate from the `kasm-use` executable.

## Client skills and workflow prompts

The server sends MCP initialization instructions automatically. Clients supporting MCP
prompts can request **`kasm-workflow`** with `mode=desktop`, `files`, `clipboard` or
`lifecycle` (default `desktop`). The prompt includes the current enabled-tool list and
operational guidance; it does not enable tools or perform actions. Some gateways/clients
only expose tools; use the portable skills or this README in that case.

Two portable [Agent Skills](skills/) are included:

- [kasm-workspaces](skills/kasm-workspaces/SKILL.md): session workflow, screen/input,
  file transfer, clipboard and cleanup.
- [kasm-server-admin](skills/kasm-server-admin/SKILL.md): deployment discovery,
  tool selection, on-demand lifecycle and updates.

Copy the skill folders into a skill directory supported by your harness, or use:

```sh
python3 scripts/install_skills.py --target /absolute/path/to/client/skills
# Codex's personal skill directory in this deployment:
python3 scripts/install_skills.py --target ~/.codex/skills
```

The installer refuses existing destinations rather than overwriting customizations. Reconnect
or restart the client as required to discover new skills. Clients without Agent Skills can
load the Markdown instructions as project guidance. Skills do not register an MCP connection,
install the server, inject credentials, or grant additional authority.

The Hermes integration lives in `hermes-plugin/kasm`; install this fork's Python package,
copy that plugin to your Hermes plugins directory and configure the environment. Its
registered tool subset follows `KASM_ENABLED_TOOLS` at process startup.

## Files and clipboard

Mount only an explicit transfer folder, not your home directory. Never put credentials in it.
Uploads use flat local filenames and arrive in the workspace upload folder (typically
`~/Uploads` on Linux; Windows depends on Kasm Desktop Service settings). To download, save
output into the workspace's **Downloads** folder, call `kasm_downloads`, then select a relative
`remote_path` and a new local filename. Files are limited to **64 MiB** per operation;
uploads use 10 MB chunks and both directions return SHA-256. Downloads never overwrite.
Traversal, symlinks, special files and HTTP redirects are rejected.

Clipboard is **UTF-8 text only, up to 1 MiB**. It never reads or writes the host OS clipboard.
Agent to workspace: set text, focus the target, paste, verify with a screenshot.
Workspace to agent: look to establish the connection, select and copy the relevant text,
then get it. Reads return the latest received event and may be stale. If the connection
closes, look and copy again. Do not dump unrelated clipboard text or send credentials.
Kasm policy may impose smaller limits or disable either transfer/clipboard direction.

## Start, stop and session ownership

1. Start the local container/gateway when needed, and connect one MCP client session.
2. List workspaces, start the requested one, and retain its `session_id`.
3. Look → act → look. Check actual results, not just input acknowledgements.
4. Call `kasm_stop` for each remote session before stopping the local process.
5. Stop the local container/gateway and verify it is no longer running.

Stopping the local server does **not** destroy remote desktops or shut down RDP hosts.
Session credentials and ownership live only in memory. A restart or Toolkit client-session
replacement loses ownership, leaving old sessions for cleanup in the Kasm dashboard.
Do not attempt to adopt another process's sessions. Do not assume closing the client cleans
up remote sessions. An explicit request to keep a session should be reported with its ID
and the need for dashboard cleanup after stopping the server.

## Security and compatibility

- Tested on Kasm 1.19.0: Forescout container desktops, Chrome and Windows RDP desktops.
  Guacamole access uses Kasm's deployed viewer through an isolated ephemeral Playwright
  context. VNC uses the session's authenticated WebSocket proxy. No browser state is persisted.
- Session routes/viewer internals are not a stable public API; Kasm updates may require changes.
  RDP needs valid workspace login settings; file transfer additionally needs Kasm Desktop Service.
- API permissions are server-wide. Protect the API key as an administrative credential.
  Tools only operate on owned sessions, but that is an application boundary, not key scoping.
- Keep TLS verification enabled. Anyone holding the HTTP token can use its enabled tools.
  Keep HTTP bound/published to loopback or an appropriately secured private connection.
- Web pages and application content are untrusted. Owner takeover is required for credentials,
  MFA, payment details and CAPTCHAs. The instructions guide agents; they do not enforce intent.

| Symptom | Check |
| --- | --- |
| Tool absent or disabled | Effective selection, gateway/client allowlists; restart/reconnect after changing policy |
| Session not owned | Same process/client session? Use a newly started session; clean old ones in the dashboard |
| Session still starting / proxy 502 or 503 | Reuse the returned ID and allow bounded readiness retries; do not create duplicates |
| RDP screen fails | Kasm 1.19 Guacamole route, workspace login and Chromium availability |
| RDP files unavailable | Kasm Desktop Service registration and upload/download policy |
| Clipboard empty/stale | Look, select the requested text, Copy again, then Get on the same connection |
| Input went to the wrong window | Inspect screenshot and focus the intended field; startup windows can steal focus |
| File exists locally | Choose a new download filename; overwrites are intentionally refused |

## Publishing and development

Every push/merge to `main` builds public GHCR images for both architectures, tagged `latest`
and `sha-<short-commit>`. `v*` tags also publish a version tag. The Docker workflow builds
**images**, not always-running containers. Running installations update only when their
operator pulls/re-pins and restarts. Keep the inherited PyPI workflow disabled in this fork;
it targets the upstream distribution identity. PRs run tests without publishing images.

```sh
pip install -e . pytest
pytest -q
# Browser smoke test inside a built image:
docker run --rm -i --entrypoint python ghcr.io/claytonraymond2004/kasm-use:latest - < tests/browser_smoke.py
```

The test suite covers scope, transfers, clipboard handling, RDP adapter invariants and real
stdio MCP tool-policy/prompt behavior. Live lab validation is separate from unit tests.
Keep API secrets, screenshots, browser state, lab addresses and test output out of commits.
