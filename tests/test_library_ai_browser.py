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
        return '[{"number":1,"tags":["电磁学"],"collection":"实验/光学","reason":"传播主题"}]'

    monkeypatch.setattr(ai, 'complete', reply)
    page.get_by_label('选择 Light propagation', exact=True).check()
    page.get_by_role('button', name='AI 管理', exact=True).click(timeout=1800)
    d = page.get_by_role('dialog')
    expect(d.get_by_label('整理范围')).to_have_value('picked')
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
