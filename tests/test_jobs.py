"""Document workers are independent of browser lifetime. No live inference."""
import threading
import time

import pytest
from fastapi.testclient import TestClient

from pixnix import ai
from pixnix.app import create_app

CFG = {'mode': 'api', 'model': 'reader', 'base': 'https://model.example/v1'}
ARGS = {'base_url': 'http://localhost:7331', 'headers': {'X-Pixnix': '1'}}


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path), **ARGS) as c:
        c.put('/api/settings', json=CFG).raise_for_status()
        yield c


def upload(c, title):
    body = f'# {title}\n\nFirst optical paragraph.\n\nSecond optical paragraph.\n\n## References\n\n[1] A citation.'
    paper = c.post('/api/files', files={'file': ('article.md', body)}).raise_for_status().json()
    return paper['id'], paper['docs'][0]['id']


def start(c, doc, kind='translate', **settings):
    return c.post('/api/jobs', json={**CFG, 'doc': doc, 'kind': kind, **settings})


def wait_state(c, doc, state):
    end = time.monotonic() + 6
    while time.monotonic() < end:
        jobs = c.get('/api/jobs').raise_for_status().json()
        for job in jobs:
            if job['doc'] == doc and job['state'] == state:
                return job
        time.sleep(.03)
    pytest.fail(f'Expected {state}, got {jobs}')


def test_typeset_job_uses_selected_text_model_and_preserves_paper(client, monkeypatch):
    import pymupdf

    with pymupdf.open() as pdf:
        sheet = pdf.new_page(width=600, height=800)
        sheet.insert_text((55, 60), 'The first expression is:')
        sheet.insert_text((155, 75), 'x = a + b')
        sheet.insert_text((500, 75), '(1)')
        sheet.insert_text((155, 145), 'y = a - b')
        sheet.insert_text((500, 145), '(2)')
        raw = pdf.tobytes()
    paper = client.post('/api/files', files={'file': ('algebra.pdf', raw)}).json()
    did = paper['docs'][0]['id']
    url = f'/api/docs/{did}'
    before = client.get('/api/papers/' + paper['id']).json()
    first, second = client.get(url + '/layout').json()['equations']
    calls = []

    def infer(cfg, messages, limit):
        calls.append(cfg.model)
        content = messages[-1]['content']
        assert isinstance(content, str) and 'x = a + b' in content
        assert 'y = a - b' not in content and 'data:image' not in content
        return r'$$x=a+b$$'

    monkeypatch.setattr(ai, 'complete', infer)
    assert start(client, did, 'typeset', model='changed').status_code == 409
    manual = client.post(url + '/formulas', json={
        'page': 1, 'region': second['region'], 'model': 'manual', 'text': r'$$y=a-b\tag{2}$$',
    }).raise_for_status().json()
    job = start(client, did, 'typeset').raise_for_status().json()
    assert job['total'] == 1
    assert wait_state(client, did, 'done')['done'] == 1
    saved, result = client.get(url + '/formulas').json()
    assert saved == manual and result['review'] == 1
    assert result['region'] == first['region'] and result['model'] == CFG['model']
    assert result['text'] == r'$$x=a+b\tag{1}$$'
    assert start(client, did, 'typeset').status_code == 400
    assert calls == [CFG['model']]
    assert before == client.get('/api/papers/' + paper['id']).json()
    assert client.get(url + '/file').content == raw


def test_typeset_one_then_resume_skips_translated_and_invalid_output(client, monkeypatch):
    import pymupdf

    with pymupdf.open() as pdf:
        sheet = pdf.new_page(width=600, height=800)
        for i in range(1, 4):
            sheet.insert_text((150, 70*i), f'x = {i}')
            sheet.insert_text((500, 70*i), f'({i})')
        p = client.post('/api/files', files={'file': ('three.pdf', pdf.tobytes())}).json()
    did = p['docs'][0]['id']
    url = f'/api/docs/{did}/formulas'
    calls = []
    def infer(cfg, messages, limit):
        calls.append(messages[-1]['content'])
        return [r'$$x=1\tag{1}$$', 'NO_FORMULA', r'$$x=3$$', r'$$x=2$$'][len(calls)-1]
    monkeypatch.setattr(ai, 'complete', infer)
    client.post('/api/translate', json={**CFG, 'doc':did, 'block':'b-1'}).raise_for_status()
    assert start(client, did, 'typeset', equation=0).status_code == 400
    assert start(client, did, 'typeset', equation=12).is_error
    assert start(client, did, 'typeset', equation=1).raise_for_status().json()['total'] == 1
    assert wait_state(client, did, 'failed')['done'] == 0 and not client.get(url).json()
    start(client, did, 'typeset', equation=2).raise_for_status()
    assert wait_state(client, did, 'done')['total'] == 1
    start(client, did, 'typeset').raise_for_status()
    assert wait_state(client, did, 'done')['total'] == 1
    assert [r['text'] for r in client.get(url).json()] == [r'$$x=3\tag{3}$$', r'$$x=2\tag{2}$$']
    assert len(calls) == 4


def test_typeset_does_not_resend_an_untagged_manual_selection(client, monkeypatch):
    import pymupdf

    monkeypatch.setattr(ai, 'complete', lambda *args: 'NO_FORMULA')
    with pymupdf.open() as pdf:
        sheet = pdf.new_page(width=600, height=800)
        for i in (1, 2):
            sheet.insert_text((150, 100*i), f'x = {i}')
            sheet.insert_text((500, 100*i), f'({i})')
        p = client.post('/api/files', files={'file': ('manual.pdf', pdf.tobytes())}).json()
    did = p['docs'][0]['id']
    client.post(f'/api/docs/{did}/formulas', json={
        'page': 1, 'region': [.1, .08, .9, .16], 'model': 'manual', 'text': '$$x=1$$',
    }).raise_for_status()
    assert start(client, did, 'typeset', equation=0).status_code == 400


def test_typeset_batch_skips_ambiguous_output_and_finishes_other_equations(client, monkeypatch):
    import pymupdf

    with pymupdf.open() as pdf:
        sheet = pdf.new_page(width=600, height=800)
        for i in range(1, 4):
            sheet.insert_text((150, 70*i), f'x = {i}')
            sheet.insert_text((500, 70*i), f'({i})')
        p = client.post('/api/files', files={'file': ('unclear.pdf', pdf.tobytes())}).json()
    did = p['docs'][0]['id']
    replies = iter(['NO_FORMULA', '$$x=2$$', '$$x=3$$'])
    monkeypatch.setattr(ai, 'complete', lambda *args: next(replies))
    start(client, did, 'typeset').raise_for_status()
    job = wait_state(client, did, 'failed')
    assert job['done'] == 2 and '第 1 页' in job['error']
    assert len(client.get(f'/api/docs/{did}/formulas').json()) == 2
    monkeypatch.setattr(ai, 'complete', lambda *args: '$$x=1$$')
    assert start(client, did, 'typeset').raise_for_status().json()['total'] == 1
    assert wait_state(client, did, 'done')['done'] == 1


def test_typeset_single_line_does_not_feed_coordinates_as_operands(client, monkeypatch):
    import pymupdf

    with pymupdf.open() as pdf:
        sheet = pdf.new_page(width=600, height=800)
        sheet.insert_text((140, 100), 'x = a + b')
        sheet.insert_text((500, 100), '(1)')
        p = client.post('/api/files', files={'file': ('line.pdf', pdf.tobytes())}).json()
    calls = []
    def infer(cfg, messages, limit):
        calls.append(messages[-1]['content'])
        return '$$x = a + b$$'
    monkeypatch.setattr(ai, 'complete', infer)
    did = p['docs'][0]['id']
    start(client, did, 'typeset').raise_for_status()
    wait_state(client, did, 'done')
    assert calls == ['x = a + b']


def test_scan_reviews_resume_empty_pages_and_preserve_manual(client, monkeypatch):
    import pymupdf

    with pymupdf.open() as pdf:
        for n in range(3):
            pdf.new_page().insert_text((40, 50), f'Optical page {n+1}')
        p = client.post('/api/files', files={'file': ('note.pdf', pdf.tobytes())}).raise_for_status().json()
    did = p['docs'][0]['id']
    url = f'/api/docs/{did}/formulas'
    manual = client.post(url, json={'model':'manual', 'page':1, 'text':'$$x$$'}).raise_for_status().json()
    calls = []

    def infer(cfg, messages, limit):
        calls.append(cfg.model)
        assert messages[-1]['content'][-1]['image_url']['url'].startswith('data:image/png;')
        if len(calls) == 2:
            raise ValueError('network unavailable')
        return 'NO_FORMULA' if len(calls) == 1 else r'$$a^2\tag{4}$$'

    monkeypatch.setattr(ai, 'complete', infer)
    start(client, did, 'scan').raise_for_status()
    assert wait_state(client, did, 'failed')['done'] == 1
    start(client, did, 'scan').raise_for_status()
    assert wait_state(client, did, 'done')['total'] == 1
    assert calls == ['reader'] * 3
    original, pending = client.get(url).json()
    assert original == manual and pending['review'] and pending['page'] == 3
    assert start(client, did, 'scan').status_code == 400
    client.patch(url+'/'+pending['id'], json={'text':r'$$a^3\tag{4}$$'}).raise_for_status()
    result = client.get(url).json()[-1]
    assert not result['review'] and 'a^3' in result['text']
    client.delete(url+'/'+result['id']).raise_for_status()
    assert client.get(url).json() == [manual]


def test_reopen_does_not_restart_inference(client, tmp_path, monkeypatch):
    import sqlite3

    _, doc = upload(client, 'Interruption')
    with sqlite3.connect(tmp_path / 'library.sqlite3') as db:
        db.execute("INSERT INTO jobs(id,doc,kind,model,state,total,created) "
                   "VALUES('old',?,'translate','reader','running',4,0)", (doc,))
    calls = []
    monkeypatch.setattr(ai, 'complete', lambda *a: calls.append(1))
    with TestClient(create_app(tmp_path), **ARGS) as restarted:
        job = wait_state(restarted, doc, 'stopped')
        assert job['done'] == 0 and '中断' in job['error']
    assert not calls


def test_queue_stops_if_endpoint_changes(client, monkeypatch):
    _, doc = upload(client, 'Optical mesh')
    calls = []

    def changed(cfg, messages, limit):
        calls.append(cfg.model)
        client.put('/api/settings', json={**CFG, 'model': 'replacement'}).raise_for_status()
        return '光学网格'

    monkeypatch.setattr(ai, 'complete', changed)
    start(client, doc).raise_for_status()
    job = wait_state(client, doc, 'failed')
    assert calls == ['reader'] and job['done'] == 1 and '模型' in job['error']
    assert CFG['base'] not in str(job)


def test_queue_cancel_resume_and_isolate(client, monkeypatch):
    c = client
    pid, first = upload(c, 'First paper')
    _, second = upload(c, 'Second paper')
    entered, release = threading.Event(), threading.Event()
    calls = []

    def answer(cfg, messages, limit):
        calls.append((cfg.model, messages[-1]['content']))
        entered.set()
        assert release.wait(5)
        return '译文 ' + messages[-1]['content']

    monkeypatch.setattr(ai, 'complete', answer)
    assert start(c, first, model='changed').status_code == 409
    try:
        job = start(c, first).raise_for_status().json()
        assert entered.wait(3)
        assert start(c, first).status_code == 409
        other = start(c, second).raise_for_status().json()
        wait_state(c, second, 'queued')
        c.post('/api/jobs/' + other['id'] + '/stop', json={}).raise_for_status()
        c.post('/api/jobs/' + job['id'] + '/stop', json={}).raise_for_status()
    finally:
        release.set()
    paused = wait_state(c, first, 'stopped')
    assert paused['done'] == 1 and len(calls) == 1
    wait_state(c, second, 'stopped')
    start(c, first).raise_for_status()
    complete = wait_state(c, first, 'done')
    assert complete['done'] == complete['total'] > 0
    blocks = c.get('/api/papers/'+pid).json()['docs'][0]['blocks']
    assert all(b['zh'].startswith('译文') for b in blocks if b['kind'] != 'reference' and b['en'])
    assert all(not b['zh'] for b in blocks if b['kind'] == 'reference')
    assert len(calls) == len(set(calls)) and all(model == 'reader' for model, _ in calls)
    assert start(c, first).status_code == 400
    assert not c.get('/api/docs/'+second+'/translations').json()
    c.delete('/api/papers/'+pid).raise_for_status()
    assert all(j['doc'] != first for j in c.get('/api/jobs').json())
