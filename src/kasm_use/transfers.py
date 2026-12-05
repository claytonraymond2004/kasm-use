"""Bounded file transfers through Kasm's authenticated session proxy.

Local paths are flat filenames in an explicitly mounted transfer directory.
Never accepts an arbitrary URL, host path, or another session's proxy path.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import stat
import urllib.error
import urllib.parse
import urllib.request
import uuid

MAX_BYTES = 64 * 1024 * 1024
CHUNK_BYTES = 10_000_000


def relative_path(value, *, flat=False, empty=False):
    if not isinstance(value, str) or (not value and not empty):
        raise ValueError("A relative filename is required.")
    if not value and empty:
        return value
    if any(c in value for c in ('\\', '%', '\x00', '\r', '\n', '"', ':')) or value.startswith('/'):
        raise ValueError("Unsafe filename.")
    if any(part in ('', '.', '..') for part in value.split('/')) or (flat and '/' in value):
        raise ValueError("Use a filename without traversal or directory separators.")
    return value


def local_open(name, *, write=False):
    relative_path(name, flat=True)
    root = Path(os.environ.get('KASM_TRANSFER_DIR', '/transfer')).resolve(strict=True)
    # openat + O_NOFOLLOW closes symlink races; O_EXCL never overwrites an existing file.
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL if write else os.O_RDONLY
        fd = os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=directory)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            raise ValueError("Transfers require a regular file.")
        return os.fdopen(fd, 'wb' if write else 'rb')
    finally:
        os.close(directory)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError("Kasm transfer redirected; check the session and proxy configuration.")


class Transfers:
    def __init__(self, origin, kid, creds, status, ctx):
        self.origin, self.kid, self.creds, self.status = origin.rstrip('/'), kid, creds, status
        self.opener = urllib.request.build_opener(NoRedirect, urllib.request.HTTPSHandler(context=ctx))

    def base(self, kind):
        settings = self.status.get('client_settings') or {}
        if isinstance(settings, dict) and settings.get('allow_kasm_' + kind) is False:
            raise PermissionError(f"Kasm disables {kind} for this session.")
        ports = self.status.get('port_map') or {}
        if self.status.get('rdp_client_type') == 'GUAC' and not self.status.get('agent_installed'):
            raise RuntimeError("RDP file transfer requires the Kasm agent on the remote host and uploads/downloads enabled.")
        port = ports.get(kind) or (ports.get('vnc') if kind == 'downloads' else None)
        path = (port or {}).get('path', '').strip('/')
        # The server supplies the route. Refuse foreign-session or absolute routes.
        if not path or not any(p.replace('-', '') == self.kid for p in path.split('/')):
            raise RuntimeError(f"Kasm did not provide a valid {kind} route for this session.")
        relative_path(path)
        return self.origin + '/' + path

    def request(self, url, data=None, content_type=None):
        headers = {'Cookie': 'username=' + self.creds['username'] + '; session_token=' + self.creds['session_token']}
        if content_type:
            headers['Content-Type'] = content_type
        try:
            return self.opener.open(urllib.request.Request(url, data=data, headers=headers), timeout=60)
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"Kasm file transfer HTTP {e.code}; check session permissions and transfer availability.") from None
        except urllib.error.URLError:
            raise RuntimeError("Could not reach Kasm's file-transfer endpoint.") from None

    def upload(self, local_name, remote_name):
        remote_name = relative_path(remote_name, flat=True)
        url = self.base('uploads') + '/upload'
        digest = hashlib.sha256()
        with local_open(local_name) as f:
            size = os.fstat(f.fileno()).st_size
            if size > MAX_BYTES:
                raise ValueError('File exceeds the 64 MiB transfer limit.')
            chunks = max(1, (size + CHUNK_BYTES - 1) // CHUNK_BYTES)
            upload_id = str(uuid.uuid4())
            for index in range(chunks):
                content = f.read(min(CHUNK_BYTES, size-index*CHUNK_BYTES))
                expected = min(CHUNK_BYTES, size-index*CHUNK_BYTES)
                if len(content) != expected:
                    raise RuntimeError('Source file changed during upload.')
                digest.update(content)
                fields = {'dzuuid': upload_id, 'dzchunkindex': index, 'dztotalfilesize': size,
                          'dzchunksize': CHUNK_BYTES, 'dztotalchunkcount': chunks,
                          'dzchunkbyteoffset': index*CHUNK_BYTES}
                boundary = 'kasmuse' + uuid.uuid4().hex
                parts = []
                for key, value in fields.items():
                    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{remote_name}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode())
                body = b''.join(parts) + content + f'\r\n--{boundary}--\r\n'.encode()
                with self.request(url, body, 'multipart/form-data; boundary=' + boundary) as r:
                    reply = r.read(65537)
                    if len(reply) > 65536:
                        raise RuntimeError('Unexpected upload response size.')
                    try:
                        result = json.loads(reply)
                    except (ValueError, UnicodeDecodeError):
                        result = {}
                    if isinstance(result, dict) and (result.get('error') or result.get('error_message') or result.get('success') is False):
                        raise RuntimeError('Kasm rejected the upload. Check permissions and available storage.')
            if f.read(1):
                raise RuntimeError('Source file changed during upload.')
        return {'filename': remote_name, 'bytes': size, 'sha256': digest.hexdigest(),
                'note': 'Uploaded to the workspace upload folder; the destination is controlled by Kasm.'}

    def list(self, path=''):
        relative_path(path, empty=True)
        url = self.base('downloads') + '/api/downloads?' + urllib.parse.urlencode({'path': path})
        with self.request(url) as r:
            raw = r.read(2*1024*1024+1)
        if len(raw) > 2*1024*1024:
            raise ValueError('Download listing too large; select a subdirectory.')
        data = json.loads(raw)
        files = data.get('files', [])
        # Never return arbitrary server metadata/URLs, only directory entries.
        return [{'filename': row.get('filename'), 'is_dir': row.get('is_dir'), 'size': row.get('size')}
                for row in files]

    def download(self, remote_path, local_name):
        relative_path(remote_path)
        url = self.base('downloads') + '/Downloads/Downloads/' + urllib.parse.quote(remote_path, safe='/')
        total, digest = 0, hashlib.sha256()
        with self.request(url) as r:
            if int(r.headers.get('Content-Length', 0)) > MAX_BYTES:
                raise ValueError('File exceeds the 64 MiB transfer limit.')
            f = local_open(local_name, write=True)
            try:
                with f:
                    while True:
                        chunk = r.read(min(1024*1024, MAX_BYTES-total+1))
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > MAX_BYTES:
                            raise ValueError('File exceeds the 64 MiB transfer limit.')
                        f.write(chunk)
                        digest.update(chunk)
            except BaseException:
                # Remove only the file created by this operation.
                path = Path(os.environ.get('KASM_TRANSFER_DIR', '/transfer')) / local_name
                path.unlink(missing_ok=True)
                raise
        return {'local_file': local_name, 'bytes': total, 'sha256': digest.hexdigest()}
