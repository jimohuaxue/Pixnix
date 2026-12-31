"""All model actions share the saved API; offline tools do not require it."""
import json
import sys

import httpx
from playwright.sync_api import expect

from pixnix import ai
from tests.test_browser import browser_page  # noqa: F401
from tests.test_evidence import client, paper

API = {'mode': 'api', 'base': 'https://model.example/v1', 'model': 'selected'}


def test_empty_and_legacy_profiles_do_not_infer_or_enable_a_saved_endpoint(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(ai, 'complete', lambda *args: calls.append(args) or '1')
    for legacy in (False, True):
        home = tmp_path / str(legacy)
        home.mkdir()
        profile = home / 'provider.json'
        if legacy:
            profile.write_text(json.dumps({**API, 'mode': 'local'}))
        with client(home) as c:
            cfg = c.get('/api/settings').json()
            assert not cfg['configured'] and '配置 API' in cfg['active']
            assert 'Qwen' not in str(cfg)
            p = paper(c, 'Private text', abstract='Do not send this text.')
            doc = p['docs'][0]['id']
            item = {'doc': doc, 'block': 'abstract', 'question': 'question'}
            match = c.post('/api/metadata-match/preview', json={
                'source':'catalog', 'current':{'journal':'PRL'}}).raise_for_status().json()
            assert match['candidates'][0]['fields']['journal'] == 'Physical Review Letters'
            for route, body in [('test-model', {}), ('ask', item), ('translate', item),
                                ('metadata-match/pick', {**API, 'confirmed':True, 'ticket': match['ticket']}),
                                ('jobs', {**API, 'doc':doc, 'kind':'translate'})]:
                r = c.post('/api/'+route, json=body)
                assert r.is_error and '配置' in r.text, (route, r.status_code)
            assert not calls and not c.get('/api/jobs').json()
            assert c.put('/api/settings', json={'mode':'local'}).is_error
            assert profile.exists() == legacy
            if legacy:
                assert json.loads(profile.read_text()) == {**API,'mode':'local'}
            assert c.put('/api/settings', json=API).raise_for_status().json()['configured']
            assert c.post('/api/test-model', json={}).is_success
            assert len(calls)==1 and calls.pop()[0].model==API['model']


def test_translation_and_chat_are_bound_to_displayed_api(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(ai, 'complete', lambda cfg, *_: calls.append((cfg.base,cfg.model)) or 'OK')
    with client(tmp_path) as c:
        c.put('/api/settings', json=API).raise_for_status()
        p = paper(c,'First record',abstract='A short experiment.')
        args = {'doc':p['docs'][0]['id'], 'block':'abstract', 'question':'Explain.'}
        for route in ('ask', 'translate'):
            for stale in ({}, {**API, 'model':'different'}, {**API, 'base':'https://other.example/v1'}):
                assert c.post('/api/'+route, json={**args, **stale}).status_code==409
            assert c.post('/api/'+route,json={**args,**API}).raise_for_status().json()['model']==API['model']
        assert calls == [(API['base'], API['model'])]*2


def test_api_error_never_retries_with_local_engine(tmp_path, monkeypatch):
    targets = []
    def offline(url, **kwargs):
        targets.append((url, kwargs['json']['model']))
        raise httpx.ConnectError('offline')
    monkeypatch.setattr(ai.httpx, 'post', offline)
    monkeypatch.setitem(sys.modules, 'llama_cpp', None)
    with client(tmp_path) as c:
        c.put('/api/settings', json=API).raise_for_status()
        assert c.post('/api/test-model', json={}).status_code == 400
        assert targets == [(API['base']+'/chat/completions',API['model'])]
        assert c.get('/api/settings').json()['active'] == API['model']


def test_api_settings_and_unconfigured_library(request, monkeypatch):
    p=request.getfixturevalue('browser_page')
    calls=[]
    monkeypatch.setattr(ai,'complete',lambda *_:calls.append(1) or '1')
    expect(p.get_by_title('配置模型')).to_contain_text('配置 API',timeout=1800)
    p.get_by_title('配置模型').click()
    d=p.get_by_role('dialog')
    expect(d).to_contain_text('共用')
    expect(d).not_to_contain_text('Qwen')
    expect(d.get_by_placeholder('https://example.org/v1')).to_be_visible()
    p.keyboard.press('Escape')
    p.get_by_title('编辑题录').click()
    d.locator('[name=journal]').fill('PRL')
    d.get_by_role('button',name='AI 辅助匹配').click()
    d.get_by_role('button',name='匹配本机刊名').click()
    expect(d.locator('.matchDiff')).to_contain_text('Physical Review Letters')
    expect(d.locator('.metaMatch')).to_contain_text('配置 API')
    expect(d.get_by_role('button',name='AI 核对候选')).to_be_disabled()
    p.keyboard.press('Escape')
    assert calls==[]
