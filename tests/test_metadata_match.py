"""Only real, reviewed candidates may be brought back to the metadata form."""
import json

import pytest

from pixnix import ai, discovery
from tests.test_evidence import client, paper

PREVIEW = '/api/metadata-match/preview'
PICK = '/api/metadata-match/pick'
API = {'mode': 'api', 'model': 'reader', 'base': 'https://model.example/v1'}
APPROVED = {**API, 'confirmed': True}


@pytest.fixture
def api(tmp_path):
    with client(tmp_path) as c:
        c.put('/api/settings', json=API).raise_for_status()
        yield c


def test_journal_uses_only_catalog_and_does_not_write(api, monkeypatch):
    calls = []
    monkeypatch.setattr(discovery, 'search', lambda *_: pytest.fail('Unexpected Crossref request'))
    monkeypatch.setattr(ai, 'complete', lambda cfg, msgs, limit: calls.append(msgs) or '1')
    p = paper(api, 'Unpublished manuscript', journal='Nat. Photonics', authors='Private author',
              abstract='Never send this abstract', tags=['Private tag'])
    body = {'source': 'catalog', 'current': {'journal': p['journal']}}
    preview = api.post(PREVIEW, json=body).raise_for_status().json()
    assert not calls
    assert preview['candidates'][0]['fields'] == {'journal': 'Nature Photonics'}
    assert preview['input']['current'] == {'journal': 'Nat. Photonics'}
    args = {**APPROVED, 'ticket': preview['ticket']}
    for change in ({'ticket': 'missing'}, {'mode': 'local'}, {'model': 'unknown'}, {'current': p}):
        assert api.post(PICK, json={**args, **change}).is_error
    assert not calls
    assert api.post(PICK, json=args).raise_for_status().json()['choice'] == 1
    assert len(calls) == 1 and json.loads(calls[0][-1]['content']) == preview['input']
    assert not any(s in str(calls) for s in ['Private', 'Unpublished', 'abstract', p['id'], '38.1'])
    assert api.get('/api/papers').json() == [p]
    assert api.get('/api/intake/history').json() == []


def test_catalog_no_false_prefix_and_ai_abstains(api, monkeypatch):
    for alias, expected in [('Nat. Photonics', 'Nature Photonics'), ('Phys. Rev. Lett.', 'Physical Review Letters'),
                            ('Opt. Express', 'Optics Express'), ('PRL', 'Physical Review Letters')]:
        response = api.post(PREVIEW, json={'source': 'catalog', 'current': {'journal': alias}}).json()
        assert [x['fields']['journal'] for x in response['candidates']] == [expected]
    for bad in ('Science', 'Unrelated Photonics', 'Optics', 'Nat'):
        response = api.post(PREVIEW, json={'source': 'catalog', 'current': {'journal': bad}}).json()
        assert not response.get('ticket') and not response.get('candidates')
    result = api.post(PREVIEW, json={'source': 'catalog', 'current': {'journal': 'PRL'}}).json()
    for answer in ['2', '-1', '1 or 2', '{"choice":1,"doi":"10.5555/made-up"}']:
        monkeypatch.setattr(ai, 'complete', lambda *_, choice=answer: choice)
        assert api.post(PICK, json={**APPROVED, 'ticket':result['ticket']}).status_code == 422
    monkeypatch.setattr(ai, 'complete', lambda *_: '0')
    assert api.post(PICK, json={**APPROVED, 'ticket':result['ticket']}).json() == {'choice':0}


def test_crossref_uses_whitelist_and_rejects_incompatible_papers(api, monkeypatch):
    calls, sent = [], []
    current = {'title': 'Reliable programmable photonic networks', 'authors':'Jane Chen', 'year':'2022'}
    row = {**current, 'doi':'10.1234/real', 'journal':'Optica', 'itemType':'journal', 'issue':'9',
           'volume':'5', 'abstract':'Private abstract', 'impactFactor':'999', 'tags':['Private tag']}

    def query(q, limit=12):
        calls.append(q)
        return [{**row,'title':'Unrelated article', 'doi':'10.1234/wrong'}, row,
                {**row,'doi':'10.1234/other', 'authors':'Peter Smith'},
                {**row,'doi':'10.1234/old', 'year':'1990'}]

    monkeypatch.setattr(discovery, 'search', query)
    monkeypatch.setattr(ai, 'complete', lambda cfg,msgs,limit: sent.append(msgs) or '1')
    assert api.post(PREVIEW, json={'source':'title','current':current}).is_error
    assert not calls
    args = {'source':'title','current':current,'confirmed':True}
    result = api.post(PREVIEW, json=args).raise_for_status().json()
    candidate, = result['candidates']
    assert candidate['fields']['doi'] == row['doi'] and candidate['fields']['issue'] == '9'
    assert '999' not in str(result) and 'Private' not in str(result)
    assert result['blocked'] == 3 and calls == [current['title']] and not sent
    assert api.post(PICK, json={**APPROVED, 'ticket':result['ticket']}).json()['choice'] == 1
    assert 'wrong' not in str(sent) and 'Private' not in str(sent)
    doi = {**current, 'doi':'https://doi.org/10.1234/REAL'}
    result = api.post(PREVIEW, json={**args, 'current':doi, 'source':'doi'}).raise_for_status().json()
    assert calls[-1] == '10.1234/real' and len(result['candidates']) == 1
    result = api.post(PREVIEW, json={**args,'current':{**doi,'doi':'10.1234/wrong'},'source':'doi'}).json()
    assert not result['ticket'] and not result['candidates']
    assert not api.get('/api/papers').json()


def test_api_refuses_without_approval_and_model_change(api, monkeypatch):
    cfg={'mode':'api', 'base':'https://example.org/v1', 'model':'test'}
    api.put('/api/settings', json=cfg).raise_for_status()
    result=api.post(PREVIEW, json={'source':'catalog','current':{'journal':'PRL'}}).json()
    calls=[]
    monkeypatch.setattr(ai,'complete',lambda *_: calls.append(1) or '1')
    args={**cfg,'ticket':result['ticket']}
    assert api.post(PICK, json=args).is_error
    assert api.post(PICK, json={**args,'confirmed':True,'base':'https://other.example'}).is_error
    assert not calls
    assert api.post(PICK, json={**args,'confirmed':True}).json() == {'choice':1} and len(calls)==1


def test_review_or_correction_not_original_and_exact_edition_first(api, monkeypatch):
    title = 'The state of OA: a large-scale analysis of the prevalence and impact of Open Access articles'
    current = {'title':title, 'year':'2018', 'itemType':'journal'}
    candidates = [
        {**current,'title':'Correction: '+title, 'doi':'10.1234/erratum'},
        {**current,'title':'Peer Review #1 of '+title, 'doi':'10.1234/review'},
        {**current,'itemType':'preprint','year':'2017','doi':'10.1234/early'},
        {**current,'doi':'10.1234/real'},
    ]
    monkeypatch.setattr(discovery, 'search', lambda *a, **k: candidates)
    result = api.post(PREVIEW, json={'source':'title','current':current,'confirmed':True}).json()
    assert [p['fields']['doi'] for p in result['candidates']] == ['10.1234/real','10.1234/early']
    assert '版本' in result['candidates'][1]['reason']
    # A different edition remains inspectable but must not be offered to the model.
    assert [r['doi'] for r in result['input']['candidates']] == ['10.1234/real']
    monkeypatch.setattr(ai, 'complete', lambda *_: '2')
    reply = api.post(PICK, json={**APPROVED, 'ticket':result['ticket']}).raise_for_status().json()
    assert not reply['choice'] and '版本' in reply['warning']
    monkeypatch.setattr(ai, 'complete', lambda *_: '1')
    assert api.post(PICK, json={**APPROVED, 'ticket':result['ticket']}).json() == {'choice':1}


def test_ai_does_not_guess_among_indistinguishable_dois(api, monkeypatch):
    current = {'title':'Reliable photonic switches', 'year':'2023'}
    rows = [{**current, 'doi':doi, 'itemType':'journal'} for doi in ('10.1234/a','10.1234/b')]
    monkeypatch.setattr(discovery, 'search', lambda *a, **k: rows)
    result = api.post(PREVIEW, json={'source':'title','current':current,'confirmed':True}).json()
    assert len(result['candidates']) == 2
    monkeypatch.setattr(ai, 'complete', lambda *_: pytest.fail('No eligible candidates: do not call the model'))
    reply = api.post(PICK, json={**APPROVED, 'ticket':result['ticket']}).raise_for_status().json()
    assert not reply['choice'] and 'DOI' in reply['warning']
