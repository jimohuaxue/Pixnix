"""Offline Word add-in checks. No Word, running service or real library required."""

import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

import pytest
from playwright.sync_api import expect, sync_playwright

WORD = Path(__file__).resolve().parents[1] / "word"


def test_ribbon_opens_existing_pane_with_local_resources():
    root = ElementTree.parse(WORD / "manifest.xml")
    ns = {"v": "http://schemas.microsoft.com/office/taskpaneappversionoverrides"}
    kind = "{http://www.w3.org/2001/XMLSchema-instance}type"
    overrides = root.find("v:VersionOverrides", ns)
    assert overrides is not None
    host = overrides.find("v:Hosts/v:Host", ns)
    assert host.get(kind) == "Document"
    tab = host.find(".//v:OfficeTab", ns)
    assert tab.get("id") == "TabHome"
    action = tab.find("v:Group/v:Control/v:Action", ns)
    assert action.get(kind) == "ShowTaskpane"
    resources = {
        x.get("id"): x.get("DefaultValue")
        for x in overrides.findall("v:Resources/*/*", ns)
    }
    assert all(x.get("resid") in resources for x in overrides.findall(".//*[@resid]"))
    assert resources[action.find("v:SourceLocation", ns).get("resid")] == (
        "https://localhost:7343/word/taskpane.html"
    )
    for url in resources.values():
        if url.startswith("https:"):
            assert url.startswith("https://localhost:7343/word/")
            assert (WORD / url.split("/")[-1]).is_file()


def run_bridge(script):
    if not shutil.which("node"):
        pytest.skip("Node.js not installed")
    subprocess.run(
        ["node", "--input-type=module", "-e", HOST + script],
        cwd=WORD,
        check=True,
        timeout=10,
    )


HOST = r"""
import assert from 'node:assert/strict';
import {updateWord} from './bridge.js';
const a = 'a'.repeat(32), b = 'b'.repeat(32), c = 'c'.repeat(32);
const cite = 'pixnix:cite:';
const items = [cite+a, 'unrelated', cite+b, cite+a, 'pixnix:bibliography'].map((tag, id) => ({
  tag, id, text: 'old',
  insertText(text, where) { assert.equal(where, 'Replace'); this.text = text; },
  getRange() { return {compareLocationWith: selection => ({value: selection.exact === id ? 'Equal' : 'Before'})}; },
}));
const parent = {load() {}, id: 0, isNullObject: false};
const selection = {parentContentControlOrNullObject: parent, getRange: () => selection};
const body = {contentControls: {items, load() {}},
  getRange: () => ({compareLocationWith: () => ({value: 'Contains'})})};
const document = {body, getSelection: () => selection};
const word = {run: callback => callback({document, async sync() {}})};
const format = async ids => ({entries: ids.map(id => id[0]), inline: ids.map((_, i) => `[${i+1}]`)});
"""


def test_merged_ids_share_one_entry_without_rewriting_control_ids():
    run_bridge(r"""
        const result = await updateWord(word, async ids => ({
          entries:['Merged paper'], inline:['[1]', '[1]'], canonical:[a,a]
        }), null, {refreshOnly:true});
        assert.equal(result.count, 1);
        assert.equal(items[2].tag, cite+b);
        assert.equal(items[2].text, '[1]');
        assert.equal(items[4].text, '参考文献\rMerged paper');
    """)


def test_replace_only_selected_occurrence_and_renumber():
    run_bridge(r"""
        const replace = (id, render = format) => updateWord(word, render, id, {replace: true});
        await assert.rejects(replace(c, async () => { throw Error('offline'); }), /offline/);
        assert.equal(items[0].tag, cite+a);
        assert.ok(items.every(item => item.text === 'old'));
        await replace(c);
        assert.equal(items[0].tag, cite+c);
        assert.equal(items[3].tag, cite+a);
        assert.deepEqual(items.map(item => item.text), ['[1]', 'old', '[2]', '[3]', '参考文献\rc\rb\ra']);
        parent.isNullObject = true;
        selection.exact = 2;
        await replace(c);
        assert.deepEqual(items.map(item => item.text), ['[1]', 'old', '[1]', '[2]', '参考文献\rc\ra']);
        selection.exact = null;
        await assert.rejects(replace(b), /选中/);
        parent.isNullObject = false;
        for (const id of [1, 4]) {
          parent.id = id;
          await assert.rejects(replace(b), /选中/);
        }
        parent.id = 0;
        items[0].cannotEdit = true;
        await assert.rejects(replace(b), /锁定/);
        assert.equal(items[0].tag, cite+c);
        assert.equal(items.length, 5);
    """)


@pytest.fixture
def pane():
    prefs = {"style": "custom", "citeMode": "library", "includeUrl": True}
    papers = [
        {
            "id": "a" * 32,
            "title": "Laser clocks",
            "authors": "Zed",
            "year": "2021",
            "collection": "实验/时钟",
            "tags": ["蓝光"],
        },
        {
            "id": "b" * 32,
            "title": "Laser imaging",
            "collection": "实验/成像",
            "tags": ["红光"],
        },
        {
            "id": "c" * 32,
            "title": "Laser lab",
            "collection": "实验室",
            "tags": ["蓝光"],
        },
    ]
    calls, errors = [], []

    def respond(route):
        req = route.request
        url = urlsplit(req.url)
        if url.path.endswith("/office.js"):
            return route.fulfill(content_type="text/javascript", body=OFFICE_JS)
        if url.hostname == "pixnix.invalid":
            if url.path.startswith("/word/") and Path(url.path).name in {
                "taskpane.html",
                "taskpane.js",
                "bridge.js",
                "taskpane.css",
                "icon-32.png",
            }:
                return route.fulfill(path=WORD / Path(url.path).name)
            assert req.headers.get("x-pixnix") == "1"
            if req.method == "GET":
                if url.path == "/api/preferences":
                    return route.fulfill(json=prefs, status=200 if prefs else 404)
                if url.path == "/api/styles":
                    return route.fulfill(json={"custom": "My style", "ieee": "IEEE"})
                if url.path == "/api/papers":
                    return route.fulfill(json=papers)
            if req.method == "POST" and url.path == "/api/citations":
                data = req.post_data_json
                calls.append(data)
                labels = [data["style"] + i[0] for i in data["ids"]]
                return route.fulfill(json={"entries": labels, "inline": labels})
        errors.append(req.url)
        route.abort()

    with sync_playwright() as pw:
        cached = list(
            Path.home().glob(".cache/ms-playwright/chromium-*/chrome-linux*/chrome")
        )
        browser = pw.chromium.launch(
            executable_path=str(cached[-1]) if cached else None
        )
        try:
            page = browser.new_page(viewport={"width": 320, "height": 640})
            page.set_default_timeout(2500)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.route("**/*", respond)
            page.goto("https://pixnix.invalid/word/taskpane.html")
            expect(page.locator("#results li")).to_have_count(3)
            yield page, prefs, calls
            assert not errors
        finally:
            browser.close()


OFFICE_JS = """
window.Office = {HostType: {Word: 'Word'}, onReady: async () => ({host: 'Word'}),
  context: {requirements: {isSetSupported: () => true}}};
window.items = [];
window.parentControl = {isNullObject: true, load() {}};
const insertContentControl = () => {
  const control = {
    id: items.length + 1,
    insertText(text) { this.text = text; },
    getRange() { return {select() {}, compareLocationWith: () => ({value: 'Before'})}; },
  };
  items.push(control);
  return control;
};
const body = {contentControls: {items, load() {}}, insertParagraph: () => ({insertContentControl}),
  getRange: () => ({compareLocationWith: () => ({value: 'Contains'})})};
const selection = {parentContentControlOrNullObject: parentControl,
  getRange: () => selection, insertContentControl};
window.Word = {run: callback => callback({document: {body, getSelection: () => selection}, async sync() {}})};
"""


def test_defaults_filters_and_last_mode(pane):
    page, prefs, calls = pane
    assert page.locator("#style").input_value() == "custom"
    expect(page.locator("#includeUrl")).to_be_checked()
    page.select_option("#collection", label="实验")
    expect(page.locator("#results li")).to_have_count(2)
    page.select_option("#tag", label="蓝光")
    expect(page.locator("#results strong")).to_have_text(["Laser clocks"])
    page.fill("#query", "LASER 2021 zed")
    expect(page.locator("#results li")).to_have_count(1)
    page.fill("#query", "laser")
    page.click("#list")
    expect(page.locator("#collection")).to_be_hidden()
    expect(page.locator("#results li")).to_have_count(3)
    page.click("#library")
    expect(page.locator("#results li")).to_have_count(1)
    page.click("#list")
    prefs.update(style="removed", citeMode="last", includeUrl=False)
    page.reload()
    expect(page.locator("#list")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#style")).to_have_value("ieee")
    expect(page.locator("#includeUrl")).not_to_be_checked()
    prefs.update(citeMode="library")
    page.reload()
    expect(page.locator("#collection")).to_be_visible()
    prefs.clear()
    page.reload()
    expect(page.locator("#results li")).to_have_count(3)
    expect(page.locator("#style")).to_have_value("ieee")
    assert not calls


def test_keyboard_insert_and_explicit_replace(pane):
    page, _, calls = pane
    page.fill("#query", "clocks")
    page.dispatch_event("#query", "keydown", {"key": "Enter", "isComposing": True})
    assert not calls
    page.press("#query", "Enter")
    expect(page.locator("#status")).to_contain_text("已插入", timeout=1500)
    assert calls == [{"ids": ["a" * 32], "style": "custom", "includeUrl": True}]
    assert page.evaluate("items[0].text") == "customa"
    page.fill("#query", "laser")
    page.check("#replace")
    page.locator("#results button").nth(1).click()
    expect(page.locator("#status")).to_contain_text("选中")
    assert len(calls) == 1
    page.evaluate("Object.assign(parentControl, {id: 1, isNullObject: false})")
    page.press("#query", "ArrowDown")
    page.keyboard.press("ArrowDown")
    expect(page.locator("#results button").nth(1)).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.locator("#replace")).not_to_be_checked()
    assert page.evaluate("items.map(c => c.tag)") == ["pixnix:cite:" + "b" * 32]
    assert page.evaluate("items[0].text") == "customb"


def test_style_refreshes_only_existing_controls_and_uses_url_preference(pane):
    page, prefs, calls = pane
    page.select_option("#style", "ieee")
    expect(page.locator("#status")).not_to_have_class("error")
    assert not calls
    page.locator("#results button").first.click()
    expect(page.locator("#refresh")).to_be_enabled()
    page.select_option("#style", "custom")
    expect(page.locator("#refresh")).to_be_enabled()
    assert page.evaluate("items.map(c => c.text)") == ["customa"]
    page.click("#refresh")
    expect(page.locator("#refresh")).to_be_enabled()
    page.select_option("#style", "ieee")
    expect(page.locator("#refresh")).to_be_enabled()
    assert page.evaluate("items.map(c => c.text)") == ["ieeea", "参考文献\rieeea"]
    prefs.update(includeUrl=False)
    page.click("#reload")
    expect(page.locator("#includeUrl")).not_to_be_checked(timeout=1000)
    expect(page.locator("#includeUrl")).to_be_disabled()
    page.click("#refresh")
    expect(page.locator("#refresh")).to_be_enabled()
    assert calls[-1] == {"style": "ieee", "ids": ["a" * 32], "includeUrl": False}
    assert page.evaluate("items.length") == 2
