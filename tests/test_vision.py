import base64
from io import BytesIO

import httpx
import pymupdf
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from pixnix.app import create_app


@pytest.fixture
def paper(tmp_path):
    with TestClient(create_app(tmp_path),base_url='http://localhost:7331',headers={'X-Pixnix':'1'}) as c:
        with pymupdf.open() as pdf:
            p=pdf.new_page(width=500,height=800)
            p.insert_text((12,50),'First page',fontsize=24)
            p.insert_text((32,130),'E=mc2')
            pdf.new_page(width=500,height=800)
            book=c.post('/api/files',files={'file':('study.pdf',pdf.tobytes())}).raise_for_status().json()
        did=book['docs'][0]['id']
        cfg={'mode':'api','model':'TestVision','base':'http://127.0.0.1:8000/v1','context':8192}
        yield c, book, {'doc':did,'page':1,'model':cfg['model'],'base':cfg['base'],'region':[0,0,0.5,0.25]},cfg


def test_image_request_and_safe_commit(paper,monkeypatch):
    c,book,request,cfg=paper
    doc=request['doc']
    url=f'/api/docs/{doc}/formulas'
    before=c.get('/api/papers/'+book['id']).json()
    assert c.post('/api/vision',json=request).status_code==400
    c.put('/api/settings',json=cfg).raise_for_status()
    seen=[]
    def post(endpoint,**kw):
        assert endpoint==cfg['base']+'/chat/completions'
        assert not kw['trust_env'] and not kw['follow_redirects']
        content=kw['json']['messages'][-1]['content']
        image=content[-1]['image_url']['url']
        assert image.startswith('data:image/png;base64,')
        with Image.open(BytesIO(base64.b64decode(image.split(',')[1]))) as rendered:
            seen.append(rendered.size)
        return httpx.Response(200,request=httpx.Request('POST',endpoint),json={'choices':[{'message':{'content':r'$$E=mc^2$$'}}]})
    monkeypatch.setattr(httpx,'post',post)
    for bad in [{'page':0},{'page':3},{'region':[.2,.4,.3,1.1]},{'region':[0,0,0,0]},{'doc':'missing'},{'model':'Changed'},{'base':'https://other.invalid'}]:
        assert c.post('/api/vision',json={**request,**bad}).is_error
    assert not seen
    result=c.post('/api/vision',json=request).raise_for_status().json()
    assert result['text']=='$$E=mc^2$$' and result['model']=='TestVision'
    assert len(seen)==1 and abs(seen[0][0]/seen[0][1]-1.25)<0.02
    assert c.get(url).json()==[]
    item=c.post(url,json={**result,'page':1,'region':request['region']}).raise_for_status().json()
    assert c.get(url).json()==[item]
    assert c.get('/api/find',params={'q':'mc^2'}).json()==[book['id']]
    assert before==c.get('/api/papers/'+book['id']).json()
    assert c.post(url,json={**item,'page':99}).is_error
    assert c.delete(url+'/'+item['id']).is_success
    assert c.get(url).json()==[]


@pytest.mark.parametrize('broken', [r'$$x\]', r'\[x$$', '$$$$', '$$x$$\n$$y', '$$x$$ extra'])
def test_formula_delimiters_must_match(broken):
    from pixnix.vision import parse

    with pytest.raises(ValueError):
        parse(broken)


def test_matrix_spacing_survives_save_and_restore(paper, tmp_path):
    c, book, request, _ = paper
    url = f"/api/docs/{request['doc']}/formulas"
    matrix = r'\begin{pmatrix}a & b \\[2pt] c & d\end{pmatrix}'
    saved = c.post(url, json={**request, 'text': r'\[' + matrix + r'\]'})
    assert saved.is_success, saved.text
    assert saved.json()['text'] == '$$' + matrix + '$$'
    restored = tmp_path / 'restored'
    restored.mkdir()
    (restored / 'library.sqlite3').write_bytes(c.get('/api/backup').raise_for_status().content)
    with TestClient(create_app(restored), base_url='http://localhost:7332', headers={'X-Pixnix':'1'}) as second:
        assert second.get(url).json() == [saved.json()]
        assert second.get('/api/find', params={'q': matrix}).json() == [book['id']]
        second.delete('/api/papers/' + book['id']).raise_for_status()
        assert second.get(url).json() == []
    assert c.get(url).json() == [saved.json()]


def test_refusal_and_no_formula(paper,monkeypatch):
    c,_,req,cfg=paper
    c.put('/api/settings',json=cfg).raise_for_status()
    for content in ['NO_FORMULA', 'This is a comment without an equation.']:
        def reply(url, text=content, **kw):
            return httpx.Response(200,request=httpx.Request('POST',url),json={'choices':[{'message':{'content':text}}]})
        monkeypatch.setattr(httpx,'post',reply)
        r=c.post('/api/vision',json=req)
        assert r.status_code==400 and '公式' in r.text
