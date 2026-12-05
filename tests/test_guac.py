"""Adapter invariants that do not require a real RDP server."""
import asyncio
import threading
import pytest
from kasm_use import guac


def test_worker_keeps_operations_on_one_thread():
    w=guac.Worker()
    async def identity():
        await asyncio.sleep(0)
        return threading.get_ident()
    try:
        assert w.run(identity()) == w.run(identity()) == w.thread.ident
        assert w.thread.ident != threading.get_ident()
    finally:
        w.loop.call_soon_threadsafe(w.loop.stop)
        w.thread.join(timeout=2)
        w.loop.close()


def test_browser_errors_never_echo_credentials():
    w=guac.Worker()
    async def fail():
        raise ValueError('session_token=private-test-token')
    try:
        with pytest.raises(RuntimeError) as error:
            w.run(fail())
        assert 'private-test-token' not in str(error.value)
    finally:
        w.loop.call_soon_threadsafe(w.loop.stop)
        w.thread.join(timeout=2)
        w.loop.close()


def test_clipboard_policy_blocks_write_before_send():
    s=guac.Session.__new__(guac.Session)
    calls=[]
    s._eval=lambda expression,arg=None:calls.append((expression,arg)) or False
    with pytest.raises(PermissionError):
        s.clipboard_set('hello')
    assert len(calls)==1 and calls[0][1] is None


def test_clipboard_read_requires_update():
    s=guac.Session.__new__(guac.Session)
    answers=iter([True,None])
    s._eval=lambda expression,arg=None:next(answers)
    with pytest.raises(RuntimeError,match='Copy text'):
        s.clipboard_get()


def test_screenshot_uses_rendered_dimensions():
    import base64
    s=guac.Session.__new__(guac.Session)
    s.width,s.height=1,1
    s._eval=lambda expression:{'data':'data:image/png;base64,'+base64.b64encode(b'png').decode(),'width':1280,'height':800}
    assert s.screenshot()==b'png'
    assert (s.width,s.height)==(1280,800)
