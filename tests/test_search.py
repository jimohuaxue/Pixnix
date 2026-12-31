"""Full-text search runs only on disposable libraries."""

import pytest
from fastapi.testclient import TestClient

from pixnix.app import create_app
from pixnix.files import attach
from pixnix.store import Shelf


@pytest.fixture
def library(tmp_path):
    app = create_app(tmp_path)
    shelf = Shelf(tmp_path)
    with shelf.db(True) as db:
        pid = shelf.save(db, {'title': 'Testing splitters', 'authors': 'Jane Lee',
                              'year': '2023', 'tags': ['optics']})['id']
        blocks = [{'id':f'b-{n}', 'kind':'text', 'label':'', 'en':f'MZI coupler {n}.',
                   'zh':'记录分束比。' if n == 1 else '', 'page':n} for n in (1, 6)]
        did = attach(db, pid, 'main', 'test.pdf', None, {'pages': 6, 'blocks': blocks})
        db.execute('INSERT INTO translations VALUES (?,?,?,?)',
                   (did, 'b-6', '分束比测试。', 'local'))
    with TestClient(app, base_url='http://localhost:7331', headers={'X-Pixnix': '1'}) as client:
        yield client, shelf, pid, did


def search(c, q, **params):
    return c.get('/api/search', params={'q': q, **params}).raise_for_status().json()


def test_zh_hits_retain_attachment_block_and_page(library):
    c, _, pid, did = library
    result = search(c, '分束比')
    assert result['total'] == 2
    assert [(r['pid'], r['doc'], r['block'], r['page'], r['kind']) for r in result['items']] == [
        (pid, did, 'b-1', 1, 'zh'), (pid, did, 'b-6', 6, 'zh')]
    assert result['items'][1]['snippet'] == '分束比测试。'
    assert c.get('/api/find', params={'q': '分束比'}).json() == [pid]


def test_paginated_literal_hits_and_short_terms(library):
    c, _, pid, _ = library
    result = search(c, 'mzi', kind='original', limit=1, offset=1)
    assert result['total'] == 2 and len(result['items']) == 1
    assert result['items'][0]['page'] == 6
    assert result['items'][0]['title'] == 'Testing splitters'
    assert result['engine'] in ('fts5', 'scan')
    assert search(c, 'MZI', kind='zh')['total'] == 0
    assert search(c, '分束')['total'] == 2
    assert search(c, 'Jane Lee', kind='meta')['items'][0]['pid'] == pid
    assert not c.get('/api/find', params={'q': 'Jane Lee'}).json()
    for term in ('"kind":', 'MZI OR NOT', '"', '***', '%_', 'MZI*'):
        assert search(c, term)['total'] == 0
    for params in ({'q': '  '}, {'q': 'x', 'offset': -1}, {'q': 'x', 'limit': 101},
                   {'q': 'a\0b'}, {'q': 'abc', 'kind': 'id'}):
        assert c.get('/api/search', params=params).is_client_error


@pytest.mark.parametrize('fallback', [False, True])
def test_source_filter_tracks_edits_deletions_and_recovery(library, fallback, monkeypatch):
    import json
    import sqlite3

    from pixnix import search as module

    if fallback:
        def unavailable(db):
            raise sqlite3.OperationalError('no such tokenizer: trigram')
        monkeypatch.setattr(module, '_fts', unavailable)
    c, shelf, pid, did = library
    assert search(c, 'optical signal')['total'] == 0
    note = c.post(f'/api/docs/{did}/notes', json={
        'block': 'b-6', 'text': 'optical signal', 'quote': 'MZI'}).raise_for_status().json()
    c.put(f'/api/papers/{pid}/notebook', json={'source': 'X' * 400 + 'optical signal', 'version': 0}).raise_for_status()
    with shelf.db(True) as db:
        db.execute('INSERT INTO formulas(id,did,page,region,text,model,review) VALUES(?,?,?,?,?,?,?)',
                   ('x', did, 1, '[]', '$$optical signal$$', 'local', 0))
        body = json.dumps({'doc': did, 'question': 'optical signal?', 'page': 2, 'scope': 'page'})
        db.execute('INSERT INTO chats VALUES(?,?,?,?)', ('y', pid, body, 1))
    hits = search(c, 'optical signal')
    assert {i['kind']:i['page'] for i in hits['items']} == {
        'note':6, 'notebook':None, 'formula':1, 'chat':2}
    assert all('optical signal' in i['snippet'] and len(i['snippet']) < 160 for i in hits['items'])
    assert search(c, 'optical signal', kind='note')['total'] == 1
    if fallback:
        assert hits['engine'] == 'scan'
    c.delete('/api/notes/' + note['id']).raise_for_status()
    assert search(c, 'optical signal')['total'] == 3
    c.delete('/api/papers/' + pid).raise_for_status()
    assert search(c, 'optical signal')['total'] == search(c, '分束比')['total'] == 0
    c.post(f'/api/trash/{pid}/restore').raise_for_status()
    assert search(c, 'optical signal')['total'] == 3
    assert search(c, '分束比')['total'] == 2
    c.delete('/api/papers/' + pid).raise_for_status()
    c.request('DELETE', '/api/trash/' + pid, json={'confirm':pid}).raise_for_status()
    assert search(c, '分束比')['total'] == 0


def test_search_unmapped_pdf_text_without_replacing_manuscript_blocks(library):
    import pymupdf

    c, shelf, pid, _ = library
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((70, 90), 'First page')
        pdf.new_page().insert_text((70, 90), 'Original laser wavelength')
        raw = pdf.tobytes()
    with shelf.db(True) as db:
        did = attach(db, pid, 'supp', 'supplement.pdf', raw, {'pages': 2, 'blocks': [
            {'id': 'caption', 'kind': 'text', 'en': 'Manual caption', 'zh': '双语稿件'}]})
    hit, = search(c, 'laser wavelength')['items']
    assert (hit['doc'],hit['page'],hit['block']) == (did, 2, '')
    assert c.get('/api/find', params={'q': 'laser wavelength'}).json() == [pid]
    block, = search(c, '双语稿')['items']
    assert block['page'] is None and block['block'] == 'caption'
    assert c.get(f'/api/docs/{did}/file').content == raw


def test_navigation_does_not_reindex_documents_and_edits_are_visible(library, monkeypatch):
    from pixnix import search as module

    c, shelf, pid, did = library
    builds = []
    original = module._passages

    def count(*args):
        builds.append(1)
        return original(*args)

    monkeypatch.setattr(module, '_passages', count)
    assert search(c, '分束比')['total'] == 2
    c.post(f'/api/papers/{pid}/open').raise_for_status()
    assert search(c, '分束比')['total'] == 2
    assert len(builds) == 1
    with shelf.db(True) as db:
        db.execute('UPDATE translations SET zh=? WHERE did=?', ('另一译文', did))
    assert search(c, '分束比')['total'] == 1
    assert search(c, '另一译文')['items'][0]['page'] == 6
    assert c.post('/api/search/rebuild').raise_for_status().json()['passages'] > 0
    assert search(c, '另一译文')['total'] == 1
    assert len(builds) == 3


def test_filters_apply_to_the_whole_paper_not_only_the_snippet(library):
    c, _, pid, did = library
    c.patch(f'/api/papers/{pid}', json={'journal':'Optics Letters'}).raise_for_status()
    c.post('/api/papers', json={'title':'MZI theory', 'year':'2010', 'authors':'Lee'}).raise_for_status()
    term = 'author:Lee year:2020-2025 journal:"Optics Letters" tag:optics has:pdf MZI'
    hits = search(c, term)
    assert hits['total'] == 2 and all(h['pid'] == pid for h in hits['items'])
    assert hits['term'] == 'MZI'
    assert search(c, 'year:2010')['total'] == 1
    assert search(c, 'author:Lee has:notes')['total'] == 0
    c.post(f'/api/docs/{did}/notes',json={'block':'b-1','text':'Power'}).raise_for_status()
    assert search(c, 'has:notes')['items'][0]['pid'] == pid
    assert search(c, 'year:2010 MZI',kind='original')['total'] == 0
    for bad in ('year:2025-2020', 'year:baz', 'has:raw'):
        assert c.get('/api/search', params={'q':bad}).status_code == 400
    assert search(c, '10.1234/foo:bar')['total'] == 0


def test_search_follows_merge_undo_and_independent_backup(library, tmp_path):
    c, _, source, did = library
    target = c.post('/api/papers', json={'title':'Testing splitters!', 'doi':'10.1234/example'}).json()['id']
    assert search(c, '分束比')['items'][0]['pid'] == source
    c.post('/api/merge',json={'source':source,'target':target}).raise_for_status()
    assert {(r['pid'], r['doc']) for r in search(c, '分束比')['items']} == {(target,did)}
    saved = tmp_path / 'restored'
    saved.mkdir()
    (saved / 'library.sqlite3').write_bytes(c.get('/api/backup').raise_for_status().content)
    c.post(f'/api/merge/{source}/undo').raise_for_status()
    assert {r['pid'] for r in search(c, '分束比')['items']} == {source}
    with TestClient(create_app(saved),base_url='http://localhost:7332') as restored:
        assert {r['pid'] for r in search(restored, '分束比')['items']} == {target}
    with Shelf(saved).db() as db:
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name LIKE 'passages%' OR name='dirty'").fetchone()
