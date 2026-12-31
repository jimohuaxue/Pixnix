from playwright.sync_api import expect

from tests.test_browser import browser_page  # noqa: F401


def test_review_then_apply_only_checked_fields(request, monkeypatch):
    from pixnix import ai, discovery

    p = request.getfixturevalue('browser_page')
    base = p.url.split('#')[0]+'api/'
    headers = {'X-Pixnix':'1'}
    assert p.request.put(base+'settings',headers=headers,data={
        'mode':'api','base':'https://example.org/v1','model':'test'}).ok
    queries, calls = [], []

    def lookup(query, limit=12):
        queries.append(query)
        return [{'title':'Light propagation','doi':'10.2345/light','authors':'Test Author',
                 'itemType':'journal','year':'2022','published':'2022-12','journal':'Optics Express',
                 'issue':'3','volume':'11','abstract':'Private candidate'}]

    monkeypatch.setattr(discovery, 'search', lookup)
    monkeypatch.setattr(ai, 'complete', lambda cfg, messages, limit: calls.append(messages) or '1')
    p.reload()
    p.get_by_title('编辑题录').click()
    d = p.get_by_role('dialog')
    d.get_by_role('button', name='AI 辅助匹配').click(timeout=1600)
    panel=d.locator('.metaMatch')
    panel.get_by_role('button', name='按题名查询').click()
    expect(panel).to_contain_text('Light propagation')
    assert not queries and not calls
    panel.get_by_role('button', name='确认查询 Crossref').click()
    expect(panel).to_contain_text('10.2345/light')
    assert queries==['Light propagation'] and not calls
    panel.get_by_role('button', name='AI 核对候选').click()
    expect(panel).to_contain_text('https://example.org/v1')
    panel.get_by_role('button', name='取消发送').click()
    assert not calls
    panel.get_by_role('button', name='AI 核对候选').click()
    panel.get_by_role('button', name='确认发送').click()
    expect(panel).to_contain_text('AI 建议候选 1')
    assert len(calls)==1 and 'Light travels' not in str(calls) and 'Private candidate' not in str(calls)
    expect(panel.get_by_role('button', name='填入勾选字段')).to_be_disabled()
    for field in ['DOI','出版物 / 期刊','卷次']:
        panel.get_by_role('checkbox',name='采用'+field,exact=True).check()
    panel.get_by_role('button', name='填入勾选字段').click()
    expect(d.locator('[name=doi]')).to_have_value('10.2345/light')
    expect(d.locator('[name=issue]')).to_have_value('')
    expect(d.locator('.journalMatch')).to_contain_text('IF 3.4')
    assert p.request.get(base+'papers').json()[0]['doi']==''
    d.get_by_role('button',name='保存文献').click()
    expect(d).not_to_be_visible()
    paper, = p.request.get(base+'papers').json()
    assert (paper['doi'], paper['journal'], paper['volume'], paper['issue']) == ('10.2345/light','Optics Express','11','')
    assert paper['abstract']=='Light travels through glass.' and not paper['impactFactor']


def test_local_journal_match_resets_on_edit_and_cancel(request, monkeypatch):
    from pixnix import ai

    p = request.getfixturevalue('browser_page')
    monkeypatch.setattr(ai,'complete',lambda *_:'1')
    assert p.request.put(p.url.split('#')[0]+'api/settings',headers={'X-Pixnix':'1'}, data={
        'mode':'api','base':'https://example.org/v1','model':'test'}).ok
    p.reload()
    p.get_by_title('编辑题录').click()
    d = p.get_by_role('dialog')
    d.locator('[name=journal]').fill('Nat. Photonics')
    d.get_by_role('button', name='AI 辅助匹配').click(timeout=1600)
    panel=d.locator('.metaMatch')
    panel.get_by_role('button',name='匹配本机刊名').click()
    panel.get_by_role('button',name='AI 核对候选').click()
    panel.get_by_role('button',name='确认发送').click()
    expect(panel).to_contain_text('AI 建议候选 1')
    p.set_viewport_size({'width':375,'height':790})
    assert d.evaluate('d=>d.scrollWidth<=d.clientWidth')
    d.locator('[name=journal]').fill('Another journal')
    expect(panel.get_by_role('button', name='填入勾选字段')).to_have_count(0)
    p.keyboard.press('Escape')
    p.reload()
    expect(p.locator('.entry .journalIF')).to_have_count(0)


def test_conflicted_preprint_is_manual_only(request, monkeypatch):
    from pixnix import ai, discovery

    p = request.getfixturevalue('browser_page')
    calls = []
    monkeypatch.setattr(ai,'complete',lambda *_:calls.append(1) or '1')
    monkeypatch.setattr(discovery,'search',lambda *args,**kwargs:[{
        'title':'Light propagation', 'doi':'10.1234/preprint', 'itemType':'preprint'}])
    p.get_by_title('编辑题录').click()
    d = p.get_by_role('dialog')
    d.get_by_role('button', name='AI 辅助匹配').click()
    panel=d.locator('.metaMatch')
    panel.get_by_role('button',name='按题名查询').click()
    panel.get_by_role('button',name='确认查询 Crossref').click()
    expect(panel).to_contain_text('10.1234/preprint')
    expect(panel).to_contain_text('仅供人工核对')
    expect(panel.get_by_role('button',name='AI 核对候选')).to_have_count(0)
    assert not calls
    p.keyboard.press('Escape')
    assert p.request.get(p.url.split('#')[0]+'api/papers').json()[0]['doi']==''
