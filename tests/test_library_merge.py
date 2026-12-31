from io import BytesIO

import pytest
from docx import Document
from fastapi.testclient import TestClient

from pixnix.app import create_app
from pixnix.store import Shelf


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path), base_url='http://localhost:7331',
                    headers={'X-Pixnix': '1'}) as c:
        yield c


def pair(c):
    a = c.post('/api/papers', json={'title': 'Waveguide: Mesh', 'authors': 'Manual',
               'tags': ['A'], 'doi': '10.1234/mesh'}).raise_for_status().json()
    b = c.post('/api/files', files={'file': ('test.md', b'# Waveguide Mesh\n\nPhotonics.')}).json()
    c.patch('/api/papers/'+b['id'], json={'tags': ['B'], 'year': '2025'}).raise_for_status()
    return a, b, {'target': a['id'], 'source': b['id']}


def test_merge_with_document_and_undo_preserves_ids(client, tmp_path):
    c = client
    a, b, args = pair(c)
    candidates = c.get('/api/duplicates').raise_for_status().json()
    assert {candidates[0]['a'], candidates[0]['b']} == set(args.values())
    did = b['docs'][0]['id']
    original = c.get('/api/papers/'+b['id']).json()
    note = c.post(f'/api/docs/{did}/notes', json={'block':original['docs'][0]['blocks'][0]['id'],
                  'text':'保留'}).raise_for_status().json()
    c.put('/api/papers/'+b['id']+'/notebook',json={'source':'note','version':0}).raise_for_status()
    with Shelf(tmp_path).db(True) as db:
        db.execute('INSERT INTO translations VALUES(?,?,?,?)',(did,'b-1','测试','example'))
    result = c.post('/api/merge', json=args).raise_for_status().json()
    assert result['id'] == a['id'] and result['year'] == '2025' and result['authors'] == 'Manual'
    assert result['tags'] == ['A','B'] and result['docs'][0]['id'] == did
    assert c.get('/api/papers').json() == [result]
    assert c.get('/api/trash').json() == []
    assert c.post('/api/trash/'+b['id']+'/restore').is_error
    assert c.get('/api/papers/'+a['id']+'/notebook').json()['source'] == 'note'
    assert c.get('/api/papers/'+a['id']).json()['docs'][0]['notes'][0]['id'] == note['id']
    ids = [b['id'], a['id']]
    cited = c.post('/api/citations', json={'ids':ids, 'style':'plain'}).raise_for_status().json()
    assert cited['inline'] == ['[1]', '[1]'] and len(cited['entries']) == 1
    doc = Document()
    doc.add_paragraph('See [[cite:'+b['id']+']]')
    data = BytesIO()
    doc.save(data)
    word = c.post('/api/word', data={'ids':a['id'], 'style':'plain'},
                  files={'file':('cites.docx',data.getvalue())}).raise_for_status()
    assert Document(BytesIO(word.content)).paragraphs[0].text == 'See [1]'
    assert c.delete('/api/papers/'+a['id']).is_error
    assert c.post('/api/merge/'+b['id']+'/undo').is_success
    assert c.get('/api/papers/'+b['id']).json()['docs'][0]['notes'][0]['id'] == note['id']
    assert c.get('/api/papers/'+b['id']+'/notebook').json()['source'] == 'note'
    assert c.get('/api/papers/'+a['id']).json()['tags'] == ['A']
    assert c.get('/api/merges').json() == []


def test_merge_refuses_conflicts_and_keeps_subsequent_edits(client):
    c = client
    a, b, args = pair(c)
    c.patch('/api/papers/'+b['id'],json={'doi':'10.5555/other'}).raise_for_status()
    assert c.post('/api/merge',json=args).status_code == 409
    assert len(c.get('/api/papers').json()) == 2
    c.patch('/api/papers/'+b['id'],json={'doi':''}).raise_for_status()
    c.post('/api/merge', json=args).raise_for_status()
    c.patch('/api/papers/'+a['id'],json={'year':'2026'}).raise_for_status()
    c.post('/api/merge/'+b['id']+'/undo').raise_for_status()
    assert c.get('/api/papers/'+a['id']).json()['year'] == '2026'
    assert c.get('/api/papers/'+b['id']).json()['year'] == '2025'


def test_undo_respects_moved_abstract_and_existing_year(client):
    c = client
    a = c.post('/api/papers',json={'title':'Journal version','year':'2024'}).json()
    b = c.post('/api/papers',json={'title':'Published', 'published':'2024-04',
                                  'abstract':'Original abstract'}).json()
    args = {'target':a['id'],'source':b['id']}
    c.post('/api/merge',json=args).raise_for_status()
    did = b['docs'][0]['id']
    assert c.get('/api/papers/'+a['id']).json()['docs'][0]['id'] == did
    c.post('/api/merge/'+b['id']+'/undo').raise_for_status()
    assert c.get('/api/papers/'+a['id']).json()['year'] == '2024'
    assert c.get('/api/papers/'+b['id']).json()['docs'][0]['id'] == did


def test_unmerge_does_not_drop_later_abstract_or_change_ownership(client):
    a, b, args = pair(client)
    source = '/api/papers/' + b['id']
    client.patch(source, json={'abstract': 'Imported text'}).raise_for_status()
    client.post('/api/merge', json=args).raise_for_status()
    target = '/api/papers/' + a['id']
    edited = client.patch(target, json={'abstract': 'Later correction'})
    assert edited.status_code == 409
    client.post('/api/merge/'+b['id']+'/undo').raise_for_status()
    assert client.get(source).json()['abstract'] == 'Imported text'
    assert client.get(target).json()['abstract'] == ''


def test_ambiguous_title_does_not_resolve_to_arbitrary_work(client):
    for name in ('one', 'two'):
        client.post('/api/papers', json={'title': 'Waveguide structures', 'doi':'10.1234/'+name}).raise_for_status()
    raw = '# Test\n\nExample.\n\n## References\n\n[1] X, “Waveguide structures,” 2024.'
    p = client.post('/api/files', files={'file': ('list.md', raw.encode())}).raise_for_status().json()
    ref, = client.get('/api/papers/'+p['id']+'/references').raise_for_status().json()
    assert ref['pid'] is None
