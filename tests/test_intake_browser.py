"""Exercise the compiled dialogs on the browser fixture's disposable shelf."""

from threading import Event

import pymupdf
import pytest
from playwright.sync_api import expect

from tests.test_browser import browser_page  # noqa: F401


@pytest.fixture
def shelf(request):
    page = request.getfixturevalue("browser_page")
    api = page.url.split("#")[0] + "api/"

    def papers():
        return page.request.get(api + "papers").json()

    def add(**data):
        response = page.request.post(api + "papers", headers={"X-Pixnix": "1"}, data=data)
        assert response.ok, response.text()
        return response.json()

    return page, papers, add


def pdf(title, doi=""):
    with pymupdf.open() as doc:
        doc.set_metadata({"title": title, "author": "PDF Author", "subject": doi})
        doc.new_page().insert_text((50, 75), f"An experiment on light. {doi}")
        return {"name": title + ".pdf", "mimeType": "application/pdf", "buffer": doc.tobytes()}


def test_match_pdf_before_attaching(shelf):
    page, papers, add = shelf
    paper = add(title="Local title", doi="10.1000/LIGHT", authors="Local Author", tags=["keep"])
    page.reload()
    page.get_by_role("button", name="缺少全文").click()
    expect(page.locator(".entry")).to_have_count(2)  # Includes the abstract-only fixture.
    page.get_by_role("button", name="智能收件箱").click()
    dialog = page.get_by_role("dialog")
    file = pdf("PDF title", paper["doi"])
    dialog.locator('input[type="file"]').set_input_files(file)
    attach = dialog.get_by_role("button", name="确认附加")
    expect(attach).to_be_enabled()
    for value in ["Local title", "PDF title", "Local Author", "PDF Author", "DOI"]:
        expect(dialog).to_contain_text(value)
    assert next(p for p in papers() if p["id"] == paper["id"]) == paper
    attach.click()
    expect(dialog).to_be_hidden()
    rows = papers()
    assert len(rows) == 2
    saved = next(p for p in rows if p["id"] == paper["id"])
    assert saved["authors"] == "Local Author" and saved["tags"] == ["keep"]
    assert [d["filename"] for d in saved["docs"]] == [file["name"]]
    expect(page.locator(".entry")).to_have_count(1)
    page.get_by_role("button", name="智能收件箱").click()
    dialog.locator('input[type="file"]').set_input_files(file)
    expect(dialog).to_contain_text("相同文件")
    expect(dialog.get_by_role("button", name="确认附加")).to_have_count(0)
    expect(dialog.get_by_role("button", name="确认新建")).to_have_count(0)
    page.keyboard.press("Escape")
    page.locator(".appbar").get_by_title("添加文献").click()
    dialog.locator('input[type="file"]').set_input_files(pdf("Other edition", paper["doi"]))
    expect(dialog).to_contain_text("已有全文")
    expect(dialog.get_by_role("button", name="确认附加")).to_have_count(0)
    expect(dialog.get_by_role("button", name="确认新建")).to_have_count(0)
    assert next(p for p in papers() if p["id"] == paper["id"]) == saved


def test_drop_preview_is_read_only_and_creation_uses_active_tag(shelf):
    page, papers, add = shelf
    add(title="Tagged work", tags=["lab"])
    deleted = add(title="Deleted study", doi="10.1000/gone")
    url = page.url.split("#")[0] + "api/papers/" + deleted["id"]
    assert page.request.delete(url, headers={"X-Pixnix": "1"}).ok
    page.reload()
    page.locator(".filters").get_by_role("button", name="# lab").click()

    def drop(where, file):
        where.evaluate(
            """(el, {name, bytes}) => {
          const dt = new DataTransfer();
          dt.items.add(new File([new Uint8Array(bytes)], name, {type: 'application/pdf'}));
          for (const type of ['dragover', 'drop'])
            el.dispatchEvent(new DragEvent(type, {bubbles: true, cancelable: true, dataTransfer: dt}));
        }""",
            {"name": file["name"], "bytes": list(file["buffer"])},
        )

    drop(page.locator(".listing"), pdf("Trashed", deleted["doi"]))
    dialog = page.get_by_role("dialog")
    expect(dialog).to_contain_text("回收站")
    expect(dialog.get_by_text("确认附加")).to_have_count(0)
    drop(dialog.locator(".drop"), pdf("New paper"))
    create = dialog.get_by_role("button", name="确认新建")
    expect(create).to_be_enabled()
    assert len(papers()) == 2
    page.set_viewport_size({"width": 320, "height": 800})
    assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
    create.click()
    expect(dialog).to_contain_text("已入库 1 个")
    rows = papers()
    assert len(rows) == 3
    assert next(p for p in rows if p["title"] == "New paper")["tags"] == ["lab"]


def test_batch_excludes_two_files_for_one_record(shelf):
    page, papers, add = shelf
    paper = add(title="Local record", doi="10.1000/shared")
    page.reload()
    page.get_by_role("button", name="智能收件箱").click()
    dialog = page.get_by_role("dialog")
    dialog.locator('input[type="file"]').set_input_files(
        [
            pdf("Preprint", paper["doi"]),
            pdf("Published", paper["doi"]),
        ]
    )
    expect(dialog.get_by_text("确认附加", exact=True)).to_have_count(2)
    expect(dialog.get_by_role("button", name="确认附加高置信项")).to_be_disabled()
    expect(dialog).to_contain_text("多个文件匹配同一题录")
    dialog.get_by_role("article").filter(has_text="Published.pdf").get_by_text("确认附加").click()
    expect(dialog.get_by_role("alert")).to_be_visible()
    expect(dialog.get_by_text("确认附加", exact=True)).to_have_count(0)
    assert next(p for p in papers() if p["id"] == paper["id"])["docs"][0]["filename"] == "Published.pdf"


def test_enrich_requires_consent_exact_doi_and_blank_fields(shelf, monkeypatch):
    from pixnix import discovery

    page, papers, add = shelf
    first = add(title="Keep title", authors="Keep author", doi="10.1000/a")
    second = add(title="Skip this", doi="10.1000/b")
    third = add(title="Mismatch", doi="10.1000/c")
    lookups, writes = [], []

    def search(query):
        lookups.append(query)
        if query == third["doi"]:
            return [{"doi": "10.1000/other", "journal": "Wrong journal"}]
        return [
            {
                "doi": "https://doi.org/" + query.upper(),
                "title": "Other title",
                "authors": "Other author",
                "journal": "Optics",
                "year": "2023",
                "impactFactor": "11",
            }
        ]

    monkeypatch.setattr(discovery, "search", search)
    page.on(
        "request",
        lambda r: writes.append(r.post_data_json) if r.url.endswith("/api/intake/enrich") else None,
    )
    page.reload()
    page.get_by_label("全选", exact=True).check()
    page.locator(".tablehead").get_by_role("button", name="补全题录").click()
    dialog = page.get_by_role("dialog")
    expect(dialog).to_contain_text("Crossref")
    expect(dialog).to_contain_text("无 DOI")
    assert not lookups and not writes
    dialog.get_by_role("button", name="查询 DOI").click()
    expect(dialog).to_contain_text("未找到相同 DOI")
    expect(dialog).not_to_contain_text("Wrong journal")
    chosen = dialog.get_by_role("article").filter(has_text=first["title"])
    expect(chosen).to_contain_text("Optics")
    expect(chosen).not_to_contain_text("Other author")
    dialog.get_by_role("checkbox", name="补全 Skip this").uncheck()
    assert sorted(lookups) == [first["doi"], second["doi"], third["doi"]]
    assert not writes
    dialog.get_by_role("button", name="确认补全").click()
    expect(dialog).to_contain_text("已补全")
    assert writes == [
        {"pid": first["id"], "doi": first["doi"], "fields": {"journal": "Optics", "year": "2023"}}
    ]
    rows = {p["id"]: p for p in papers()}
    assert rows[first["id"]]["journal"] == "Optics" and rows[first["id"]]["authors"] == "Keep author"
    assert rows[second["id"]] == second and rows[third["id"]] == third


def test_stop_discovery_keeps_current_preview(shelf, monkeypatch):
    from pixnix import discovery

    page, papers, add = shelf
    add(title="A", doi="10.1000/a")
    add(title="B", doi="10.1000/b")
    calls, release = [], Event()

    def search(query):
        calls.append(query)
        release.wait(5)
        return [{"doi": query, "journal": "Local test"}]

    monkeypatch.setattr(discovery, "search", search)
    page.reload()
    page.get_by_label("全选", exact=True).check()
    page.locator(".tablehead").get_by_role("button", name="补全题录").click()
    dialog = page.get_by_role("dialog")
    try:
        with page.expect_request("**/api/discover"):
            dialog.get_by_role("button", name="查询 DOI").click()
        dialog.get_by_text("停止后续查询").click()
    finally:
        release.set()
    expect(dialog.get_by_role("button", name="查询 DOI")).to_be_enabled()
    assert len(calls) == 1
    dialog.get_by_role("button", name="确认补全").click()
    expect(dialog).to_contain_text("已补全")
    assert [p["doi"] for p in papers() if p["journal"] == "Local test"] == calls


def test_mixed_batch_recheck_and_manual_match(shelf):
    page, papers, add = shelf
    first = add(title="First", doi="10.1000/one")
    second = add(title="Second", doi="10.1000/two")
    page.reload()
    page.get_by_role("button", name="智能收件箱").click()
    dialog = page.get_by_role("dialog")
    dialog.locator('input[type="file"]').set_input_files(
        [
            pdf("First full text", first["doi"]),
            pdf("Second full text", second["doi"]),
            pdf("Light propagation"),
            pdf("First", "10.1000/different"),
            pdf("Unknown"),
        ]
    )
    batch = dialog.get_by_role("button", name="确认附加高置信项（2）")
    expect(batch).to_be_enabled()
    weak = dialog.get_by_role("article").filter(has_text="Light propagation.pdf")
    expect(weak.get_by_role("button", name="选择", exact=True)).to_be_visible()
    expect(weak.get_by_text("确认附加")).to_have_count(0)
    conflict = dialog.get_by_role("article").filter(has_text="First.pdf")
    expect(conflict).to_contain_text("DOI 冲突")
    expect(conflict.get_by_text("确认附加")).to_have_count(0)
    # Simulate a concurrent edit, then retry without selecting the file again.
    url = page.url.split("#")[0] + "api/papers/" + second["id"]
    assert page.request.patch(url, headers={"X-Pixnix": "1"}, data={"title": "New title"}).ok
    batch.click()
    expect(dialog.get_by_role("alert")).to_be_visible()
    saved = {p["id"]: p for p in papers()}
    assert len(saved) == 3 and saved[first["id"]]["docs"][0]["filename"] == "First full text.pdf"
    assert not saved[second["id"]]["docs"]
    dialog.get_by_text("重新预览").click()
    changed = dialog.get_by_role("article").filter(has_text="Second full text.pdf")
    expect(changed).to_contain_text("New title")
    changed.get_by_text("确认附加").click()
    expect(changed).to_contain_text("已入库")
    unknown = dialog.get_by_role("article").filter(has_text="Unknown.pdf")
    unknown.locator("summary").click()
    unknown.get_by_label("查找题录").fill("propagation")
    unknown.get_by_role("button", name="选择", exact=True).click()
    unknown.get_by_text("确认附加").click()
    expect(unknown).to_contain_text("已入库")
    expect(weak.get_by_role("button", name="选择", exact=True)).to_have_count(0)
    paper = next(p for p in papers() if p["title"] == "Light propagation")
    assert {d["part"] for d in paper["docs"]} == {"main", "abstract"}
    assert next(d for d in paper["docs"] if d["part"] == "main")["filename"] == "Unknown.pdf"


def test_bib_offer_can_be_applied_by_field_and_undone_without_network(shelf):
    page, papers, add = shelf
    entry = add(title="Manual title", doi="10.1234/example", authors="Manual")
    page.reload()
    page.get_by_title("添加文献", exact=True).click()
    dlg = page.get_by_role('dialog')
    bib = b'@article{demo,title={A study},doi={10.1234/example},year={2025},journal={Optics},author={Other}}'
    dlg.locator('input[type="file"]').set_input_files({'name':'optics.bib','mimeType':'text/plain','buffer':bib})
    expect(dlg.get_by_text('本地题录补全', exact=True)).to_be_visible(timeout=2200)
    expect(dlg).to_contain_text('Manual title')
    expect(dlg).to_contain_text('optics.bib')
    expect(dlg).not_to_contain_text('Other')
    def paper():
        return next(p for p in papers() if p['id'] == entry['id'])
    assert paper() == entry
    dlg.get_by_role('checkbox', name='采用年份', exact=True).uncheck()
    dlg.get_by_role('button', name='确认补全').click()
    expect(dlg.get_by_text('已补全', exact=True)).to_be_visible()
    assert paper()['journal'] == 'Optics' and not paper()['year']
    dlg.get_by_text('完成', exact=True).click()
    page.get_by_role('button', name='整理记录').click()
    page.once('dialog', lambda d: d.accept())
    dlg.get_by_role('button', name='撤销补全').click()
    expect(dlg).to_contain_text('还没有整理记录')
    assert paper() == entry


def test_doi_retry_and_reject_field_that_conflicts_with_local_year(shelf, monkeypatch):
    from pixnix import discovery
    p, papers, add = shelf
    entry = add(title='Test record', doi='10.1122/abc', year='2025')
    calls = []
    def lookup(query):
        calls.append(query)
        if len(calls) == 1:
            raise ValueError('Temporary failure')
        return [{'doi':query,'journal':'A journal','published':'2024-04'}]
    monkeypatch.setattr(discovery, 'search', lookup)
    p.reload()
    p.get_by_label('全选', exact=True).check()
    p.get_by_role('button', name='补全题录', exact=True).click()
    dlg = p.get_by_role('dialog')
    dlg.get_by_role('button', name='查询 DOI').click()
    expect(dlg).to_contain_text('Temporary failure')
    dlg.get_by_role('button', name='重试查询').click(timeout=1800)
    expect(dlg).to_contain_text('A journal')
    expect(dlg).to_contain_text('年份不一致')
    dlg.get_by_role('button', name='确认补全').click()
    expect(dlg).to_contain_text('已补全')
    saved = next(row for row in papers() if row['id']==entry['id'])
    assert (saved['journal'],saved['year'],saved['published']) == ('A journal','2025','')
    assert calls == [entry['doi'],entry['doi']]


def test_local_cover_and_pdf_first_record(shelf):
    page, papers, _ = shelf
    page.get_by_role('button', name='智能收件箱').click()
    dlg = page.get_by_role('dialog')
    dlg.locator('input[type=file]').set_input_files(pdf('Light propagation'))
    dlg.get_by_text('预览首页', exact=True).click(timeout=2000)
    expect(dlg.locator('canvas')).to_be_visible()
    assert dlg.locator('canvas').evaluate('c=>c.width > 300 && c.height > 300')
    assert len(papers()) == 1
    dlg.get_by_role('button', name='选择', exact=True).click()
    dlg.get_by_role('button', name='确认附加').click()
    expect(dlg).to_be_hidden()
    page.get_by_role('button', name='打开阅读器').click()
    expect(page.locator('.originalPage canvas').first).to_be_visible()


def test_manual_lookup_does_not_overwrite_paper_fields(shelf, monkeypatch):
    from pixnix import discovery
    p, _, add = shelf
    entry = add(title='My title', authors='Local Author', doi='10.1234/probe', year='2020')
    monkeypatch.setattr(discovery, 'search', lambda q: [
        {'doi':q,'authors':'Incoming','title':'Incoming','journal':'Science','published':'2024-01'}])
    p.reload()
    p.locator('.entry').filter(has_text=entry['title']).click()
    p.get_by_title('编辑题录').click()
    dlg = p.get_by_role('dialog')
    dlg.get_by_role('button', name='在线补全').click()
    expect(dlg.locator('[name=journal]')).to_have_value('Science')
    assert dlg.locator('[name=authors]').input_value() == 'Local Author'
    assert dlg.locator('[name=title]').input_value() == 'My title'
    assert dlg.locator('[name=year]').input_value() == '2020'
    assert not dlg.locator('[name=published]').input_value()
