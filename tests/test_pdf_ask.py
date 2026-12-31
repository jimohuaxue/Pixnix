"""Questions start with original PDF pages, even for imported bilingual manuscripts."""

import pymupdf
import pytest
from fastapi.testclient import TestClient

from pixnix import ai
from pixnix.app import create_app
from pixnix.files import attach
from pixnix.store import Shelf


@pytest.fixture
def pdf(tmp_path, monkeypatch):
    calls = []

    def answer(cfg, messages, limit):
        calls.append(messages)
        return 'The coupling ratio is specified [第 2 页].'

    monkeypatch.setattr(ai, 'complete', answer)
    with pymupdf.open() as doc:
        for s in ['Unrelated first-page passage.', 'Coupling ratio of the waveguide is 50:50.', 'Noise in the phase shifter.', '']:
            doc.new_page().insert_text((55, 90), s)
        raw = doc.tobytes()
    with TestClient(create_app(tmp_path), base_url='http://localhost:7331', headers={'X-Pixnix': '1'}) as c:
        shelf = Shelf(tmp_path)
        with shelf.db(True) as db:
            pid = shelf.save(db, {'title': 'My optics paper'})['id']
            did = attach(db, pid, 'main', 'paper.pdf', raw, {'pages': 4, 'blocks': [
                {'id':'a', 'kind':'text', 'en':'Edited unrelated transcription', 'zh':'错误译文'},
            ]})
        cfg = {'mode':'api', 'model':'reader', 'base':'https://example.org/v1'}
        c.put('/api/settings', json=cfg).raise_for_status()
        yield c, pid, {'doc':did, 'page':2, 'scope':'page', 'question':'What ratio?', **cfg}, calls


def test_pdf_page_question_does_not_require_reflow_or_include_other_pages(pdf):
    c, pid, request, calls = pdf
    res = c.post('/api/ask-pdf', json=request)
    assert res.status_code == 200, res.text
    turn = res.json()
    assert turn['page'] == 2 and turn['scope'] == 'page'
    assert [s['page'] for s in turn['pdfSources']] == [2]
    assert 'Coupling ratio' in turn['pdfSources'][0]['snippet']
    assert '50:50' in calls[0][-1]['content']
    assert all(x not in str(calls) for x in ('Unrelated', 'Edited', '错误译文', 'Noise'))
    assert c.get('/api/papers/'+pid).json()['chats'] == [turn]


def test_pdf_paper_retrieval_and_selection_do_not_leak_across_scopes(pdf):
    c, _, req, calls = pdf
    turn = c.post('/api/ask-pdf', json={**req, 'page':1, 'scope':'paper'}).raise_for_status().json()
    assert {s['page'] for s in turn['pdfSources']} == {1,2,3}
    assert turn['partial'] and '[第 2 页]' in calls[0][-1]['content']
    assert '50:50' in str(calls[0]) and 'Edited' not in str(calls[0])
    quote = 'Coupling ratio'
    selection = {**req, 'scope':'selection', 'quote':quote, 'question':'Translate'}
    turn = c.post('/api/ask-pdf', json=selection).raise_for_status().json()
    assert turn['quote'] == quote and turn['pdfSources'] == [{'page':2, 'snippet':quote}]
    assert quote in str(calls[-1]) and '50:50' not in str(calls[-1])
    assert c.post('/api/ask-pdf', json={**req, 'page':4}).status_code == 400
    assert c.post('/api/ask-pdf', json={**req, 'page':5}).status_code == 404
    assert c.post('/api/ask-pdf', json={**req, 'model':'other'}).status_code == 409
    assert len(calls) == 2


def test_pdf_visual_question_only_sends_confirmed_crop(pdf):
    import base64
    import io

    from PIL import Image

    c, pid, req, calls = pdf
    data = {**req, 'scope':'image', 'region':[0.1,0.1,0.6,0.35]}
    assert c.post('/api/ask-pdf', json={**data,'mode':'local'}).status_code == 409
    cfg = {'mode':'api', 'model':'vision', 'base':'https://example.org/v1'}
    c.put('/api/settings', json=cfg).raise_for_status()
    assert c.post('/api/ask-pdf', json=data).status_code == 409
    data.update(cfg)
    assert c.post('/api/ask-pdf', json={**data, 'region':[0,0,0,0]}).is_error
    assert not calls
    turn = c.post('/api/ask-pdf', json=data).raise_for_status().json()
    assert turn['region'] == data['region'] and turn['page'] == 2
    text, image = calls[-1][-1]['content']
    assert '50:50' not in str(text) and '第 2 页' in str(text)
    raw = base64.b64decode(image['image_url']['url'].split(',')[1])
    with Image.open(io.BytesIO(raw)) as im:
        assert im.height == 600 and im.width < 1000
    assert 'base64' not in c.get('/api/papers/'+pid).text
