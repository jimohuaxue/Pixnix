"""Probe an actual installed desktop runtime using its own Python and a disposable library."""
import json
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx
import pymupdf


def smoke(runtime):
    binary = runtime / 'python' / ('python.exe' if os.name == 'nt' else 'bin/python3.12')
    assert not (runtime / 'data').exists() and not (runtime / '.models').exists()
    for filename in ('provider.json', 'library.sqlite3', 'library-location.json', 'rclone.conf'):
        assert not list(runtime.rglob(filename))
    if os.name != 'nt':
        assert os.access(binary, os.X_OK)
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp) / 'Project 研究库'
        for attempt in range(2):
            key = secrets.token_hex(32)
            with subprocess.Popen([str(binary), '-I', '-B', '-X', 'utf8', str(runtime/'desktop/serve.py'), str(home)],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
                try:
                    proc.stdin.write((key+'\n').encode())
                    proc.stdin.flush()
                    hello = proc.stdout.readline()
                    if not hello:
                        raise RuntimeError('No desktop handshake')
                    port = json.loads(hello)['port']
                    with httpx.Client(base_url=f'http://127.0.0.1:{port}', trust_env=False, timeout=30) as api:
                        assert api.get('/api/papers').status_code == 403
                        api.headers.update({'X-Pixnix-Session':key, 'X-Pixnix':'1'})
                        assert api.get('/').raise_for_status().content == (runtime/'dist/index.html').read_bytes()
                        assert not api.get('/api/settings').json()['configured']
                        if not attempt:
                            assert api.get('/api/papers').json() == []
                            with pymupdf.open() as doc:
                                doc.new_page().insert_text((40,60),'Desktop waveguide example')
                                pdf = doc.tobytes()
                            paper = api.post('/api/files', files={'file':('sample.pdf', pdf)}).raise_for_status().json()
                            paper = api.get('/api/papers/'+paper['id']).raise_for_status().json()
                            did = paper['docs'][0]['id']
                            assert api.get('/api/docs/'+did+'/page/1').raise_for_status().content.startswith(b'\x89PNG')
                            api.post('/api/docs/'+did+'/notes', json={'block':paper['docs'][0]['blocks'][0]['id'],
                                     'text':'demo note'}).raise_for_status()
                            prefs = api.get('/api/preferences').json()
                            api.put('/api/preferences',json={**prefs,'size':20}).raise_for_status()
                            assert api.post('/api/speak',json={'text':'waveguide'}).raise_for_status().content.startswith(b'RIFF')
                        else:
                            assert api.get('/api/preferences').json()['size'] == 20
                            record, = api.get('/api/papers').json()
                            assert record['noteCount'] == 1
                            assert api.get('/api/docs/'+record['docs'][0]['id']+'/file').content == pdf
                            assert api.post('/api/storage/check',json={}).raise_for_status().json()['papers'] == 1
                finally:
                    proc.stdin.close()
                    try:
                        proc.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        raise
                assert proc.returncode == 0
    print('Runtime OK: isolated service, PDF import/render, notes, WAV, settings, restart and readback')


if __name__ == '__main__':
    smoke(Path(sys.argv[1]).resolve())
