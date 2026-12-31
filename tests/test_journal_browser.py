from playwright.sync_api import expect

from tests.test_browser import browser_page  # noqa: F401
from tests.test_journal_metadata import cover


def test_catalog_and_user_issue_cover(request):
    import base64

    p = request.getfixturevalue('browser_page')
    root = p.url.split('#')[0]
    outbound = []
    p.on('request', lambda r: outbound.append(r.url) if not r.url.startswith((root, 'blob:', 'data:')) else None)
    p.get_by_title('编辑题录').click()
    d = p.get_by_role('dialog')
    d.locator('[name=journal]').fill('Optics Express')
    d.locator('[name=year]').fill('2017')
    expect(d.locator('.journalMatch')).to_contain_text('IF 3.4', timeout=1400)
    d.get_by_role('button', name='保存文献').click()
    expect(d).not_to_be_visible()
    detail = p.locator('.detail')
    expect(detail.locator('.journalCard')).to_contain_text('2025')
    expect(detail.locator('.journalCard')).to_contain_text('期刊识别图')
    expect(p.locator('.entry .journalIF')).to_contain_text('IF 3.4')
    assert p.locator('.entry .journalThumb').get_attribute('src').startswith('data:image/svg+xml,')
    assert p.locator('.entry .journalThumb').evaluate('async img=>{await img.decode();return img.naturalWidth>0}')
    expect(detail.locator('.metadataDetails')).to_contain_text('2017')
    expect(detail.get_by_role('link', name='IF 来源')).to_have_attribute('href', 'https://opg.optica.org/library/docs/catalog.pdf#page=5')
    p.get_by_title('编辑题录').click()
    d.locator('[name=volume]').fill('25')
    d.locator('[name=issue]').fill('1')
    d.locator('[name=impactFactor]').fill('4.20')
    d.locator('[name=impactYear]').fill('2017')
    d.locator('[name=impactSource]').fill('年度报告')
    d.get_by_label('选择封面图片').set_input_files({'name': 'issue.png', 'mimeType': 'image/png',
                                                'buffer': base64.b64decode(cover()['image'])})
    d.get_by_label('封面类型').select_option('issue')
    expect(d.locator('.journalPreview img')).to_be_visible()
    d.get_by_role('button', name='保存文献').click()
    expect(d).not_to_be_visible()
    p.reload()
    expect(detail.locator('.journalCard')).to_contain_text('当期封面')
    expect(detail.locator('.metadataDetails')).to_contain_text('年度报告')
    expect(p.locator('.entry .journalIF')).to_contain_text('4.20')
    img = detail.locator('.journalCard img')
    assert img.evaluate('async img=>{await img.decode();return img.naturalHeight===640}')
    src = img.get_attribute('src')
    assert '/cover/' in src
    p.get_by_role('button', name='论文地图', exact=True).click()
    expect(d.locator('.atlasInspector')).to_contain_text('IF 4.20')
    expect(d.locator('.atlasInspector img')).to_have_attribute('src', src)
    p.keyboard.press('Escape')
    p.get_by_title('编辑题录').click()
    d.get_by_role('button', name='移除自定义封面').click()
    d.locator('[name=impactFactor]').fill('')
    d.locator('[name=impactYear]').fill('')
    d.locator('[name=impactSource]').fill('')
    p.set_viewport_size({'width':375, 'height':790})
    assert d.evaluate('el=>el.scrollWidth<=el.clientWidth')
    d.get_by_role('button', name='保存文献').click()
    expect(d).not_to_be_visible()
    expect(p.locator('.entry .journalIF')).to_contain_text('IF 3.4')
    assert p.request.get(root+src.lstrip('/')).status == 404
    assert not outbound
