---
name: kasm-workspaces
description: Operate Kasm container and RDP workspaces through kasm-use MCP for development and testing, including desktop input, scoped files and text clipboard.
---

Use the connected kasm-use MCP server for the workspace task the user requested.
The client may prefix tool names with its connection name. Discover `tools/list`
(or the harness's equivalent) before choosing tools. Read the server's
`kasm-workflow` prompt for the relevant mode if the client exposes prompts.

## Sessions and desktop control

- `kasm_list` returns workspace inventory and sessions owned by this process.
  Listed workspaces do not necessarily imply launch permission. Start only a requested workspace,
  using its exact name. Keep the returned `session_id` and pass it explicitly on subsequent calls.
- `kasm_start` may return a still-starting session. Reuse its ID and check readiness;
  do not create duplicates. RDP startup can take a minute. If retries do not progress,
  report the error and retain the session ID for cleanup.
- Call `kasm_look` before coordinates or copying, click the intended field, act, and
  look again to confirm. Input acknowledgement means sent, not successful.
  Windows can restore existing documents or steal focus with startup windows.
- `kasm_capabilities` reports KasmVNC/Guacamole, workspace transfer support and the
  enabled tools. RDP horizontal scrolling is unsupported.
- Let the owner handle passwords, MFA, payment details and CAPTCHAs in Kasm.
  Do not change unrelated Forescout, domain or appliance settings during a UI test.

## Files

Use these operations only when available and relevant to the requested task.
Stage a file in the deployment's shared transfer directory. In Docker its default
container path is `/transfer`; the host path is chosen by the operator.

1. `kasm_upload(session_id=..., local_file="input.txt")` sends a flat filename to
   the workspace upload folder. Optional `filename` changes its remote name.
2. Save output into the workspace Downloads folder, then use `kasm_downloads`.
3. `kasm_download(session_id=..., remote_path="result.txt", local_file="result-new.txt")`
   writes a new flat filename into the shared directory.

Files are capped at 64 MiB, with no local overwrites, traversal or symlinks.
Use returned SHA-256 values when a task requires round-trip validation.
RDP transfer requires Kasm Desktop Service. Workspace policy can further restrict it.

## Clipboard

Text only, at most 1 MiB. These tools do not access the host's OS clipboard.

- Agent to workspace: `kasm_clipboard_set`, focus the intended field, paste using
  `kasm_key`, then look to verify. Setting clipboard text alone does not paste it.
- Workspace to agent: `kasm_look` to connect, select and copy the specific text,
  then `kasm_clipboard_get`. The result is the latest copy event and may be stale.
  Keep the same MCP session; if the connection closes, look and copy again.
- Do not retrieve unrelated clipboard contents or transfer credentials.

## Disabled tools and cleanup

Respect disabled capabilities. Do not bypass disabled clipboard/file tools through
terminal commands, typing encoded files or another transport. If needed, explain which
capability is missing; changing policy requires the owner's requested scope.

Call `kasm_stop` for each remote session created for the task, unless the owner asks
to keep it. Stop remote sessions **before** stopping/restarting the local server.
Ownership exists only in the process that started them; a new process cannot adopt
old sessions. Remove leftovers through the Kasm dashboard. For server configuration
use the repository's server-admin skill or README, not desktop commands.
