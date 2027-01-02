"""Display conversion stays local, without editing the imported book or its notes."""
import pytest
from playwright.sync_api import expect

from tests.test_book_reader import block, book
from tests.test_browser import browser_page  # noqa: F401
from tests.test_ebooks import cbz, epub, mobi


def upload(p, name, data):
    url = p.url.split('#')[0] + 'api/files'
    r = p.request.post(url, headers={'X-Pixnix': '1'}, multipart={
        'file': {'name': name, 'mimeType': 'application/octet-stream', 'buffer': data}})
    assert r.ok, r.status
    return r.json()


def script(p, name):
    p.get_by_title('字体与排版').click()
    choice = p.get_by_role('group', name='简繁转换').get_by_role('button', name=name, exact=True)
    expect(choice).to_be_visible(timeout=1400)
    choice.click()
    expect(choice).to_have_attribute('aria-pressed', 'true')
    p.keyboard.press('Escape')


@pytest.mark.parametrize('ext', ['EPUB', 'equb', 'mobi'])
def test_book_script_conversion_and_search(request, ext):
    p = request.getfixturevalue('browser_page')
    base = p.url.split('#')[0]
    text = '<h1>第一章 風聲</h1><p>窗外的樹葉。理发师剪头发。</p><h1>第二章 歸航</h1><p>白雲飄過。</p>'
    raw = mobi(body=text) if ext == 'mobi' else epub(first='<html><body>'+text+'</body></html>')
    item = upload(p, 'demo.'+ext, raw)
    path = base+'api/papers/'+item['id']
    original = p.request.get(path).json()['docs'][0]
    external = []
    p.route('**/*', lambda r: r.continue_() if r.request.url.startswith(base) else (external.append(r.request.resource_type), r.abort()))
    p.goto(base+'#/read/'+item['id'])
    view = p.locator('.bookView')
    expect(view).to_contain_text('窗外的樹葉。理发师剪头发。')
    script(p, '简体')
    expect(view).to_contain_text('窗外的树叶。理发师剪头发。')
    expect(p.locator('.chapterHint')).to_have_text('第一章 风声')
    p.get_by_title('目录', exact=True).click()
    p.get_by_placeholder('搜索章节').fill('归航')
    expect(p.locator('.chapterList button')).to_have_text('第二章 归航')
    p.keyboard.press('Escape')
    p.keyboard.press('Control+f')
    p.get_by_placeholder('搜索全书').fill('白云')
    p.locator('.chapterList button').filter(has_text='白云飘过。').click()
    expect(view.locator('mark.hit')).to_have_text('白云')
    p.reload()
    expect(view).to_contain_text('白云飘过。')
    p.get_by_label('章节目录').select_option(index=0)
    script(p, '繁體')
    expect(view).to_contain_text('窗外的樹葉。理髮師剪頭髮。')
    script(p, '原文')
    expect(view).to_contain_text('窗外的樹葉。理发师剪头发。')
    assert p.request.get(path).json()['docs'][0] == original
    assert p.request.get(base+'api/docs/'+original['id']+'/file').body() == raw
    assert not external


def test_highlight_uses_original_offsets_and_isolated_script(request, tmp_path):
    p = request.getfixturevalue('browser_page')
    base = p.url.split('#')[0]
    # 㗲 and 𠵾 have different lengths in JavaScript's UTF-16 indexing.
    pid, _ = book(tmp_path, 'one.epub', [block('line', '㗲風聲，書架與頭髮。')])
    p.goto(base+'#/read/'+pid)
    script(p, '简体')
    line = p.locator('[data-book-block=line]')
    expect(line).to_have_text('𠵾风声，书架与头发。')
    line.evaluate("""e => {
        const n=e.firstChild, r=document.createRange(), start=n.data.indexOf('书架');
        r.setStart(n,start); r.setEnd(n,start+2);
        getSelection().removeAllRanges(); getSelection().addRange(r);
    }""")
    line.dispatch_event('mouseup')
    p.get_by_role('button', name='划线', exact=True).click()
    expect(line.locator('mark')).to_have_text('书架')
    saved = p.request.get(base+'api/papers/'+pid).json()['docs'][0]['notes'][0]
    assert (saved['start'],saved['end'],saved['quote']) == (4,6,'書架')
    p.reload()
    expect(line.locator('mark')).to_have_text('书架')
    line.locator('mark').click()
    p.get_by_placeholder('写下你的想法…').fill('自己寫的笔记')
    p.get_by_role('button',name='保存笔记').click()
    expect(p.get_by_role('dialog')).not_to_be_visible()
    script(p, '原文')
    expect(line.locator('mark')).to_have_text('書架')
    script(p, '简体')
    p.get_by_title('笔记与书签').click()
    expect(p.locator('.bookNote')).to_contain_text('自己寫的笔记')
    p.keyboard.press('Escape')
    another = upload(p, 'two.mobi', mobi(body='<p>藍天白雲。</p>'))
    p.goto(base+'#/read/'+another['id'])
    expect(p.locator('.bookView')).to_contain_text('藍天白雲。')
    comic = upload(p, 'comic.cbz', cbz())
    p.goto(base+'#/read/'+comic['id'])
    expect(p.locator('.bookComic')).to_be_visible()
    expect(p.get_by_title('字体与排版')).to_have_count(0)
