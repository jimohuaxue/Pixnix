"""Desktop uses a fenced loopback server, never the user's web server."""

import json
import os
import secrets
import subprocess
import sys
from io import BytesIO
from pathlib import Path

import httpx
import pymupdf
import pytest
from PIL import Image

from pixnix.files import render_page


@pytest.mark.skipif(os.name == 'nt', reason='Unix interpreter aliases')
def test_runtime_cleanup_drops_broken_script_links_before_signing(tmp_path):
    from desktop.prepare import clean_scripts

    (tmp_path / 'python3.12').touch()
    (tmp_path / 'python3').symlink_to('python3.12')
    (tmp_path / 'idle3.12').touch()
    (tmp_path / 'idle3').symlink_to('idle3.12')
    # macOS can enumerate a script after its target has already been pruned.
    (tmp_path / '2to3').symlink_to('2to3-3.12')
    clean_scripts(tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ['python3', 'python3.12']
    assert (tmp_path / 'python3').is_file()


def test_bundled_pdf_renderer_without_system_tools(monkeypatch):
    monkeypatch.setenv('PATH', '')
    with pymupdf.open() as doc:
        page = doc.new_page(width=200, height=300)
        page.insert_text((36, 55), 'Desktop sample')
        page.set_rotation(90)
        raw = doc.tobytes()
    with Image.open(BytesIO(render_page(raw, 1, 900))) as image:
        assert image.size == (900, 600)
        assert image.convert('L').getextrema()[0] < 80
    with pytest.raises(ValueError):
        render_page(raw, 0)


def test_desktop_session_is_private_and_persistent(tmp_path):
    profile = tmp_path / '独立文献库'
    previous = None
    for restart in (False, True):
        key = secrets.token_hex(32)
        child = subprocess.Popen(
            [sys.executable, '-I', str(Path('desktop/serve.py').resolve()), str(profile)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            env={**os.environ, 'PIXNIX_HOME': str(tmp_path / 'ignored'),
                 'PIXNIX_MODEL_HOME': str(tmp_path / 'ignored')},
        )
        try:
            child.stdin.write((key+'\n').encode())
            child.stdin.flush()
            handshake = child.stdout.readline()
            assert key.encode() not in handshake
            port = json.loads(handshake)['port']
            assert 0 < port < 65536
            if restart:
                assert port == previous
            previous = port
            with httpx.Client(base_url=f'http://127.0.0.1:{port}', trust_env=False) as c:
                assert c.get('/api/papers').status_code == 403
                c.headers['X-Pixnix-Session'] = key
                assert c.get('/api/settings').json()['shared'] is False
                assert c.get('/api/storage').json()['profile'] == str(profile)
                assert c.post('/api/papers', json={'title':'no header'}).status_code == 403
                c.headers['X-Pixnix'] = '1'
                assert c.get('/api/papers', headers={'Origin':'https://example.org'}).status_code == 403
                if not restart:
                    assert c.get('/api/papers').json() == []
                    c.post('/api/papers', json={'title':'Desktop sample'}).raise_for_status()
                assert [p['title'] for p in c.get('/api/papers').json()] == ['Desktop sample']
                assert not (tmp_path / 'ignored').exists()
        finally:
            child.stdin.close()
            try:
                child.wait(timeout=8)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        assert child.returncode == 0
