---
name: kasm-server-admin
description: Configure kasm-use MCP tool availability and on-demand server lifecycle for Docker Toolkit or direct MCP clients. Use for enabling or disabling tools, connection setup, updates and shutdown checks.
---

Distinguish the local MCP process/container from remote Kasm desktops. A server stop
leaves remote desktops running and forgets their ownership. Finish or preserve them
according to the user's request before changing the server.

## Discover the deployment

Read its README and configuration; do not assume client names, paths or ports.
If `references/local-install.md` is present, read it for this machine's helper location.
Never print environment files, API secrets, bearer headers or raw Docker inspection
containing credentials. Inventory names and selected tool settings are sufficient.

For a deployment with `mcp_control.py`, run it from its project directory:

```sh
python3 mcp_control.py status
python3 mcp_control.py tools list
```

The helper supports `start`, `stop`, `update`, and `tools enable|disable|set`.
For direct deployments, `kasm-use --list-tools` prints schemas and the effective selection
without credentials. Set `KASM_ENABLED_TOOLS` in the server environment, or use
`kasm-use --enabled-tools <selection>`. The CLI flag takes precedence.

## Select capabilities

Tool names and groups are accepted, separated by commas. Groups:
`inventory`, `sessions`, `view`, `input`, `desktop`, `clipboard-read`,
`clipboard-write`, `clipboard`, `upload`, `download`, `files`.
`all` is the compatibility default; `none` disables everything. A selection containing
`kasm_start` must also contain `kasm_stop`, so cleanup remains possible.

With the helper, while stopped:

```sh
python3 mcp_control.py tools disable clipboard files
python3 mcp_control.py tools enable clipboard-read upload
python3 mcp_control.py tools set inventory sessions desktop
```

`set` replaces the selection; enable/disable modify it. Changes persist through image
updates. They do not start the server. Do not broaden tools merely to work around an
operator restriction. These are feature controls, not a data-loss boundary: desktop
access still allows interaction with applications and visible data.

## Apply and verify

1. Ask the connected agent to `kasm_stop` its owned sessions, respecting any explicit
   request to keep them. Do not destroy another user's sessions.
2. Stop the dedicated local server/gateway before changing policy or updating images.
3. Apply the requested selection and restart only if the user wants it running.
4. Reconnect the harness. Compare `tools/list` with the selected names; disabled tools
   must be absent and direct calls must be rejected. Policy is fixed at process startup.
5. When finished, stop the server and verify the endpoint, dedicated containers and
   client entry are off. Do not stop unrelated Docker workloads.

For strict on-demand operation use an explicitly started HTTP gateway; a client-owned
stdio launcher can start the server automatically. Do not install restart policies,
login items or background schedules unless requested. Use a loopback authenticated
endpoint, preserve TLS verification and keep credentials in the existing secret store.
Skills and MCP prompts provide instructions; they do not install or start a server.
