from concurrent.futures import ThreadPoolExecutor

import pymupdf
import pytest

from pixnix import ai
from tests.test_evidence import attach, client, paper


@pytest.fixture
def api(tmp_path):
    with client(tmp_path) as c:
        yield c


def scan(c, ids, metric='插入损耗', **opts):
    return c.post('/api/evidence/scan', json={'ids': ids, 'metric': metric, **opts}).raise_for_status().json()


def test_scan_is_local_scoped_and_review_is_explicit(api, monkeypatch):
    monkeypatch.setattr(ai, 'complete', lambda *_: pytest.fail('unexpected model call'))
    a = paper(api)['id']
    first = attach(api, a)
    second = attach(api, a, 'version')
    supp = attach(api, a, 'supp')
    bare = paper(api, 'No full text', abstract='insertion loss 42 dB')['id']
    unselected = paper(api, 'Outside scope')['id']
    attach(api, unselected)
    original, missing = scan(api, [a, bare])
    assert original['pid'] == a and original['status'] == 'found'
    assert missing == {'pid': bare, 'status': 'missing', 'hits': [], 'limited': False}
    assert {h['doc'] for h in original['hits']} == {first}
    assert {h['page'] for h in original['hits']} == {1, 2}
    assert not api.get('/api/evidence').json()
    expanded, = scan(api, [a], attachments='all', limit=10)
    assert {h['doc'] for h in expanded['hits']} == {first, second, supp}
    hit = next(h for h in expanded['hits'] if h['doc'] == second and h['page'] == 2)
    assert '2.5 dB' in hit['quote'] and '1550 nm' in hit['quantities']
    preview = '/api/evidence-source/' + hit['source']
    target = api.get(preview).raise_for_status().json()
    assert target['quote'] == hit['quote'] and target['doc'] == second and target['page'] == 2
    assert scan(api, [a], metric='absent')[0]['status'] == 'none'
    assert scan(api, [a], limit=1)[0]['limited']
    assert scan(api, [a], metric='自选列', aliases=['coupler'])[0]['status'] == 'none'
    payload = {k: hit[k] for k in ('doc', 'block', 'quote', 'page')}
    payload.update(pid=a, metric='插入损耗', value='2.5 dB', condition='1550 nm')
    assert api.post('/api/evidence/review', json={**payload, 'page': 1}).status_code == 409
    with ThreadPoolExecutor(2) as pool:
        codes = sorted(pool.map(lambda _: api.post('/api/evidence/review', json=payload).status_code, range(2)))
    assert codes == [200, 409]
    card, = api.get('/api/evidence').json()
    assert card['doc'] == second and card['value'] == '2.5 dB'
    api.delete('/api/papers/'+a).raise_for_status()
    assert scan(api, [a])[0]['status'] == 'unavailable'
    assert api.get(preview).status_code == 404
    assert api.post('/api/evidence/review', json=payload).status_code == 409


def test_preserves_signs_ranges_and_denominators_and_literal_aliases(api):
    text = 'The insertion loss was 0.935 dB/mm at 1550 nm. Crosstalk was −19.5 dB. Δλ was 3–10 nm.'
    p = api.post('/api/files', files={'file': ('data.txt', text.encode())}).raise_for_status().json()
    hit, = scan(api, [p['id']], '带宽', aliases=['Δλ'])[0]['hits']
    assert hit['block'] and hit['page'] is None and hit['doc'] == p['docs'][0]['id']
    assert api.get('/api/evidence-source/'+hit['source']).json()['block'] == hit['block']
    assert '3–10 nm' in hit['quantities']
    assert '−19.5 dB' in scan(api, [p['id']], '串扰')[0]['hits'][0]['quantities']
    numbers = scan(api, [p['id']])[0]['hits'][0]['quantities']
    assert '0.935 dB/mm' in numbers and '0.935 dB' not in numbers
    assert scan(api, [p['id']], '.*')[0]['status'] == 'none'
    assert scan(api, [p['id']], 'IL', aliases=[])[0]['status'] == 'none'
    assert api.post('/api/evidence/scan', json={'ids': [p['id']]*2, 'metric': 'loss'}).is_error
    assert api.post('/api/evidence/scan', json={'ids': [], 'metric': 'loss'}).is_error


def test_pdf_uses_original_page_and_unknowns_are_explicit(api):
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((50, 70), 'Waveguides have similar properties.')
        pdf.new_page().insert_text((50, 70), 'The IL was 0.7 dB at 1310 nm.')
        p = api.post('/api/files', files={'file': ('paper.pdf', pdf.tobytes())}).json()
    hit, = scan(api, [p['id']])[0]['hits']
    assert hit['page'] == 2 and hit['block'] == '' and '0.7 dB' in hit['quantities']
    assert scan(api, ['gone'])[0]['status'] == 'unavailable'
    assert scan(api, [p['id']], 'unmatched', aliases=['ilar'])[0]['status'] == 'none'


def test_signed_measurements_survive_cjk_context_and_split_glyphs(api):
    text = '串扰为−20 dB，插入损耗为0.3 dB，功耗2 mW。Crosstalk was − 19.5 dB and power 1.2 × 10−3 mW.'
    p = api.post('/api/files', files={'file': ('results.txt', text.encode())}).raise_for_status().json()
    hits = scan(api, [p['id']], '串扰')[0]['hits']
    numbers = {v for h in hits for v in h['quantities']}
    assert numbers == {'−20 dB', '0.3 dB', '2 mW', '− 19.5 dB', '1.2 × 10−3 mW'}


def test_ai_rejects_stripped_qualifiers_and_units():
    from pixnix.evidence import _whole_excerpt

    for number, quote in [('19.5 dB', '− 19.5 dB'), ('20 dB', '<20 dB'), ('2 dB', '2 dB / mm'),
                          ('5 dB', '3–5 dB'), ('3 mW', '1.2 × 10−3 mW')]:
        assert not _whole_excerpt(number, quote)
        assert _whole_excerpt(quote, quote)


def test_scan_keeps_inequalities_and_separates_explicit_design_targets(api):
    text = ('IL of 0.935 dB/mm, outperforming the target value of 2 dB/mm. '
            'Bandwidth of less than 1 GHz with an insertion loss of 0.37 dB. '
            '插入损耗为不超过0.3 dB，目标值为0.5 dB。')
    p = api.post('/api/files', files={'file': ('compared.txt', text.encode())}).raise_for_status().json()
    a, b, c = scan(api, [p['id']])[0]['hits']
    assert a['quantities'] == ['0.935 dB/mm'] and a['targets'] == ['2 dB/mm']
    assert b['quantities'] == ['less than 1 GHz', '0.37 dB']
    assert c['quantities'] == ['不超过0.3 dB'] and c['targets'] == ['0.5 dB']


def test_model_cannot_promote_a_target_or_strip_a_bound(monkeypatch):
    from pixnix.evidence import Suggest, _suggest, _whole_excerpt

    args = Suggest(pid='p', doc='d', mode='local', base='', model='', metric='损耗',
                   quote='IL of 0.935 dB/mm, outperforming the target value of 2 dB/mm.')
    monkeypatch.setattr(ai, 'complete', lambda *_: '{"value":"0.935 dB/mm", "condition":"2 dB/mm"}')
    result = _suggest(ai.Config(), args)
    assert result['value'] == '0.935 dB/mm' and not result['condition']
    monkeypatch.setattr(ai, 'complete', lambda *_: '{"value":"2 dB/mm"}')
    with pytest.raises(ValueError):
        _suggest(ai.Config(), args)
    args.quote = 'Bandwidth of less than 1 GHz with an insertion loss of only 0.37 dB.'
    assert not _whole_excerpt('1 GHz', args.quote)
    monkeypatch.setattr(ai, 'complete', lambda *_: '{"value":"0.37 dB", "condition":"1 GHz"}')
    result = _suggest(ai.Config(), args)
    assert result['value'] == '0.37 dB' and result['condition'] == 'less than 1 GHz'
    args.quote = 'Bandwidth of less than 1 GHz or more than 1 GHz with insertion loss of only 0.37 dB.'
    with pytest.raises(ValueError):
        _suggest(ai.Config(), args)


def test_reference_heading_excludes_citations_but_not_body_or_appendix(api):
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((30, 70), 'Insertion loss was 1 dB.\nReferences\n[1] Insertion loss of 9 dB.')
        pdf.new_page().insert_text((30, 70), '[2] Insertion loss of 7 dB.')
        pdf.new_page().insert_text((30, 70), 'Appendix A\nInsertion loss was 2 dB.')
        p = api.post('/api/files', files={'file': ('withrefs.pdf', pdf.tobytes())}).json()
    hits = scan(api, [p['id']])[0]['hits']
    assert [(h['page'], h['quantities']) for h in hits] == [(1, ['1 dB']), (3, ['2 dB'])]
