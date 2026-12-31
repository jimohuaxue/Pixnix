"""Journal cover thumbnails, local IF overrides, and legacy metadata."""
import base64
import sqlite3
from contextlib import closing
from io import BytesIO

import pytest
from PIL import Image

from tests.test_evidence import client, paper


def cover(color='teal', kind='issue'):
    f = BytesIO()
    Image.new('RGB', (540, 810), color).save(f, format='PNG')
    return {'kind': kind, 'image': base64.b64encode(f.getvalue()).decode(), 'expected': ''}


def test_local_cover_with_source_survives_backup_and_trash(tmp_path):
    with client(tmp_path) as c:
        original = paper(c, 'Seed', journal='Example journal', volume='5', issue='2', year='2022')
    dbfile = tmp_path/'library.sqlite3'
    with closing(sqlite3.connect(dbfile)) as db:
        with db:
            db.execute('DROP TABLE IF EXISTS paper_covers')
            db.execute('PRAGMA user_version=7')
        raw = db.execute('SELECT meta FROM papers').fetchone()[0]
    key = original['id']
    path = '/api/papers/'+key
    with client(tmp_path) as c:
        with closing(sqlite3.connect(dbfile)) as db:
            assert db.execute('SELECT meta FROM papers').fetchone()[0] == raw
        saved = c.patch(path, json={'coverEdit': cover(), 'impactFactor': '5.60', 'impactYear': '2024',
                                    'impactSource': 'JCR 2024'}).raise_for_status().json()
        assert saved['impactSource'] == 'JCR 2024' and saved['impactYear'] == '2024'
        assert saved['coverKind'] == 'issue' and saved['coverId']
        assert 'image' not in saved and 'coverEdit' not in saved and not saved['docs']
        url = path+'/cover/'+saved['coverId']
        result = c.get(url).raise_for_status()
        assert result.headers['content-type'] == 'image/jpeg'
        with Image.open(BytesIO(result.content)) as img:
            assert img.width < 540 and img.height <= 640 and img.width/img.height == pytest.approx(2/3, abs=.01)
        assert c.patch(path, json={'favorite': True}).json()['coverId'] == saved['coverId']
        assert c.get('/api/papers').json()[0]['coverId'] == saved['coverId']
        assert c.patch(path, json={'coverEdit': cover('red'), 'title': 'Wrong'}).status_code == 409
        assert c.get(path).json()['title'] == 'Seed'
        c.delete(path).raise_for_status()
        assert c.get(url).status_code == 404
        c.post(f'/api/trash/{key}/restore').raise_for_status()
        assert c.get(url).content == result.content
        home = tmp_path/'restore'
        home.mkdir()
        (home/'library.sqlite3').write_bytes(c.get('/api/backup').raise_for_status().content)
    old, = tmp_path.glob('pre-migration-v7-*.sqlite3')
    with closing(sqlite3.connect(old)) as db:
        assert db.execute('pragma user_version').fetchone()[0] == 7
        assert db.execute('SELECT meta FROM papers').fetchone()[0] == raw
    with client(home) as restored:
        assert restored.get(url).content == result.content
        assert restored.get(path).json()['impactSource'] == 'JCR 2024'
        assert restored.patch(path, json={'issue': '3'}).status_code == 409
        after = restored.patch(path, json={'issue': '3', 'coverEdit': {'kind': 'remove',
                               'expected': saved['coverId']}}).raise_for_status().json()
        assert not after['coverId'] and after['impactFactor'] == '5.60'
        assert restored.get(url).status_code == 404


def test_catalog_is_scoped_to_exact_journals_and_never_persisted(tmp_path):
    with client(tmp_path) as c:
        row = paper(c, 'An old work', journal='Nature   PHOTONICS', year='2017')
        path = '/api/papers/'+row['id']
        info = row['journalInfo']
        assert info['factor'] == '38.1' and info['year'] == '2025'
        assert info['source'] == 'https://www.nature.com/nphoton/journal-impact'
        assert 'cover' not in info and 'coverSource' not in info
        assert not row['impactFactor'] and not row['impactYear'] and not row['coverId']
        assert c.patch(path, json={'favorite': True}).json()['journalInfo'] == info
        override = c.patch(path, json={'impactFactor': '6.1', 'impactYear': '2017'}).json()
        assert override['impactYear'] == '2017' and override['journalInfo'] == info
        assert c.patch(path, json={'journal': 'Optica'}).status_code == 409
        moved = c.patch(path, json={'journal': 'Optica', 'impactFactor': '', 'impactYear': ''}).json()
        assert moved['journalInfo']['name'] == 'Optica'
        assert not c.patch(path, json={'itemType': 'conference'}).json().get('journalInfo')
        for name in ('Optica · Manuscript', 'Optical', 'Nature Photon', 'Other'):
            assert not paper(c, name, journal=name).get('journalInfo')
        with closing(sqlite3.connect(tmp_path/'library.sqlite3')) as db:
            assert all('journalInfo' not in r[0] for r in db.execute('SELECT meta FROM papers'))


@pytest.mark.parametrize('bad', [
    {'impactFactor': '-1'}, {'impactYear': '20X5', 'impactFactor': '2'}, {'impactSource': 'No IF'},
    {'coverEdit': {'kind': 'journal', 'expected': '', 'image': 'ZmFrZQ=='}},
    {'coverEdit': {'kind': 'issue', 'expected': '', 'image': 'eA=='}},
    {'coverEdit': {'kind': 'journal', 'expected': '', 'image': 'https://invalid.example/image'}},
])
def test_invalid_metadata_is_atomic(tmp_path, bad):
    with client(tmp_path) as c:
        row = paper(c, 'No damage', journal='A')
        path = '/api/papers/'+row['id']
        assert c.patch(path, json={**bad, 'title': 'Do not store'}).is_error
        assert c.get(path).json()['title'] == 'No damage'
        assert c.get('/api/papers').json() == [row]
