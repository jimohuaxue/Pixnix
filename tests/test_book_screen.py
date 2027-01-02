import re

from playwright.sync_api import expect

from tests.test_book_reader import block, book, panels
from tests.test_browser import browser_page  # noqa: F401


def test_auto_columns_and_book_tools(request, tmp_path):
    p = request.getfixturevalue('browser_page')
    pid, _ = book(tmp_path, 'story.epub', [
        block('c1', '第一章 潮汐', 'heading'),
        *[block(f'p{i}', f'第{i}段 ' + '一条船靠向码头。'*8) for i in range(45)],
        block('c2', '第二章 星光', 'heading'), block('end', '归来。')])
    p.goto(p.url.split('#')[0] + f'#/read/{pid}')
    view = p.locator('.bookView')
    expect(view).to_have_attribute('data-columns', '2', timeout=1600)
    first = view.get_by_text('第0段', exact=False)
    expect(first).to_be_in_viewport()
    p.get_by_title('下一页').click()
    expect(first).not_to_be_in_viewport()
    expect(view).not_to_contain_text('第二章')
    block_id = p.evaluate("() => JSON.parse(localStorage[Object.keys(localStorage).find(k => k.startsWith('book-position:'))]).block")
    # Chromium's IntersectionObserver can report zero for the second fragment
    # of a paragraph spanning a column break. Verify the rendered fragments.
    def anchored():
        p.wait_for_function("""id => {
            const pane = document.querySelector('.bookView');
            const node = pane?.querySelector(`[data-book-block="${id}"]`);
            if (!node) return false;
            const box = pane.getBoundingClientRect();
            return [...node.getClientRects()].some(r => r.left < box.right && r.right > box.left && r.top < box.bottom && r.bottom > box.top);
        }""", arg=block_id)
    anchored()
    p.get_by_title('放大字号').click()
    anchored()
    p.reload()
    anchored()
    p.get_by_title('缩小字号').click()
    p.get_by_label('章节目录').select_option(index=1)
    p.get_by_label('章节目录').select_option(index=0)
    p.get_by_title('下一页').click()
    p.get_by_title('上一页').click()
    expect(first).to_be_in_viewport()
    first.select_text()
    first.dispatch_event('mouseup')
    p.get_by_role('button', name='划线', exact=True).click()
    expect(view.locator('mark').first).to_be_visible()
    p.get_by_title('添加书签').click()
    p.get_by_title('笔记与书签').click()
    expect(p.locator('.bookPanel')).to_contain_text('第一章 潮汐')
    expect(p.locator('.bookPanel')).to_contain_text('第0段')
    p.keyboard.press('Escape')
    p.get_by_title('字体与排版').click()
    p.get_by_role('button', name='霞鹜文楷', exact=True).click()
    p.get_by_role('slider', name='字号大小').press('ArrowRight')
    expect(p.locator('.bookText')).to_have_css('font-family', re.compile('.*LXGW.*'))
    p.keyboard.press('Escape')
    p.set_viewport_size({'width': 375, 'height': 680})
    expect(view).to_have_attribute('data-columns', '1')
    p.get_by_title('目录', exact=True).click()
    expect(p.locator('.bookPanel .bookSummary')).to_contain_text('海岸来信', timeout=1500)
    p.get_by_title('倒序排列').click()
    expect(p.locator('.chapterList button').first).to_have_text('第二章 星光')
    p.get_by_placeholder('搜索章节').fill('星光')
    p.locator('.bookPanel').get_by_text('第二章 星光', exact=True).click()
    expect(view).to_contain_text('归来。')
    p.reload()
    expect(view).to_contain_text('归来。')
    expect(p.locator('.bookText')).to_have_css('font-family', re.compile('.*LXGW.*'))
    p.get_by_title('笔记与书签').click()
    p.locator('.bookPanel').get_by_text('第一章 潮汐', exact=True).first.click()
    expect(first).to_be_in_viewport()
    expect(view.locator('mark').first).to_be_visible()


def test_small_scroll_does_not_remove_previous_bookmark(request, tmp_path):
    p = request.getfixturevalue('browser_page')
    pid, did = book(tmp_path, 'story.epub', [block(f'p{i}', '一条船靠向码头。'*14) for i in range(100)])
    p.goto(p.url.split('#')[0]+f'#/read/{pid}')
    p.get_by_title('阅读方式').click()
    p.get_by_role('button', name='滚动', exact=True).click()
    p.get_by_title('添加书签').click()
    expect(p.get_by_title('移除书签')).to_be_visible()
    p.locator('.bookView').evaluate('el=>el.scrollTop+=12')
    p.wait_for_function("id=>JSON.parse(localStorage['book-position:'+id]).offset>0", arg=did)
    expect(p.get_by_title('添加书签')).to_be_visible(timeout=1200)
    p.get_by_title('添加书签').click()
    expect(p.get_by_title('移除书签')).to_be_visible()
    p.get_by_title('笔记与书签').click()
    expect(p.locator('.bookNote')).to_have_count(2)


def test_comic_double_page_and_width(request, tmp_path):
    p = request.getfixturevalue('browser_page')
    blocks, images = panels(5)
    pid, _ = book(tmp_path, 'story.cbz', blocks, images)
    p.goto(p.url.split('#')[0] + f'#/read/{pid}')
    view = p.locator('.bookView')
    p.get_by_title('阅读方式').click(timeout=1600)
    p.get_by_role('button', name='双页', exact=True).click()
    expect(view.locator('img')).to_have_count(2)
    p.get_by_title('下一页').click()
    expect(view.locator('img').first).to_have_attribute('src', re.compile('.*page%202.png'))
    p.set_viewport_size({'width': 375, 'height': 680})
    expect(view.locator('img')).to_have_count(1)
    p.get_by_title('阅读方式').click()
    p.get_by_role('button', name='适宽', exact=True).click()
    assert view.locator('img').first.bounding_box()['width'] >= view.bounding_box()['width'] * .95


def ctrl_wheel(p, view, delta):
    view.hover()
    p.keyboard.down('Control')
    try:
        p.mouse.wheel(0, delta)
    finally:
        p.keyboard.up('Control')


def test_book_width_and_local_ctrl_wheel(request, tmp_path):
    p = request.getfixturevalue('browser_page')
    pid, _ = book(tmp_path, 'novel.epub', [block('first', '正文题名', 'heading'),
        *[block(f't{i}', f'第{i}段 ' + '落日照亮整条河流。'*9) for i in range(62)]])
    p.goto(p.url.split('#')[0]+f'#/read/{pid}')
    view = p.locator('.bookView')
    expect(view).to_be_visible()
    expect(p.locator('.reader,.chatdock')).to_have_count(0, timeout=1400)
    p.get_by_title('阅读方式').click()
    p.get_by_role('button', name='单栏', exact=True).click()
    sizes = []
    for width in ('舒适', '宽版', '适应宽度'):
        p.get_by_title('阅读方式').click()
        p.get_by_role('button', name=width, exact=True).click()
        sizes.append(view.bounding_box()['width'])
    assert sizes[0] < sizes[1] < sizes[2]
    zoom = p.get_by_label('字号',exact=True)
    old = int(zoom.inner_text())
    p.get_by_title('下一页').click()
    anchor = p.evaluate("JSON.parse(localStorage[Object.keys(localStorage).find(k=>k.startsWith('book-position:'))]).block")
    ctrl_wheel(p,view,-110)
    expect(zoom).to_have_text(str(old+1))
    assert p.evaluate('visualViewport.scale') == 1
    assert p.evaluate("JSON.parse(localStorage[Object.keys(localStorage).find(k=>k.startsWith('book-position:'))]).block") == anchor
    ctrl_wheel(p,view,110)
    expect(zoom).to_have_text(str(old))
    p.reload()
    expect(view).to_be_visible()
    assert view.bounding_box()['width'] == sizes[-1]
    p.set_viewport_size({'width': 320, 'height': 660})
    assert view.bounding_box()['width'] <= 320
    assert p.locator('.bookHead').evaluate('e=>e.scrollWidth<=e.clientWidth')


def test_comic_wheel_zoom_does_not_turn_or_scale_window(request, tmp_path):
    p = request.getfixturevalue('browser_page')
    blocks, images = panels(4)
    pid,_ = book(tmp_path,'comic.cbz',blocks,images)
    p.goto(p.url.split('#')[0]+f'#/read/{pid}')
    view = p.locator('.bookView')
    img = view.locator('img').first
    p.get_by_title('下一页').click()
    old = img.bounding_box()
    ctrl_wheel(p,view,-100)
    expect(p.get_by_title('适应窗口')).to_have_text('125%', timeout=1500)
    assert img.bounding_box()['height'] > old['height']
    ctrl_wheel(p,view,100)
    expect(p.get_by_title('适应窗口')).to_have_text('适页')
    expect(img).to_have_attribute('src', re.compile('.*page%201.png'))
    assert p.evaluate('visualViewport.scale') == 1
