"""UI exercises for library-only actions, always against an isolated backend."""
from playwright.sync_api import expect

from tests.test_browser import browser_page  # noqa: F401


def test_trash_restore_and_purge(request):
    p = request.getfixturevalue('browser_page')
    p.get_by_role('button', name='缺少全文').click(timeout=1800)
    expect(p.locator('.entry')).to_have_count(1)
    p.on('dialog', lambda d: d.accept())
    p.get_by_role('button', name='移至回收站', exact=True).click()
    expect(p.locator('.entry')).to_have_count(0)
    p.reload()
    p.get_by_role('button', name='回收站', exact=True).click()
    dlg = p.get_by_role('dialog')
    expect(dlg).to_contain_text('Light propagation')
    dlg.get_by_role('button', name='恢复', exact=True).click()
    expect(p.locator('.entry')).to_have_count(1)
    p.keyboard.press('Escape')
    p.get_by_role('button', name='移至回收站', exact=True).click()
    expect(p.locator('.entry')).to_have_count(0)
    p.get_by_role('button', name='回收站', exact=True).click()
    dlg.get_by_role('button', name='永久删除', exact=True).click()
    expect(dlg).to_contain_text('回收站为空')
    assert not p.request.get(p.url.split('#')[0]+'api/trash').json()


def test_view_duplicates_merge_and_restore(request):
    p = request.getfixturevalue('browser_page')
    base = p.url.split('#')[0]
    assert p.request.post(base+'api/papers',headers={'X-Pixnix':'1'},data={
        'title':'Light: propagation', 'year':'2016'}).ok
    p.reload()
    p.get_by_role('button',name='疑似重复',exact=True).click(timeout=1800)
    dlg = p.get_by_role('dialog')
    dlg.get_by_role('button',name='对比合并').click()
    expect(dlg).to_contain_text('2016')
    p.once('dialog',lambda d:d.accept())
    dlg.get_by_role('button',name='确认合并').click()
    expect(p.locator('.entry')).to_have_count(1)
    p.keyboard.press('Escape')
    p.get_by_role('button',name='整理记录',exact=True).click()
    p.once('dialog',lambda d:d.accept())
    dlg.get_by_role('button',name='撤销合并').click()
    expect(p.locator('.entry')).to_have_count(2)


def test_large_list_pages_without_losing_selection_or_search(request):
    p = request.getfixturevalue('browser_page')
    base = p.url.split('#')[0]
    bib = '\n'.join(f'@article{{key{i},title={{Test record {i:03d}}}}}' for i in range(205))
    result = p.request.post(base+'api/import',headers={'X-Pixnix':'1'},multipart={'file':{
        'name':'list.bib','mimeType':'text/plain','buffer':bib.encode()}})
    assert result.ok and len(result.json()['ids']) == 205
    p.reload()
    p.get_by_label('排序', exact=True).select_option('标题')
    expect(p.locator('.entry')).to_have_count(100, timeout=1500)
    p.get_by_label('全选', exact=True).check()
    expect(p.locator('.tablehead')).to_contain_text('已选 206 篇')
    p.get_by_role('button', name='下一页文献').click()
    assert p.locator('.entry input[type=checkbox]').first.is_checked()
    p.get_by_placeholder('搜索标题、作者、DOI 或全文').fill('Test record 204')
    expect(p.locator('.entry')).to_have_count(1)
    expect(p.locator('.entry')).to_contain_text('Test record 204')
