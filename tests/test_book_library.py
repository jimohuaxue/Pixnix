from playwright.sync_api import expect

from tests.test_browser import browser_page  # noqa: F401


def test_library_offers_ebook_formats_and_filter(request):
    page = request.getfixturevalue('browser_page')
    page.get_by_title('添加文献', exact=True).click()
    d = page.get_by_role('dialog')
    allowed = d.locator('input[type=file]').first.get_attribute('accept').split(',')
    assert {'.epub', '.equb', '.mobi', '.cbz', '.pdf', '.bib', '.ris'} <= set(allowed)
    expect(d).to_contain_text('EPUB')
    page.keyboard.press('Escape')
    page.get_by_role('button', name='电子书').click()
    expect(page.locator('.entry')).to_have_count(0)
    expect(page.locator('.dropHint')).to_contain_text('MOBI')
    page.get_by_role('button', name='导入电子书', exact=True).click(timeout=1400)
    expect(d).to_be_visible()
    page.keyboard.press('Escape')
    page.get_by_role('button', name='全部文献').click()
    expect(page.locator('.entry')).to_have_count(1)
