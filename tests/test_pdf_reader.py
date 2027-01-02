from io import BytesIO

import pymupdf
import pytest
from PIL import Image
from playwright.sync_api import expect

from pixnix import ai
from tests.test_browser import browser_page  # noqa: F401


@pytest.fixture
def original(request, monkeypatch):
    page = request.getfixturevalue('browser_page')
    calls = []

    def answer(cfg, messages, limit):
        calls.append(messages)
        return '原图显示了耦合器 [第 1 页]。'

    monkeypatch.setattr(ai, 'complete', answer)
    base = page.url.split('#')[0]
    headers = {'X-Pixnix': '1'}
    with pymupdf.open() as pdf:
        for i in range(1,4):
            page_pdf = pdf.new_page(width=500, height=740)
            page_pdf.insert_text((50,75), f'Photonic device {i} with a single coupler.')
            page_pdf.draw_rect((50,110,260,230),fill=(.2,.6,.8))
        pdf.set_toc([[1,'First chapter',1],[1,'Next chapter',2],[1,'Last chapter',3]])
        paper = page.request.post(base+'api/files', headers=headers, multipart={'file':{
            'name':'optics.pdf','mimeType':'application/pdf','buffer':pdf.tobytes()}}).json()
    assert page.request.put(base+'api/settings',headers=headers,data={
        'mode':'api','model':'vision','base':'https://example.org/v1'}).ok
    page.goto(base+'#/read/'+paper['id'])
    page.locator('[data-pdf-page="1"] canvas').wait_for()
    return page, calls


def test_pdf_primary_toolbar_and_manual_translations(original):
    p, calls = original
    toolbar = p.locator('.workspace .tools')
    expect(toolbar.locator('.modes, .pdfModes')).to_have_count(0, timeout=1200)
    expect(toolbar).not_to_contain_text('翻译')
    p.get_by_title('下一页', exact=True).click()
    expect(p.locator('.pagetools')).to_contain_text('第 2 / 3 页')
    p.get_by_title('更多操作').click()
    p.get_by_role('button', name='译文与对照', exact=True).click()
    expect(toolbar.get_by_role('button', name='双栏')).to_be_visible()
    expect(p.locator('.paperblock').first).to_be_visible()
    p.evaluate("() => { for (const k of Object.keys(localStorage)) if (k.startsWith('pdf-page:')) localStorage.setItem(k.replace('pdf-page:', 'pdf-mode:'), 'text'); }")
    p.reload()
    expect(p.locator('.pagetools')).to_contain_text('第 2 / 3 页')
    expect(toolbar.locator('.modes, .pdfModes')).to_have_count(0)
    assert not calls


@pytest.mark.parametrize('drawer', [False, True], ids=['reader', 'comparison'])
def test_pdf_middle_drag_pans_only_the_zoomed_pane(original, drawer):
    p, calls = original
    if drawer:
        p.get_by_title('更多操作').click()
        p.get_by_role('button', name='译文与对照', exact=True).click()
        p.get_by_role('button', name='展开原版 PDF').click()
        p.locator('.pdfSheet img').evaluate('img => img.decode()')
    pane = p.locator('.pdfSheet' if drawer else '.viewport')
    zoom = p.get_by_title('放大原页' if drawer else '放大 PDF', exact=True)
    zoom.click()
    zoom.click()
    p.wait_for_function('el => el.scrollWidth - el.clientWidth >= 150', arg=pane.element_handle())
    # Let the comparison drawer finish centering after its resize observer fires.
    pane.evaluate('() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))')
    offsets = 'el => [el.scrollLeft, el.scrollTop]'
    if drawer:
        text_position = p.locator('.viewport').evaluate(offsets)
        box = pane.bounding_box()
    else:
        # Start on actual selectable text, not just a blank margin.
        line = p.locator('[data-pdf-page="1"] .textLayer span').first
        expect(line).to_be_in_viewport()
        box = line.bounding_box()
    before = pane.evaluate(offsets)
    x, y = box['x'] + box['width'] / 2, box['y'] + box['height'] / 2
    p.mouse.move(x, y)
    p.mouse.down(button='middle')
    # Fractional steps must not accumulate per-event scroll rounding errors.
    p.mouse.move(x - 85, y - 55, steps=8)
    assert pane.evaluate(offsets) == pytest.approx([before[0] + 85, before[1] + 55], abs=1)
    expect(pane).to_have_css('cursor', 'grabbing')
    p.mouse.move(x - 25, y - 15, steps=4)
    p.mouse.up(button='middle')
    p.mouse.move(x + 30, y + 20)
    assert pane.evaluate(offsets) == pytest.approx([before[0] + 25, before[1] + 15], abs=1)
    expect(pane).not_to_have_css('cursor', 'grabbing')
    assert not p.evaluate('getSelection().toString()')
    expect(p.locator('.float, .pdfRect, .quotechip')).to_have_count(0)
    if drawer:
        assert p.locator('.viewport').evaluate(offsets) == text_position
    assert not calls


def test_pdf_drag_paints_selection_background_but_no_second_text(original):
    p, calls = original
    line = p.locator('[data-pdf-page="1"] .textLayer span').first
    expect(line).to_be_in_viewport()
    # An app-wide selection theme must not paint the PDF.js glyphs over the canvas.
    p.add_style_tag(content='::selection { color: #142b45 !important; text-shadow: 2px 0 #142b45; }')
    box = line.bounding_box()
    y = box['y'] + box['height'] / 2

    def pixels():
        return Image.open(BytesIO(p.screenshot(clip=box))).convert('L')

    before = pixels()
    p.mouse.move(box['x'] + 1, y)
    p.mouse.down()
    p.mouse.move(box['x'] + box['width'] - 1, y, steps=8)
    selected = pixels()
    p.mouse.up()
    assert 'single coupler' in p.evaluate('getSelection().toString()')
    # On white paper a translucent blue selection may tint blank pixels,
    # but never add dark strokes in the spaces around the printed letters.
    blank = before.point(lambda value: 255 if value > 245 else 0)
    histogram = selected.histogram(mask=blank)
    assert sum(histogram[160:240]) > 100
    assert sum(histogram[:140]) == 0
    p.locator('.float').get_by_text('问 AI', exact=True).click()
    expect(p.locator('.quotechip')).to_contain_text('single coupler')
    assert not calls


def test_pdf_bookmark_and_saved_highlight(original):
    p, calls = original
    p.get_by_role('button',name='Next chapter').click(timeout=1500)
    line = p.locator('[data-pdf-page="2"] .textLayer span').first
    expect(line).to_be_in_viewport()
    line.select_text()
    line.dispatch_event('mouseup')
    p.get_by_title('高亮',exact=True).click()
    expect(p.locator('.pdfNote').first).to_be_visible()
    p.reload()
    expect(p.locator('[data-pdf-page="2"] .pdfNote').first).to_be_in_viewport()
    p.get_by_title('下一页',exact=True).click()
    p.locator('.outlineTabs button').last.click()
    p.locator('.snippet').first.click()
    expect(p.get_by_label('跳转 PDF 页码')).to_have_value('2')
    assert not calls


def test_pdf_crop_confirmation_and_backlink(original):
    p, calls = original
    p.get_by_title('框选图表或公式提问').click()
    box = p.locator('[data-pdf-page="1"]').bounding_box()
    p.mouse.move(box['x']+box['width']*.1, box['y']+box['height']*.12)
    p.mouse.down()
    p.mouse.move(box['x']+box['width']*.55,box['y']+box['height']*.35,steps=5)
    p.mouse.up()
    expect(p.locator('.quotechip')).to_contain_text('框选图像')
    p.locator('.companion textarea').fill('图里有什么？')
    p.once('dialog',lambda d:d.dismiss())
    p.get_by_title('发送', exact=True).click()
    assert not calls
    p.once('dialog',lambda d:d.accept())
    p.get_by_title('发送',exact=True).click()
    expect(p.locator('.answer')).to_contain_text('耦合器')
    assert len(calls)==1 and calls[0][-1]['content'][1]['type']=='image_url'
    p.get_by_title('下一页',exact=True).click()
    p.locator('.answer button').click()
    expect(p.locator('.pdfRect')).to_be_in_viewport()
    assert p.locator('.pdfRect').bounding_box()['width'] == pytest.approx(box['width']*.45,abs=2)


def test_pdf_last_page_on_narrow_screen(original):
    p, calls = original
    p.set_viewport_size({'width':375,'height':880})
    p.get_by_title('收起伴读').click()
    p.get_by_label('跳转 PDF 页码').select_option('3')
    expect(p.locator('[data-pdf-page="3"] canvas')).to_be_in_viewport()
    p.wait_for_timeout(350)
    assert p.get_by_label('跳转 PDF 页码').input_value() == '3'
    assert p.locator('.viewport').evaluate('el=>el.scrollWidth===el.clientWidth')
    assert not calls


def test_pdf_paper_theme_keeps_original_canvas_and_draft(original):
    p, calls = original
    p.emulate_media(color_scheme='dark')
    p.get_by_label('跳转 PDF 页码').select_option('2')
    sheet = p.locator('[data-pdf-page="2"]')
    line = sheet.locator('.textLayer span').first
    expect(line).to_be_in_viewport()
    canvas = sheet.locator('canvas')
    expect(canvas).to_have_css('filter', 'none')
    p.locator('.companion textarea').fill('尚未发送')
    colors = p.locator('.pagetools').get_by_label('PDF 纸张')
    expect(colors).to_have_value('original', timeout=1500)
    prev = canvas.element_handle()
    box = line.bounding_box()
    colors.select_option('night')
    expect(canvas).not_to_have_css('filter', 'none')
    assert prev.evaluate('c => c.isConnected')
    assert line.bounding_box() == box
    expect(line).to_have_css('color', 'rgba(0, 0, 0, 0)')
    expect(p.locator('.companion textarea')).to_have_value('尚未发送')
    p.emulate_media(color_scheme='light')
    expect(p.locator('.companion')).to_have_css('background-color', 'rgb(255, 255, 255)')
    expect(canvas).not_to_have_css('filter', 'none')
    colors.select_option('follow')
    expect(canvas).to_have_css('filter', 'none')
    p.emulate_media(color_scheme='dark')
    expect(canvas).not_to_have_css('filter', 'none')
    expect(p.get_by_label('跳转 PDF 页码')).to_have_value('2')
    p.reload()
    expect(colors).to_have_value('follow')
    expect(sheet.locator('canvas')).not_to_have_css('filter', 'none')
    line.select_text()
    line.dispatch_event('mouseup')
    p.get_by_title('高亮', exact=True).click()
    expect(sheet.locator('.pdfNote')).to_have_css('mix-blend-mode', 'screen')
    p.get_by_title('设置', exact=True).click()
    p.get_by_role('dialog').get_by_label('PDF 纸张').select_option('original')
    p.keyboard.press('Escape')
    expect(colors).to_have_value('original')
    expect(canvas).to_have_css('filter', 'none')
    expect(sheet.locator('.pdfNote')).to_have_css('mix-blend-mode', 'multiply')
    assert not calls


def test_pdf_paper_controls_fit_the_reading_pane(original):
    p, calls = original
    p.locator('.pagetools').get_by_label('PDF 纸张').select_option('night')
    p.get_by_title('放大 PDF').click()
    for width in (1024, 390, 320):
        p.set_viewport_size({'width': width, 'height': 820})
        tools = p.locator('.pagetools')
        assert tools.evaluate('el => el.scrollWidth <= el.clientWidth && el.clientHeight <= 48'), width
        assert p.locator('.appbar .logo').evaluate('el => el.scrollWidth <= el.clientWidth'), width
        expect(tools.get_by_role('button', name='识别公式')).to_be_in_viewport()
        expect(tools.get_by_label('PDF 纸张')).to_be_in_viewport()
        expect(p.locator('.companion textarea')).to_be_in_viewport()
    assert not calls
