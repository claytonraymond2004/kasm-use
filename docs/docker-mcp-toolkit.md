# Docker MCP Toolkit

Use `ghcr.io/claytonraymond2004/kasm-use:latest` (or pin a released digest).
Images contain Chromium for RDP and support `linux/amd64` and `linux/arm64`.

Start with [toolkit-server.json](toolkit-server.json), save it under `~/.docker/mcp/catalogs/`,
and register it in a dedicated Toolkit profile. Configure `transfer_dir` as an absolute path.
The recipe includes:

- `longLived: true` so session ownership and RDP/clipboard connections survive tool calls.
- `KASM_USE_TRANSPORT=stdio`.
- Configuration variables `KASM_API_URL`, `KASM_USER_ID`, `KASM_VERIFY_TLS=true`.
- `KASM_ENABLED_TOOLS` from the profile's `enabled_tools` string (set it explicitly
  to `all` or a selection such as `inventory,sessions,desktop`).
- Docker MCP secrets for `KASM_API_KEY` and `KASM_API_KEY_SECRET`.
- One explicit writable host folder mounted at `/transfer`; `KASM_TRANSFER_DIR=/transfer`.

Do not mount your home directory. Files in the transfer folder are accessible to the agent.
Keep secrets outside it. `kasm_upload` accepts a filename in this folder, and `kasm_download`
writes a new filename there. Use `kasm_downloads` to discover remote files. Downloads come
from the workspace's Downloads folder; uploads go to its Kasm-configured upload folder.
On Linux these are normally `/home/kasm-user/Downloads` and `/home/kasm-user/Uploads`.
On Windows the destination depends on the Kasm Desktop Service configuration and login mode.

For gateways enforcing bind restrictions, explicitly allow only this directory using
`MCP_GATEWAY_DOCKER_BIND_ALLOWED_PATHS` and `MCP_GATEWAY_DOCKER_BIND_ALLOW_WRITABLE_PATHS`
in the gateway environment. The recipe's mount and the allowed path must match.

## On-demand lifecycle

For strict manual start/stop, run the Toolkit gateway as a separate process bound to
`127.0.0.1`, using authenticated streaming HTTP. Point Codex or another harness at that
HTTP endpoint. Avoid a harness-owned stdio `docker mcp gateway run` command if you want
to prevent that harness from launching Docker automatically.

1. Start Docker Desktop, then explicitly start the dedicated gateway.
2. Connect/reconnect the coding harness and use one MCP session throughout the task.
3. Call `kasm_stop` for every remote session created during the task.
4. Stop the gateway and its dedicated kasm-use containers, then disable its harness entry.
5. Confirm the gateway process and containers are absent in Docker Desktop or `docker ps`.

Stopping a container does **not** destroy remote Kasm desktops. A new MCP process cannot
adopt sessions from a previous process. Remove leftovers through the Kasm dashboard.
Do not configure a Docker restart policy, launch agent, or login item for this server.

## Tool selection and skills

Version 0.6 adds server-enforced tool selection. While the dedicated gateway is stopped,
set the `enabled_tools` profile setting, for example:

```sh
docker mcp profile config YOUR_PROFILE --set 'kasm-use-local.enabled_tools="inventory,sessions,desktop"'
```

Restart the gateway and reconnect clients. Disabled tools disappear from discovery and
direct calls are rejected by kasm-use. This takes precedence over a client's allowlist.
If the gateway uses `--tools`, keep it consistent with the server's selected names.
See the [README's groups and individual tool names](../README.md#enable-or-disable-tools).
Close remote sessions before restarting; ownership cannot be recovered afterward.

The optional local maintainer helper instead stores a literal `KASM_ENABLED_TOOLS` selection
in its recipe and synchronizes the gateway and Codex allowlists. Use its `tools` command
or Configure Kasm Tools launcher; do not also add a second policy environment entry.

[Portable skills](../skills/) teach compatible harnesses the workflows. Direct MCP clients
can also request the `kasm-workflow` prompt. Prompt forwarding depends on the gateway/client;
the skills and README remain usable if only tools are exposed.

## Updates and publishing

The inherited GitHub Actions Docker workflow publishes multiarchitecture
images after every push/merge to `main`. Tags: `latest` and `sha-<short-commit>`.
The separate Tests workflow runs regression tests on pushes and pull requests.
Version tags such as `v0.5.0` also produce `0.5.0`. PRs run tests without publishing images.
Keep the inherited PyPI workflow disabled in this fork; it targets the upstream distribution identity.

GitHub may create a first container package as private even for a public repository.
Set the package visibility to Public once, then verify an unauthenticated manifest request.
For deterministic local updates: stop the gateway, pull the desired image, update the recipe's
image digest, preserve profile settings when replacing the recipe, then start and test it.
A newly published image does not replace an already running container.

## Supported boundaries

RDP screen and keyboard/pointer operations use Kasm 1.19's Guacamole viewer. The workspace
must have valid host credentials or the owner must log in through Kasm. File operations on
RDP require a registered Kasm Desktop Service and enabled upload/download settings.
Clipboard is text only; local OS clipboard access and automatic clipboard mirroring are disabled.
Policy limits remain enforced by Kasm. Horizontal RDP scrolling is not supported.

All tools refuse sessions not created by the current MCP process. File operations reject
traversal and symlinks, cap transfers at 64 MiB, and never overwrite local files. Tokens,
API secrets, private browser state, test screenshots, and lab addresses must not be committed.
