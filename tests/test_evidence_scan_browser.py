from playwright.sync_api import expect

from tests.test_browser import browser_page  # noqa: F401
from tests.test_pdf_reader import original  # noqa: F401


def start(p):
    p.get_by_title('返回文献库').click()
    p.get_by_label('全选', exact=True).check()
    p.get_by_role('button', name='参数对比', exact=True).click()
    dlg = p.get_by_role('dialog')
    dlg.get_by_role('button', name='批量找参数').click(timeout=1800)
    dlg.get_by_label('目标指标').fill('coupler')
    dlg.get_by_role('button', name='本机检索').click()
    expect(dlg.locator('.scanHit')).to_have_count(3)
    expect(dlg).to_contain_text('缺正文')
    return dlg


def test_batch_review_table_and_reusable_template(request):
    p, calls = request.getfixturevalue('original')
    dlg = start(p)
    api = p.url.split('#')[0] + 'api/'
    assert not calls and not p.request.get(api+'evidence').json()
    hit = dlg.locator('.scanHit').nth(1)
    with p.expect_popup() as opened:
        hit.get_by_role('link', name='核对原文').click()
    expect(opened.value.get_by_label('跳转 PDF 页码')).to_have_value('2')
    expect(opened.value.locator('.pdfHit').first).to_be_in_viewport()
    opened.value.close()
    hit.get_by_role('button', name='审核入库').click()
    expect(dlg).to_contain_text('Photonic device 2')
    expect(dlg.get_by_label('指标 / 主题')).to_have_value('coupler')
    dlg.get_by_label('数值或结论').fill('single coupler')
    dlg.get_by_label('研究方式').select_option('实验')
    dlg.get_by_role('button', name='保存证据卡').click()
    expect(dlg).to_contain_text('已入库')
    assert len(p.request.get(api+'evidence').json()) == 1 and not calls
    dlg.get_by_role('button', name='返回对比').click()
    expect(dlg.get_by_role('table')).to_contain_text('single coupler')
    dlg.get_by_label('新增对比指标').fill('功耗')
    dlg.get_by_label('新增对比指标').press('Enter')
    dlg.get_by_role('button', name='保存方案').click()
    dlg.get_by_label('方案名称').fill('Coupler study')
    dlg.get_by_role('button', name='另存对比表').click()
    expect(dlg).to_contain_text('Coupler study')
    dlg.get_by_role('button', name='保存方案').click()
    dlg.get_by_label('方案名称').fill('空白模板')
    dlg.get_by_role('button', name='另存指标模板').click()
    expect(dlg.locator('option').filter(has_text='空白模板')).to_have_count(1)
    p.reload()
    p.get_by_role('button', name='科研证据库').click()
    dlg.get_by_role('button', name='参数对比').click()
    dlg.get_by_label('载入方案').select_option(label='对比表 · Coupler study')
    table = dlg.get_by_role('table')
    expect(table.locator('tbody tr')).to_have_count(2)
    expect(table).to_contain_text('功耗')
    expect(table).to_contain_text('single coupler')
    dlg.get_by_title('隐藏指标 功耗').click()
    expect(table).not_to_contain_text('功耗')
    dlg.get_by_label('载入方案').select_option(label='模板 · 空白模板')
    expect(table).to_contain_text('功耗')
    assert dlg.evaluate('d => d.scrollWidth <= d.clientWidth')


def test_remote_batch_requires_explicit_selection_and_confirmation(request, monkeypatch):
    from pixnix import ai

    p, _ = request.getfixturevalue('original')
    calls = []

    def respond(cfg, messages, limit):
        calls.append(messages)
        return '{"value":"single coupler", "condition":""}'

    monkeypatch.setattr(ai, 'complete', respond)
    dlg = start(p)
    button = dlg.get_by_role('button', name='AI 提取所选')
    expect(button).to_be_disabled()
    dlg.locator('.scanHit input[type=checkbox]').first.check()
    p.once('dialog', lambda d: d.dismiss())
    button.click()
    assert not calls
    p.once('dialog', lambda d: d.accept())
    button.click()
    expect(dlg.locator('.scanSuggestion')).to_have_count(1)
    assert len(calls) == 1 and 'Photonic device 1' in str(calls) and 'Photonic device 2' not in str(calls)
    assert p.request.get(p.url.split('#')[0]+'api/evidence').json() == []
    p.set_viewport_size({'width': 375, 'height': 790})
    assert dlg.evaluate('d => d.scrollWidth <= d.clientWidth')


def test_stop_queue_does_not_resume_on_delayed_response(request, monkeypatch):
    from threading import Event

    from pixnix import ai

    p, _ = request.getfixturevalue('original')
    entered, release = Event(), Event()
    calls = []

    def delayed(cfg, messages, limit):
        calls.append(messages)
        entered.set()
        release.wait(6)
        return '{"value":"single coupler"}'

    monkeypatch.setattr(ai, 'complete', delayed)
    dlg = start(p)
    boxes = dlg.locator('.scanHit input[type=checkbox]')
    boxes.first.check()
    boxes.nth(1).check()
    p.once('dialog', lambda d: d.accept())
    with p.expect_response('**/api/evidence/suggest') as pending:
        dlg.get_by_role('button', name='AI 提取所选').click()
        try:
            assert entered.wait(3)
            dlg.get_by_role('button', name='停止排队').click()
        finally:
            release.set()
    pending.value.finished()
    p.evaluate('() => new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)))')
    assert len(calls) == 1
    expect(dlg.locator('.scanSuggestion')).to_have_count(0)
    assert p.request.get(p.url.split('#')[0]+'api/evidence').json() == []
