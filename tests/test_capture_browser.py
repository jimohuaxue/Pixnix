"""Browser connector handoff: untrusted page metadata, never a write command."""
import json
from pathlib import Path
from urllib.parse import quote

from playwright.sync_api import expect

from tests.test_browser import browser_page  # noqa: F401


def test_collect_page_citation_metadata(request):
    page = request.getfixturevalue('browser_page')
    page.route('https://journal.example.org/**', lambda r: r.fulfill(content_type='text/html', body='''
        <title>Fallback</title><meta name="citation_title" content="  Optical   mesh ">
        <meta name="citation_author" content="A. Lee"><meta name="citation_author" content="B. Lewis">
        <meta name="citation_journal_title" content="Optical Letters">
        <meta name="citation_publication_date" content="2026/02/03">
        <meta name="citation_doi" content="https://doi.org/10.5555/Example">
        <meta name="citation_pdf_url" content="/files/paper.pdf?temporary=ignore">
        <p>Unrelated prose</p>'''))
    page.goto('https://journal.example.org/paper?temporary=ignore#draft')
    script = Path('firefox/collect.js')
    assert script.is_file()
    item = page.evaluate(script.read_text())
    assert item['title'] == 'Optical mesh' and item['authors'] == 'A. Lee; B. Lewis'
    assert item['journal'] == 'Optical Letters' and item['year'] == '2026'
    assert item['doi'] == '10.5555/example'
    assert item['url'] == 'https://journal.example.org/paper'
    assert item['pdf'] == 'https://journal.example.org/files/paper.pdf'
    assert 'ignore' not in str(item) and 'Unrelated' not in str(item)


def capture(base, item):
    return base + '#/capture/' + quote(json.dumps(item, ensure_ascii=False),safe='')


def test_already_consumed_capture_ignores_delayed_hash_event(request):
    page = request.getfixturevalue('browser_page')
    base = page.url.split('#')[0]
    url = capture(base, {'title': 'Pending handoff', 'url': 'https://example.org/paper'})
    # The initial load may consume the capture before the browser dispatches
    # its queued fragment event. At that point the current URL is the library.
    page.goto(url)
    dialog = page.get_by_role('dialog')
    expect(dialog).to_be_visible()
    assert page.url == base+'#/library'
    page.evaluate('''url => {
        window.dispatchEvent(new HashChangeEvent('hashchange', {newURL:url, oldURL:location.href}));
        return new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)));
    }''', url)
    expect(dialog.locator('[name=title]')).to_have_value('Pending handoff', timeout=1200)
    page.keyboard.press('Escape')
    assert len(page.request.get(base+'api/papers').json()) == 1


def test_capture_is_editable_explicit_and_deduplicated(request):
    p = request.getfixturevalue('browser_page')
    base = p.url.split('#')[0]
    projects = base+'api/projects'
    key = p.request.post(projects, headers={'X-Pixnix':'1'},data={'name':'Team'}).json()['id']
    item = {'title':'From web', 'doi':'10.1234/web', 'url':'https://example.org/page?temporary=ignore',
            'pdf':'javascript:alert(1)', 'project':key, 'tags':['not trusted'], 'authors':'A; B'}
    writes = []
    p.on('request', lambda r: writes.append(r.url) if r.method != 'GET' else None)
    p.goto(capture(base,item))
    dlg = p.get_by_role('dialog')
    expect(dlg).to_contain_text('核对网页题录')
    assert p.url == base+'#/library'
    expect(dlg.locator('[name=title]')).to_have_value(item['title'])
    expect(dlg.locator('[name=url]')).to_have_value('https://example.org/page')
    expect(dlg.locator('[name=tags]')).to_have_value('')
    expect(dlg.locator('a')).to_have_count(0)
    expect(dlg.get_by_label('加入研究项目')).to_have_value('')
    p.keyboard.press('Escape')
    assert not writes
    p.goto(capture(base,item))
    dlg.locator('[name=title]').fill('Corrected title')
    dlg.get_by_label('加入研究项目').select_option(key)
    dlg.locator('[name=tags]').fill('test，web')
    dlg.get_by_role('button',name='保存文献').click()
    expect(dlg).not_to_be_visible()
    rows = p.request.get(base+'api/papers').json()
    paper, = [r for r in rows if r['doi']==item['doi']]
    assert paper['title']=='Corrected title' and paper['tags']==['test','web']
    assert p.request.get(projects).json()[0]['ids']==[paper['id']]
    p.goto(capture(base,item))
    expect(dlg).to_contain_text('相同 DOI')
    expect(dlg).to_contain_text('Corrected title')
    expect(dlg.get_by_role('button',name='保存文献')).to_be_disabled()
    assert writes == [base+'api/papers']
    p.reload()
    expect(p.locator('.entry')).to_have_count(2)
    expect(dlg).not_to_be_visible()


def test_compact_capture_duplicate_project_only_and_malformed_data(request):
    p = request.getfixturevalue('browser_page')
    base = p.url.split('#')[0]
    headers = {'X-Pixnix':'1'}
    key = p.request.post(base+'api/projects', headers=headers, data={'name':'Research'}).json()['id']
    existing = p.request.post(base+'api/papers',headers=headers,
                              data={'title':'Existing','doi':'10.1234/unchanged'}).json()
    p.set_viewport_size({'width':390,'height':720})
    p.goto(capture(base, {'url':'https://example.org/my-page', 'title':'Untrusted',
                          'pdf':'https://files.example.org/test.pdf#page=2','doi':existing['doi']}))
    dlg = p.get_by_role('dialog')
    expect(dlg.locator('a')).to_have_attribute('href','https://files.example.org/test.pdf')
    expect(dlg.get_by_role('button',name='保存文献')).to_be_in_viewport(timeout=1500)
    assert dlg.evaluate('d=>d.scrollWidth<=d.clientWidth')
    dlg.get_by_label('加入研究项目').select_option(key)
    dlg.get_by_role('button',name='仅将已有文献加入项目').click()
    expect(dlg).not_to_be_visible()
    assert p.request.get(base+'api/projects').json()[0]['ids']==[existing['id']]
    assert existing in p.request.get(base+'api/papers').json()
    p.goto(base+'#/capture/%zz')
    expect(p.get_by_text('无法识别网页题录，请重新采集或手动录入。')).to_be_visible()
    expect(dlg).not_to_be_visible()
    assert p.url == base+'#/library'


def test_collector_identifies_conferences_and_preprints(request):
    page = request.getfixturevalue('browser_page')
    script = Path('firefox/collect.js').read_text()
    page.route('https://proceedings.mlr.press/**', lambda route: route.fulfill(content_type='text/html',
        body='<meta name="citation_inbook_title" content="ICML"><meta name="citation_publisher" content="PMLR"><title>Network</title>'))
    base = page.url.split('#')[0]
    page.goto('https://proceedings.mlr.press/v48/test.html')
    item=page.evaluate(script)
    assert item['itemType']=='conference' and item['journal']=='ICML' and item['publisher']=='PMLR'
    page.goto(capture(base,item))
    dlg = page.get_by_role('dialog')
    expect(dlg.get_by_label('文献类型')).to_have_value('conference')
    page.route('https://arxiv.org/**', lambda route: route.fulfill(content_type='text/html',body='<title>Preprint</title>'))
    page.goto('https://arxiv.org/abs/1511.06464v1')
    item=page.evaluate(script)
    assert item['itemType']=='preprint' and item['eprint']=='1511.06464v1'
    page.goto(capture(base,item))
    expect(dlg.get_by_label('预印本编号')).to_have_value('1511.06464v1')
