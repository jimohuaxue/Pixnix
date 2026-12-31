"""Exercise the persisted mark and the visible highlight together."""
from playwright.sync_api import expect

from tests.test_browser import browser_page  # noqa: F401
from tests.test_pdf_reader import original  # noqa: F401


def select(p, el):
    el.select_text()
    el.dispatch_event('mouseup')
    expect(p.locator('.float')).to_be_visible()


def notes(p):
    url, route = p.url.split('#/read/')
    return p.request.get(url+'api/papers/'+route.split('/')[0]).json()['docs'][0]['notes']


def test_cancel_old_pdf_mark_and_remove_jump_overlay(request):
    p, calls = request.getfixturevalue('original')
    select(p, p.locator('[data-pdf-page="1"] .textLayer span').first)
    p.get_by_title('高亮', exact=True).click()
    mark = p.locator('.pdfNote').first
    expect(mark).to_be_visible()
    prev, = notes(p)
    p.reload()
    p.locator('.outlineTabs button').last.click()
    p.locator('.snippet').first.click()
    mark.click()
    dialog = p.get_by_role('dialog')
    dialog.get_by_role('button', name='取消划线', exact=True).click(timeout=1800)
    expect(p.locator('.pdfNote,.pdfRect,.snippet')).to_have_count(0)
    assert not notes(p)
    p.keyboard.press('Control+z')
    expect(mark).to_be_visible()
    restored, = notes(p)
    assert all(restored[k] == v for k, v in prev.items() if k not in ('id', 'created'))
    p.locator('.side').get_by_role('button', name='取消划线', exact=True).click()
    expect(p.locator('.pdfNote,.snippet')).to_have_count(0)
    p.reload()
    p.locator('.originalPage canvas').first.wait_for()
    assert not notes(p) and not calls


def test_undo_redo_pdf_highlight_and_protect_native_undo(request):
    p, calls = request.getfixturevalue('original')
    line = p.locator('[data-pdf-page="1"] .textLayer span').first
    select(p, line)
    p.get_by_title('高亮', exact=True).click()
    mark = p.locator('.pdfNote').first
    expect(mark).to_be_visible()
    p.keyboard.press('Control+z')
    expect(mark).to_have_count(0, timeout=1800)
    assert not notes(p)
    p.keyboard.press('Control+Shift+z')
    expect(mark).to_be_visible()
    question = p.locator('.companion textarea')
    question.click()
    p.keyboard.type('x')  # Only one native edit: grouping consecutive keys is browser-dependent.
    expect(question).to_have_value('x')
    p.keyboard.press('Control+z')
    expect(question).to_have_value('')
    expect(mark).to_be_visible()
    mark.click()
    p.get_by_placeholder('写下你的想法…').fill('Keep this annotation')
    p.get_by_text('保存批注', exact=True).click()
    expect(p.get_by_role('dialog')).not_to_be_visible()
    mark.click()
    d = p.get_by_role('dialog')
    d.get_by_role('button', name='取消划线', exact=True).click()
    expect(mark).to_have_count(0)
    saved, = notes(p)
    assert saved['text'] == 'Keep this annotation' and saved['quote'] and not saved['pdfRects']
    p.keyboard.press('Control+z')
    expect(mark).to_be_visible()
    assert notes(p)[0]['text'] == 'Keep this annotation'
    p.keyboard.press('Control+z')
    expect(mark).not_to_have_attribute('title', 'Keep this annotation')
    assert notes(p)[0]['text'] == ''
    p.get_by_role('button', name='撤销划线', exact=True).click()
    expect(mark).to_have_count(0)
    p.get_by_role('button', name='重做划线', exact=True).click()
    expect(mark).to_be_visible()
    p.keyboard.press('Control+y')
    expect(mark).to_have_attribute('title', 'Keep this annotation')
    assert len(notes(p)) == 1 and not calls


def test_reflow_highlight_history_and_failed_delete_remains_retryable(request):
    p = request.getfixturevalue('browser_page')
    p.get_by_text('Light propagation', exact=True).first.click()
    el = p.locator('[data-side=en]').first
    select(p, el)
    p.get_by_title('高亮', exact=True).click()
    mark = el.locator('mark')
    expect(mark).to_be_visible()
    mark.click()
    p.route('**/api/notes/*', lambda route: route.fulfill(status=503, json={'detail': '稍后重试'}), times=1)
    remove = p.get_by_role('dialog').get_by_role('button', name='取消划线', exact=True)
    remove.click(timeout=1800)
    expect(p.get_by_role('dialog')).to_contain_text('稍后重试')
    assert len(notes(p)) == 1
    remove.click()
    expect(mark).to_have_count(0)
    p.keyboard.press('Control+z')
    expect(mark).to_be_visible()
    p.keyboard.press('Control+z')
    expect(mark).to_have_count(0)
    assert not notes(p)
    select(p, el)
    p.get_by_title('高亮', exact=True).click()
    expect(mark).to_be_visible()
    expect(p.get_by_role('button', name='重做划线')).to_have_count(0)
    assert len(notes(p)) == 1
