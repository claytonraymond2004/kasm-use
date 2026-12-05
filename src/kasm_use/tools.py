"""Kasm Workspaces desktop control tools — work with any stock Kasm image.

Shared by the MCP server (kasm_use.server) and the Hermes Agent plugin (register() below).

Eyes and hands are the session's own KasmVNC server, reached through Kasm's proxy (see vnc.py):
live framebuffer reads for screenshots, VNC pointer/key events for input.

Scope: every tool acts ONLY on sessions this process started with kasm_start. Two Kasm facts make
that the important boundary:
- A Kasm API key is server-wide. With the permissions kasm-use needs it can list, view and stop any
  user's sessions, and "Users Auth Session" lets it log in on behalf of any user.
- The session_token request_kasm returns is a login token for KASM_USER_ID, not for one session:
  it opens every session that user has.
So kasm-use never accepts a session it didn't start, never returns tokens or keys to the model, and
doesn't use Kasm's exec or screenshot APIs at all.

Configuration comes from the environment only:
  KASM_API_URL, KASM_API_KEY, KASM_API_KEY_SECRET  - a Kasm API key (see README for permissions)
  KASM_USER_ID       - the Kasm user sessions are created for, so the owner can watch/take over
  KASM_VERIFY_TLS    - "false" to accept a self-signed Kasm certificate (default: verify)

Coordinates: every click/scroll uses the coordinate space of the most recent kasm_look image for
that session. The desktop resizes when someone opens the session in their browser, so clicks are
scaled to the size VNC reports on each connection.
"""
from __future__ import annotations

import base64
import json
import os
import re
import ssl
import threading
import time
import urllib.error
import urllib.request

from . import vnc, guac, transfers, policy

TOOLSET = "kasm"
_REQUIRED_ENV = ["KASM_API_URL", "KASM_API_KEY", "KASM_API_KEY_SECRET", "KASM_USER_ID"]
_CTX = (ssl.create_default_context() if os.environ.get("KASM_VERIFY_TLS", "true").lower() not in ("0", "false", "no")
        else ssl._create_unverified_context())

# Sessions this process started: kasm_id (no dashes) -> {"username", "session_token", "path",
# "workspace", "started"}. The allowlist for every tool. In memory only — never logged or returned
# to the model; a restart forgets them (the sessions keep running and can be stopped in Kasm).
_SESSIONS: dict[str, dict] = {}
_LOCK = threading.Lock()

# kasm_id -> (image_width, image_height) of the last screenshot shown to the model.
_LAST_SHOT: dict[str, tuple[int, int]] = {}
_CLIPBOARDS: dict[str, vnc.Clipboard] = {}
_CLIPBOARD_LOCK = threading.Lock()


# ----------------------------------------------------------------------------------- API
def _call(endpoint: str, **payload):
    body = dict(api_key=os.environ["KASM_API_KEY"], api_key_secret=os.environ["KASM_API_KEY_SECRET"], **payload)
    req = urllib.request.Request(
        f"{os.environ['KASM_API_URL'].rstrip('/')}/api/public/{endpoint}",
        data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        data = urllib.request.urlopen(req, timeout=120, context=_CTX).read()
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Kasm {endpoint} HTTP {e.code}") from None
    parsed = json.loads(data or b"{}")
    if isinstance(parsed, dict) and parsed.get("error_message"):
        raise RuntimeError(f"Kasm {endpoint}: {parsed['error_message']}")
    return parsed


def _user() -> str:
    return os.environ["KASM_USER_ID"]


def _kid(kasm_id: str) -> str:
    return str(kasm_id).replace("-", "").strip().lower()


def _ok(**fields) -> str:
    return json.dumps({"ok": True, **fields})


def _err(msg: str) -> str:
    secrets = [os.environ.get("KASM_API_KEY_SECRET"), os.environ.get("KASM_API_KEY")]
    with _LOCK:
        secrets += [s.get("session_token") for s in _SESSIONS.values()]
    for secret in secrets:
        if secret:
            msg = msg.replace(secret, "[redacted]")
    return json.dumps({"ok": False, "error": msg})


def _resolve_session(args: dict) -> str:
    """The session to act on — always one this process started."""
    with _LOCK:
        mine = list(_SESSIONS)
    requested = _kid(args.get("session_id") or "")
    if requested:
        if requested not in mine:
            raise PermissionError(
                "kasm-use only controls sessions it started with kasm_start in this run. "
                "That session wasn't started here (or kasm-use restarted since); start a new one.")
        return requested
    if not mine:
        raise RuntimeError("No session started yet. Start one with kasm_start first.")
    return max(mine, key=lambda k: _SESSIONS[k]["started"])


def _status(kid: str) -> dict:
    status = _call("get_kasm_status", kasm_id=kid, user_id=_user()).get("kasm") or {}
    _SESSIONS[kid]["status"] = status
    return status


def _session(kid: str):
    creds = _SESSIONS[kid]
    status = creds.get("status") or {}
    if status.get("operational_status") != "running":
        status = _status(kid)
    path = ((status.get("port_map") or {}).get("vnc") or {}).get("path")
    if not path:
        raise RuntimeError("Kasm did not report a desktop route for this session.")
    if status.get("rdp_client_type") == "GUAC":
        return guac.Session(kid, os.environ["KASM_API_URL"], path, creds["username"], creds["session_token"],
                            _CTX.verify_mode != ssl.CERT_NONE)
    params = (os.environ["KASM_API_URL"], path, creds["username"], creds["session_token"], _CTX)
    for attempt in range(5):
        try:
            with _CLIPBOARD_LOCK:
                if kid not in _CLIPBOARDS and policy.current().intersection(policy.GROUPS['clipboard']):
                    _CLIPBOARDS[kid] = vnc.Clipboard(*params)
            return vnc.Session(*params)
        except ConnectionError as e:
            if attempt == 4 or not any(code in str(e) for code in ("502", "503")):
                raise
            time.sleep(1)


def _transfers(kid):
    return transfers.Transfers(os.environ["KASM_API_URL"], kid, _SESSIONS[kid], _status(kid), _CTX)


def _to_desktop(kid: str, x, y, width: int, height: int) -> tuple[int, int]:
    w, h = _LAST_SHOT.get(kid, (0, 0))
    if not w:
        raise RuntimeError("Call kasm_look first so coordinates can be mapped to the screen.")
    x, y = max(0, min(int(x), w - 1)), max(0, min(int(y), h - 1))
    return x * width // w, y * height // h


# --------------------------------------------------------------------------------- tools
def kasm_list(args, **kw):
    try:
        images = [{"workspace": i.get("friendly_name"), "image": i.get("name")}
                  for i in _call("get_images").get("images", []) if i.get("enabled")]
        running = {_kid(k["kasm_id"]): k.get("operational_status") for k in _call("get_kasms").get("kasms", [])}
        with _LOCK:
            removed = [k for k in _SESSIONS if k not in running]
            for kid in removed:  # stopped elsewhere (e.g. dashboard)
                _SESSIONS.pop(kid, None)
                _LAST_SHOT.pop(kid, None)
            sessions = [{"session_id": kid, "workspace": s["workspace"], "status": running.get(kid)}
                        for kid, s in _SESSIONS.items()]
        for kid in removed:
            _close_desktop(kid)
        return _ok(workspaces=images, sessions=sessions,
                   note="Only sessions started by kasm-use in this run are listed or controllable.")
    except Exception as e:
        return _err(str(e))


def kasm_start(args, **kw):
    workspace = (args.get("workspace") or "Chrome").strip().lower()
    try:
        images = [i for i in _call("get_images").get("images", []) if i.get("enabled")]
        matches = [i for i in images if workspace == (i.get("friendly_name") or "").lower()] or [i for i in images if workspace in (i.get("friendly_name") or "").lower()]
        if not matches:
            return _err(f"No workspace matching {workspace!r}. Available: "
                        + ", ".join(sorted({i.get('friendly_name') for i in images})))
        # Prefer the newest image tag when the same workspace exists more than once.
        img = sorted(matches, key=lambda i: i.get("name") or "")[-1]
        started = _call("request_kasm", image_id=img["image_id"], user_id=_user(), enable_sharing=False)
        kid = _kid(started["kasm_id"])
        if not (started.get("session_token") and started.get("username")):
            try:  # don't leave an uncontrollable session running
                _call("destroy_kasm", kasm_id=kid, user_id=_user())
            except Exception:
                pass
            return _err("Kasm did not return a session login token (needs Kasm 1.19+ and the API key's "
                        "'Users Auth Session' permission), so kasm-use can't control the session.")
        with _LOCK:
            _SESSIONS[kid] = {"username": started["username"], "session_token": started["session_token"],
                              "workspace": img.get("friendly_name"), "started": time.time()}
        # Kasm reports a transient error while RDP sessions are provisioning.
        # Stay below common MCP timeouts; retain ownership and return the ID if still starting.
        deadline = time.monotonic() + 90
        status = {}
        while time.monotonic() < deadline:
            try:
                status = _status(kid)
            except RuntimeError as e:
                if "currently starting" not in str(e).lower():
                    raise
            if status.get("operational_status") == "running":
                break
            time.sleep(2)
        else:
            return _ok(session_id=kid, workspace=img.get("friendly_name"), status="starting",
                       note="Still starting. Retry kasm_look shortly or kasm_stop to cancel.")
        return _ok(session_id=kid, workspace=img.get("friendly_name"), image=img.get("name"),
                   note="Session is running and visible in the owner's Kasm dashboard. Call kasm_look next.")
    except Exception as e:
        return _err((f"Session {kid} remains owned; use kasm_stop to clean up. " if "kid" in locals() and kid in _SESSIONS else "") + str(e))


def kasm_look(args, **kw):
    try:
        kid = _resolve_session(args)
        time.sleep(max(0, min(float(args.get("wait_seconds", 2)), 30)))
        with _session(kid) as s:
            png, size = s.screenshot(), (s.width, s.height)
        _LAST_SHOT[kid] = size
        summary = (f"Screenshot of Kasm session {kid[:8]} ({size[0]}x{size[1]}, live). Give kasm_click / kasm_drag / "
                   f"kasm_scroll coordinates in THIS image's pixels.")
        return {
            "_multimodal": True,
            "content": [
                {"type": "text", "text": summary},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode()}},
            ],
            "text_summary": summary,
        }
    except Exception as e:
        return _err(str(e))


def kasm_click(args, **kw):
    try:
        kid = _resolve_session(args)
        button = {"left": 1, "middle": 2, "right": 3}.get(args.get("button", "left"), 1)
        with _session(kid) as s:
            s.click(*_to_desktop(kid, args["x"], args["y"], s.width, s.height), button,
                    2 if args.get("double") else 1)
        return _ok(session_id=kid, clicked=[args["x"], args["y"]])
    except Exception as e:
        return _err(str(e))


def kasm_drag(args, **kw):
    try:
        kid = _resolve_session(args)
        button = {"left": 1, "middle": 2, "right": 3}.get(args.get("button", "left"), 1)
        with _session(kid) as s:
            start = _to_desktop(kid, args["from_x"], args["from_y"], s.width, s.height)
            end = _to_desktop(kid, args["to_x"], args["to_y"], s.width, s.height)
            s.drag(*start, *end, button)
        return _ok(session_id=kid, dragged=[[args["from_x"], args["from_y"]], [args["to_x"], args["to_y"]]])
    except Exception as e:
        return _err(str(e))


def kasm_type(args, **kw):
    text = args.get("text", "")
    if not text:
        return _err("text is required")
    try:
        kid = _resolve_session(args)
        with _session(kid) as s:
            s.type(text)
            if args.get("press_enter"):
                s.combo([vnc.keysym("Return")])
        return _ok(session_id=kid, typed_chars=len(text), pressed_enter=bool(args.get("press_enter")))
    except Exception as e:
        return _err(str(e))


_KEY_RE = re.compile(r"^[A-Za-z0-9_+]+$")


def kasm_key(args, **kw):
    keys = [k for k in re.split(r"[\s,]+", args.get("keys", "")) if k]
    bad = [k for k in keys if not _KEY_RE.match(k)]
    if not keys or bad:
        return _err(f"keys must be key names like ctrl+l, Return, Tab, Escape (invalid: {bad})")
    try:
        combos = [[vnc.keysym(part) for part in k.split("+") if part] for k in keys]
        kid = _resolve_session(args)
        with _session(kid) as s:
            for combo in combos:
                s.combo(combo)
        return _ok(session_id=kid, keys=keys)
    except Exception as e:
        return _err(str(e))


def kasm_scroll(args, **kw):
    try:
        kid = _resolve_session(args)
        amount = max(1, min(int(args.get("amount", 5)), 30))
        direction = args.get("direction", "down")
        if direction not in ("up", "down", "left", "right"):
            return _err("direction must be up, down, left or right")
        with _session(kid) as s:
            if "x" in args and "y" in args:
                x, y = _to_desktop(kid, args["x"], args["y"], s.width, s.height)
            else:
                x, y = s.width // 2, s.height // 2
            s.scroll(x, y, direction, amount)
        return _ok(session_id=kid, direction=direction, amount=amount)
    except Exception as e:
        return _err(str(e))


def kasm_stop(args, **kw):
    try:
        kid = _resolve_session(args)
        _call("destroy_kasm", kasm_id=kid, user_id=_user())
        _close_desktop(kid)
        with _LOCK:
            _SESSIONS.pop(kid, None)
            _LAST_SHOT.pop(kid, None)
        return _ok(session_id=kid, stopped=True)
    except Exception as e:
        return _err(str(e))



def kasm_capabilities(args, **kw):
    try:
        kid = _resolve_session(args)
        status = _status(kid)
        guacamole = status.get("rdp_client_type") == "GUAC"
        settings = status.get("client_settings") or {}
        settings = settings if isinstance(settings, dict) else {}
        ports = status.get("port_map") or {}
        return _ok(session_id=kid, backend="guacamole" if guacamole else "kasmvnc",
                   enabled_tools=sorted(policy.current()),
                   agent_installed=status.get("agent_installed"),
                   uploads=bool(ports.get("uploads")) and (not guacamole or bool(status.get("agent_installed"))) and settings.get("allow_kasm_uploads") is not False,
                   downloads=bool(ports.get("downloads") or ports.get("vnc")) and (not guacamole or bool(status.get("agent_installed"))) and settings.get("allow_kasm_downloads") is not False,
                   clipboard_up=settings.get("allow_kasm_clipboard_up", "server enforced"),
                   clipboard_down=settings.get("allow_kasm_clipboard_down", "server enforced"),
                   max_file_bytes=transfers.MAX_BYTES, max_clipboard_bytes=1048576,
                   note="Routes indicate availability; Kasm enforces policy on each operation. RDP files require the Kasm agent.")
    except Exception as e:
        return _err(str(e))


def kasm_upload(args, **kw):
    try:
        kid = _resolve_session(args)
        return _ok(session_id=kid, **_transfers(kid).upload(args["local_file"], args.get("filename") or args["local_file"]))
    except Exception as e:
        return _err(str(e))


def kasm_downloads(args, **kw):
    try:
        kid = _resolve_session(args)
        return _ok(session_id=kid, files=_transfers(kid).list(args.get("path", "")))
    except Exception as e:
        return _err(str(e))


def kasm_download(args, **kw):
    try:
        kid = _resolve_session(args)
        return _ok(session_id=kid, **_transfers(kid).download(args["remote_path"], args["local_file"]))
    except Exception as e:
        return _err(str(e))


def _close_desktop(kid):
    guac.close(kid)
    with _CLIPBOARD_LOCK:
        clipboard = _CLIPBOARDS.pop(kid, None)
    if clipboard:
        clipboard.close()


def shutdown():
    guac.close()
    for kid in list(_CLIPBOARDS):
        _close_desktop(kid)


def _clipboard(args, write=False):
    kid = _resolve_session(args)
    status = _status(kid)
    settings = status.get("client_settings") or {}
    key = "allow_kasm_clipboard_" + ("up" if write else "down")
    if isinstance(settings, dict) and settings.get(key) is False:
        raise PermissionError("Kasm disables this clipboard direction.")
    if write:
        text = args["text"]
        if not isinstance(text, str) or len(text.encode("utf-8")) > 1048576:
            raise ValueError("Clipboard text must be at most 1 MiB.")
    with _session(kid) as session:
        if status.get("rdp_client_type") == "GUAC":
            if write:
                session.clipboard_set(text)
            else:
                text = session.clipboard_get()
        else:
            try:
                if write:
                    _CLIPBOARDS[kid].set(text)
                else:
                    text = _CLIPBOARDS[kid].get()
            except (OSError, ConnectionError):
                with _CLIPBOARD_LOCK:
                    clipboard = _CLIPBOARDS.pop(kid, None)
                if clipboard:
                    clipboard.close()
                raise RuntimeError("Clipboard connection closed. Look again, copy in the workspace, then retry.") from None
    if write:
        return _ok(session_id=kid, sent_chars=len(text), note="Paste in the workspace to use the text; Kasm may apply clipboard limits.")
    return _ok(session_id=kid, text=text, note="Latest text received from the workspace clipboard. Host clipboard is not accessed.")


def kasm_clipboard_set(args, **kw):
    try:
        return _clipboard(args, True)
    except Exception as e:
        return _err(str(e))


def kasm_clipboard_get(args, **kw):
    try:
        return _clipboard(args)
    except Exception as e:
        return _err(str(e))


# ------------------------------------------------------------------------------ schemas
_SID = {"session_id": {"type": "string",
                       "description": "A session started by kasm_start. Omit to use the most recent one."}}

_TOOLS = [
    ("kasm_list", kasm_list, "List Kasm workspaces you can start, and the sessions you started.",
     {"type": "object", "properties": {}}),
    ("kasm_start", kasm_start,
     "Start a Kasm workspace session (e.g. 'Chrome', 'Terminal') as the owner, so they can watch it. "
     "Returns once the session is running; then call kasm_look. Only sessions you start can be controlled.",
     {"type": "object", "properties": {"workspace": {"type": "string", "description": "Workspace name, e.g. Chrome"}}}),
    ("kasm_look", kasm_look,
     "Live screenshot of your Kasm session. Always look before clicking, and look again after "
     "each action to confirm it worked.",
     {"type": "object", "properties": {**_SID, "wait_seconds": {"type": "number", "description": "Pause before capturing (default 2)."}}}),
    ("kasm_click", kasm_click, "Click at x,y in the coordinate space of the latest kasm_look image.",
     {"type": "object", "required": ["x", "y"], "properties": {
         **_SID, "x": {"type": "integer"}, "y": {"type": "integer"},
         "button": {"type": "string", "enum": ["left", "right", "middle"]},
         "double": {"type": "boolean"}}}),
    ("kasm_drag", kasm_drag,
     "Drag with the mouse held down from one point to another, in the coordinate space of the latest "
     "kasm_look image: move menu items, drag windows or tabs, move sliders, select text, drag and drop.",
     {"type": "object", "required": ["from_x", "from_y", "to_x", "to_y"], "properties": {
         **_SID, "from_x": {"type": "integer"}, "from_y": {"type": "integer"},
         "to_x": {"type": "integer"}, "to_y": {"type": "integer"},
         "button": {"type": "string", "enum": ["left", "right", "middle"]}}}),
    ("kasm_type", kasm_type,
     "Type text into the focused field of the Kasm session (click the field first). NEVER type passwords, "
     "MFA codes, or payment details — stop and ask the owner to take over the session for those.",
     {"type": "object", "required": ["text"], "properties": {
         **_SID, "text": {"type": "string"}, "press_enter": {"type": "boolean"}}}),
    ("kasm_key", kasm_key, "Press keys/shortcuts in the Kasm session, e.g. 'ctrl+l', 'Return', 'Tab', 'Escape'.",
     {"type": "object", "required": ["keys"], "properties": {**_SID, "keys": {"type": "string"}}}),
    ("kasm_scroll", kasm_scroll, "Scroll the Kasm session, optionally at x,y from the latest kasm_look image.",
     {"type": "object", "properties": {
         **_SID, "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
         "amount": {"type": "integer", "description": "Wheel clicks, 1-30 (default 5)"},
         "x": {"type": "integer"}, "y": {"type": "integer"}}}),
    ("kasm_stop", kasm_stop, "Stop (destroy) a session you started, when the task is finished or the owner asks.",
     {"type": "object", "properties": {**_SID}}),
]

_TOOLS += [
    ("kasm_capabilities", kasm_capabilities, "Inspect your session's desktop backend and transfer capabilities.",
     {"type": "object", "properties": {**_SID}}),
    ("kasm_upload", kasm_upload, "Upload a file from KASM_TRANSFER_DIR to your workspace upload folder (64 MiB max). Local names are flat filenames, not host paths.",
     {"type": "object", "required": ["local_file"], "properties": {**_SID, "local_file": {"type": "string"}, "filename": {"type": "string"}}}),
    ("kasm_downloads", kasm_downloads, "List files in your workspace's Downloads folder, optionally in a relative subdirectory.",
     {"type": "object", "properties": {**_SID, "path": {"type": "string"}}}),
    ("kasm_download", kasm_download, "Download a relative file from the workspace Downloads folder into KASM_TRANSFER_DIR (64 MiB max). Never overwrites an existing local file.",
     {"type": "object", "required": ["remote_path", "local_file"], "properties": {**_SID, "remote_path": {"type": "string"}, "local_file": {"type": "string"}}}),
    ("kasm_clipboard_set", kasm_clipboard_set, "Send text to the workspace clipboard. Does not paste or access your Mac clipboard. Do not send credentials.",
     {"type": "object", "required": ["text"], "properties": {**_SID, "text": {"type": "string"}}}),
    ("kasm_clipboard_get", kasm_clipboard_get, "Read text copied in your workspace. Does not read your Mac clipboard. Copy in the workspace first; only use when needed for the task.",
     {"type": "object", "properties": {**_SID}}),
]


def _available() -> bool:
    return all(os.environ.get(v) for v in _REQUIRED_ENV)


def register(ctx) -> None:
    """Hermes Agent plugin entry point (see hermes-plugin/)."""
    def guard(name, handler):
        def guarded(args, **kw):
            policy.require(name)
            return handler(args, **kw)
        return guarded

    for name, handler, description, params in _TOOLS:
        if name not in policy.current():
            continue
        ctx.register_tool(
            name=name, toolset=TOOLSET,
            schema={"name": name, "description": description, "parameters": params},
            handler=guard(name, handler), check_fn=_available, requires_env=_REQUIRED_ENV,
            description=description, emoji="🖥️",
        )
