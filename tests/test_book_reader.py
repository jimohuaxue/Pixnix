"""Run the compiled readers against synthetic blocks in a disposable library."""

from io import BytesIO

import pytest
from PIL import Image
from playwright.sync_api import expect

from pixnix.files import attach
from pixnix.store import Shelf
from tests.test_browser import browser_page  # noqa: F401


def block(key, text, kind="text", **fields):
    return {"id": key, "kind": kind, "en": text, "zh": "", "label": key, **fields}


def book(tmp_path, filename, blocks, images=None):
    shelf = Shelf(tmp_path)
    with shelf.db(True) as db:
        pid = shelf.save(db, {"title": "海岸来信", "itemType": "book"})["id"]
        did = attach(db, pid, "main", filename, None, {"blocks": blocks}, images)
        attach(db, pid, "supp", "notes.txt", None, {"blocks": [block("s", "附录")]})
    return pid, did


def test_book_only_reader_keeps_notes_attachments_and_global_draft(request, tmp_path):
    p = request.getfixturevalue("browser_page")
    pid, _ = book(tmp_path, "shore.EPUB", [
        block("c1", "一 · 潮汐", "heading"), block("p1", "天亮前，海风送来了一封信。"),
    ])
    p.goto(p.url.split("#")[0] + f"#/read/{pid}")
    expect(p.locator(".bookReader")).to_contain_text("海风送来")
    expect(p.get_by_role("button", name="标准阅读器")).to_have_count(0, timeout=1200)
    expect(p.locator(".reader,.chatdock")).to_have_count(0)
    p.get_by_title('笔记与书签').click()
    p.get_by_text('写想法', exact=True).click()
    p.get_by_placeholder('写下你的想法…').fill('线索')
    p.get_by_text('保存笔记', exact=True).click()
    expect(p.locator('.bookNote')).to_contain_text('线索')
    p.keyboard.press('Escape')
    p.get_by_title('文献库对话').click()
    expect(p.get_by_label('整理范围')).to_contain_text('整个文献库 · 1 项')
    p.get_by_label('消息',exact=True).fill('未发送的问题')
    p.keyboard.press('Escape')
    p.get_by_title('目录', exact=True).click()
    p.get_by_label('切换附件版本').select_option(index=1)
    expect(p.locator('.viewport')).to_contain_text('附录')
    p.get_by_role('button', name='正文', exact=True).click()
    expect(p.locator('.bookReader')).to_be_visible()
    p.get_by_title('文献库对话').click()
    expect(p.get_by_label('消息',exact=True)).to_have_value('未发送的问题')
    p.keyboard.press('Escape')
    p.get_by_title('笔记与书签').click()
    expect(p.locator('.bookNote')).to_contain_text('线索')
    p.keyboard.press('Escape')
    p.get_by_title('返回文献库').click()
    expect(p.get_by_role('button', name='阅读 海岸来信')).to_be_visible()


def test_novel_chapters_progress_and_resume(request, tmp_path):
    p = request.getfixturevalue("browser_page")
    base = p.url.split("#")[0]
    pid, did = book(tmp_path, "shore.mobi", [
        block("start", "第一章 码头", "heading"), block("first", "潮水退去。"),
        block("sea", "第二章 远航", "heading"),
        *[block(f"p{i}", f"第 {i} 段。" + "远处的船帆正随风起伏。" * 8) for i in range(75)],
        block("end", "第三章 归途", "heading"), block("last", "船靠岸了。"),
    ])
    p.goto(base + f"#/read/{pid}")
    view = p.locator(".bookView")
    expect(view).to_contain_text("第一章")
    expect(view).not_to_contain_text("第二章")
    # The original scrollIntoView/paragraph-offset contract is the scrolling mode.
    p.get_by_title("阅读方式").click()
    p.get_by_role("button", name="滚动", exact=True).click()
    p.keyboard.press("ArrowRight")
    expect(view).to_contain_text("第二章")
    para = view.get_by_text("第 38 段。")
    para.evaluate("el => el.scrollIntoView()")
    expect(para).to_be_in_viewport()
    original = para.evaluate("el => parseFloat(getComputedStyle(el).fontSize)")
    p.get_by_title("放大字号").click()
    assert para.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") > original
    expect(para).to_be_in_viewport()
    p.get_by_title('目录', exact=True).click()
    p.keyboard.press('Escape')
    expect(para).to_be_in_viewport()
    p.reload()
    expect(para).to_be_in_viewport()
    assert para.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") > original
    assert p.evaluate("pid => localStorage.getItem('doc:' + pid)", pid) == did
    p.get_by_label("章节目录").select_option(index=2)
    expect(view).to_contain_text("归途")
    expect(p.locator(".bookReader progress")).to_have_attribute("value", "100")
    p.keyboard.press("ArrowLeft")
    expect(view).to_contain_text("第二章")
    p.get_by_title("上一节").click()
    expect(view).to_contain_text("第一章")
    p.get_by_title("下一节").click()
    expect(view).to_contain_text("第二章")
    for enabled, chapter in [(False, "第一章"), (True, "第二章")]:
        assert p.request.put(base + "api/preferences", headers={"X-Pixnix": "1"},
                             data={"resume": enabled}).ok
        p.reload()
        expect(view).to_contain_text(chapter)


def panels(count):
    images = {}
    blocks = []
    for i in range(count):
        buf = BytesIO()
        Image.new("RGB", (400, 600), (40 + i, 150, 200)).save(buf, "PNG")
        name = f"page {i}.png"
        images[name] = buf.getvalue()
        blocks.append(block(f"img{i}", "", "figure", img=name, width=400, height=600))
    return blocks, images


@pytest.mark.parametrize("extension", ["cbz", "equb"])
def test_comic_turn_zoom_mobile_and_resume(request, tmp_path, extension):
    p = request.getfixturevalue("browser_page")
    blocks, images = panels(5)
    if extension == "equb":
        blocks.insert(0, block("cover", "第一话", "heading"))
        blocks.append(block("afterword", "未完待续"))
    pid, did = book(tmp_path, "shore." + extension, blocks, images)
    p.emulate_media(color_scheme="dark")
    p.goto(p.url.split("#")[0] + f"#/read/{pid}")
    view = p.locator(".bookView")
    img = view.locator("img").first
    expect(img).to_have_attribute("src", f"/api/docs/{did}/image/page%200.png")
    img.evaluate("el => el.decode()")
    expect(img).to_be_in_viewport(ratio=0.99)
    expect(p.locator("html")).to_have_attribute("data-theme", "dark")
    p.get_by_title("下一页").click()
    expect(img).to_have_attribute("src", f"/api/docs/{did}/image/page%201.png")
    p.keyboard.press("ArrowRight")
    expect(img).to_have_attribute("src", f"/api/docs/{did}/image/page%202.png")
    p.reload()
    expect(img).to_have_attribute("src", f"/api/docs/{did}/image/page%202.png")
    p.set_viewport_size({"width": 320, "height": 680})
    for pane in (p.locator(".bookReader"), p.locator(".bookFoot"), view):
        assert pane.evaluate("el => el.scrollWidth <= el.clientWidth")
    before = img.bounding_box()["width"]
    p.get_by_title("放大图片").click()
    assert img.bounding_box()["width"] > before
    p.get_by_title("适应窗口").click()
    expect(img).to_be_in_viewport(ratio=0.99)
    p.get_by_label("跳转页码").select_option(index=4)
    expect(img).to_have_attribute("src", f"/api/docs/{did}/image/page%204.png")
    expect(p.get_by_title("下一页")).to_be_disabled()
    if extension == "equb":
        expect(view).to_contain_text("未完待续")
    p.reload()
    expect(p.locator(".reader")).to_have_count(0)
    expect(img).to_have_attribute("src", f"/api/docs/{did}/image/page%204.png")


def test_long_book_and_explicit_search_target(request, tmp_path):
    p = request.getfixturevalue("browser_page")
    pid, _ = book(tmp_path, "shore.epub", [
        block(f"p{i}", "Sundial" if i == 2210 else f"Page {i}") for i in range(2300)
    ])
    p.goto(p.url.split("#")[0] + f"#/read/{pid}")
    expect(p.locator(".bookText p").first).to_have_text("Page 0")
    assert p.locator(".bookText p").count() < 200
    index = p.get_by_label("章节目录")
    index.select_option(index=index.locator("option").count() - 1)
    expect(p.locator(".bookText p").last).to_have_text("Page 2299")
    p.get_by_title("返回文献库").click()
    p.get_by_title("全库检索 · Enter").click()
    p.get_by_label("全库关键词").fill("Sundial")
    p.locator(".searchHit").click()
    expect(p.locator('[data-book-block="p2210"]')).to_be_in_viewport()
    assert p.locator(".bookText p").count() < 200
    expect(p.locator(".bookView").get_by_text("Sundial")).to_be_in_viewport()
    p.keyboard.press("Control+f")
    p.get_by_placeholder("搜索全书").fill("Page 15")
    p.locator('.bookPanel').get_by_role('button',name='Page 15',exact=True).click()
    expect(p.locator('[data-book-block="p15"]')).to_be_in_viewport()
    p.keyboard.press("Escape")
    p.get_by_title('下一节').click()
    expect(p.locator('[data-book-block="p15"]')).to_have_count(0)
    p.get_by_title('上一节').click()
    expect(p.locator('[data-book-block="p0"]')).to_be_in_viewport()


def test_switch_near_end_of_short_book(request, tmp_path):
    p = request.getfixturevalue("browser_page")
    pid, _ = book(tmp_path, "short.epub", [
        block("intro", "序", "heading"), block("first", "风起。"),
        block("end", "尾声", "heading"), block("last", "风停了。"),
    ])
    p.goto(p.url.split("#")[0] + f"#/read/{pid}")
    p.get_by_title("下一节").click()
    expect(p.locator(".bookView")).to_contain_text("尾声")
    p.get_by_title('阅读方式').click()
    p.get_by_role('button', name='适应宽度', exact=True).click()
    expect(p.locator('[data-book-block="end"]')).to_be_in_viewport()
    expect(p.locator(".bookView")).to_contain_text("尾声")
