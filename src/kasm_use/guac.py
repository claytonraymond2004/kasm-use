"""Kasm 1.19 Guacamole viewer adapter. Browser credentials stay in memory.

One worker owns Playwright; MCP's blocking handlers may run on different threads.
Contexts persist between calls so the RDP connection and clipboard survive.
"""
from __future__ import annotations

import asyncio
import base64
import concurrent.futures
import threading
import time

from .vnc import char_keysym


class Worker:
    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True, name="kasm-guac")
        self.thread.start()
        self.browser = self.playwright = None
        self.sessions = {}
        self.lock = threading.RLock()

    def run(self, coro):
        future = asyncio.run_coroutine_threadsafe(coro, self.loop)
        try:
            return future.result(timeout=100)
        except concurrent.futures.TimeoutError:
            future.cancel()
            raise RuntimeError("RDP operation timed out. Check the session in Kasm.") from None
        except Exception:
            # Playwright errors may contain URLs, source snippets, or arguments with secrets.
            raise RuntimeError("RDP viewer operation failed. Check Kasm connectivity, saved host credentials, and session permissions.") from None

    async def connect(self, kid, origin, path, username, token, verify):
        if kid in self.sessions:
            return self.sessions[kid][1]
        if self.browser is None:
            from playwright.async_api import async_playwright
            self.playwright = await async_playwright().start()
            self.browser = await self.playwright.chromium.launch(headless=True, args=["--disable-dev-shm-usage"])
        context = await self.browser.new_context(viewport={"width": 1280, "height": 800},
                                                 ignore_https_errors=not verify)
        try:
            await context.add_cookies([{"name": n, "value": v, "url": origin + "/"}
                                       for n, v in [("username", username), ("session_token", token)]])
            page = await context.new_page()
            # No host clipboard permissions. Capture only the remote text clipboard.
            await page.add_init_script("""window.__kasmClipboard = null;
                window.addEventListener('message', e => {
                    if (e.source === window && e.data?.action === 'clipboardrx') {
                        const text = e.data.value;
                        window.__kasmClipboard = typeof text === 'string' && new TextEncoder().encode(text).length <= 1048576
                            ? {text, received_at: Date.now()} : {error: 'Clipboard exceeds 1 MiB'};
                    }
                });""")
            await page.goto(origin + "/" + path.strip("/") + "/vnc.html", wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_function("typeof app !== 'undefined' && app.guac && app.guac.getDisplay().getWidth() > 0", timeout=60000)
            self.sessions[kid] = (context, page)
            return page
        except BaseException:
            await context.close()
            raise

    async def evaluate(self, kid, expression, arg=None):
        return await self.sessions[kid][1].evaluate(expression, arg)

    async def close(self, kid=None):
        for key in ([kid] if kid else list(self.sessions)):
            entry = self.sessions.pop(key, None)
            if entry:
                await entry[0].close()
        if not self.sessions and self.browser:
            await self.browser.close()
            await self.playwright.stop()
            self.browser = self.playwright = None


_WORKER = None
_LOCK = threading.Lock()


def worker():
    global _WORKER
    with _LOCK:
        if _WORKER is None:
            _WORKER = Worker()
        return _WORKER


def close(kid=None):
    if _WORKER:
        with _WORKER.lock:
            _WORKER.run(_WORKER.close(kid))


class Session:
    def __init__(self, kid, origin, path, username, token, verify=True):
        self.kid, self.worker = kid, worker()
        self.params = (kid, origin.rstrip("/"), path, username, token, verify)

    def __enter__(self):
        self.worker.lock.acquire()
        try:
            self.worker.run(self.worker.connect(*self.params))
            self.width, self.height = self._eval("() => [app.guac.getDisplay().getWidth(), app.guac.getDisplay().getHeight()]")
            return self
        except BaseException:
            self.worker.lock.release()
            raise

    def __exit__(self, *exc):
        self.worker.lock.release()

    def _eval(self, expression, arg=None):
        return self.worker.run(self.worker.evaluate(self.kid, expression, arg))

    def screenshot(self):
        result = self._eval("""() => new Promise(resolve => {
            const display = app.guac.getDisplay();
            display.flush(() => {
                const canvas = display.flatten();
                resolve({data:canvas.toDataURL('image/png'),width:canvas.width,height:canvas.height});
            });
        })""")
        self.width, self.height = result["width"], result["height"]
        return base64.b64decode(result["data"].split(",", 1)[1])

    def pointer(self, x, y, button=0):
        self._eval("""([x,y,b]) => {
            app.guac.sendMouseState({x,y,left:b===1,middle:b===2,right:b===3,up:b===4,down:b===5});
            if(app.mouse) app.mouse.lastActiveAt = Date.now();
        }""", [x, y, button])

    def click(self, x, y, button=1, count=1):
        for _ in range(count):
            self.pointer(x, y, button)
            time.sleep(.06)
            self.pointer(x, y)
            time.sleep(.08)

    def drag(self, x1, y1, x2, y2, button=1):
        self.pointer(x1, y1, button)
        try:
            for i in range(1, 13):
                self.pointer(x1 + (x2-x1)*i//12, y1 + (y2-y1)*i//12, button)
                time.sleep(.03)
        finally:
            self.pointer(x2, y2)

    def combo(self, syms):
        self._eval("""async syms => {
            try { for(const sym of syms) { app.guac.sendKeyEvent(1,sym); await new Promise(r=>setTimeout(r,30)); } }
            finally { for(const sym of [...syms].reverse()) app.guac.sendKeyEvent(0,sym); }
            if(app.keyboard) app.keyboard.lastActiveAt = Date.now();
        }""", syms)

    def type(self, text):
        for ch in text:
            self.combo([char_keysym(ch)])

    def scroll(self, x, y, direction, amount):
        if direction in ("left", "right"):
            raise ValueError("Horizontal scroll is not supported by the Kasm Guacamole viewer.")
        self.click(x, y, 4 if direction == "up" else 5, amount)

    def clipboard_set(self, text):
        if not self._eval("() => !!window.settings.isClipboardUpEnabled"):
            raise PermissionError("Kasm disables clipboard upload for this session.")
        self._eval("""async text => {
            const writer = new Guacamole.StringWriter(app.guac.createClipboardStream('text/plain'));
            writer.sendText(text); writer.sendEnd();
            // Allow the RDP clipboard announcement/request exchange before a subsequent Paste.
            await new Promise(resolve => setTimeout(resolve, 500));
        }""", text)

    def clipboard_get(self):
        if not self._eval("() => !!window.settings.isClipboardDownEnabled"):
            raise PermissionError("Kasm disables clipboard download for this session.")
        result = self._eval("() => window.__kasmClipboard")
        if result is None:
            raise RuntimeError("No remote clipboard update received. Copy text in the workspace, then retry.")
        if "error" in result:
            raise ValueError(result["error"])
        return result["text"]
