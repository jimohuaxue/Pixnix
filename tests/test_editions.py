import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from pixnix.app import create_app
from pixnix.store import Shelf
from tests.test_library_intake import pdf


def client(path):
    return TestClient(create_app(path), base_url='http://localhost:7331', headers={'X-Pixnix':'1'})


@pytest.fixture
def api(tmp_path):
    with client(tmp_path) as c:
        yield c


def upload(c, pid, part, name, raw, **kw):
    return c.post('/api/files', data={'pid':pid, 'part':part, **kw}, files={'file':(name,raw)})


def test_version_and_supplements_are_independent_after_upgrade(tmp_path):
    shelf = Shelf(tmp_path)
    with shelf.db(True) as db:
        pid = shelf.save(db, {'title':'Legacy study'})['id']
        db.execute('DROP TABLE IF EXISTS doc_editions')
        db.execute('PRAGMA user_version=3')
    with client(tmp_path) as c:
        main = upload(c,pid,'main','paper.txt',b'First draft').raise_for_status().json()['docs'][0]
        raw = b'Second draft'
        res = upload(c,pid,'version','paper.txt',raw,label='Final',source='https://example.org/final')
        assert res.status_code == 200, res.text
        version = res.json()['docs'][1]
        assert version['part']=='version' and version['label']=='Final'
        assert version['source']=='https://example.org/final'
        assert main['id'] != version['id']
        for text in (b'Figure 1',b'Figure 2'):
            upload(c,pid,'supp','fig.txt',text).raise_for_status()
        assert upload(c,pid,'supp','x.txt',raw).status_code==409
        assert upload(c,pid,'main','paper.txt',b'No overwrite').status_code==409
    with client(tmp_path) as c:
        p,=c.get('/api/papers').json()
        assert [d['part'] for d in p['docs']]==['main','version','supp','supp']
        assert c.get('/api/docs/'+version['id']+'/file').content==raw
    backup,=tmp_path.glob('pre-migration-v3-*.sqlite3')
    with closing(sqlite3.connect(backup)) as db:
        assert db.execute('PRAGMA user_version').fetchone()[0]==3
        assert db.execute('SELECT id FROM papers').fetchone()[0]==pid


def test_default_switch_preserves_anchors_and_guards_stale_and_busy(api,tmp_path):
    c = api
    pid = c.post('/api/papers',json={'title':'Work'}).json()['id']
    upload(c,pid,'main','a.txt',b'Older text').raise_for_status()
    upload(c,pid,'version','b.txt',b'Newer text',label='v2').raise_for_status()
    old,new = c.get('/api/papers/'+pid).json()['docs']
    did = old['id']
    block = old['blocks'][0]['id']
    c.post(f'/api/docs/{did}/notes',json={'block':block,'text':'Earlier note'}).raise_for_status()
    url = f'/api/papers/{pid}/primary'
    args = {'doc':new['id'],'expected':did}
    with Shelf(tmp_path).db(True) as db:
        db.execute('INSERT INTO translations VALUES(?,?,?,?)',(did,block,'原稿翻译','local'))
        db.execute("INSERT INTO jobs(id,doc,kind,model,state,total,created) VALUES('job',?,'translate','local','running',1,0)",(did,))
    assert c.post(url,json=args).status_code==409
    with Shelf(tmp_path).db(True) as db:
        db.execute("UPDATE jobs SET state='done'")
    c.post(url,json=args).raise_for_status()
    assert c.post(url,json=args).status_code==409
    active,prior=c.get('/api/papers/'+pid).json()['docs']
    assert active['id']==new['id'] and active['part']=='main' and active['label']=='v2'
    assert not active['notes'] and not active['blocks'][0]['zh']
    assert prior['id']==did and prior['part']=='version'
    assert prior['notes'][0]['text']=='Earlier note' and prior['blocks'][0]['zh']=='原稿翻译'
    assert c.get('/api/search',params={'q':'原稿翻译'}).json()['items'][0]['doc']==did
    c.post(url,json={'expected':new['id'],'doc':did}).raise_for_status()
    c.delete('/api/papers/'+pid).raise_for_status()
    assert c.post(url,json=args).status_code==404
    c.post(f'/api/trash/{pid}/restore').raise_for_status()
    assert c.get('/api/docs/'+did+'/file').content==b'Older text'


def test_additional_version_cannot_bypass_intake_rules(api):
    p = api.post('/api/papers',json={'title':'Mesh','doi':'10.1234/mesh'}).json()
    pid=p['id']
    assert upload(api,pid,'version','first.pdf',pdf()).is_error
    upload(api,pid,'main','first.pdf',pdf()).raise_for_status()
    assert upload(api,pid,'version','other.pdf',pdf(doi='10.1234/wrong')).status_code==409
    assert upload(api,pid,'version','b.txt',b'Other',source='javascript:alert(1)').is_error
    assert upload(api,pid,'version','b.txt',b'Other',expectedMain='changed').status_code==409
    upload(api,pid,'version','b.txt',b'Other').raise_for_status()
    key=api.get('/api/intake/history').json()[0]['id']
    assert api.post('/api/intake/undo/'+key).status_code==409
    assert len(api.get('/api/papers/'+pid).json()['docs'])==2
