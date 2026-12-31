"""Exercise the library workbench against a private disposable shelf."""
import pymupdf
import pytest
from fastapi.testclient import TestClient

from pixnix.app import create_app


@pytest.fixture
def api(tmp_path):
    with TestClient(create_app(tmp_path), base_url='http://localhost:7331',
                    headers={'X-Pixnix': '1'}) as c:
        yield c


def pdf(title='Silicon circuits', doi='10.1234/Mesh'):
    with pymupdf.open() as doc:
        doc.set_metadata({'title': title, 'author': 'Test Author', 'subject': doi})
        doc.new_page().insert_text((60, 100), 'A photonic device with a tunable coupler.')
        return doc.tobytes()


def add(c, title, **other):
    return c.post('/api/papers', json={'title': title, **other}).raise_for_status().json()


def preview(c, data):
    return c.post('/api/intake/preview', files={'file': ('paper.pdf', data)}).raise_for_status().json()


def test_matching_is_read_only_and_confirmation_rechecks(api):
    p = add(api, 'My corrected title', doi='10.1234/mesh', authors='Corrected', tags=['保留'])
    raw = pdf()
    plan = preview(api, raw)
    candidate, = plan['candidates']
    assert candidate['id'] == p['id'] and candidate['strong'] and not candidate['hasMain']
    assert api.get('/api/papers').json() == [p]
    form = {'action':'attach', 'pid':p['id'], 'expectedDoi':p['doi'], 'expectedTitle':p['title'],
            'digest':plan['digest']}

    def submit(content):
        return api.post('/api/intake/confirm', data=form, files={'file': ('paper.pdf', content)})

    assert submit(pdf('Different bytes')).status_code == 409
    api.patch('/api/papers/'+p['id'], json={'title': 'Edited'}).raise_for_status()
    assert submit(raw).status_code == 409
    form['expectedTitle'] = 'Edited'
    saved = submit(raw).raise_for_status().json()
    assert saved['id'] == p['id'] and saved['authors'] == 'Corrected' and saved['tags'] == ['保留']
    assert submit(raw).status_code == 409
    assert preview(api, raw)['candidates'][0]['exactFile']
    assert len(api.get('/api/papers').json()) == 1
    change, = api.get('/api/intake/history').json()
    assert change['kind'] == 'attach'
    api.post('/api/intake/undo/'+change['id']).raise_for_status()
    assert not api.get('/api/papers').json()[0]['docs']
    assert submit(raw).is_success
    did = api.get('/api/papers').json()[0]['docs'][0]['id']
    b = api.get('/api/papers/'+p['id']).json()['docs'][0]['blocks'][0]
    api.post(f'/api/docs/{did}/notes', json={'block': b['id'], 'text': 'Do not delete'}).raise_for_status()
    change, = api.get('/api/intake/history').json()
    assert api.post('/api/intake/undo/'+change['id']).status_code == 409
    assert api.get(f'/api/docs/{did}/file').content == raw


def test_enrichment_and_undo_never_replace_manual_fields(api):
    p = add(api, 'Photonic circuits', doi='10.5555/test', authors='Original')
    url = '/api/intake/enrich'
    body = {'pid':p['id'], 'doi':p['doi'], 'fields':{'year':'2024', 'journal':'Science'}}
    assert api.post(url, json={**body, 'doi': '10.5555/other'}).status_code == 409
    assert api.post(url, json={**body, 'fields': {'favorite': 'true'}}).is_error
    assert api.post(url, json={**body, 'fields': {'authors': 'Other'}}).status_code == 409
    response = api.post(url, json=body).raise_for_status().json()
    assert response['year'] == '2024' and response['authors'] == 'Original'
    edit, = api.get('/api/intake/history').json()
    api.patch('/api/papers/'+p['id'], json={'journal': 'Manual'}).raise_for_status()
    assert api.post('/api/intake/undo/'+edit['id']).status_code == 409
    api.patch('/api/papers/'+p['id'], json={'journal': 'Science'}).raise_for_status()
    api.post('/api/intake/undo/'+edit['id']).raise_for_status()
    assert api.get('/api/papers').json() == [p]


def test_intake_doi_conflict_and_trashed_fingerprint(api):
    p = add(api, 'Silicon circuits', doi='10.5555/other')
    raw = pdf()
    plan = preview(api, raw)
    assert plan['candidates'][0]['conflict']
    form = {'action':'attach', 'digest':plan['digest'], 'pid':p['id'], 'expectedTitle':p['title'],
            'expectedDoi':p['doi']}
    files = {'file': ('study.pdf', raw)}
    assert api.post('/api/intake/confirm', data=form, files=files).status_code == 409
    raw = pdf('Another study')
    form = {'action': 'create', 'digest': preview(api, raw)['digest'], 'collection': '测试', 'tags': '待看'}
    files = {'file': ('study.pdf', raw)}
    saved = api.post('/api/intake/confirm', data=form, files=files).raise_for_status().json()
    assert saved['collection'] == '测试' and saved['tags'] == ['待看']
    api.delete('/api/papers/'+saved['id']).raise_for_status()
    hit = preview(api, raw)['candidates'][0]
    assert hit['trashed'] and hit['exactFile']
    assert api.post('/api/intake/confirm', data=form, files=files).status_code == 409
    did = saved['docs'][0]['id']
    assert api.get(f'/api/docs/{did}/file').status_code == 404
    assert api.get(f'/api/docs/{did}/layout').status_code == 404
    assert api.get('/api/find', params={'q':'tunable coupler'}).json() == []
    assert api.get('/api/papers/'+saved['id']+'/notebook').status_code == 404
    api.post('/api/trash/'+saved['id']+'/restore').raise_for_status()
    assert api.get(f'/api/docs/{did}/file').content == raw
    assert api.get('/api/find', params={'q':'tunable coupler'}).json() == [saved['id']]
    assert api.get('/api/find', params={'q':'"kind":'}).json() == []


def test_manual_attachment_cannot_bypass_pdf_conflicts_and_has_undo(api):
    other = add(api, 'Wrong paper', doi='10.4444/wrong')
    raw = pdf()
    files = {'file': ('the-paper.pdf', raw)}
    assert api.post('/api/files', data={'pid':other['id']}, files=files).status_code == 409
    paper = add(api, 'Correct paper', doi='10.1234/mesh')
    api.post('/api/files', data={'pid':paper['id']}, files=files).raise_for_status()
    entry, = api.get('/api/intake/history').json()
    assert entry['pid'] == paper['id'] and entry['kind'] == 'attach'
    api.post('/api/intake/undo/'+entry['id']).raise_for_status()
    assert not api.get('/api/papers/'+paper['id']).json()['docs']


def test_enrich_abstract_undo_keeps_existing_year_and_other_fields(api):
    paper = add(api, 'Experimental results', year='2024', doi='10.5555/abs')
    response = api.post('/api/intake/enrich',json={'pid':paper['id'], 'doi':paper['doi'],
                        'fields':{'published':'2024-04-01', 'abstract':'Sample abstract'}})
    assert response.is_success
    change, = api.get('/api/intake/history').json()
    assert 'year' not in change['fields']
    api.post('/api/intake/undo/'+change['id']).raise_for_status()
    assert api.get('/api/papers').json() == [paper]


def test_pdf_first_bib_later_suggests_only_missing_fields(api):
    p = api.post('/api/files', files={'file': ('chip.pdf', pdf())}).raise_for_status().json()
    data = b'@article{mesh,title={Silicon circuits},year={2025},author={X, Y},doi={10.1234/MESH},journal={Workshop}}'
    result = api.post('/api/import', files={'file': ('refs.bib', data)}).raise_for_status().json()
    assert result['skipped'] == 1 and result['ids'] == []
    offer, = result['suggestions']
    assert offer['pid'] == p['id'] and offer['fields'] == {'journal': 'Workshop', 'year': '2025'}
    assert api.get('/api/papers').json() == [p]
    enriched = api.post('/api/intake/enrich', json=offer).raise_for_status().json()
    assert enriched['docs'] == p['docs'] and enriched['authors'] == 'Test Author'
    change, = api.get('/api/intake/history').json()
    api.post('/api/intake/undo/'+change['id']).raise_for_status()
    assert api.get('/api/papers').json() == [p]
    api.delete('/api/papers/'+p['id']).raise_for_status()
    assert not api.post('/api/import', files={'file': ('refs.bib', data)}).json()['suggestions']


def test_divergent_titles_not_eligible_for_bulk_association(api):
    add(api, 'An overview of the evolution of integrated photonics', doi='10.1234/mesh')
    hit, = preview(api, pdf('A clinical trial of a new medical device'))['candidates']
    assert not hit['strong'] and '核对' in hit['reason']
