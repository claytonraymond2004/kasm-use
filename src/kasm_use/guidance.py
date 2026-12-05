"""Client-readable workflows; no credentials or deployment-specific values."""
INSTRUCTIONS = (
    'Use only tools returned by tools/list. Availability is fixed by the operator at startup; '
    'do not bypass a disabled capability or enable it without the owner requesting that change. '
    'Use kasm_list, then kasm_start with the exact workspace name. Retain the returned session_id '
    'and pass it explicitly. Only sessions started by this process can be controlled. '
    'Look before input and again afterward to verify the result. '
    'Passwords, MFA, payment details and CAPTCHAs are handled by the owner in Kasm. '
    'Stop each remote session with kasm_stop before stopping the local server. '
    'Clipboard/file operations must serve the requested task; never dump unrelated clipboard text. '
    'The kasm-workflow prompt provides desktop, files, clipboard and lifecycle instructions.'
)
WORKFLOWS = {
    'desktop': 'List workspaces; choose the exact requested name; start it and retain session_id, including if it is still starting. '
               'Look, click the intended field, act, then look to verify. Coordinates use the latest screenshot. '
               'Use kasm_capabilities to distinguish KasmVNC from Guacamole RDP. RDP can take a minute to become usable; '
               'retry readiness with bounded look calls instead of starting duplicate sessions. Do not modify pre-existing documents. '
               'RDP horizontal scrolling is unsupported. Stop the session when finished.',
    'files': 'Use kasm_capabilities to check workspace transfer routes and policy. Stage uploads in the configured transfer directory '
             '(Docker default /transfer); kasm_upload takes a flat local_file name, not an absolute path. Uploads arrive in the '
             'workspace upload folder. Downloads must first be saved in the workspace Downloads folder; list with kasm_downloads, '
             'then kasm_download with relative remote_path and a new flat local_file name. No overwrites, symlinks or traversal. '
             'Limit 64 MiB; compare returned SHA-256 when validating a round trip. RDP files need Kasm Desktop Service. '
             'If disabled or blocked, report the boundary rather than copying via another channel.',
    'clipboard': 'Text only, at most 1 MiB; no automatic host clipboard mirroring. For agent to workspace: kasm_clipboard_set, '
                 'focus the intended field, paste with kasm_key, then look to verify. For workspace to agent: kasm_look to connect, '
                 'select and Copy the relevant text in the workspace, then kasm_clipboard_get. The result is the latest received '
                 'copy event and can be stale. Keep the same MCP session and retry look/copy if the connection closed. '
                 'Do not retrieve unrelated clipboard contents or transfer credentials. Respect independent read/write controls.',
    'lifecycle': 'A remote Kasm desktop and the local MCP server are separate. Finish work and kasm_stop every owned remote session '
                 'before stopping the local gateway/container. Stopping the local process forgets ownership and leaves remote sessions '
                 'running; remove leftovers in the Kasm dashboard. A new process cannot adopt old sessions. To change tool selection, '
                 'clean up sessions, stop the server, set KASM_ENABLED_TOOLS, restart and reconnect the client. '
                 'No MCP tool can broaden its own permissions. With the optional local helper use tools list/enable/disable/set while stopped. '
                 'Do not add startup services or restart policies for an on-demand deployment.',
}
