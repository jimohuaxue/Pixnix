from io import BytesIO

from openpyxl import load_workbook
from playwright.sync_api import expect

from tests.test_browser import browser_page  # noqa: F401
from tests.test_pdf_reader import original  # noqa: F401


def test_capture_compare_export_and_open_exact_pdf(request):
    p, calls = request.getfixturevalue('original')
    p.get_by_label('跳转 PDF 页码').select_option('2')
    line = p.locator('[data-pdf-page="2"] .textLayer span').first
    expect(line).to_be_in_viewport()
    line.select_text()
    line.dispatch_event('mouseup')
    p.locator('.float').get_by_title('存为证据卡').click(timeout=1800)
    dlg = p.get_by_role('dialog')
    expect(dlg).to_contain_text('Photonic device 2')
    dlg.get_by_label('指标 / 主题').fill('器件类型')
    dlg.get_by_label('数值或结论').fill('coupler')
    dlg.get_by_label('研究方式').select_option('实验')
    dlg.get_by_role('button', name='保存证据卡').click()
    expect(dlg).not_to_be_visible()
    p.get_by_title('框选图表或公式提问').click()
    box = p.locator('[data-pdf-page="2"]').bounding_box()
    p.mouse.move(box['x']+box['width']*.1, box['y']+box['height']*.15)
    p.mouse.down()
    p.mouse.move(box['x']+box['width']*.52, box['y']+box['height']*.31, steps=5)
    p.mouse.up()
    p.get_by_role('button', name='保存框选为证据卡').click()
    dlg.get_by_label('指标 / 主题').fill('器件结构')
    dlg.get_by_role('button', name='保存证据卡').click()
    expect(dlg).not_to_be_visible()
    p.get_by_title('本篇证据卡').click()
    expect(dlg.locator('.evidenceItem')).to_have_count(2)
    dlg.locator('img').first.evaluate('img=>img.decode()')
    dlg.get_by_label('关闭', exact=True).click()
    p.get_by_title('返回文献库').click()
    p.get_by_label('全选', exact=True).check()
    p.get_by_role('button', name='参数对比', exact=True).click()
    expect(dlg.get_by_role('table')).to_contain_text('Light propagation')
    expect(dlg.get_by_role('table')).to_contain_text('coupler')
    dlg.get_by_label('新增对比指标').fill('串扰')
    dlg.get_by_label('新增对比指标').press('Enter')
    expect(dlg.get_by_role('table')).to_contain_text('串扰')
    with p.expect_download() as pending:
        dlg.get_by_role('button', name='导出 Excel').click()
    wb = load_workbook(BytesIO(pending.value.path().read_bytes()))
    assert wb['证据明细'].max_row == 3 and wb['论文对比'].max_row == 3
    assert all(cell.value is None for cell in list(wb['论文对比'].columns)[-1][1:])
    with p.expect_popup() as tab:
        dlg.get_by_role('table').get_by_role('link').filter(has_text='coupler').click()
    target = tab.value
    expect(target.get_by_label('跳转 PDF 页码')).to_have_value('2')
    expect(target.locator('[data-pdf-page="2"] .pdfHit').first).to_be_in_viewport()
    target.close()
    p.set_viewport_size({'width': 375, 'height': 770})
    assert dlg.evaluate('el=>el.scrollWidth<=el.clientWidth')
    dlg.get_by_role('button', name='证据列表').click()
    dlg.get_by_label('搜索证据').fill('器件结构')
    expect(dlg.locator('.evidenceItem')).to_have_count(1)
    with p.expect_popup() as tab:
        dlg.get_by_role('link', name='回到原文').click()
    expect(tab.value.locator('[data-pdf-page="2"] .pdfRect')).to_be_in_viewport()
    tab.value.close()
    assert not calls


def test_evidence_highlights_the_selected_occurrence_after_new_version(request):
    import pymupdf

    p = request.getfixturevalue('browser_page')
    base = p.url.split('#')[0]
    headers = {'X-Pixnix': '1'}
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for y in [90, 400]:
            page.insert_text((120, y), 'Repeated value 3 dB')
        paper = p.request.post(base+'api/files', headers=headers, multipart={'file': {
            'name': 'v1.pdf', 'mimeType': 'application/pdf', 'buffer': pdf.tobytes()}}).json()
    pid, did = paper['id'], paper['docs'][0]['id']
    p.goto(base+'#/read/'+pid)
    lines = p.locator('.textLayer span').filter(has_text='Repeated value')
    expect(lines).to_have_count(2)
    lines.last.select_text()
    lines.last.dispatch_event('mouseup')
    p.locator('.float').get_by_title('存为证据卡').click()
    dlg = p.get_by_role('dialog')
    dlg.get_by_label('指标 / 主题').fill('重复数值')
    dlg.get_by_role('button', name='保存证据卡').click()
    expect(dlg).not_to_be_visible()
    version = p.request.post(base+'api/files', headers=headers, multipart={
        'file': {'name': 'v2.txt', 'mimeType': 'text/plain', 'buffer': b'Other edition.'},
        'pid': pid, 'part': 'version'}).json()['docs'][1]['id']
    assert p.request.post(base+f'api/papers/{pid}/primary', headers=headers,
                          data={'expected': did, 'doc': version}).ok
    card, = p.request.get(base+'api/evidence').json()
    p.goto(base+'#/evidence/'+card['id'])
    expect(p.get_by_label('切换附件版本')).to_have_value(did)
    expect(lines.last).to_have_class('pdfHit', timeout=2000)
    expect(lines.first).not_to_have_class('pdfHit')
