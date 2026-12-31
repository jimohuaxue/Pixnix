import sqlite3
from contextlib import closing
from io import BytesIO

import pymupdf
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from pixnix.app import create_app
from pixnix.store import Shelf


def client(path):
    return TestClient(create_app(path), base_url='http://localhost:7331', headers={'X-Pixnix': '1'})


@pytest.fixture
def api(tmp_path):
    with client(tmp_path) as c:
        yield c


def paper(c, title='Optical circuit', **fields):
    return c.post('/api/papers', json={'title': title, **fields}).raise_for_status().json()


def attach(c, pid, part='main'):
    with pymupdf.open() as pdf:
        for n in (1, 2):
            page = pdf.new_page(width=400, height=600)
            page.insert_text((40, 70), f'{part} insertion loss {n}.5 dB at 1550 nm')
            page.draw_rect((40, 120, 200, 240), fill=(0, .5, .8))
        data = pdf.tobytes()
    docs = c.post('/api/files', data={'pid': pid, 'part': part, 'label': part},
                  files={'file': ('optics.pdf', data)}).raise_for_status().json()['docs']
    return next(d['id'] for d in docs if d['part'] == part)


def source(pid, did):
    return {'pid': pid, 'doc': did, 'page': 2, 'quote': 'insertion loss 2.5 dB',
            'metric': '插入损耗', 'value': '2.5 dB', 'method': '实验', 'condition': '1550 nm'}


def test_upgrade_then_evidence_stays_with_edition_and_backup(tmp_path):
    with client(tmp_path) as c:
        pid = paper(c)['id']
        did = attach(c, pid)
        final = attach(c, pid, 'version')
    with Shelf(tmp_path).db(True) as db:
        db.execute('DROP TABLE IF EXISTS evidence')
        db.execute('PRAGMA user_version=4')
    with client(tmp_path) as c:
        item = source(pid, did)
        card = c.post('/api/evidence', json=item).raise_for_status().json()
        assert all(card[k] == v for k, v in item.items())
        url = '/api/evidence/' + card['id']
        c.post(f'/api/papers/{pid}/primary', json={'doc': final, 'expected': did}).raise_for_status()
        assert c.get(url).json()['doc'] == did
        assert c.patch(url, json={'rev': 1, 'page': 1}).is_error
        change = {'rev': card['rev'], 'metric': '损耗', 'value': '2.5 dB', 'note': '复核', 'method': '实验'}
        updated = c.patch(url, json=change).raise_for_status().json()
        assert updated['quote'] == card['quote'] and updated['rev'] == 2
        assert c.patch(url, json=change).status_code == 409
        assert c.delete(url+'?rev=1').status_code == 409
        c.delete('/api/papers/'+pid).raise_for_status()
        assert c.get('/api/evidence').json() == [] and c.get(url).status_code == 404
        c.post(f'/api/trash/{pid}/restore').raise_for_status()
        assert c.get('/api/evidence').json() == [updated]
        restored = tmp_path/'restored'
        restored.mkdir()
        (restored/'library.sqlite3').write_bytes(c.get('/api/backup').raise_for_status().content)
    with client(restored) as c:
        assert c.get(url).json() == updated
        c.delete(url+'?rev=2').raise_for_status()
        assert c.get(url).status_code == 404
    snapshot, = tmp_path.glob('pre-migration-v4-*.sqlite3')
    with closing(sqlite3.connect(snapshot)) as db:
        assert db.execute('PRAGMA user_version').fetchone()[0] == 4
        assert db.execute('select count(*) from docs').fetchone()[0] == 2


def test_source_checks_crop_and_intake_undo(api):
    pid = paper(api)['id']
    did = attach(api, pid)
    item = source(pid, did)
    for delta in ({'page': 3}, {'pid': 'stale'}, {'page': 1}, {'metric': ' '}, {'quote': ''},
                  {'region': [0, 0, 1.1, 1]}, {'region': [.6, .2, .5, .4]}, {'block': 'unknown'}):
        assert 400 <= api.post('/api/evidence', json={**item, **delta}).status_code < 500
    assert not api.get('/api/evidence').json()
    card = api.post('/api/evidence', json={**item, 'quote': '', 'region': [.1, .2, .5, .4]}).raise_for_status().json()
    path = '/api/evidence/' + card['id'] + '/image'
    with Image.open(BytesIO(api.get(path).raise_for_status().content)) as img:
        assert img.format == 'PNG' and img.getpixel((img.width//2, img.height//2))[2] > 180
    key = api.get('/api/intake/history').json()[0]['id']
    assert api.post('/api/intake/undo/'+key).status_code == 409
    api.delete('/api/papers/'+pid).raise_for_status()
    assert api.get(path).status_code == 404
    api.request('DELETE', '/api/trash/'+pid, json={'confirm': pid}).raise_for_status()
    assert api.get(path).status_code == 404


def test_block_evidence_protects_abstract(api):
    p = paper(api, abstract='The measured result is stable.')
    item = {'pid': p['id'], 'doc': p['docs'][0]['id'], 'block': 'abstract', 'quote': 'measured result', 'metric': '结论'}
    assert api.post('/api/evidence', json={**item, 'quote': 'invented'}).is_error
    assert api.post('/api/evidence', json={**item, 'side': 'zh'}).is_error
    api.post('/api/evidence', json=item).raise_for_status()
    for text in ('', 'Different summary'):
        assert api.patch('/api/papers/'+p['id'], json={'abstract': text}).status_code == 409
    api.patch('/api/papers/'+p['id'], json={'favorite': True}).raise_for_status()
    assert api.get('/api/evidence').json()[0]['quote'] == item['quote']


def test_compare_xlsx_preserves_multiple_results_empty_cells_and_sources(api):
    from openpyxl import load_workbook

    a, b = paper(api)['id'], paper(api, '=NOT_A_FORMULA()')['id']
    did = attach(api, a)
    item = source(a, did)
    cards = [api.post('/api/evidence', json={**item, 'method': method, 'note': '=1+1'}).json()
             for method in ['实验', '仿真']]
    args = {'ids': [a, b], 'cards': {c['id']: c['rev'] for c in cards}, 'metrics': ['插入损耗', '串扰']}
    result = api.post('/api/evidence/export', json=args).raise_for_status()
    wb = load_workbook(BytesIO(result.content))
    matrix, rows = wb['论文对比'], wb['证据明细']
    assert matrix.freeze_panes and rows.auto_filter.ref
    assert matrix['B1'].value == '插入损耗' and matrix['C1'].value == '串扰'
    assert all(word in matrix['B2'].value for word in ['实验', '仿真', '2.5 dB', '1550 nm'])
    assert matrix['C2'].value is None and matrix['B3'].value is None
    assert matrix['A3'].value == '=NOT_A_FORMULA()'
    assert not any(cell.data_type == 'f' for ws in wb for row in ws for cell in row)
    assert rows.max_row == 3 and item['quote'] in list(rows.values)[1]
    assert {cell.hyperlink.target for row in rows for cell in row if cell.hyperlink} == {
        'http://localhost:7331/#/evidence/'+c['id'] for c in cards}
    assert api.post('/api/evidence/export', json={**args, 'ids': [b]}).is_error
    api.delete('/api/evidence/'+cards[0]['id']+'?rev=1').raise_for_status()
    assert api.post('/api/evidence/export', json=args).status_code == 409


def test_card_tracks_merge_and_undo(api):
    from tests.test_library_merge import pair

    a, b, merge = pair(api)
    doc = api.get('/api/papers/'+b['id']).json()['docs'][0]
    item = {'pid': b['id'], 'doc': doc['id'], 'block': doc['blocks'][-1]['id'],
            'quote': 'Photonics.', 'metric': '学科'}
    card = api.post('/api/evidence', json=item).raise_for_status().json()
    api.post('/api/merge', json=merge).raise_for_status()
    assert api.get('/api/evidence/'+card['id']).json()['pid'] == a['id']
    api.post('/api/merge/'+b['id']+'/undo').raise_for_status()
    assert api.get('/api/evidence').json() == [card]


def test_suggestion_is_bounded_and_never_writes(api, monkeypatch):
    from pixnix import ai

    calls = []

    def complete(cfg, messages, limit):
        calls.append(messages)
        return '{"value":"2.5 dB", "condition":"1550 nm", "method":"实验"}'

    monkeypatch.setattr(ai, 'complete', complete)
    pid = paper(api)['id']
    item = {**source(pid, attach(api, pid)), 'quote': 'insertion loss 2.5 dB at 1550 nm'}
    settings = api.put('/api/settings', json={'mode':'api', 'model':'reader',
                                              'base':'https://example.org/v1'}).raise_for_status().json()
    args = {k: settings[k] for k in ('mode', 'base', 'model')}
    args.update({k: item[k] for k in ('pid', 'doc', 'page', 'metric', 'quote')})
    url = '/api/evidence/suggest'
    assert api.post(url, json={**args, 'model': 'stale'}).status_code == 409
    assert api.post(url, json={**args, 'quote': 'forged'}).is_error and not calls
    assert api.post(url, json=args).raise_for_status().json()['value'] == '2.5 dB'
    assert len(calls) == 1 and item['quote'] in str(calls) and '1.5 dB' not in str(calls)
    monkeypatch.setattr(ai, 'complete', lambda *_: '{"value":"9.5 dB"}')
    assert api.post(url, json=args).is_error
    for truncated in ('2', '5 dB', '155', ' 5 dB'):
        monkeypatch.setattr(ai, 'complete', lambda *_, v=truncated: '{"value":"' + v + '"}')
        assert api.post(url, json=args).is_error
    assert api.get('/api/evidence').json() == []


def test_card_never_discards_numeric_signs_or_units(tmp_path, monkeypatch):
    from pixnix import ai
    from pixnix.evidence import Suggest, _suggest

    args = Suggest(pid='p', doc='d', mode='local', base='', model='', metric='损耗',
                   quote='loss −19.5 dB at 1550 nm and 0.935 dB/mm at another point')
    for truncated in ('19.5 dB', '19', '0.935 dB', '0.935', '15', '−19.5'):
        monkeypatch.setattr(ai, 'complete', lambda *_, v=truncated: '{"value":"' + v + '"}')
        with pytest.raises(ValueError):
            _suggest(ai.Config(), args)
