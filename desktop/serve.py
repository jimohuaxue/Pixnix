"""Private desktop sidecar. Handshake and lifetime belong to the parent's pipes."""

import asyncio
import json
import os
import re
import secrets
import socket
import sys
import threading
from pathlib import Path

import uvicorn


def bind(profile):
    # Reuse the origin for localStorage, but never attach to an existing service.
    saved = profile / 'desktop-port'
    try:
        port = int(saved.read_text(encoding='ascii'))
    except (OSError, ValueError):
        port = 0
    sock = socket.socket()
    if sys.platform == 'win32':
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(('127.0.0.1', port if 1024 <= port <= 65535 else 0))
    except OSError:
        sock.bind(('127.0.0.1', 0))
    sock.listen(128)
    return sock


async def run(profile, key):
    from pixnix.app import create_app
    from pixnix.preferences import atomic_text

    app = create_app(profile)
    sock = bind(profile)
    port = sock.getsockname()[1]
    atomic_text(profile / 'desktop-port', str(port))

    async def private(scope, receive, send):
        if scope['type'] == 'http':
            headers = dict(scope['headers'])
            if (headers.get(b'host') != f'127.0.0.1:{port}'.encode() or
                    not secrets.compare_digest(headers.get(b'x-pixnix-session', b''), key)):
                await send({'type': 'http.response.start', 'status': 403, 'headers': []})
                await send({'type': 'http.response.body', 'body': b''})
                return
        await app(scope, receive, send)

    server = uvicorn.Server(uvicorn.Config(private, interface='asgi3', host='127.0.0.1', port=port,
                                            proxy_headers=False, access_log=False, log_level='error', ws='none'))

    def watch_parent():
        sys.stdin.buffer.read(1)
        server.should_exit = True

    threading.Thread(target=watch_parent, daemon=True).start()
    task = asyncio.create_task(server.serve(sockets=[sock]))
    while not server.started and not task.done():
        await asyncio.sleep(0.02)
    if server.started:
        print(json.dumps({'port': port}), flush=True)
    await task


if __name__ == '__main__':
    os.umask(0o077)
    for name in ('PIXNIX_MODEL_HOME', 'PIXNIX_HOME', 'PIXNIX_HTTP_BASE'):
        os.environ.pop(name, None)
    token = sys.stdin.buffer.readline(66).strip()
    if not re.fullmatch(rb'[a-f0-9]{64}', token):
        sys.exit(2)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    asyncio.run(run(Path(sys.argv[1]).resolve(), token))
