import json

from playwright.sync_api import expect

from tests.test_browser import browser_page, configure_reader  # noqa: F401


def test_review_scope_and_undo(request, monkeypatch):
    from pixnix import ai

    page = request.getfixturevalue('browser_page')
    base = page.url.split('#')[0] + 'api/'
    configure_reader(page)
    assert page.request.post(base+'papers', headers={'X-Pixnix': '1'}, data={'title': 'Another paper'}).ok
    page.reload()
    calls = []

    def reply(cfg, messages, limit):
        calls.append(json.loads(messages[-1]['content']))
        return json.dumps({'answer': '可按光学主题整理。', 'suggestions': [
            {'number':1, 'tags':['电磁学'], 'collection':'实验/光学', 'reason':'传播主题'}]})

    monkeypatch.setattr(ai, 'complete', reply)
    page.get_by_label('选择 Light propagation', exact=True).check()
    page.get_by_role('button', name='文献库对话', exact=True).click(timeout=1800)
    d = page.get_by_role('dialog')
    expect(d.get_by_label('整理范围')).to_have_value('picked')
    d.get_by_label('消息', exact=True).fill('按研究主题分类')
    d.get_by_text('预览发送内容', exact=True).click()
    expect(d).to_contain_text('Light propagation')
    expect(d).not_to_contain_text('Another paper')
    expect(d).not_to_contain_text('Light travels')
    d.get_by_text('取消发送', exact=True).click()
    assert not calls
    d.get_by_text('预览发送内容', exact=True).click()
    d.get_by_text('确认发送', exact=True).click()
    expect(d).to_contain_text('传播主题')
    assert len(calls) == 1 and len(calls[0]['entries']) == 1
    assert not page.request.get(base+'intake/history').json()
    expect(d.locator('.aiApply')).to_be_disabled()
    d.get_by_role('checkbox', name='采用标签 Light propagation', exact=True).check()
    d.locator('.aiApply').click()
    expect(d).to_contain_text('已整理 1 项')
    updated = next(p for p in page.request.get(base+'papers').json() if p['title']=='Light propagation')
    assert updated['tags'] == ['电磁学'] and updated['collection'] == ''
    d.get_by_text('撤销本次整理', exact=True).click()
    expect(d).to_contain_text('已撤销 1 项')
    assert not page.request.get(base+'intake/history').json()
    assert not any(p['tags'] for p in page.request.get(base+'papers').json())


def test_global_chat_followups_and_scope_boundaries(request, monkeypatch):
    from pixnix import ai
    p = request.getfixturevalue('browser_page')
    api = p.url.split('#')[0]+'api/'
    configure_reader(p)
    assert p.request.post(api+'papers', headers={'X-Pixnix':'1'}, data={'title':'Second article'}).ok
    p.reload()
    calls = []

    def reply(cfg, messages, limit):
        calls.append(messages)
        return json.dumps({'answer': f'建议第{len(calls)}轮', 'suggestions': []})

    monkeypatch.setattr(ai, 'complete', reply)
    launch = p.get_by_role('button', name='文献库对话', exact=True)
    expect(p.locator('.libtitle .aiLaunch')).to_have_count(0, timeout=1200)
    expect(p.locator('header [title="文献库对话"] + [title="设置"]')).to_have_count(1, timeout=1200)
    launch.click()
    d = p.get_by_role('dialog')
    msg = d.get_by_label('消息', exact=True)
    msg.fill('我该先读哪篇？')
    msg.press('Enter')
    expect(d).to_contain_text('Second article')
    assert not calls
    d.get_by_text('确认发送', exact=True).click()
    expect(d).to_contain_text('建议第1轮')
    msg.fill('能说下理由吗？')
    p.keyboard.press('Escape')
    p.locator('.papername').filter(has_text='Light propagation').click()
    expect(p.locator('.reader')).to_be_visible()
    launch.click()
    expect(msg).to_have_value('能说下理由吗？')
    expect(d).to_contain_text('建议第1轮')
    msg.press('Enter')
    expect(d).to_contain_text('最近 1 轮')
    d.get_by_text('确认发送', exact=True).click()
    expect(d).to_contain_text('建议第2轮')
    assert calls[1][1]['content'] == '我该先读哪篇？'
    assert calls[1][2]['content'] == '建议第1轮'
    p.keyboard.press('Escape')
    p.get_by_title('返回文献库').click()
    p.get_by_label('选择 Light propagation').check()
    launch.click()
    expect(d.get_by_label('整理范围')).to_have_value('picked')
    msg.fill('只看这篇')
    msg.press('Enter')
    d.get_by_text('确认发送', exact=True).click()
    expect(d).to_contain_text('建议第3轮')
    assert len(calls[2]) == 2 and 'Second article' not in str(calls[2])
    d.get_by_role('button', name='新对话').click()
    expect(d).not_to_contain_text('建议第3轮')
    assert len(calls) == 3


def test_chat_three_batches_keep_separate_suggestions(request, monkeypatch):
    from pixnix import ai
    p = request.getfixturevalue('browser_page')
    api = p.url.split('#')[0]+'api/'
    configure_reader(p)
    for i in range(32):
        assert p.request.post(api+'papers', headers={'X-Pixnix':'1'}, data={'title':f'Item {i}'}).ok
    p.reload()
    calls = []

    def reply(cfg, messages, limit):
        calls.append(messages)
        return json.dumps({'answer': '有如下建议。', 'suggestions': [
            {'number':1, 'collection':f'主题{len(calls)}', 'tags': ['光子']}]})

    monkeypatch.setattr(ai, 'complete', reply)
    p.set_viewport_size({'width':375, 'height':680})
    p.get_by_title('文献库对话').click()
    d = p.get_by_role('dialog')
    msg = d.get_by_label('消息', exact=True)
    msg.fill('帮我分类并打标签')
    msg.press('Enter')
    d.get_by_text('下一批', exact=True).click()
    d.get_by_text('下一批', exact=True).click()
    expect(d.locator('.aiSource')).to_have_count(1)
    assert not calls
    d.get_by_text('确认发送',exact=True).click()
    expect(d).to_contain_text('主题3')
    assert [len(json.loads(c[-1]['content'])['entries']) for c in calls] == [16,16,1]
    msg.fill('上次的分类名都缩短一点')
    msg.press('Enter')
    d.locator('summary').click()
    expect(d).to_contain_text('主题1', timeout=1400)
    expect(d).not_to_contain_text('主题2')
    d.get_by_text('确认发送',exact=True).click()
    expect(d).to_contain_text('主题6')
    assert len(calls) == 6
    for i in range(3):
        assert f'主题{i+1}' in calls[i+3][2]['content']
        assert f'主题{(i+1)%3+1}' not in calls[i+3][2]['content']
    assert d.evaluate('e=>e.scrollWidth<=e.clientWidth')
    assert not p.request.get(api+'intake/history').json()
