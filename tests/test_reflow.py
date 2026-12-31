"""A reader overlay must leave extracted text, selection offsets and originals intact."""
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from pixnix.app import create_app


@pytest.fixture
def library(tmp_path):
    with TestClient(create_app(tmp_path), base_url='http://localhost:7331', headers={'X-Pixnix':'1'}) as c:
        yield c


def test_layout_rejects_non_pdf_and_missing_docs(library):
    p = library.post('/api/files', files={'file': ('memo.txt', 'Optics')}).raise_for_status().json()
    for did in (p['docs'][0]['id'], 'unknown'):
        assert library.get(f'/api/docs/{did}/layout').status_code == 404
        assert library.get(f'/api/docs/{did}/crop/figure/0').status_code == 404


def test_optical_layout_readback_preserves_blocks(library):
    pdf = Path('qa/optics/PMC11146662.pdf')
    if not pdf.is_file():
        pytest.skip('Optional optics sample')
    raw = pdf.read_bytes()
    p = library.post('/api/files', files={'file': (pdf.name, raw)}).raise_for_status().json()
    url = '/api/docs/' + p['docs'][0]['id']
    paper = '/api/papers/' + p['id']
    blocks = library.get(paper).json()['docs'][0]['blocks']
    text = next(b for b in blocks if b.get('page') == 3 and 'ABCD law' in b['en'])
    library.post(url+'/notes', json={'block':text['id'], 'text':'test note'}).raise_for_status()
    before = library.get(paper).json()
    overlay = library.get(url+'/layout').raise_for_status().json()
    assert sorted(overlay['order']) == sorted(b['id'] for b in blocks)
    assert overlay == library.get(url+'/layout').json()
    assert any(x['number'] == '1' and x['page'] == 3 for x in overlay['equations'])
    assert any(x['page'] == 3 for x in overlay['figures'])
    for kind in ['figure', 'equation']:
        idx = next(i for i, x in enumerate(overlay[kind+'s']) if x['page'] == 3)
        image = library.get(f'{url}/crop/{kind}/{idx}').raise_for_status()
        with Image.open(BytesIO(image.content)) as picture:
            assert picture.format == 'PNG' and picture.width > 50 and picture.height > 10
        assert library.get(f'{url}/crop/{kind}/-1').status_code == 404
    assert library.get(paper).json() == before
    assert library.get(url+'/file').content == raw
    library.delete(paper).raise_for_status()
    assert library.get(url+'/layout').status_code == 404
    assert library.get(url+'/crop/figure/0').status_code == 404
