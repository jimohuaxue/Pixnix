from playwright.sync_api import expect

from tests.test_browser import browser_page  # noqa: F401


def test_row_menu_is_independent_of_selection(request):
    p = request.getfixturevalue('browser_page')
    api = p.url.split('#')[0] + 'api/'
    headers = {'X-Pixnix': '1'}
    work = p.request.post(api + 'papers', headers=headers,
                          data={'title': 'Second work', 'tags': ['Old'], 'collection': 'Start'}).json()
    p.reload()
    other = p.get_by_label('选择 Light propagation', exact=True)
    other.check()
    row = p.locator('.entry').filter(has_text='Second work')
    trigger = row.locator('.iconcol button').last
    menu = p.get_by_role('menu')
    dialog = p.get_by_role('dialog')

    def action(name):
        trigger.click()
        expect(menu).to_be_visible(timeout=1500)
        menu.get_by_role('menuitem', name=name, exact=True).click()
        expect(menu).not_to_be_visible()

    action('编辑题录')
    expect(dialog.locator('[name=title]')).to_have_value('Second work')
    p.keyboard.press('Escape')
    action('管理标签')
    dialog.get_by_title('移除标签 Old').click()
    expect(dialog.get_by_title('移除标签 Old')).to_have_count(0)
    dialog.get_by_placeholder('添加标签，回车确认').fill('New')
    dialog.get_by_placeholder('添加标签，回车确认').press('Enter')
    expect(dialog.get_by_title('移除标签 New')).to_be_visible()
    p.keyboard.press('Escape')
    action('移动到分类')
    expect(dialog.get_by_label('目标分类')).to_have_value('Start')
    dialog.get_by_label('目标分类').fill('Research')
    dialog.get_by_role('button', name='应用').click()
    expect(dialog).not_to_be_visible()
    action('管理项目')
    expect(dialog).to_contain_text('管理项目 · 1 篇')
    p.keyboard.press('Escape')
    action('引用与导出')
    expect(dialog.locator('h2')).to_have_text('引用与导出')
    p.keyboard.press('Escape')
    action('添加原文')
    expect(dialog).to_contain_text('Second work')
    dialog.locator('input[type=file]').set_input_files({
        'name': 'body.txt', 'mimeType': 'text/plain', 'buffer': b'Second work\n\nAn original article.'})
    expect(dialog).not_to_be_visible()
    saved = p.request.get(api + 'papers/' + work['id']).json()
    assert saved['collection'] == 'Research' and saved['tags'] == ['New']
    assert saved['docs'][0]['part'] == 'main'
    trigger.click()
    expect(menu.get_by_role('menuitem', name='打开原始文件')).to_have_attribute(
        'href', '/api/docs/' + saved['docs'][0]['id'] + '/file')
    menu.get_by_role('menuitem', name='添加补充材料').click()
    expect(dialog).to_contain_text('Second work')
    p.keyboard.press('Escape')
    expect(other).to_be_checked()
    p.once('dialog', lambda d: d.dismiss())
    action('移至回收站')
    expect(row).to_be_visible()
    p.once('dialog', lambda d: d.accept())
    action('移至回收站')
    expect(row).to_have_count(0)
    expect(other).to_be_checked()
    remaining = p.request.get(api + 'papers').json()
    assert len(remaining) == 1 and remaining[0]['title'] == 'Light propagation'
    assert not remaining[0]['tags'] and not remaining[0]['collection']


def test_menu_keyboard_dismissal_and_mobile_details(request):
    p = request.getfixturevalue('browser_page')
    row = p.locator('.entry')
    trigger = row.locator('.iconcol button').last
    query = p.locator('.libsearch input')
    query.fill('Light')
    row.get_by_role('checkbox').check()
    trigger.press('Enter')
    menu = p.get_by_role('menu')
    expect(menu).to_be_visible(timeout=1500)
    expect(menu.get_by_role('menuitem', name='打开原始文件')).to_have_count(0)
    p.keyboard.press('End')
    expect(menu.get_by_role('menuitem', name='移至回收站')).to_be_focused()
    p.keyboard.press('ArrowDown')
    expect(menu.get_by_role('menuitem').first).to_be_focused()
    p.keyboard.press('Escape')
    expect(menu).not_to_be_visible()
    expect(trigger).to_be_focused()
    expect(query).to_have_value('Light')
    expect(row.get_by_role('checkbox')).to_be_checked()
    trigger.click()
    p.locator('.libtitle h1').click()
    expect(menu).not_to_be_visible()
    p.set_viewport_size({'width': 375, 'height': 492})
    trigger.click()
    expect(menu).to_be_visible()
    assert menu.evaluate('el => {const r = el.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight}')
    menu.get_by_role('menuitem', name='文献详情').click()
    expect(p.locator('aside.detail')).to_be_visible()
    p.get_by_title('关闭详情').click()
    row.get_by_title('星标').click()
    expect(p.locator('aside.detail')).not_to_be_visible()
    row.locator('.byline').click()
    expect(p.locator('aside.detail')).to_be_visible()
