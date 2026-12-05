import hashlib
import io
import json
import os
import ssl
from pathlib import Path

import pytest
from kasm_use import tools, transfers


@pytest.mark.parametrize('name', ['../x', '/tmp/x', 'a/../x', 'a\\x', 'a%2fb', 'a\r\nx', 'a"x', 'a:x', 'a//b'])
def test_unsafe_paths(name):
    with pytest.raises(ValueError):
        transfers.relative_path(name)


def test_local_files_no_escape_or_overwrite(tmp_path, monkeypatch):
    monkeypatch.setenv('KASM_TRANSFER_DIR', str(tmp_path))
    (tmp_path / 'good').write_bytes(b'hello')
    (tmp_path / 'link').symlink_to(tmp_path / 'good')
    with transfers.local_open('good') as f:
        assert f.read() == b'hello'
    for name in ['link', '../good']:
        with pytest.raises((OSError, ValueError)):
            transfers.local_open(name)
    with pytest.raises(FileExistsError):
        transfers.local_open('good', write=True)
    assert (tmp_path / 'good').read_bytes() == b'hello'


class Response(io.BytesIO):
    headers = {}


@pytest.fixture
def transfer(tmp_path, monkeypatch):
    monkeypatch.setenv('KASM_TRANSFER_DIR', str(tmp_path))
    return transfers.Transfers('https://kasm.invalid:8443', 'abc', {'username':'u','session_token':'s'},
                               {'port_map':{'uploads':{'path':'desktop/abc/uploads'}, 'downloads':{'path':'desktop/abc/downloads'}}}, ssl.create_default_context())


def test_upload_chunks(transfer, tmp_path, monkeypatch):
    monkeypatch.setattr(transfers, 'CHUNK_BYTES', 3)
    (tmp_path/'input').write_bytes(b'abcdefg')
    calls = []
    monkeypatch.setattr(transfer, 'request', lambda *args: calls.append(args) or Response(b'{}'))
    result = transfer.upload('input', 'remote.txt')
    assert len(calls) == 3
    assert all(c[0] == 'https://kasm.invalid:8443/desktop/abc/uploads/upload' for c in calls)
    assert b'name="dzchunkindex"\r\n\r\n2' in calls[2][1]
    assert b'name="dzchunkbyteoffset"\r\n\r\n6' in calls[2][1]
    assert result['sha256'] == hashlib.sha256(b'abcdefg').hexdigest()


def test_download_limits_and_cleanup(transfer, tmp_path, monkeypatch):
    monkeypatch.setattr(transfers, 'MAX_BYTES', 4)
    monkeypatch.setattr(transfer, 'request', lambda *a: Response(b'12345'))
    with pytest.raises(ValueError):
        transfer.download('sub/file.txt', 'local')
    assert not (tmp_path/'local').exists()
    monkeypatch.setattr(transfer, 'request', lambda *a: Response(b'1234'))
    result = transfer.download('sub/file.txt', 'local')
    assert result['bytes'] == 4 and (tmp_path/'local').read_bytes() == b'1234'


def test_session_routes_and_policy(transfer):
    transfer.status['port_map']['uploads']['path'] = 'desktop/foreign/uploads'
    with pytest.raises(RuntimeError):
        transfer.base('uploads')
    transfer.status['rdp_client_type'] = 'GUAC'
    with pytest.raises(RuntimeError, match='agent'):
        transfer.base('downloads')
    transfer.status['agent_installed'] = True
    transfer.status['client_settings'] = {'allow_kasm_downloads': False}
    with pytest.raises(PermissionError):
        transfer.base('downloads')


@pytest.mark.parametrize('name,args', [
    ('kasm_capabilities', {}), ('kasm_upload', {'local_file':'x'}),
    ('kasm_downloads', {}), ('kasm_download', {'remote_path':'x','local_file':'x'}),
    ('kasm_clipboard_get', {}), ('kasm_clipboard_set', {'text':'x'}),
])
def test_new_tools_scope(name, args, monkeypatch):
    tools._SESSIONS.clear()
    monkeypatch.setattr(tools, '_call', lambda *a, **kw: pytest.fail('must not call API'))
    result = json.loads(getattr(tools,name)({**args,'session_id':'foreign'}))
    assert result['ok'] is False and 'only controls' in result['error']


def test_start_retries_transient_status(monkeypatch):
    tools._SESSIONS.clear()
    statuses = [RuntimeError('This session is currently starting.'), {'kasm':{'operational_status':'running'}}]
    def api(endpoint, **kw):
        if endpoint == 'get_images':
            return {'images':[{'friendly_name':'Test','enabled':True,'image_id':'i'}]}
        if endpoint == 'request_kasm':
            return {'kasm_id':'abc','username':'u','session_token':'token'}
        result = statuses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result
    monkeypatch.setattr(tools,'_call',api)
    monkeypatch.setattr(tools.time,'sleep',lambda _:None)
    assert json.loads(tools.kasm_start({'workspace':'Test'}))['session_id'] == 'abc'
    assert not statuses
    tools._SESSIONS.clear()
