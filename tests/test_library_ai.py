"""Library organization never sends files or applies unreviewed changes."""
import json

import pytest

from pixnix import ai
from tests.test_evidence import client, paper

ROOT = '/api/library-ai/'
TARGET = {'mode': 'api', 'base': 'https://model.example/v1', 'model': 'organizer'}


@pytest.fixture
def library(tmp_path):
    with client(tmp_path) as api:
        api.put('/api/settings', json=TARGET).raise_for_status()
        yield api


def request_for(*papers):
    entries = [{'id': p['id'], **{k: p[k] for k in ('title', 'journal', 'year', 'itemType')}} for p in papers]
    return {**TARGET, 'confirmed': True, 'instruction': '按主题分组', 'entries': entries}


def test_only_reviewed_fields_can_leave_the_library(library, monkeypatch):
    p = paper(library, 'New circuits', authors='Private Author', journal='Optica', year='2022',
              abstract='Private abstract', tags=['personal'], collection='private/shelf', doi='10.1234/secret')
    calls = []
    result = [{'number': 1, 'tags': ['光子', '光子', 'personal'], 'collection': '光学/器件', 'reason': '题名涉及电路'}]
    monkeypatch.setattr(ai, 'complete', lambda cfg, msgs, limit: calls.append(msgs) or json.dumps(result))
    req = request_for(p)
    for change in ({'confirmed': False}, {'model': 'other'}, {'base': ''}, {'entries': [p]},
                   {'entries': req['entries'] * 2}, {'entries': [{**req['entries'][0], 'title': 'old'}]}):
        assert library.post(ROOT+'suggest', json={**req, **change}).is_error
    assert not calls
    out = library.post(ROOT+'suggest', json=req).raise_for_status().json()
    assert len(calls) == 1
    assert json.loads(calls[0][-1]['content']) == {'instruction': '按主题分组', 'entries': [
        {'number': 1, 'title': 'New circuits', 'journal': 'Optica', 'year': '2022', 'itemType': 'journal'}]}
    assert not any(k in str(calls) for k in ['Private', p['id'], 'personal', 'private/shelf', 'secret'])
    suggestion, = out['suggestions']
    assert suggestion == {'id': p['id'], 'title': p['title'], 'before': {'tags': ['personal'], 'collection': 'private/shelf'},
                          'tags': ['光子'], 'collection': '光学/器件', 'reason': '题名涉及电路'}
    assert out['ticket'] and library.get('/api/papers').json() == [p]
    assert library.get('/api/intake/history').json() == []


def test_batch_is_atomic_selective_and_reversible(library, monkeypatch, tmp_path):
    first = paper(library, 'Circuit A', collection='旧', tags=['保留'], abstract='unchanged')
    second = paper(library, 'Circuit B', collection='未整理')
    other = paper(library, 'Unselected')
    entries = [first, second, other]
    result = [{'number': n, 'tags': ['光子'], 'collection': '物理/光学'} for n in [3, 1, 2]]
    monkeypatch.setattr(ai, 'complete', lambda *_: '```json\n' + json.dumps(result) + '\n```')
    reply = library.post(ROOT+'suggest', json=request_for(*entries)).raise_for_status().json()
    choices = [{'ticket': reply['ticket'], 'id': p['id'], 'tags': i == 0, 'collection': i == 1}
               for i, p in enumerate(entries[:2])]

    def apply(rows):
        return library.post(ROOT+'apply', json={'choices': rows, 'confirmed': True})

    for bad in ({'id': 'fake'}, {'tags': ['invented']}, {'ticket': 'gone'}, {'tags': False}):
        assert apply([{**choices[0], **bad}]).is_error
    assert apply(choices*2).is_error
    path = '/api/papers/' + second['id']
    library.patch(path, json={'collection': '手动'}).raise_for_status()
    assert apply(choices).status_code == 409
    assert library.get('/api/intake/history').json() == []
    assert library.get('/api/papers/'+first['id']).json()['tags'] == ['保留']
    library.patch(path, json={'collection': '未整理'}).raise_for_status()
    saved = apply(choices).raise_for_status().json()
    assert saved['count'] == 2 and apply(choices).is_error
    actual = {p['id']: p for p in library.get('/api/papers').json()}
    assert actual[first['id']] == {**first, 'tags': ['保留', '光子']}
    assert actual[second['id']] == {**second, 'collection': '物理/光学'}
    assert actual[other['id']] == other
    assert '物理/光学' in library.get('/api/collections').json()
    history = library.get('/api/intake/history').json()
    assert len(history) == 2 and {h['kind'] for h in history} == {'library-ai'}
    library.patch(path, json={'collection': '手动'}).raise_for_status()
    endpoint = ROOT+'undo/'+saved['batch']
    assert library.post(endpoint, json={}).status_code == 409
    assert len(library.get('/api/intake/history').json()) == 2
    library.patch(path, json={'collection': '物理/光学', 'favorite': True}).raise_for_status()
    assert library.post(endpoint, json={}).raise_for_status().json()['count'] == 2
    assert library.get('/api/intake/history').json() == []
    assert library.get(path).json()['favorite'] and library.get(path).json()['collection'] == '未整理'
    assert library.get('/api/papers/'+first['id']).json()['tags'] == ['保留']
    reply = library.post(ROOT+'suggest', json=request_for(*entries)).json()
    apply([{**choices[0], 'ticket': reply['ticket']}]).raise_for_status()
    with client(tmp_path) as restarted:
        change, = restarted.get('/api/intake/history').json()
        restored = restarted.post('/api/intake/undo/'+change['id']).raise_for_status().json()
        assert restored == first


def test_reject_invalid_output_and_unconfigured_model(library, monkeypatch):
    p = paper(library)
    req = request_for(p)
    for response in ([{'number': 1, 'collection': '../file'}], [{'number': 2}], [{'number': True}],
                     [{'number': 1}]*2, [{'number': 1, 'title': 'rewritten'}], [{'number': 1, 'tags': ['x\ny']}], None):
        monkeypatch.setattr(ai, 'complete', lambda *_, answer=response: json.dumps(answer))
        assert library.post(ROOT+'suggest', json=req).status_code == 422
    assert library.get('/api/papers').json() == [p]


def test_empty_profile_never_calls_model(tmp_path, monkeypatch):
    monkeypatch.setattr(ai, 'complete', lambda *_: pytest.fail('Must not call unconfigured model'))
    with client(tmp_path) as api:
        req = request_for(paper(api))
        assert api.post(ROOT+'suggest', json=req).status_code == 400
