"""Runs the compiled site and a real browser against a private disposable shelf."""

import os
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import expect, sync_playwright


@pytest.fixture
def browser_page(tmp_path):
    from pixnix.app import create_app
    from pixnix.store import Shelf

    store = Shelf(tmp_path)
    with store.db(True) as db:
        store.save(
            db,
            {
                "title": "Light propagation",
                "authors": "Test Author",
                "abstract": "Light travels through glass.",
            },
        )
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(tmp_path), host="127.0.0.1", port=port, log_level="error"
        )
    )
    t = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    with sync_playwright() as pw:
        cached = list(
            Path.home().glob(".cache/ms-playwright/chromium-*/chrome-linux*/chrome")
        )
        path = os.getenv("PIXNIX_CHROME") or (str(cached[-1]) if cached else None)
        browser = pw.chromium.launch(executable_path=path)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.set_default_timeout(5000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        try:
            r = page.goto(f"http://127.0.0.1:{port}/#/library")
            assert r.ok, "先构建站点 npm run build"
            yield page
            assert not errors, errors
        finally:
            browser.close()
            server.should_exit = True
            t.join(timeout=3)


def configure_reader(page):
    cfg = {'mode': 'api', 'model': 'reader', 'base': 'https://model.example/v1'}
    assert page.request.put(page.url.split('#')[0]+'api/settings', data=cfg, headers={'X-Pixnix':'1'}).ok
    return cfg


def test_read(browser_page, monkeypatch):
    from pixnix import ai

    page = browser_page
    cfg = configure_reader(page)
    calls = []
    monkeypatch.setattr(ai, 'complete', lambda target, *_: calls.append(target.model) or '光穿过玻璃。')
    page.get_by_text("Light propagation", exact=True).first.click()
    en = page.locator("[data-side=en]").first
    expect(en).to_contain_text("Light travels")
    en.select_text()
    en.dispatch_event("mouseup")
    page.get_by_role("button", name="批注", exact=True).last.click()
    page.get_by_placeholder("写下你的想法…").fill("A note about light")
    page.get_by_text("保存批注", exact=True).click()
    expect(page.locator("mark").first).to_be_visible()
    page.reload()
    expect(page.locator("mark").first).to_be_visible()
    translate = page.get_by_text("翻译此段", exact=True).first
    page.once('dialog', lambda d: d.dismiss())
    translate.click()
    assert not calls
    page.once('dialog', lambda d: d.accept())
    translate.click()
    expect(page.locator("[data-side=zh]").first).to_contain_text("玻璃")
    ask = page.get_by_placeholder("就这篇论文提问…")
    ask.fill("光穿过什么？")
    page.once('dialog', lambda d: d.dismiss())
    ask.press("Enter")
    expect(ask).to_have_value("光穿过什么？")
    assert calls == [cfg['model']]
    page.once('dialog', lambda d: d.accept())
    ask.press("Enter")
    expect(page.locator(".answer").last).to_contain_text("玻璃")
    assert calls == [cfg['model'], cfg['model']]
    page.reload()
    page.get_by_title("展开对话").click()
    expect(page.locator(".answer")).to_contain_text("玻璃")


def test_shelf(browser_page):
    page = browser_page
    page.get_by_text("添加文献", exact=True).first.click()
    page.get_by_text("手动录入", exact=True).click()
    page.locator("[name=title]").fill("Another book")
    page.locator("[name=collection]").fill("Science")
    page.get_by_text("保存文献", exact=True).click()
    expect(page.get_by_text("Another book", exact=True).first).to_be_visible()
    page.reload()
    page.get_by_placeholder("搜索标题、作者、DOI 或全文").fill("travels")
    expect(page.get_by_text("Another book", exact=True)).to_have_count(0)
    expect(page.get_by_text("Light propagation", exact=True).first).to_be_visible()


@pytest.fixture
def review(browser_page, tmp_path):
    from pixnix.files import attach
    from pixnix.store import Shelf

    store = Shelf(tmp_path)
    with store.db(True) as db:
        pid = store.save(db, {"title": "Mesh layouts"})["id"]
        rows = "Mesh | Loss $L$\nClements | 3.14 dB\nReck | 4.2 dB"
        blocks = [
            {
                "id": "sec-3",
                "kind": "heading",
                "label": "3",
                "en": "Results",
                "zh": "结果",
            },
            {
                "id": "3.P1",
                "kind": "text",
                "label": "3.P1",
                "en": "Light propagation in a mesh. " * 10
                + "[1]\n\nSecond observation.",
                "zh": "光的传播。[1]\n\n第二段。",
            },
            {
                "id": "Table.1",
                "kind": "text",
                "label": "Table.1",
                "en": "Table 1. Loss\n\n" + rows,
                "zh": "表一。损耗\n\n" + rows,
            },
            {
                "id": "ref-1",
                "kind": "reference",
                "label": "[1]",
                "en": "[1] Sample study of a light sensor. https://doi.org/10.1234/pixnix-demo-01",
                "zh": "",
            },
        ]
        attach(db, pid, "main", "", None, {"blocks": blocks})
        attach(
            db,
            pid,
            "supp",
            "",
            None,
            {
                "blocks": [
                    {
                        "id": "S1",
                        "kind": "text",
                        "label": "S1",
                        "en": "Here is a supplement.",
                        "zh": "补充材料。",
                    }
                ]
            },
        )
    page = browser_page
    page.goto(page.url.split("#")[0] + "#/read/" + pid)
    page.wait_for_selector(".viewport")
    return page


def test_review_table_and_annotation_offsets(review):
    page = review
    page.get_by_role("button", name="图表").click()
    expect(page.locator(".thumbList")).to_contain_text("Table.1", timeout=1200)
    page.locator(".thumbList button").first.click()
    table = page.get_by_role("table")
    expect(table).to_have_count(1)
    expect(table.get_by_role("columnheader")).to_have_count(2)
    expect(table.locator(".katex")).to_have_count(1)
    expect(page.locator(".pages")).not_to_contain_text("Mesh | Loss")
    cell = table.get_by_text("3.14 dB", exact=True)
    cell.select_text()
    cell.dispatch_event("mouseup")
    page.get_by_title("高亮", exact=True).click()
    page.reload()
    expect(table.locator("mark")).to_have_text("3.14 dB")
    page.get_by_text("中文", exact=True).first.click()
    expect(table).to_be_visible()
    expect(table.locator("mark")).to_have_text("3.14 dB")
    page.set_viewport_size({"width": 375, "height": 760})
    assert page.locator(".viewport").evaluate("el => el.scrollWidth === el.clientWidth")


def test_bilingual_reader_uses_wide_pane(review):
    page = review
    page.set_viewport_size({"width": 1900, "height": 1000})
    pane = page.locator(".viewport")
    block = page.locator(".paperblock").first
    expect(block).to_be_visible()
    outer = pane.evaluate("""el => {
        const card = el.querySelector('.paperblock').getBoundingClientRect();
        const left = card.left - el.getBoundingClientRect().left;
        return [left, el.clientWidth - left - card.width];
    }""")
    assert all(0 < gap <= 24 for gap in outer), outer
    for column in block.locator(".pair > .col").all():
        padding = column.evaluate("el => parseFloat(getComputedStyle(el).paddingInlineStart)")
        assert 12 <= padding <= 20
    assert pane.evaluate("el => el.scrollWidth === el.clientWidth")


def test_bilingual_alignment_and_selection(review):
    page = review
    en = page.locator('[data-id="3.P1"][data-side=en]')
    zh = page.locator('[data-id="3.P1"][data-side=zh]')

    def last_line(el):
        return el.evaluate("""el => {
            const iter = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
            let end;
            while (iter.nextNode()) end = iter.currentNode;
            const r = document.createRange();
            r.setStart(end, end.length - 1);
            r.setEnd(end, end.length);
            return r.getBoundingClientRect().top;
        }""")

    page.evaluate("document.fonts.ready")
    drag_split(page, '中英文栏比例', -96)
    assert abs(last_line(en) - last_line(zh)) < 6
    zh.evaluate("""el => {
        const n = el.lastChild.lastChild;
        window.getSelection().setBaseAndExtent(n,0,n,3);
    }""")
    zh.dispatch_event("mouseup")
    page.get_by_title("高亮", exact=True).click()
    page.reload()
    page.get_by_text("上下", exact=True).first.click()
    expect(zh.locator("mark")).to_have_text("第二段")


def test_reference_navigation(review):
    page = review
    page.locator(".pair .en .cite").first.click()
    expect(page.locator(".return")).to_be_visible()
    entry = page.locator(".refblock")
    assert entry.inner_text().count("[1]") == 1
    expect(entry.locator("a")).to_have_attribute(
        "href", "https://doi.org/10.1234/pixnix-demo-01"
    )
    page.locator(".return").click()
    expect(page.locator(".return")).to_have_count(0)
    page.get_by_text("Supplement", exact=True).click()
    expect(page.locator(".viewport")).to_contain_text("Here is a supplement.")
    page.reload()
    expect(page.locator(".viewport")).to_contain_text("补充材料。")
    page.get_by_text("正文", exact=True).click()
    expect(page.locator(".viewport")).to_contain_text("Results")


def test_word_translation_and_pronunciation(browser_page):
    page = browser_page
    paper = page.request.post(
        page.url.split("#")[0] + "api/papers",
        data={"title": "Photonic circuits", "abstract": "An optical waveguide."},
        headers={"X-Pixnix": "1"},
    ).json()
    page.goto(page.url.split("#")[0] + "#/read/" + paper["id"])
    first = page.locator("[data-side=en]").first
    first.evaluate(
        "el => window.getSelection().setBaseAndExtent(el.firstChild,11,el.firstChild,20)"
    )
    first.dispatch_event("mouseup")
    page.locator(".float").get_by_text("翻译", exact=True).click()
    expect(page.locator(".definition")).to_contain_text("波导", timeout=10000)
    expect(page.locator(".definition")).to_contain_text("本地光子学术语表")
    expect(page.locator(".definition")).to_contain_text("eɪ")
    page.evaluate("""() => {
      const play = HTMLMediaElement.prototype.play;
      HTMLMediaElement.prototype.play = function () {
        this.addEventListener('timeupdate', () => {
          if (this.currentTime > 0 && this.duration > 0.2) document.body.dataset.playing = 'yes';
        });
        return play.call(this);
      };
    }""")
    with page.expect_response("**/api/speak") as info:
        page.get_by_title("朗读", exact=True).click()
    assert info.value.ok and info.value.headers["content-type"] == "audio/wav"
    expect(page.locator("body")).to_have_attribute("data-playing", "yes")
    page.locator(".float").get_by_text("问 AI", exact=True).click()
    expect(page.locator(".quotechip")).to_have_text("waveguide")


def test_offline_reference_to_word(review):
    page = review
    url = page.url.split("#")[0]
    new = page.request.post(
        url + "api/papers",
        data={
            "title": "Sample study of a light sensor",
            "doi": "10.1234/pixnix-demo-01",
        },
        headers={"X-Pixnix": "1"},
    )
    assert new.ok
    page.reload()
    requests = []
    page.on(
        "request",
        lambda r: requests.append(r.url) if r.url.endswith("/api/discover") else None,
    )
    page.get_by_title("更多操作").click()
    page.get_by_text("相关文献", exact=True).click()
    dialog = page.get_by_role("dialog")
    expect(dialog).to_contain_text("已匹配 1 篇", timeout=1500)
    dialog.get_by_role("button", name="引用已匹配文献").click()
    expect(dialog.locator(".refpreview")).to_contain_text(
        "Sample study of a light sensor"
    )
    with page.expect_download() as download:
        dialog.get_by_text("导出 DOCX", exact=True).click()
    from docx import Document

    ref = Document(download.value.path()).paragraphs[-1].text
    assert "Sample study of a light sensor" in ref and not requests


def test_pending_chat_stays_with_its_paper(review, monkeypatch):
    from pixnix import ai

    page = review
    configure_reader(page)
    page.reload()
    monkeypatch.setattr(ai, 'complete', lambda *_:'Mesh layouts')
    requests = []
    page.route("**/api/ask", lambda route: requests.append(route))
    page.get_by_placeholder("就这篇论文提问…").fill("What is this about?")
    page.once('dialog', lambda d: d.accept())
    page.get_by_title("发送", exact=True).click()
    expect(page.get_by_text("正在阅读相关段落…")).to_be_visible()
    page.get_by_title("返回文献库").click()
    page.get_by_text("Light propagation", exact=True).first.click()
    expect(page.locator(".viewport")).to_contain_text("Light travels")
    assert len(requests) == 1
    with page.expect_response("**/api/ask", timeout=60000) as response:
        requests[0].continue_()
    assert response.value.ok
    assert response.value.finished() is None
    page.evaluate(
        "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve(true))))"
    )
    page.get_by_title("展开对话").click()
    expect(page.locator(".chatempty")).to_be_visible(timeout=1300)
    expect(page.locator(".turn")).to_have_count(0)
    page.go_back()
    page.get_by_text("Mesh layouts", exact=True).first.click()
    page.get_by_title("展开对话").click()
    expect(page.locator(".turn")).to_have_count(1)


def test_categories_and_drop(browser_page):
    page = browser_page
    page.get_by_title("新建分类", exact=True).click(timeout=1500)
    dlg = page.get_by_role("dialog")
    dlg.get_by_label("分类名称").fill("课程/光子学")
    dlg.get_by_role("button", name="创建").click()
    expect(page.locator(".libtitle")).to_contain_text("课程/光子学")
    page.reload()
    expect(page.locator(".libtitle")).to_contain_text("课程/光子学")
    page.locator(".listing").evaluate("""el => {
      const dt=new DataTransfer();
      dt.items.add(new File(['# Optical study\\n\\nExperiments.'],'study.md'));
      dt.items.add(new File(['@article{key,title={Mesh article},year={2023}}'],'study.bib'));
      for(const type of ['dragenter','dragover','drop']) el.dispatchEvent(new DragEvent(type,{bubbles:true,cancelable:true,dataTransfer:dt}));
    }""")
    expect(page.locator(".entry")).to_have_count(2)
    page.get_by_placeholder("添加标签，回车确认").fill("复现，重点")
    page.get_by_placeholder("添加标签，回车确认").press("Enter")
    expect(page.locator(".filters .tag")).to_have_count(2)
    page.get_by_label("全选", exact=True).check()
    page.get_by_role("button", name="打标签", exact=True).click()
    dlg.get_by_label("标签名称").fill("必读")
    dlg.get_by_role("button", name="应用").click()
    expect(page.locator(".filters")).to_contain_text("必读")
    page.locator(".filters .tag").filter(has_text="必读").click()
    expect(page.locator(".entry")).to_have_count(2)
    page.get_by_title("课程", exact=True).click()
    expect(page.locator(".entry")).to_have_count(2)
    page.get_by_title("管理分类 课程", exact=True).click()
    dlg.get_by_label("分类名称").fill("实验")
    dlg.get_by_role("button", name="保存", exact=True).click()
    expect(page.locator(".libtitle")).to_contain_text("实验")
    expect(page.get_by_title("实验/光子学", exact=True)).to_be_visible()
    page.get_by_title("实验/光子学", exact=True).click()
    expect(page.locator(".entry")).to_have_count(2)


def test_model_picker(browser_page):
    page = browser_page
    url = page.url.split("#")[0]
    cfg = {"mode": "api", "base": "http://localhost:9999/v1", "model": "Model/A"}
    assert page.request.put(
        url + "api/settings", data=cfg, headers={"X-Pixnix": "1"}
    ).ok
    page.route(
        "**/api/models",
        lambda route: route.fulfill(
            json={
                "base": cfg["base"],
                "models": [
                    {"id": "Model/A", "context": 922000, "output": 128000},
                    {"id": "Local/B", "context": 8192, "output": 1024},
                ],
            }
        ),
    )
    page.reload()
    page.get_by_title("配置模型").click()
    dialog = page.get_by_role("dialog")
    expect(dialog).to_contain_text("2 个模型", timeout=1800)
    expect(dialog.get_by_label("上下文窗口", exact=True)).to_have_value("922000")
    dialog.get_by_placeholder("搜索模型 ID").fill("local")
    dialog.get_by_role("button", name="Local/B").click()
    expect(dialog.get_by_label("上下文窗口", exact=True)).to_have_value("8192")
    assert page.request.get(url + "api/settings").json()["model"] == "Model/A"
    dialog.get_by_label("上下文窗口", exact=True).fill("6000")
    dialog.get_by_text("保存设置", exact=True).click()
    expect(dialog).to_contain_text("设置已保存")
    data = page.request.get(url + "api/settings").json()
    assert (data["model"], data["context"], data["output"]) == ("Local/B", 6000, 1024)


def test_backup_dialog(browser_page, tmp_path):
    page = browser_page
    destination = tmp_path.parent / (tmp_path.name + "-同步")
    destination.mkdir()
    page.get_by_role("button", name="备份文献库").click(timeout=1400)
    dlg = page.get_by_role("dialog")
    expect(dlg.get_by_role("link", name="下载到本机")).to_have_attribute(
        "href", "/api/backup"
    )
    dlg.get_by_label("备份方式").select_option("local")
    dlg.get_by_label("目标目录", exact=True).fill(str(destination))
    dlg.get_by_text("开始备份", exact=True).click()
    expect(dlg).to_contain_text("回读校验通过")
    assert len(list(destination.glob("*.sqlite3"))) == 1
    for kind in ("sftp", "smb", "webdav", "remote", "s3"):
        dlg.get_by_label("备份方式").select_option(kind)
        expect(dlg).not_to_contain_text("回读校验通过")


def test_drag_to_another_category_and_tag(browser_page):
    page = browser_page
    base = page.url.split("#")[0]
    for folder in ["物理/光学", "材料"]:
        assert page.request.post(
            base + "api/collections", data={"path": folder}, headers={"X-Pixnix": "1"}
        ).ok
    page.reload()
    page.get_by_title("材料", exact=True).click()

    def drop_text(where, title):
        where.evaluate(
            """(el,name) => {
            const dt=new DataTransfer();
            dt.items.add(new File(['# '+name+'\\n\\nTest.'],name+'.md'));
            el.dispatchEvent(new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer:dt}));
        }""",
            title,
        )

    drop_text(page.get_by_title("物理/光学", exact=True), "Waves")
    expect(page.locator(".libtitle")).to_contain_text("物理/光学")
    expect(page.locator(".entry")).to_have_count(1)
    page.get_by_placeholder("添加标签，回车确认").fill("阅读")
    page.get_by_placeholder("添加标签，回车确认").press("Enter")
    page.locator(".filters .tag").filter(has_text="阅读").first.click()
    drop_text(page.locator(".shelf"), "Modes")
    expect(page.locator(".entry")).to_have_count(2)
    page.get_by_label("全选", exact=True).check()
    page.get_by_role("button", name="移动", exact=True).click()
    page.get_by_label("目标分类").fill("材料")
    page.get_by_role("button", name="应用", exact=True).click()
    expect(page.locator(".libtitle")).to_contain_text("材料")
    expect(page.locator(".entry")).to_have_count(2)


def test_settings_save_visible_without_scroll(browser_page):
    page = browser_page
    base = page.url.split("#")[0]
    assert page.request.put(
        base + "api/settings",
        data={"mode": "api", "base": "http://localhost:9999/v1", "model": "test"},
        headers={"X-Pixnix": "1"},
    ).ok
    page.route(
        "**/api/models",
        lambda route: route.fulfill(
            json={
                "base": "http://localhost:9999/v1",
                "models": [
                    {"id": str(n), "context": 8192, "output": 1024} for n in range(40)
                ],
            }
        ),
    )
    page.reload()
    page.get_by_title("配置模型").click()
    expect(page.locator(".catalogList button")).to_have_count(40)
    for width, height in [(1440, 810), (390, 760)]:
        page.set_viewport_size({"width": width, "height": height})
        save = page.get_by_text("保存设置", exact=True)
        expect(save).to_be_in_viewport(ratio=1, timeout=1000)
        assert page.locator(".modelActions").evaluate(
            "el => el.previousElementSibling.getBoundingClientRect().bottom <= el.getBoundingClientRect().top + 1"
        )
        field = page.get_by_label("最大输出", exact=True)
        field.scroll_into_view_if_needed()
        expect(field).to_be_in_viewport(ratio=1, timeout=1500)


def test_preferences_and_paper_details(browser_page):
    page = browser_page
    page.get_by_title("设置", exact=True).click(timeout=1500)
    dlg = page.get_by_role("dialog")
    expect(dlg.get_by_text("兼容 API")).to_have_count(0)
    dlg.get_by_label("默认排序").select_option("标题")
    dlg.get_by_label("阅读字号").select_option("20")
    dlg.get_by_role("tab", name="引用").click()
    styles = dlg.get_by_label("默认引用样式")
    styles.select_option("optics-express")
    dlg.get_by_role("button", name="样式预览").click()
    expect(dlg.get_by_role("status")).to_contain_text("[1]")
    styles.select_option("apa")
    dlg.get_by_role("button", name="获取更多样式").click()
    dlg.get_by_placeholder("搜索期刊或样式").fill("optics and laser technology")
    dlg.get_by_title("添加 Optics and Laser Technology", exact=True).click(timeout=10000)
    dlg.get_by_role("button", name="样式预览").click()
    expect(dlg).to_contain_text("Light propagation")
    expect(dlg.locator('a[download][href="/word/manifest.xml"]')).to_have_count(1)
    dlg.get_by_role("tab", name="高级").click()
    dlg.get_by_role("button", name="检查数据库完整性").click()
    expect(dlg).to_contain_text("完整性检查通过")
    dlg.get_by_role("button", name="保存设置").click()
    expect(dlg).to_have_count(0)
    page.reload()
    expect(page.get_by_label("排序", exact=True)).to_have_value("标题")
    page.get_by_title("编辑题录").click()
    for name, v in [
        ("url", "https://example.org/light"),
        ("published", "2025-01-02"),
        ("impactFactor", "5.7"),
        ("impactYear", "2024"),
    ]:
        dlg.locator("input[name=" + name + "]").fill(v)
    dlg.get_by_role("button", name="保存文献").click()
    expect(page.locator(".detail")).to_contain_text("5.7")
    expect(page.locator(".detail")).to_contain_text("添加日期")
    page.locator(".detail").get_by_role("button", name="引用", exact=True).click()
    expect(dlg.locator("select")).to_have_value("apa")
    page.keyboard.press("Escape")
    page.get_by_role("button", name="阅读摘要").click()
    expect(page.locator(".fonttools")).to_contain_text("20")
    page.get_by_title("设置", exact=True).click()
    expect(dlg.get_by_role("tab", name="常规")).to_be_visible()
    page.keyboard.press("Escape")
    page.get_by_title("放大字号").click()
    page.get_by_title("设置", exact=True).click()
    expect(dlg.get_by_label("阅读字号")).to_have_value("21")
    dlg.get_by_label("阅读字号").select_option("20")
    dlg.get_by_role("button", name="保存设置").click()
    expect(page.locator(".fonttools")).to_contain_text("20", timeout=1500)


def test_notebook_in_library_and_reader(browser_page):
    page = browser_page
    page.get_by_role("button", name="Typst 笔记").click()
    dialog = page.get_by_role("dialog")
    source = dialog.get_by_label("Typst 源码")
    expect(source).to_be_visible(timeout=2300)
    dialog.get_by_text("插入阅读模板").click()
    note = (
        source.input_value()
        + "\n$ Delta phi = (2 pi) / lambda n L $\n#pagebreak()\n= 研究记录"
    )
    source.fill(note)
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Typst 笔记").click()
    expect(source).to_have_value(note)
    source.press("Control+s")
    expect(dialog).to_contain_text("已保存 · v1")
    source.press("Control+Enter")
    expect(dialog.locator(".nbCanvas img")).to_be_visible(timeout=12500)
    dialog.get_by_role("button", name="下一页").click()
    expect(dialog.get_by_text("2 / 2")).to_be_visible(timeout=12500)
    for label, prefix in [("导出 .typ", note.encode()), ("导出 PDF", b"%PDF-")]:
        with page.expect_download(timeout=12500) as export:
            dialog.get_by_text(label, exact=True).click()
        assert export.value.path().read_bytes().startswith(prefix)
    page.keyboard.press("Escape")
    page.reload()
    page.get_by_role("button", name="阅读摘要").click()
    page.get_by_title("Typst 笔记").click()
    expect(source).to_have_value(note)
    page.set_viewport_size({"width": 390, "height": 844})
    assert dialog.evaluate("e=>e.scrollWidth<=e.clientWidth+1")


def drag_split(page, name, x=0, y=0):
    bar=page.get_by_role('separator',name=name,exact=True).first
    expect(bar).to_be_visible(timeout=1500)
    bar.scroll_into_view_if_needed()
    b=bar.bounding_box()
    cx,cy=b['x']+b['width']/2,b['y']+b['height']/2
    page.mouse.move(cx,cy)
    page.mouse.down()
    page.mouse.move(cx+x,cy+y,steps=6)
    page.mouse.up()
    return bar


def test_translation_runs_after_navigation(browser_page, monkeypatch):
    from pixnix import ai

    page = browser_page
    base = page.url.split('#')[0]
    release = threading.Event()
    calls = []

    def answer(cfg, messages, limit):
        calls.append(cfg.model)
        assert release.wait(10)
        return '光穿过玻璃。'

    monkeypatch.setattr(ai, 'complete', answer)
    cfg = {'mode':'api', 'model':'reader', 'base':'https://model.example/v1'}
    page.request.put(base+'api/settings', data=cfg, headers={'X-Pixnix':'1'})
    page.get_by_text('阅读摘要', exact=True).click()
    page.once('dialog', lambda d: d.accept())
    page.get_by_role('button', name='AI 翻译', exact=True).click()
    try:
        expect(page.get_by_title('后台任务')).to_contain_text('1', timeout=2500)
        page.get_by_title('返回文献库').click()
        page.locator('.library').wait_for()
        page.reload()
        page.get_by_title('后台任务').click()
        expect(page.locator('dialog')).to_contain_text('Light propagation')
    finally:
        release.set()
    expect(page.locator('dialog')).to_contain_text('已完成')
    page.get_by_role('button', name='打开文献', exact=True).click()
    expect(page.locator('[data-side=zh]')).to_have_text('光穿过玻璃。')
    assert calls == ['reader']


def test_resizable_panes(browser_page):
    page=browser_page
    def dimension(selector,name='width'):
        return page.locator(selector).first.bounding_box()[name]
    w=dimension('.side')
    drag_split(page,'分类栏宽度',64)
    assert abs(dimension('.side')-w-64)<3
    d=dimension('.detail')
    drag_split(page,'详情栏宽度',-58)
    assert abs(dimension('.detail')-d-58)<3
    page.reload()
    assert abs(dimension('.side')-w-64)<3
    page.get_by_role('separator',name='分类栏宽度').dblclick()
    assert abs(dimension('.side')-w)<3
    page.get_by_role('button',name='Typst 笔记').click()
    nw=dimension('.nbPane')
    drag_split(page,'笔记编辑区宽度',-70)
    assert dimension('.nbPane')<nw-60
    page.keyboard.press('Escape')
    page.get_by_text('阅读摘要',exact=True).click()
    w=dimension('.reader .side')
    drag_split(page,'目录栏宽度',56)
    assert abs(dimension('.side')-w-56)<3
    width=dimension('.pair .en')
    bar=drag_split(page,'中英文栏比例',88)
    assert dimension('.pair .en')>width+73
    bar.press('Home')
    assert dimension('.pair .en')<width
    bar.press('Enter')
    assert abs(dimension('.pair .en')-width)<3
    page.get_by_title('展开对话').click()
    h=dimension('.chatdock','height')
    drag_split(page,'对话区高度',y=-90)
    assert dimension('.chatdock','height')>h+65
    page.set_viewport_size({'width':390,'height':844})
    expect(page.get_by_role('separator',name='中英文栏比例')).to_have_count(0)
    assert page.evaluate('document.body.scrollWidth<=innerWidth')


def test_unmapped_review_formulas_stay_with_pdf(review, tmp_path):
    import pymupdf

    from pixnix.store import Shelf

    page = review
    with Shelf(tmp_path).db(True) as db, pymupdf.open() as pdf:
        pdf.new_page()
        pdf.new_page()
        pid = page.url.split('/')[-1]
        did = db.execute("SELECT id FROM docs WHERE pid=? AND part='main'", (pid,)).fetchone()[0]
        db.execute('UPDATE docs SET raw=?,filename=?,pages=2 WHERE id=?', (pdf.tobytes(), 'main.pdf', did))
    result = page.request.post(
        page.url.split('#')[0] + f'api/docs/{did}/formulas', headers={'X-Pixnix': '1'},
        data={'model': 'manual', 'text': '$$' + 'x^2+' * 20 + r'y^2\tag{12a}$$', 'page': 2},
    )
    assert result.ok
    page.reload()
    page.get_by_role('button', name='双栏', exact=True).click()
    expect(page.locator('.pageMath')).to_contain_text('第 2 页', timeout=2000)
    expect(page.locator('[data-item] .pageMath')).to_have_count(0)
    page.get_by_text('查看公式原页').click()
    expect(page.locator('.pagetools')).to_contain_text('第 2 / 2 页')
    expect(page.locator('.visionSaved')).to_have_count(1)
    page.evaluate('document.fonts.ready')
    # An equation wider than the pane must scroll with its number clear of the last term.
    expression = page.locator('.visionSaved .katex-html')
    assert expression.evaluate('''el => {
        const end = el.querySelectorAll(':scope > .katex-base');
        return el.querySelector(':scope > .katex-tag').getBoundingClientRect().left
            - end[end.length-1].getBoundingClientRect().right;
    }''') > 6
    assert page.locator('.visionPanel').evaluate('el=>el.clientWidth===el.scrollWidth')
    page.locator('.part button').last.click()
    expect(page.locator('.reader.supp')).to_be_visible()
    expect(page.locator('.pageMath, .visionPanel')).to_have_count(0)
    page.locator('.part button').first.click()
    page.get_by_role('button', name='双栏', exact=True).click()
    expect(page.locator('.pageMath')).to_have_count(1)
    page.get_by_title('原版 PDF').click()
    expect(page.locator('.visionPanel')).to_have_count(0)


def test_pdf_direct_read_selection_and_page_backlinks(browser_page, monkeypatch):
    import pymupdf

    from pixnix import ai

    page = browser_page
    base = page.url.split('#')[0]
    calls = []

    def answer(cfg, messages, limit):
        calls.append(messages)
        return '光波导 [第 2 页]，未核实 [第 99 页]。'

    monkeypatch.setattr(ai, 'complete', answer)
    configure_reader(page)
    with pymupdf.open() as pdf:
        for line in ('An optical experiment.', 'The waveguide is short.', 'Final conclusions.'):
            pdf.new_page().insert_text((60, 100), line)
        paper = page.request.post(base+'api/files', headers={'X-Pixnix':'1'}, multipart={'file':{
            'name':'original.pdf', 'mimeType':'application/pdf', 'buffer':pdf.tobytes()}}).json()
    page.goto(base+'#/read/'+paper['id'])
    panel = page.get_by_role('region', name='PDF 伴读')
    expect(panel).to_be_visible(timeout=1800)
    sheet = page.locator('[data-pdf-page="1"] canvas')
    expect(sheet).to_be_visible()
    assert panel.bounding_box()['x'] > sheet.bounding_box()['x']+sheet.bounding_box()['width']-1
    page.get_by_title('下一页', exact=True).click()
    line = page.locator('[data-pdf-page="2"] .textLayer span').filter(has_text='waveguide').first
    expect(line).to_be_in_viewport()
    line.evaluate('''el=>{const r=new Range();r.setStart(el.firstChild,4);r.setEnd(el.firstChild,13);
        const s=getSelection();s.removeAllRanges();s.addRange(r)}''')
    line.dispatch_event('mouseup')
    page.locator('.float').get_by_text('问 AI', exact=True).click()
    expect(panel.locator('.quotechip')).to_contain_text('waveguide')
    assert not calls
    panel.locator('textarea').fill('解释一下')
    page.once('dialog', lambda d: d.accept())
    panel.get_by_title('发送', exact=True).click()
    expect(panel.locator('.answer')).to_contain_text('光波导')
    assert len(calls) == 1 and 'waveguide' in str(calls) and 'is short' not in str(calls)
    page.get_by_title('下一页', exact=True).click()
    expect(page.locator('.pagetools')).to_contain_text('第 3 / 3 页')
    page.reload()
    expect(page.locator('.pagetools')).to_contain_text('第 3 / 3 页')
    links = panel.locator('.answer button')
    expect(links).to_have_count(1)
    links.click()
    expect(page.locator('.pagetools')).to_contain_text('第 2 / 3 页')
    expect(page.locator('[data-pdf-page="2"] .pdfHit').first).to_be_in_viewport()
    page.get_by_role('button',name='双栏',exact=True).click()
    expect(page.locator('.paperblock').first).to_be_visible()
    assert len(calls) == 1


@pytest.fixture
def illustrated_pdf(browser_page, tmp_path):
    import pymupdf

    from pixnix.store import Shelf

    page = browser_page
    base = page.url.split("#")[0]
    with pymupdf.open() as pdf:
        for n in range(1, 4):
            sheet = pdf.new_page(width=500, height=700)
            sheet.insert_text((55, 72), f"{n} Optical structure", fontsize=17)
            sheet.insert_text((55, 110), f"The beam propagates through device number {n}.")
            sheet.draw_rect((65, 190, 375, 305), fill=(0.2, 0.5, 0.8))
            sheet.insert_text((95, 250), "(a) Output", fontsize=10)
            sheet.insert_text((55, 330), f"Figure {n}. An optical circuit.")
            sheet.insert_text((55, 430), f"Measurements for device number {n} are shown here.")
        raw = pdf.tobytes()
    p = page.request.post(
        base + "api/files", headers={"X-Pixnix": "1"},
        multipart={"file": {"name": "figures.pdf", "mimeType": "application/pdf", "buffer": raw}},
    ).json()
    doc = page.request.get(base + "api/papers/" + p["id"]).json()["docs"][0]
    with Shelf(tmp_path).db(True) as db:
        for block in doc["blocks"]:
            if block["kind"] == "figure" or block["en"] == "(a) Output":
                zh = "图中输出" if block["kind"] == "text" else f"图 {block['page']}：光路。"
                db.execute("INSERT INTO translations VALUES(?,?,?,?)", (doc["id"], block["id"], zh, "test"))
    page.goto(base + "#/read/" + p["id"])
    page.get_by_role('button', name='双栏', exact=True).click()
    page.locator(".figure img").first.wait_for(state="attached")
    return page, doc


def test_figure_zoom_is_local_to_the_open_image(illustrated_pdf):
    page, _ = illustrated_pdf
    figure = page.locator("button.figure").first
    figure.click()
    viewer = page.get_by_role("dialog", name="论文插图")
    expect(viewer).to_be_visible(timeout=1300)
    image = viewer.get_by_role("img")
    expect(image).to_be_visible()
    # An unloaded image can already be visible via its 5px borders.
    image.evaluate("img => img.decode()")
    width = image.bounding_box()["width"]
    viewer.get_by_role("button", name="放大图片").click()
    assert image.bounding_box()["width"] == pytest.approx(width * 1.25, abs=2)
    expect(viewer).to_contain_text("125%")
    viewer.get_by_role("button", name="缩小图片").click()
    assert image.bounding_box()["width"] == pytest.approx(width, abs=2)
    page.keyboard.press("Escape")
    expect(viewer).to_have_count(0)
    expect(figure).to_be_focused()

    page.get_by_role("button", name="展开原版 PDF").click()
    page.get_by_role("button", name="图表").click()
    page.locator(".thumbList button").first.click()
    expect(page.locator(".pdfSheet img")).to_be_visible()
    page.get_by_title("放大原页").click()
    pdf_zoom = page.locator(".pdfZoom").inner_text()
    font = page.locator(".fonttools").inner_text()
    page.get_by_role("button", name="放大插图").first.click()
    expect(viewer).to_contain_text("100%")
    page.keyboard.press("=")
    expect(viewer).to_contain_text("125%")
    viewer.get_by_role("button", name="适应窗口").click()
    expect(viewer).to_contain_text("100%")
    viewer.get_by_role("button", name="关闭").click()
    expect(viewer).to_have_count(0)
    expect(page.locator(".pdfZoom")).to_have_text(pdf_zoom)
    expect(page.locator(".fonttools")).to_have_text(font)


def test_figure_wheel_zoom_drag_and_reset(illustrated_pdf):
    page, _ = illustrated_pdf
    page.set_viewport_size({"width": 800, "height": 640})
    page.locator("button.figure").first.click()
    viewer = page.get_by_role("dialog", name="论文插图")
    img = viewer.get_by_role("img")
    expect(img).to_be_visible()
    img.evaluate("el => el.decode()")
    pos = page.locator(".viewport").evaluate("el => el.scrollTop")
    initial = img.bounding_box()
    x, y = initial["x"] + initial["width"] * 0.65, initial["y"] + initial["height"] / 2
    page.mouse.move(x, y)
    page.mouse.wheel(0, -120)
    expect(viewer.locator("output")).to_have_text("125%", timeout=1400)
    enlarged = img.bounding_box()
    assert enlarged["x"] + enlarged["width"] * 0.65 == pytest.approx(x, abs=2)
    page.mouse.down()
    page.mouse.move(x + 48, y, steps=6)
    page.mouse.up()
    assert img.bounding_box()["x"] == pytest.approx(enlarged["x"] + 48, abs=2)
    page.mouse.wheel(0, 120)
    expect(viewer.locator("output")).to_have_text("100%")
    img.dblclick()
    expect(viewer.locator("output")).to_have_text("200%")
    page.keyboard.press("0")
    assert img.bounding_box() == pytest.approx(initial, abs=2)
    page.mouse.click(4, 8)
    expect(viewer).to_have_count(0)
    assert page.locator(".viewport").evaluate("el => el.scrollTop") == pytest.approx(pos, abs=2)


def test_figure_touch_pinch_changes_only_image_scale(illustrated_pdf):
    page, _ = illustrated_pdf
    page.set_viewport_size({"width": 375, "height": 720})
    page.locator("button.figure").first.click()
    viewer = page.get_by_role("dialog", name="论文插图")
    expect(viewer.get_by_role("button", name="关闭")).to_be_in_viewport(ratio=1)
    expect(viewer.get_by_role("button", name="缩小图片")).to_be_in_viewport(ratio=1)
    image = viewer.get_by_role("img")
    expect(image).to_be_visible()
    image.evaluate("img => img.decode()")
    initial = image.bounding_box()
    cdp = page.context.new_cdp_session(page)
    cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 2})
    for event, gap in [("touchStart", 44), ("touchMove", 66), ("touchMove", 88), ("touchEnd", 0)]:
        touches = [{"id": i, "x": x, "y": 330} for i, x in enumerate([188 - gap, 188 + gap])] if gap else []
        cdp.send("Input.dispatchTouchEvent", {"type": event, "touchPoints": touches})
    expect(viewer.locator("output")).to_have_text("200%", timeout=1500)
    assert image.bounding_box()["width"] == pytest.approx(initial["width"] * 2, abs=2)
    assert page.evaluate("visualViewport.scale") == 1


def test_pdf_drawer_keeps_bilingual_text_and_follows_pages(illustrated_pdf):
    page, doc = illustrated_pdf
    requests = []
    page.on("request", lambda r: requests.append(r.url) if r.method == "POST" else None)
    toggle = page.get_by_role("button", name="展开原版 PDF", exact=True)
    expect(toggle).to_have_attribute("aria-expanded", "false", timeout=1200)
    page.locator(".toc button").nth(1).click()
    toggle.click()
    panel = page.get_by_role("region", name="原版 PDF 对照")
    original = panel.get_by_role("img", name="原版 PDF 第 2 页")
    expect(original).to_be_visible()
    assert original.get_attribute("src") == f"/api/docs/{doc['id']}/page/2"
    assert panel.evaluate("p => p.getBoundingClientRect().bottom <= document.querySelector('.viewport').getBoundingClientRect().top+1")
    expect(page.locator(".pages")).to_contain_text("Figure 2. An optical circuit.")
    expect(page.locator(".pages")).to_contain_text("图 2：光路。")
    page.get_by_role("button", name="中文", exact=True).click()
    expect(page.locator(".pages")).not_to_contain_text("Figure 2. An optical circuit.")
    expect(original).to_be_visible()
    panel.get_by_title("下一页", exact=True).click()
    expect(panel.get_by_role("img", name="原版 PDF 第 3 页")).to_be_visible()
    expect(page.locator(".toc .active")).to_have_attribute("title", "3 Optical structure")
    expect(panel.get_by_title("下一页", exact=True)).to_be_disabled()
    page.locator(".viewport").evaluate("v => v.scrollTop = 0")
    expect(panel.get_by_role("img", name="原版 PDF 第 1 页")).to_be_visible()
    page.get_by_role("button", name="收起原版 PDF", exact=True).click()
    expect(panel).to_have_count(0)
    expect(page.locator(".pages")).to_contain_text("图 1：光路。")
    assert not requests


def test_pdf_figure_keeps_labels_and_translations_with_the_caption(illustrated_pdf):
    page, doc = illustrated_pdf
    figure = page.locator("#b-b-4")
    labels = figure.locator("details")
    expect(labels.locator("summary")).to_contain_text("图内文字", timeout=1200)
    expect(labels.locator("[data-side=zh]")).not_to_be_visible()
    labels.locator("summary").click()
    expect(labels.locator("[data-side=zh]")).to_have_text("图中输出")
    expect(labels.locator("[data-side=en]")).to_have_text("(a) Output")
    labels.locator("summary").click()
    page.keyboard.press("Control+f")
    page.get_by_placeholder("搜索原文和译文").fill("图中输出")
    expect(page.locator("#b-b-3 mark.hit")).to_be_visible()
    page.keyboard.press("Escape")
    page.get_by_role("button", name="展开原版 PDF").click()
    page.get_by_role("button", name="图表").click()
    page.locator(".thumbList button").first.click()
    expect(page.locator(".pdfSheet img")).to_be_visible()
    expect(figure.locator(".figure img")).not_to_be_visible()
    expect(figure.get_by_text("图 1：光路。", exact=True)).to_be_in_viewport()
    page.get_by_role("button", name="收起原版 PDF").click()
    expect(figure.locator(".figure img")).to_be_visible()
    assert sorted(page.locator("[data-item]").evaluate_all("els => els.map(e => e.dataset.item)")) == sorted(b["id"] for b in doc["blocks"])


def test_pdf_drawer_resume_survives_reflow_and_full_page_view(illustrated_pdf):
    page, _ = illustrated_pdf
    page.get_by_role("button", name="展开原版 PDF").click()
    page.locator(".toc button").nth(2).click()
    index = page.get_by_label("原版 PDF 页码")
    expect(index).to_have_value("3")
    page.reload()
    expect(index).to_have_value("3", timeout=2500)
    expect(page.locator(".toc .active")).to_have_attribute("title", "3 Optical structure")
    page.get_by_title("原版 PDF", exact=True).click()
    expect(page.locator(".pagetools")).to_contain_text("第 3 / 3 页")
    expect(index).to_have_count(0)
    page.get_by_title("原版 PDF", exact=True).click()
    expect(index).to_have_value("3")
    page.get_by_role("button", name="收起原版 PDF").click()
    page.reload()
    expect(index).to_have_count(0)
    expect(page.locator(".toc .active")).to_have_attribute("title", "3 Optical structure")


def test_pdf_drawer_fits_active_figure_and_allows_independent_reading(illustrated_pdf):
    page, _ = illustrated_pdf
    page.get_by_role("button", name="展开原版 PDF").click()
    panel = page.get_by_role("region", name="原版 PDF 对照")
    previous = panel.bounding_box()["height"]
    drag_split(page, "原版 PDF 高度", y=-86)
    assert abs(panel.bounding_box()["height"] - previous + 86) < 3
    page.get_by_role("button", name="图表").click()
    page.locator(".thumbList button").nth(1).click()
    img = panel.get_by_role("img", name="原版 PDF 第 2 页")
    expect(img).to_be_visible()
    page.wait_for_function('''() => {
        const r = document.querySelector('.pdfSheet img').getBoundingClientRect();
        const v = document.querySelector('.pdfSheet').getBoundingClientRect();
        return r.height > 0 && r.top + r.height*190/700 >= v.top
            && r.top + r.height*305/700 <= v.bottom;
    }''', timeout=1800)
    width = img.bounding_box()["width"]
    panel.get_by_title("放大原页").click()
    assert img.bounding_box()["width"] > width
    panel.get_by_title("停止跟随正文").click()
    panel.get_by_label("原版 PDF 页码").select_option("3")
    expect(panel.get_by_role("img", name="原版 PDF 第 3 页")).to_be_visible()
    page.locator(".viewport").evaluate("v => v.scrollTop = 0")
    page.wait_for_timeout(200)
    expect(panel.get_by_label("原版 PDF 页码")).to_have_value("3")
    panel.get_by_title("跟随正文定位原页").click()
    expect(panel.get_by_label("原版 PDF 页码")).to_have_value("1")
    page.set_viewport_size({"width": 375, "height": 750})
    assert page.evaluate('''() => ['.tools', '.pdfControls', '.viewport'].every(sel => {
        const el = document.querySelector(sel); return el.scrollWidth === el.clientWidth;
    })''')


def test_text_equation_job_embeds_in_both_columns_and_reuses_translation(browser_page, tmp_path, monkeypatch):
    import pymupdf

    from pixnix import ai
    from pixnix.store import Shelf

    page = browser_page
    base = page.url.split('#')[0]
    headers = {'X-Pixnix': '1'}
    with pymupdf.open() as pdf:
        sheet = pdf.new_page(width=600, height=800)
        for y, text in [(80, 'First we have the identity:'), (110, 'where we also have:'),
                        (140, 'and here we continue.')]:
            sheet.insert_text((50, y), text)
        for y, text, tag in [(95, 'x = a + b', '(6)'), (125, 'z = y / 2', '(7)')]:
            sheet.insert_text((150, y), text)
            sheet.insert_text((500, y), tag)
        raw = pdf.tobytes()
    paper = page.request.post(base+'api/files', headers=headers, multipart={'file':{
        'name':'mixed.pdf', 'mimeType':'application/pdf', 'buffer':raw}}).json()
    did = paper['docs'][0]['id']
    translation = r'第一个式子：\[x=a+b\tag{6}\] 另一个式子：z = y / 2 (7) 结束。'
    with Shelf(tmp_path).db(True) as db:
        db.execute('INSERT INTO translations VALUES(?,?,?,?)', (did, 'b-1', translation, 'test'))
    calls = []
    def infer(cfg, messages, limit):
        calls.append((cfg.model, messages[-1]['content']))
        return r'$$z=\frac{y}{2}$$'
    monkeypatch.setattr(ai, 'complete', infer)
    page.request.put(base+'api/settings', data={'mode':'api', 'model':'text-only','base':'https://example.org/v1'}, headers=headers)
    requests = []
    page.on('request', lambda r: requests.append(r.url) if '/crop/equation/' in r.url else None)
    page.goto(base+'#/read/'+paper['id'])
    page.get_by_role('button', name='双栏', exact=True).click()
    en = page.locator('#b-b-1 [data-side=en]')
    zh = page.locator('#b-b-1 [data-side=zh]')
    expect(en.locator('.katex-tag')).to_have_text(['(6)'], timeout=1700)
    expect(zh.locator('.katex-tag')).to_have_text(['(6)'])
    assert not requests and not calls
    action = page.get_by_role('button', name='AI 排版公式 (7)', exact=True)
    page.once('dialog', lambda d: d.dismiss())
    action.click()
    assert not calls
    page.once('dialog', lambda d: d.accept())
    action.click()
    for el in (en, zh):
        expect(el.locator('.katex-tag')).to_have_text(['(6)', '(7)'])
        expect(el).not_to_contain_text('z = y / 2')
    expect(page.locator('.pages .pageMath, .equationImage')).to_have_count(0)
    expect(en).to_contain_text('and here we continue.')
    expect(zh).to_contain_text('结束。')
    assert len(calls) == 1 and calls[0][0] == 'text-only'
    assert 'x = a + b' not in calls[0][1] and 'z = y / 2' in calls[0][1]
    en.evaluate('''el => {
        const n = el.lastChild, r = document.createRange();
        r.selectNodeContents(n); const s = getSelection(); s.removeAllRanges(); s.addRange(r);
    }''')
    en.dispatch_event('mouseup')
    page.get_by_title('高亮', exact=True).click()
    expect(en.locator('mark')).to_contain_text('and here we continue.')
    page.reload()
    expect(en.locator('.katex-tag')).to_have_text(['(6)', '(7)'])
    expect(en.locator('mark')).to_contain_text('and here we continue.')
    doc = page.request.get(base+'api/papers/'+paper['id']).json()['docs'][0]
    assert doc['blocks'][0]['zh'] == translation
    assert doc['notes'][0]['start'] == doc['blocks'][0]['en'].index('and here')
    assert len(calls) == 1 and not requests


def test_typeset_batch_wraps_long_equations_and_keeps_tags_visible(browser_page, monkeypatch):
    import pymupdf

    from pixnix import ai

    page = browser_page
    base = page.url.split('#')[0]
    headers = {'X-Pixnix': '1'}
    with pymupdf.open() as pdf:
        sheet = pdf.new_page(width=600, height=800)
        sheet.insert_text((55, 80), 'The transfer matrix is:')
        sheet.insert_text((150, 95), 'M = A + B + C + D + E')
        sheet.insert_text((500, 95), '(1)')
        sheet.insert_text((150, 180), 'z = y / 2')
        sheet.insert_text((500, 180), '(2)')
        paper = page.request.post(base+'api/files', headers=headers, multipart={'file':{
            'name':'wide.pdf', 'mimeType':'application/pdf', 'buffer':pdf.tobytes()}}).json()
    matrix = r'\begin{pmatrix}a_{11}&a_{12}\\a_{21}&a_{22}\end{pmatrix}'
    answers = iter(['$$M=' + '+'.join([matrix] * 9) + '$$', r'$$z=\frac{y}{2}$$'])
    monkeypatch.setattr(ai, 'complete', lambda *args: next(answers))
    configure_reader(page)
    page.goto(base+'#/read/'+paper['id'])
    page.get_by_role('button', name='双栏', exact=True).click()
    expect(page.locator('.equationText')).to_have_count(2)
    page.get_by_title('更多操作').click()
    page.once('dialog', lambda d: d.accept())
    page.get_by_role('button', name='AI 排版全部公式 · 2').click()
    expect(page.locator('.katex-tag')).to_have_text(['(1)', '(2)'])
    expect(page.get_by_text('z = y / 2 (2)', exact=True)).to_have_count(0)
    expect(page.locator('.equationText .mathResult')).to_have_count(1)
    page.set_viewport_size({'width': 375, 'height': 760})
    page.evaluate('document.fonts.ready')
    formula = page.locator('.prose .displayFormula').first
    expect(formula).to_be_visible()
    assert formula.evaluate('el => el.scrollWidth <= el.clientWidth + 1 && el.clientWidth <= innerWidth')
    assert formula.evaluate('''el => {
        const bases = el.querySelectorAll('.katex-html > .katex-base');
        return bases[bases.length - 1].getBoundingClientRect().top > bases[0].getBoundingClientRect().bottom;
    }''')
    assert formula.evaluate('''el => {
        const tag = el.querySelector('.katex-tag').getBoundingClientRect();
        const box = el.getBoundingClientRect();
        return tag.left >= box.left && tag.right <= box.right + 1 && tag.bottom <= box.bottom + 1;
    }''')


def test_bilingual_revision_preserves_first_translation_and_pdf(browser_page, tmp_path):
    import pymupdf

    from pixnix.files import attach
    from pixnix.store import Shelf

    page = browser_page
    base = page.url.split('#')[0]
    with pymupdf.open() as pdf:
        sheet = pdf.new_page(width=600, height=800)
        sheet.insert_text((50, 80), 'An expression:')
        sheet.insert_text((150, 95), 'z = y / 2')
        sheet.insert_text((500, 95), '(1)')
        raw = pdf.tobytes()
    paper = page.request.post(base+'api/files', headers={'X-Pixnix': '1'}, multipart={'file': {
        'name': 'mesh.pdf', 'mimeType': 'application/pdf', 'buffer': raw}}).json()
    original = paper['docs'][0]['id']
    math = r'$$z=\frac{y}{2}\tag{1}$$'
    with Shelf(tmp_path).db(True) as db:
        db.execute('INSERT INTO translations VALUES(?,?,?,?)', (original, 'b-1', '初稿内容', 'test'))
        revision = attach(db, paper['id'], 'revision', 'mesh.pdf', raw, {'pages': 1, 'blocks': [
            {'id': 'b-1', 'label': '1', 'kind': 'text', 'page': 1,
             'en': 'An expression: '+math, 'zh': '校订内容：'+math},
        ]})
    page.goto(base+'#/read/'+paper['id'])
    page.get_by_role('button', name='双栏', exact=True).click()
    expect(page.locator('.viewport')).to_contain_text('初稿内容')
    page.get_by_title('更多操作').click()
    page.get_by_role('button', name='查看校订版').click()
    expect(page.locator('.viewport')).to_contain_text('校订内容', timeout=1600)
    expect(page.locator('.prose .katex-tag')).to_have_text(['(1)', '(1)'])
    expect(page.locator('.equationText')).to_contain_text('复制 LaTeX')
    page.keyboard.press('Control+f')
    page.get_by_placeholder('搜索原文和译文').fill('expression')
    expect(page.locator('.prose .katex-tag')).to_have_count(2)
    page.keyboard.press('Escape')
    page.get_by_title('更多操作').click()
    page.get_by_role('button', name='查看初译版').click()
    expect(page.locator('.viewport')).to_contain_text('初稿内容')
    page.get_by_title('更多操作').click()
    page.get_by_role('button', name='查看校订版').click()
    expect(page.locator('.viewport')).to_contain_text('校订内容')
    page.get_by_role('button', name='展开原版 PDF').click()
    expect(page.locator('.pdfSheet img')).to_be_visible()
    assert page.request.get(base+'api/docs/'+revision+'/file').body() == raw
    cfg = configure_reader(page)
    reply = page.request.post(base+'api/jobs', headers={'X-Pixnix': '1'}, data={
        **cfg, 'doc':revision, 'kind':'typeset',
    })
    assert reply.status == 400 and '没有待处理' in reply.json()['detail']


def test_reader_places_numbered_math_and_paired_figure(browser_page):
    import pymupdf

    page = browser_page
    base = page.url.split('#')[0]
    headers = {'X-Pixnix': '1'}
    with pymupdf.open() as pdf:
        sheet = pdf.new_page()
        for y, txt in enumerate(['Introduction', 'An initial paragraph.', 'x = k (1)', 'Next paragraph.',
                                 'y = k (2)', 'Fig. 1. Result of a measurement.']):
            sheet.insert_text((60, 70 + 55*y), txt, fontsize=10)
        image = sheet.get_pixmap().tobytes('png')
        p = page.request.post(base+'api/files', headers=headers, multipart={'file':{
            'name':'geometry.pdf', 'mimeType':'application/pdf', 'buffer':pdf.tobytes()}}).json()
    d = page.request.get(base+'api/papers/'+p['id']).json()['docs'][0]
    order = [b['id'] for b in d['blocks']]
    assert len(order) == 6
    eqs = [{'block':order[i], 'page':1, 'blocks':[order[i]], 'number':str(n),
            'region':[.1, .1*n, .5, .1*n+.05]} for i,n in [(2,1),(4,2)]]
    page.route('**/layout', lambda route: route.fulfill(json={
        'order':order, 'equations':eqs, 'figures':[{'block':order[-1], 'page':1,'region':[.1,.5,.6,.7]}]}))
    page.route('**/crop/figure/0', lambda route: route.fulfill(body=image, content_type='image/png'))
    page.request.post(base+'api/docs/'+d['id']+'/formulas', headers=headers,
                      data={'text':r'$$x=k\tag{1}$$ $$y=k\tag{2}$$', 'page':1, 'model':'test'})
    page.goto(base+'#/read/'+p['id'])
    page.get_by_role('button', name='双栏', exact=True).click()
    expect(page.locator('.pageMath')).to_have_count(2, timeout=2000)
    expect(page.locator('.pageMath .katex-tag')).to_have_text(['(1)','(2)'])
    expect(page.locator('.figure img')).to_have_count(1)
    expect(page.get_by_text('x = k (1)', exact=True)).to_have_count(0)
    page.get_by_title('更多操作').click()
    page.get_by_role('button', name='显示原始提取文本').click()
    expect(page.get_by_text('x = k (1)', exact=True)).to_be_visible()
    expect(page.locator('.figure img')).to_have_count(0)
    page.reload()
    expect(page.get_by_text('x = k (1)', exact=True)).to_be_visible()


def test_page_scan_can_be_reviewed_and_reopened(browser_page, monkeypatch):
    import pymupdf

    from pixnix import ai

    page = browser_page
    base = page.url.split('#')[0]
    headers = {'X-Pixnix': '1'}
    calls = []

    def complete(cfg, messages, limit):
        calls.append(cfg.model)
        return r'$$x^2\tag{1}$$'

    monkeypatch.setattr(ai, 'complete', complete)
    with pymupdf.open() as pdf:
        sheet = pdf.new_page()
        sheet.insert_text((40, 60), 'An optical calculation', fontsize=20)
        sheet.insert_text((40, 100), 'Consider this expression.')
        sheet.insert_text((180, 140), 'x = k                  (1)')
        sheet.insert_text((40, 180), 'The value is measured in meters.')
        p = page.request.post(base+'api/files', headers=headers, multipart={'file':{
            'name':'equations.pdf', 'mimeType':'application/pdf', 'buffer':pdf.tobytes()}}).json()
    page.request.put(base+'api/settings', data={'mode':'api','model':'image-model','base':'https://example.org/v1'}, headers=headers)
    page.goto(base+'#/read/'+p['id'])
    page.get_by_role('button', name='双栏', exact=True).click()
    page.get_by_title('更多操作').click()
    page.once('dialog', lambda d: d.accept())
    page.get_by_role('button', name='整篇识别公式').click()
    expect(page.locator('.pageMath')).to_contain_text('待校对')
    page.get_by_text('查看公式原页').click()
    page.get_by_role('button', name='校对公式').click()
    page.get_by_label('公式源码').fill(r'$$x=k\tag{1}$$')
    page.get_by_role('button', name='保存公式', exact=True).click()
    expect(page.locator('.visionSaved pre')).to_have_text(r'$$x=k\tag{1}$$')
    page.reload()
    page.get_by_role('button', name='双栏', exact=True).click()
    expect(page.locator('.pageMath')).to_contain_text('已保存公式')
    assert calls == ['image-model']


def test_pdf_vision_crop_and_persistence(browser_page):
    import pymupdf
    page=browser_page
    base=page.url.split('#')[0]+'api/'
    headers={'X-Pixnix':'1'}
    with pymupdf.open() as pdf:
        pdf.new_page(width=500,height=650).insert_text((40,100),'E = mc2')
        pdf.new_page(width=500,height=650).insert_text((40,100),'Another page')
        p=page.request.post(base+'files',headers=headers,multipart={'file':{'name':'optics.pdf','mimeType':'application/pdf','buffer':pdf.tobytes()}}).json()
    assert page.request.put(base+'settings',data={'mode':'api','model':'vision','base':'https://example.org/v1'},headers=headers).ok
    received=[]
    def respond(route):
        received.append(route.request.post_data_json)
        route.fulfill(json={'text':'$$E=mc^2$$','model':'vision'})
    page.route('**/api/vision',respond)
    page.goto(page.url.split('#')[0]+'#/read/'+p['id'])
    page.get_by_role('button',name='识别公式',exact=True).click(timeout=1900)
    img=page.locator('.pdfpage')
    expect(img).to_be_visible()
    panel = page.locator('.visionPanel')
    width = panel.bounding_box()['width']
    drag_split(page, '公式校对区宽度', -32)
    assert abs(panel.bounding_box()['width'] - width - 32) < 3
    expect(page.get_by_role('button', name='识别本页')).to_be_enabled()
    page.once('dialog', lambda d: d.dismiss())
    page.get_by_role('button', name='识别本页').click()
    box=img.bounding_box()
    page.mouse.move(box['x']+box['width']*.1,box['y']+box['height']*.08)
    page.mouse.down()
    page.mouse.move(box['x']+box['width']*.5,box['y']+box['height']*.22,steps=6)
    page.mouse.up()
    assert not received
    page.once('dialog',lambda d:d.accept())
    page.get_by_role('button',name='识别选区').click()
    expect(page.locator('.visionPanel .katex')).to_be_visible()
    assert len(received)==1 and received[0]['page']==1
    assert received[0]['region'] == pytest.approx([.1, .08, .5, .22], abs=.005)
    page.get_by_label('公式源码').fill('$$E = m c^2$$')
    page.get_by_title('下一页', exact=True).click()
    expect(page.locator('.visionDraft, .visionBox')).to_have_count(0)
    page.get_by_title('上一页', exact=True).click()
    expect(page.get_by_label('公式源码')).to_have_value('$$E = m c^2$$', timeout=1800)
    expect(page.locator('.visionBox')).to_be_visible()
    assert len(received) == 1
    page.get_by_role('button',name='保存公式',exact=True).click()
    expect(page.locator('.visionSaved')).to_have_count(1)
    page.get_by_title('下一页',exact=True).click()
    expect(page.locator('.visionSaved')).to_have_count(0)
    page.reload()
    page.get_by_role('button', name='双栏', exact=True).click()
    expect(page.locator('.pageMath .katex')).to_be_visible()
    assert len(received)==1
    page.get_by_text('查看公式原页').first.click()
    expect(page.locator('.visionSaved')).to_have_count(1)
    page.get_by_role('button', name='定位原图').click()
    expect(page.locator('.visionBox')).to_be_visible()
    page.set_viewport_size({'width':390,'height':844})
    assert page.evaluate('document.body.scrollWidth<=innerWidth')
    assert panel.bounding_box()['y'] >= page.locator('.visionPage').bounding_box()['y'] + 100
    page.once('dialog', lambda d: d.accept())
    page.get_by_title('删除公式').click()
    expect(page.locator('.visionSaved')).to_have_count(0)
    assert not page.request.get(base+'docs/'+p['docs'][0]['id']+'/formulas').json()
    assert len(received) == 1
