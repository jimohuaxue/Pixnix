"""Project membership never duplicates or moves papers or their files."""

import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from pixnix.app import create_app
from pixnix.store import Shelf


def client(home):
    return TestClient(create_app(home), base_url='http://localhost:7331', headers={'X-Pixnix': '1'})


@pytest.fixture
def api(tmp_path):
    with client(tmp_path) as c:
        yield c


def project(c, name):
    return c.post('/api/projects', json={'name': name}).raise_for_status().json()['id']


def members(c, key, *ids, action='add'):
    return c.post(f'/api/projects/{key}/members', json={'ids': list(ids), 'action': action})


def groups(c):
    return {p['name']: set(p['ids']) for p in c.get('/api/projects').raise_for_status().json()}


def test_v2_snapshot_then_reopen_with_projects(tmp_path):
    shelf = Shelf(tmp_path)
    with shelf.db(True) as db:
        pid = shelf.save(db, {'title': 'Prior study'})['id']
        db.execute('DROP VIEW IF EXISTS active_project_papers')
        db.execute('DROP TABLE IF EXISTS project_papers')
        db.execute('DROP TABLE IF EXISTS projects')
        db.execute('PRAGMA user_version=2')
    with client(tmp_path) as c:
        assert groups(c) == {}
        key = project(c, '光学')
        members(c, key, pid).raise_for_status()
    with client(tmp_path) as c:
        assert groups(c) == {'光学': {pid}}
    copy, = tmp_path.glob('pre-migration-v2-*.sqlite3')
    assert not copy.stat().st_mode & 0o077
    with closing(sqlite3.connect(copy)) as db:
        assert db.execute('pragma user_version').fetchone()[0] == 2
        assert db.execute('select id from papers').fetchone()[0] == pid
        assert db.execute('pragma integrity_check').fetchone()[0] == 'ok'


def test_shared_membership_rename_search_and_delete(api):
    c = api
    one = project(c, 'Mesh')
    two = project(c, '毕业论文')
    assert c.post('/api/projects', json={'name':'  ＭＥＳＨ  '}).status_code == 409
    assert c.post('/api/projects', json={'name':'   '}).is_error
    p = c.post('/api/files', files={'file':('a.txt',b'Shared citation')},
               data={'collection':'Course'}).raise_for_status().json()
    pid = p['id']
    assert members(c, one, pid, 'missing').status_code == 409
    assert groups(c)['Mesh'] == set()
    for key in (one,two,one):
        members(c,key,pid,pid).raise_for_status()
    assert groups(c) == {'Mesh':{pid}, '毕业论文':{pid}}
    path = '/api/projects/' + one
    c.patch(path, json={'name':'Silicon Mesh'}).raise_for_status()
    assert c.patch(path, json={'name':'毕业论文'}).status_code == 409
    query = {'q':'project:"Silicon Mesh" Shared citation', 'kind':'original'}
    assert c.get('/api/search',params=query).json()['items'][0]['pid'] == pid
    members(c, one, pid, action='remove').raise_for_status()
    assert c.get('/api/search',params=query).json()['total'] == 0
    assert groups(c) == {'Silicon Mesh':set(), '毕业论文':{pid}}
    path = '/api/projects/' + two
    assert c.request('DELETE',path,json={'confirm':'wrong'}).status_code == 409
    c.request('DELETE',path,json={'confirm':'毕业论文'}).raise_for_status()
    assert groups(c) == {'Silicon Mesh':set()}
    assert c.get('/api/papers').json() == [p]
    assert c.get('/api/docs/'+p['docs'][0]['id']+'/file').content == b'Shared citation'


def test_membership_survives_backup_merge_trash_and_undo(api,tmp_path):
    c = api
    a, b = (c.post('/api/papers',json={'title':title}).json()['id'] for title in ('A','B'))
    k = project(c,'Lab')
    members(c,k,b).raise_for_status()
    c.post('/api/merge',json={'source':b,'target':a}).raise_for_status()
    assert groups(c)['Lab'] == {a}
    members(c,k,a).raise_for_status()
    assert members(c,k,b).is_error
    c.post(f'/api/merge/{b}/undo').raise_for_status()
    assert groups(c)['Lab'] == {b}
    c.delete('/api/papers/'+b).raise_for_status()
    assert groups(c)['Lab'] == set()
    saved=tmp_path/'copy'
    saved.mkdir()
    (saved/'library.sqlite3').write_bytes(c.get('/api/backup').content)
    with client(saved) as restored:
        restored.post(f'/api/trash/{b}/restore').raise_for_status()
        assert groups(restored)['Lab'] == {b}
    c.request('DELETE','/api/trash/'+b,json={'confirm':b}).raise_for_status()
    with Shelf(tmp_path).db() as db:
        assert not db.execute('SELECT * FROM project_papers').fetchall()
        assert not db.execute('PRAGMA foreign_key_check').fetchall()


def test_new_paper_imports_and_atomic_project_link(api):
    from tests.test_library_intake import pdf

    c = api
    key = project(c,'Design')
    path = '/api/projects/' + key
    p = c.post('/api/papers',json={'title':'A','project':key}).raise_for_status().json()
    f = c.post('/api/files',files={'file':('b.txt',b'Chip design')}, data={'project':key}).raise_for_status().json()
    bib = b'@article{c,title={Mesh design}}'
    b = c.post('/api/import',files={'file':('x.bib',bib)},data={'project':key}).raise_for_status().json()
    file = {'file':('optics.pdf',pdf())}
    preview = c.post('/api/intake/preview',files=file).json()
    assert groups(c)['Design'] == {p['id'], f['id'], *b['ids']}
    args = {'action':'create','project':key,'digest':preview['digest']}
    doc = c.post('/api/intake/confirm',files=file,data=args).raise_for_status().json()
    assert groups(c)['Design'] == {p['id'], f['id'], *b['ids'], doc['id']}
    c.request('DELETE',path,json={'confirm':'Design'}).raise_for_status()
    assert c.post('/api/papers',json={'title':'No orphan','project':key}).status_code == 404
    assert c.post('/api/import',files={'file':('x.bib',b'@article{a,title={Lost}}')},data={'project':key}).is_error
    assert len(c.get('/api/papers').json()) == 4
