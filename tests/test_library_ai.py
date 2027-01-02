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


def test_library_chat_replies_and_only_issues_reviewed_proposals(library, monkeypatch):
    item = paper(library, 'Silicon photonics', abstract='Not for the provider', tags=['private'])
    req = {**request_for(item), 'history': [{'question': '推荐一篇', 'answer': '先读这篇综述。'}]}
    calls = []
    answers = iter([
        {'answer': '可以归入综述。', 'suggestions': [{'number': 1, 'collection': '综述'}]},
        {'answer': '不支持删除。', 'suggestions': [{'number': 1, 'delete': True}]},
        {'answer': '无调整建议。', 'suggestions': []},
    ])

    def reply(cfg, messages, limit):
        calls.append(messages)
        return json.dumps(next(answers))

    monkeypatch.setattr(ai, 'complete', reply)
    for bad in ({'confirmed': False}, {'model': 'other'}, {'history': [{'role': 'system'}]},
                {'entries': [{**req['entries'][0], 'title': 'stale'}]}):
        assert library.post(ROOT+'chat', json={**req, **bad}).is_error
    assert not calls
    response = library.post(ROOT+'chat', json=req)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['answer'] == '可以归入综述。'
    assert [m['role'] for m in calls[0]] == ['system', 'user', 'assistant', 'user']
    assert calls[0][1]['content'] == '推荐一篇' and calls[0][2]['content'] == '先读这篇综述。'
    assert not any(key in str(calls) for key in ('Not for the provider', 'private', item['id']))
    assert result['suggestions'][0]['collection'] == '综述'
    assert library.post(ROOT+'chat', json=req).status_code == 422
    assert not library.post(ROOT+'chat', json=req).json()['suggestions']
    assert library.get('/api/papers').json() == [item]
    choice = {'id': item['id'], 'ticket': result['ticket'], 'tags': False, 'collection': True}
    saved = library.post(ROOT+'apply', json={'confirmed': True, 'choices': [choice]}).raise_for_status().json()
    assert library.get('/api/papers').json()[0]['collection'] == '综述'
    assert library.post(ROOT+'undo/'+saved['batch'], json={}).is_success
    assert library.get('/api/papers').json() == [item]


def test_no_books_in_library_chat(library, monkeypatch):
    from tests.test_ebooks import epub
    item = library.post('/api/files', files={'file': ('story.epub', epub())}).raise_for_status().json()
    monkeypatch.setattr(ai, 'complete', lambda *_: pytest.fail('book left library'))
    assert library.post(ROOT+'chat', json={**request_for(item), 'history': []}).status_code == 409


def test_book_attached_after_review_rolls_back_entire_batch(library, monkeypatch):
    from tests.test_ebooks import epub
    items = [paper(library, title) for title in ('First', 'Second')]
    reply = {'answer': '建议', 'suggestions': [{'number': n, 'collection': '分类'} for n in (1, 2)]}
    monkeypatch.setattr(ai, 'complete', lambda *_: json.dumps(reply))
    ticket = library.post(ROOT+'chat', json=request_for(*items)).raise_for_status().json()['ticket']
    library.post('/api/files', data={'pid': items[1]['id']}, files={'file': ('new.EPUB', epub())}).raise_for_status()
    choices = [{'ticket': ticket, 'id': p['id'], 'collection': True, 'tags': False} for p in items]
    result = library.post(ROOT+'apply', json={'confirmed': True, 'choices': choices})
    assert result.status_code == 409
    assert not library.get('/api/intake/history').json()
    assert not library.get('/api/collections').json()
    assert all(not p['collection'] for p in library.get('/api/papers').json())
