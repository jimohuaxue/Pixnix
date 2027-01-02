from playwright.sync_api import expect

from tests.test_book_reader import block, book
from tests.test_browser import browser_page  # noqa: F401
from tests.test_ebooks import cbz, epub


def test_book_categories_are_independent(request):
    p = request.getfixturevalue('browser_page')
    api = p.url.split('#')[0] + 'api/'
    headers = {'X-Pixnix': '1'}
    for name, data in [('story.epub', epub()), ('frames.cbz', cbz())]:
        resp = p.request.post(api+'files', headers=headers, multipart={
            'file': {'name': name, 'mimeType': 'application/octet-stream', 'buffer': data},
            'bookCollection': '小说' if name.endswith('epub') else '漫画'})
        assert resp.ok
    assert not p.request.get(api+'collections').json()
    p.reload()
    expect(p.locator('.entry')).to_have_count(1, timeout=1600)
    p.get_by_role('button', name='文献库对话', exact=True).click()
    expect(p.get_by_label('整理范围').locator('option').first).to_have_text('整个文献库 · 1 项')
    p.keyboard.press('Escape')
    p.get_by_role('button', name='电子书').click()
    grid = p.get_by_role('region', name='封面书架')
    expect(grid.locator('.bookTile')).to_have_count(2)
    covers = grid.locator('.bookTile img')
    expect(covers).to_have_count(2)
    assert covers.evaluate_all('imgs => Promise.all(imgs.map(i => i.decode())).then(() => imgs.every(i => i.naturalWidth > 0))')
    p.get_by_role('button', name='分类 小说', exact=True).click()
    expect(grid.locator('.bookTile')).to_have_count(1)
    grid.get_by_title('更多操作').click()
    p.get_by_role('menuitem', name='移动到分类').click()
    p.get_by_label('书籍分类', exact=True).fill('文学')
    p.get_by_role('button', name='应用').click()
    expect(p.get_by_role('dialog')).not_to_be_visible()
    p.reload()
    p.get_by_role('button', name='分类 文学', exact=True).click()
    grid.get_by_role('button', name='阅读 潮汐手记').click()
    expect(p.locator('.bookReader')).to_be_visible()
    p.get_by_title('返回文献库').click()
    expect(grid).to_be_visible()
    assert not p.request.get(api+'collections').json()
    assert not p.request.get(api+'projects').json()
    p.get_by_role('button', name='全部文献').click()
    expect(p.locator('.entry')).to_have_count(1)
    expect(p.locator('.entry').first).to_contain_text('Light propagation')
    assert sorted(x.get('bookCollection', '') for x in p.request.get(api+'papers').json()) == ['', '文学', '漫画']


def test_older_books_get_a_readable_fallback(request, tmp_path):
    p = request.getfixturevalue('browser_page')
    book(tmp_path, 'demo.mobi', [block('start', '没有图片的书。')])
    p.reload()
    p.set_viewport_size({'width': 375, 'height': 685})
    p.get_by_title('打开导航').click()
    p.get_by_role('button', name='电子书').click()
    expect(p.locator('.bookTile .bookCover')).to_contain_text('海岸来信', timeout=1600)
    assert p.locator('.bookGrid').evaluate('el=>el.scrollWidth <= el.clientWidth')
    p.get_by_role('button', name='阅读 海岸来信').click()
    expect(p.locator('.bookView')).to_contain_text('没有图片的书。')


def test_shelf_import_and_filter_reset(request):
    p = request.getfixturevalue('browser_page')
    p.get_by_role('button', name='电子书').click()
    p.get_by_title('添加电子书').click()
    dialog = p.get_by_role('dialog')
    dialog.get_by_label('书籍分类').fill('文学')
    dialog.locator('input[type=file]').set_input_files({
        'name':'poem.epub', 'mimeType':'application/epub+zip', 'buffer':epub()})
    expect(dialog).not_to_be_visible()
    p.get_by_role('button',name='分类 文学').click()
    expect(p.locator('.bookTile')).to_have_count(1)
    p.locator('.libsearch input').fill('missing title')
    p.get_by_role('button', name='清除筛选').click()
    expect(p.locator('.bookTile')).to_have_count(1, timeout=1400)
    expect(p.locator('.entry')).to_have_count(0)
    p.get_by_label('全选', exact=True).check()
    p.get_by_role('button', name='移动到分类', exact=True).click()
    dialog.get_by_label('书籍分类').fill('散文')
    dialog.get_by_role('button', name='应用').click()
    expect(p.locator('.libtitle h1')).to_have_text('散文')
    p.get_by_role('button',name='全部文献').click()
    expect(p.get_by_title('散文',exact=True)).to_have_count(0)


def test_mixed_project_keeps_book_moves_and_chat_separate(request):
    p = request.getfixturevalue('browser_page')
    api = p.url.split('#')[0] + 'api/'
    headers = {'X-Pixnix': '1'}
    project = p.request.post(api+'projects', headers=headers, data={'name': '阅读'}).json()['id']
    pid = p.request.get(api+'papers').json()[0]['id']
    assert p.request.post(api+'projects/'+project+'/members', headers=headers, data={'ids':[pid], 'action':'add'}).ok
    assert p.request.post(api+'files', headers=headers, multipart={
        'file': {'name': 'story.epub', 'mimeType': 'application/epub+zip', 'buffer': epub()}, 'project': project}).ok
    p.reload()
    p.get_by_title('查看项目 阅读').click()
    p.get_by_label('选择 潮汐手记').check()
    p.get_by_title('文献库对话').click()
    expect(p.get_by_label('整理范围')).to_have_value('picked', timeout=1400)
    expect(p.get_by_label('整理范围').locator('option:checked')).to_contain_text('0 项')
    p.keyboard.press('Escape')
    move = p.locator('.tablehead').get_by_role('button', name='移动', exact=True)
    p.get_by_label('选择 Light propagation').check()
    expect(move).to_be_disabled()
    p.get_by_label('选择 Light propagation').uncheck()
    move.click()
    p.get_by_label('书籍分类', exact=True).fill('小说')
    p.get_by_role('button', name='应用', exact=True).click()
    expect(p.get_by_role('dialog')).not_to_be_visible()
    expect(p.locator('.libtitle h1')).to_have_text('阅读')
    assert not p.request.get(api+'collections').json()
    assert sorted(x['bookCollection'] for x in p.request.get(api+'papers').json()) == ['', '小说']
