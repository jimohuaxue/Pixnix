"""Browser checks for search navigation against the compiled reader."""

import pymupdf
from playwright.sync_api import expect

from pixnix.files import attach
from pixnix.store import Shelf
from tests.test_browser import browser_page  # noqa: F401


def test_search_hit_opens_right_attachment_page_and_returns_to_results(request, tmp_path):
    page = request.getfixturevalue('browser_page')
    with pymupdf.open() as pdf:
        for n in range(1, 4):
            pdf.new_page().insert_text((55, 70), f'Laser waveguide {n}')
        raw = pdf.tobytes()
    shelf = Shelf(tmp_path)
    with shelf.db(True) as db:
        pid = shelf.save(db, {'title':'Integrated photonics'})['id']
        attach(db, pid, 'main', 'intro.txt', b'Intro', {'blocks': [
            {'id':'title', 'kind':'text', 'en':'Introduction', 'zh':'', 'label':'Introduction'}]})
        blocks = [{'id':str(n), 'kind':'text', 'label':'Body', 'en': f'Laser waveguide {n}',
                   'zh':f'激光波导 {n}', 'page':n} for n in range(1, 4)]
        did = attach(db, pid, 'supp', 'optics.pdf', raw, {'blocks':blocks, 'pages':3})
    page.reload()
    page.evaluate('(id) => localStorage.setItem("pdf-mode:"+id, "text")', did)
    page.keyboard.press('Control+k')
    box = page.get_by_placeholder('搜索标题、作者、DOI 或全文')
    box.fill('激光波导')
    box.press('Enter')
    dlg = page.get_by_role('dialog')
    expect(dlg).to_contain_text('全库检索')
    dlg.get_by_label('检索范围').select_option('zh')
    hits = dlg.locator('.searchHit')
    expect(hits).to_have_count(3)
    expect(hits.nth(1)).to_contain_text('第 2 页')
    expect(hits.nth(1)).to_contain_text('补充材料')
    expect(hits.nth(1).locator('mark')).to_have_text('激光波导')
    hits.nth(1).click()
    expect(page.get_by_label('跳转 PDF 页码')).to_have_value('2')
    expect(page.locator('[data-pdf-page="2"] .pdfHit').first).to_be_in_viewport()
    assert did in page.url and '激光波导' not in page.url
    page.get_by_title('返回文献库').click()
    expect(dlg.get_by_label('检索范围')).to_have_value('zh')
    expect(hits).to_have_count(3)
    page.set_viewport_size({'width': 390, 'height': 740})
    assert dlg.evaluate('el=>el.scrollWidth<=el.clientWidth')
    dlg.get_by_label('检索范围').select_option('all')
    dlg.get_by_label('全库关键词').fill('travels')
    expect(hits).to_have_count(1)
    hits.first.click()
    expect(page.locator('[data-item="abstract"]')).to_be_in_viewport()


def test_filtered_highlights_pagination_and_rebuild(request):
    p = request.getfixturevalue('browser_page')
    base = p.url.split('#')[0]
    bib = '\n'.join(f'@article{{x{i},title={{Optical test {i}}},year={{2022}}}}' for i in range(24))
    assert p.request.post(base+'api/import', headers={'X-Pixnix':'1'}, multipart={'file':{
        'name':'sample.bib','mimeType':'text/plain','buffer':bib.encode()}}).ok
    p.reload()
    p.get_by_title('全库检索 · Enter').click()
    dlg = p.get_by_role('dialog')
    box = dlg.get_by_label('全库关键词')
    box.fill('year:2023-2021')
    expect(dlg.get_by_role('alert')).to_contain_text('年份格式')
    box.fill('year:2022 optical')
    hits = dlg.locator('.searchHit')
    expect(hits).to_have_count(20)
    expect(hits.first.locator('mark')).to_have_text('Optical')
    first = hits.first.locator('strong').inner_text()
    dlg.get_by_role('button', name='下一页').click()
    expect(hits).to_have_count(4)
    assert first not in hits.locator('strong').all_inner_texts()
    dlg.get_by_role('button', name='上一页').click()
    expect(hits).to_have_count(20)
    with p.expect_response('**/api/search/rebuild') as response:
        dlg.get_by_role('button',name='重建索引').click()
    assert response.value.ok
    expect(hits).to_have_count(20)
    hits.first.click()
    expect(p.locator('.detail h2')).to_have_text(first)
