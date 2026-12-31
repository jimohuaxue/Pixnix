import json
import sqlite3
from contextlib import closing

import pytest

from pixnix import ai
from tests.test_evidence import attach, client, paper, source


@pytest.fixture
def api(tmp_path):
    with client(tmp_path) as c:
        yield c


def upload(c, text):
    return c.post('/api/files', files={'file': ('study.md', text.encode())}).raise_for_status().json()


def inputs(c):
    a = paper(c, 'Private paper title')['id']
    did = attach(c, a)
    b = upload(c, '# Second\n\nMeasured insertion loss of 0.37 dB at 1550 nm.\n\nDo not send this paragraph.')
    hit = c.post('/api/evidence/scan', json={'metric': '插入损耗', 'ids': [b['id']]}).json()[0]['hits'][0]
    cfg = {'mode':'api', 'base':'https://example.org/v1', 'model':'reader'}
    c.put('/api/settings', json=cfg).raise_for_status()
    args = {'question': '比较插入损耗', **cfg, 'task': 'ask'}
    args['sources'] = [{'pid': a, 'doc': did, 'page': 2, 'quote': 'insertion loss 2.5 dB at 1550 nm'},
                       {'pid': b['id'], **{k: hit[k] for k in ('doc', 'block', 'quote')}}]
    return args


def test_only_checked_sources_reach_model_and_only_valid_citations_return(api, monkeypatch):
    args = inputs(api)
    calls = []

    def answer(cfg, messages, limit):
        calls.append(messages)
        return ('[S1] 论文报告 2.5 dB。\n[S2] 另一篇报告 0.37 dB。\n[S1] 损耗是 0.37 dB。\n'
                '[S99] 不存在。\n[S1] 混入伪造来源 [S3]。\n没有来源。')

    monkeypatch.setattr(ai, 'complete', answer)
    url = '/api/research/answer'
    a, b = args['sources']
    for change in ({'model': 'changed'}, {'sources': []}, {'sources': [a, a]},
                   {'sources': [dict(a, page=1), b]}, {'sources': [dict(a, pid=b['pid'])]},
                   {'sources': [dict(a, quote='forged')]}, {'sources': [dict(a, note='private')]}):
        assert api.post(url, json={**args, **change}).is_error
    assert not calls
    result = api.post(url, json=args).raise_for_status().json()
    assert result['text'] == '[S1] 论文报告 2.5 dB。\n[S2] 另一篇报告 0.37 dB。'
    assert result['omitted'] == 4 and not result['fallback']
    payload = str(calls[0])
    assert all(x in payload for x in [a['quote'], b['quote'], args['question']])
    assert not any(x in payload for x in ['Private paper title', 'Do not send', '1.5 dB', a['doc'], b['pid']])
    assert api.get('/api/research/notes').json() == []
    assert api.get('/api/evidence').json() == []
    assert api.post(url, json={**args, 'task': 'review', 'sources': [a]}).is_error
    monkeypatch.setattr(ai, 'complete', lambda *_: 'unsubstantiated')
    summary = api.post(url, json={**args, 'task': 'review'}).raise_for_status().json()
    assert summary['fallback'] and a['quote'] in summary['text'] and 'unsubstantiated' not in summary['text']
    api.delete('/api/papers/'+b['pid']).raise_for_status()
    assert api.post(url, json=args).is_error


def test_citation_numbers_keep_bounds_units_sign_and_source():
    from pixnix.research import supported

    quote = 'less than 1 GHz, IL 0.935 dB/mm and crosstalk −19.5 dB.'
    assert supported('IL 0.935 dB/mm，串扰 −19.5 dB，带宽 less than 1 GHz。', [quote])
    for wrong in ['19.5 dB', '0.935 dB', '1 GHz', '12 nm', '1.2%', '0.935 dB/cm']:
        assert not supported(wrong, [quote])


def test_multi_source_cannot_swap_or_drop_units():
    from pixnix.research import supported

    quotes = ['IL was 0.37 dB.', 'Loss was 0.935 dB/mm.']
    for text in ['损耗为 0.37', '损耗为 0.37 dB per mm', '损耗为 0.37 dB/mW', '论文报告 32 个芯片', '损耗为 12 伏']:
        assert not supported(text, quotes)


def test_distinct_loss_units_and_bracketed_values(api, monkeypatch):
    args = inputs(api)
    b = upload(api, '# Loss\n\nThe reported IL was 0.935 dB/mm, better than the target value of 2 dB/mm.')
    hit, = api.post('/api/evidence/scan', json={'metric': '插入损耗', 'ids': [b['id']]}).json()[0]['hits']
    args['sources'][0] = {'pid': b['id'], **{k: hit[k] for k in ('doc', 'block', 'quote')}}
    answer = ('[S1] 损耗为 [0.935 dB/mm]。\n[S2] 损耗为 [0.37 dB]。\n[S1][S2] 可以直接比较。\n'
              '[S1] 实测为 2 dB/mm。\n[S2] 损耗为 [9]。\n[S2] 99 THz。')
    monkeypatch.setattr(ai, 'complete', lambda *_: answer)
    result = api.post('/api/research/answer', json={**args, 'task': 'review'}).raise_for_status().json()
    assert not result['fallback'] and result['omitted'] == 4
    assert result['text'].startswith('[S1] 损耗为 0.935 dB/mm。\n[S2] 损耗为 0.37 dB。')
    assert '不可直接比较' in result['text'] and '可以直接比较' not in result['text']
    assert '2 dB/mm' not in result['text']
    valid = '[S1][S2] 分别为 0.935 dB/mm 和 0.37 dB，数值不能直接比较。'
    monkeypatch.setattr(ai, 'complete', lambda *_: valid)
    result = api.post('/api/research/answer', json={**args, 'task': 'review'}).raise_for_status().json()
    assert result['text'].startswith(valid) and not result['fallback']


def test_research_notes_have_stable_sources_and_no_implicit_writes(tmp_path):
    with client(tmp_path) as c:
        args = inputs(c)
    with closing(sqlite3.connect(tmp_path/'library.sqlite3')) as db:
        db.execute('DROP TABLE IF EXISTS research_sources')
        db.execute('DROP TABLE IF EXISTS research_notes')
        db.execute('PRAGMA user_version=6')
        db.commit()
    url = '/api/research/notes'
    with client(tmp_path) as c:
        draft = {'title': '损耗调研', 'text': '[S1] 第一篇。\n[S2] 第二篇。', 'sources': args['sources']}
        assert c.post(url, json={**draft, 'text': '[S3] forged'}).is_error
        assert c.post(url, json={**draft, 'sources': [dict(args['sources'][0], quote='forged')]}).is_error
        saved = c.post(url, json=draft).raise_for_status().json()
        key = url+'/'+saved['id']
        ref = '/api/research-source/'+saved['sources'][0]['id']
        assert c.get(ref).json()['page'] == 2
        update = {'title': '修订稿', 'text': '[S2] 手动笔记', 'rev': saved['rev']}
        assert c.patch(key, json=update).raise_for_status().json()['rev'] == 2
        assert c.patch(key, json=update).status_code == c.delete(key+'?rev=1').status_code == 409
        assert c.get(url).json()[0]['title'] == '修订稿'
        home = tmp_path/'restored'
        home.mkdir()
        (home/'library.sqlite3').write_bytes(c.get('/api/backup').raise_for_status().content)
    assert len(list(tmp_path.glob('pre-migration-v6-*.sqlite3'))) == 1
    with client(home) as c:
        assert c.get(key).json()['text'] == update['text']
        a = args['sources'][0]
        attach(c, a['pid'], 'version')
        assert c.get(ref).json()['doc'] == a['doc']
        c.delete('/api/papers/'+a['pid']).raise_for_status()
        assert c.get(ref).status_code == 404 and c.get(key).json()['sources'][0] is None
        c.post('/api/trash/'+a['pid']+'/restore').raise_for_status()
        assert c.get(ref).json()['quote'] == a['quote']
        c.delete('/api/papers/'+a['pid']).raise_for_status()
        c.request('DELETE', '/api/trash/'+a['pid'], json={'confirm': a['pid']}).raise_for_status()
        sources = c.get(key).json()['sources']
        assert sources[0] is None and sources[1]['id'] == saved['sources'][1]['id']
        c.delete(key+'?rev=2').raise_for_status()
        assert c.get('/api/research-source/'+sources[1]['id']).status_code == 404
        assert c.get(url).json() == [] and len(c.get('/api/papers').json()) == 1


def test_graph_is_scoped_and_differences_require_same_conditions(api):
    a = paper(api, 'Mesh design', doi='10.1234/mesh')
    did = attach(api, a['id'])
    b = upload(api, '# Second\n\nInsertion loss of 0.37 dB at 1550 nm.\n\n## References\n\n'
                    '[1] A. Writer, Mesh. doi:10.1234/mesh\n\n[2] Writer, doi:10.1234/other')
    other = paper(api, 'Other', doi='10.1234/other')
    ids = [a['id'], b['id']]
    url = '/api/research/inspect'
    item = source(a['id'], did)
    first = api.post('/api/evidence', json=item).raise_for_status().json()
    block = api.get('/api/papers/'+b['id']).json()['docs'][0]['blocks']
    data = dict(item, pid=b['id'], doc=b['docs'][0]['id'], page=None, quote='Insertion loss of 0.37 dB at 1550 nm.',
                value='0.37 dB', block=next(i['id'] for i in block if '0.37' in i['en']))
    for changes in [{'condition': '1310 nm'}, {'method': '仿真'}, {'value': '0.37 dB/mm'}, {'condition': ''},
                    {'value': '0.12 dB'}, {'value': '0.37 dBm'}]:
        api.post('/api/evidence', json={**data, **changes}).raise_for_status()
    check = api.post(url, json={'ids': ids}).raise_for_status().json()
    assert not check['differences'] and len(check['edges']) == 1
    edge, = check['edges']
    assert edge['from'] == b['id'] and edge['to'] == a['id'] and edge['block'] == 'ref-1'
    assert other['id'] not in json.dumps(check)
    second = api.post('/api/evidence', json=data).raise_for_status().json()
    check = api.post(url, json={'ids': ids}).json()
    difference, = check['differences']
    assert set(difference['cards']) == {first['id'], second['id']}
    assert api.post(url, json={'ids': ids[:1]}).json() == {'edges': [], 'differences': []}
