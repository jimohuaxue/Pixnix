import json
import shutil
import subprocess
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from docx import Document
from lxml import etree

from pixnix.citations import STYLES, format_refs, make_docx

FIRST = {
    "id": "ab" * 16,
    "title": "Optical clocks",
    "authors": "Grace Zed; Hopper, Bea",
    "year": "2021",
    "journal": "Time Studies",
    "volume": "12",
    "issue": "4",
    "pages": "23-27",
    "doi": "10.1234/clock",
    "abstract": "Not for export",
}
SECOND = dict(
    FIRST,
    id="cd" * 16,
    title="A second oscillator",
    authors="Alice Adams",
    year="2019",
    doi="",
)
PAPERS = [FIRST, SECOND]


def test_ieee_in_input_order():
    result = format_refs(PAPERS, "ieee")
    assert result.keys() == {"entries", "inline"}
    assert result["inline"] == ["[1]", "[2]"]
    first, second = result["entries"]
    assert first.startswith("[1] ") and second.startswith("[2] ")
    for value in (
        "G. Zed",
        "B. Hopper",
        "Optical clocks",
        "Time Studies",
        "2021",
        "12",
        "4",
        "23",
        "27",
        "10.1234/clock",
    ):
        assert value in first
    assert FIRST["abstract"] not in first
    assert SECOND["title"] in second


def test_supported_styles_and_empty_input():
    assert {"ieee", "apa", "gb7714", "nature", "plain"} <= STYLES.keys()
    for style, label in STYLES.items():
        assert isinstance(label, str) and label
        assert format_refs([], style) == {"entries": [], "inline": []}
        result = format_refs([{"id": FIRST["id"], "title": "仅有题名"}], style)
        assert result["entries"][0].count("仅有题名") == 1
        assert result["inline"][0]


@pytest.mark.parametrize(
    "style, label, prefix",
    [
        ("science", "(1)", "1. "),
        ("optica", "[1]", "1. "),
        ("optics-express", "[1]", "1. "),
        ("optics-letters", "[1]", "1. "),
        ("american-physics-society", "[1]", "[1] "),
        ("spie-journals", "¹", "1. "),
        ("association-for-computing-machinery", "[1]", "[1] "),
        ("american-chemical-society", "¹", "(1) "),
        ("elsevier-with-titles", "[1]", "[1] "),
        ("nlm-citation-sequence", "(1)", "1. "),
        ("harvard-cite-them-right", "(Zed and Hopper, 2021)", "Zed"),
        ("chicago-author-date", "(Zed and Hopper 2021)", "Zed"),
        ("modern-language-association", "(Zed and Hopper)", "Zed"),
    ],
)
def test_common_presets_preserve_order_and_plain_text(style, label, prefix):
    assert style in STYLES
    refs = format_refs(PAPERS, style)
    assert refs["inline"][0] == label
    first, second = refs["entries"]
    assert first.startswith(prefix) and "Zed" in first and "Adams" in second
    assert "Time Studies" in first and "2021" in first
    if style == "optics-letters":
        assert "Optical clocks" not in first  # abbreviated journal style
    else:
        assert "optical clocks" in first.lower()


def test_reject_unknown_style_without_loading_a_file():
    with pytest.raises(ValueError, match="样式"):
        format_refs(PAPERS, "../../apa")


def test_bad_metadata_rejected_with_chinese_message():
    with pytest.raises(ValueError, match="文献"):
        make_docx([dict(FIRST, title="损坏\x00的题名")], "plain")
    with pytest.raises(ValueError, match="文献"):
        format_refs([None], "apa")


def test_apa_normalizes_doi_keeps_sequence_and_disambiguates():
    other = dict(
        FIRST, id="ef" * 16, title="Another clock", doi="https://doi.org/10.1234/other"
    )
    result = format_refs([*PAPERS, other], "apa")
    assert result["inline"] == [
        "(Zed & Hopper, 2021a)",
        "(Adams, 2019)",
        "(Zed & Hopper, 2021b)",
    ]
    first, second, third = result["entries"]
    assert first.startswith("Zed, G., & Hopper, B. (2021a)")
    assert second.startswith("Adams, A. (2019)")
    assert "2021b" in third and third.count("doi.org/") == 1


def test_gb_journal_marker_and_chinese_names():
    paper = dict(SECOND, title="光学时钟", authors="李明；陈晓")
    result = format_refs([FIRST, paper], "gb7714")
    assert result["inline"] == ["[1]", "[2]"]
    first, second = result["entries"]
    assert "Optical clocks[J/OL]" in first and "10.1234/clock" in first
    assert second.startswith("[2] 李明, 陈晓. 光学时钟[J].")


@pytest.mark.parametrize(
    "suffix, inline",
    [
        ("2015-author-date", "(李明, 2019)"),
        ("2025-numeric", "[2]"),
        ("2025-author-date", "（李明，2019）"),
    ],
)
def test_gb_presets_preserve_print_and_online_markers(suffix, inline):
    style = "china-national-standard-gb-t-7714-" + suffix
    paper = dict(SECOND, title="光学时钟", authors="李明")
    result = format_refs([FIRST, paper], style)
    assert result["inline"][1] == inline
    first, second = result["entries"]
    assert "Optical clocks[J/OL]" in first and "10.1234/clock" in first
    assert "光学时钟[J]" in second
    if suffix.endswith("numeric"):
        assert second.startswith("[2] 李明")


def test_gb_marker_follows_the_title_not_a_matching_author():
    same = dict(SECOND, authors="李明", title="李明")
    assert format_refs([same], "gb7714")["entries"][0].startswith("[1] 李明. 李明[J].")


def test_nature_uses_superscript_numbers_and_plain_is_readable():
    nature = format_refs(PAPERS, "nature")
    assert nature["inline"] == ["¹", "²"]
    assert nature["entries"][1].startswith("2. Adams, A.")
    plain = format_refs(PAPERS, "plain")
    assert plain["inline"] == ["[1]", "[2]"]
    assert plain["entries"][0].startswith("[1] Grace Zed; Hopper, Bea")
    assert "10.1234/clock" in plain["entries"][0]
    assert "Not for export" not in plain["entries"][0]


def _save(document):
    output = BytesIO()
    document.save(output)
    return output.getvalue()


def test_docx_standalone_round_trip():
    data = make_docx(PAPERS, "apa")
    assert isinstance(data, bytes)
    with ZipFile(BytesIO(data)) as package:
        assert package.testzip() is None
        assert "word/document.xml" in package.namelist()
    doc = Document(BytesIO(data))
    assert [p.text for p in doc.paragraphs] == [
        "参考文献",
        *format_refs(PAPERS, "apa")["entries"],
    ]
    assert doc.paragraphs[1].paragraph_format.first_line_indent < 0
    with pytest.raises(ValueError, match="文献"):
        make_docx([], "ieee")


def test_fill_docx_split_runs_preserves_text_images_styles_and_tables():
    from PIL import Image

    source = Document()
    source.sections[0].header.paragraphs[0].text = "原页眉"
    paragraph = source.add_paragraph()
    first = paragraph.add_run("证据 [[ci")
    first.bold = True
    paragraph.add_run("te:" + SECOND["id"][:12])
    paragraph.add_run(SECOND["id"][12:] + "]] 补充").italic = True
    tail = paragraph.add_run(f"\t[[cite:{FIRST['id']}]][[cite:{SECOND['id']}]]")
    pic = BytesIO()
    Image.new("RGB", (24, 24), "navy").save(pic, format="PNG")
    tail.add_picture(pic)
    cell = source.add_table(1, 1).cell(0, 0)
    cell.add_table(1, 1).cell(0, 0).text = f"见 [[cite:{FIRST['id']}]]"
    marker = source.add_paragraph("[[biblio")
    marker.add_run("graphy]]")
    source.add_paragraph("附录")

    result = Document(BytesIO(make_docx(PAPERS, "ieee", _save(source))))
    first_para = result.paragraphs[0]
    assert first_para.text == "证据 [2] 补充\t[1][2]"
    assert first_para.runs[0].bold and first_para.runs[0].text == "证据 [2]"
    assert any(r.italic and r.text == " 补充" for r in first_para.runs)
    assert result.sections[0].header.paragraphs[0].text == "原页眉"
    assert len(result.inline_shapes) == 1
    assert result.tables[0].cell(0, 0).tables[0].cell(0, 0).text == "见 [1]"
    assert [p.text for p in result.paragraphs[1:]] == [
        *format_refs(PAPERS, "ieee")["entries"],
        "附录",
    ]


def test_no_bibliography_marker_appends_all_selected_papers():
    source = Document()
    source.add_paragraph(f"对照 [[cite:{SECOND['id']}]]")
    refs = format_refs(PAPERS, "apa")
    result = Document(BytesIO(make_docx(PAPERS, "apa", _save(source))))
    assert [p.text for p in result.paragraphs] == [
        "对照 " + refs["inline"][1],
        "参考文献",
        *refs["entries"],
    ]


def test_inline_bibliography_keeps_surrounding_text():
    source = Document()
    source.add_paragraph(f"[[cite:{SECOND['id']}]] 来源：[[bibliography]]（完）")
    refs = format_refs(PAPERS, "plain")
    result = Document(BytesIO(make_docx(PAPERS, "plain", _save(source))))
    assert [p.text for p in result.paragraphs] == [
        "[2] 来源：" + "\n".join(refs["entries"]) + "（完）"
    ]


@pytest.mark.parametrize(
    "marker", ["[[cite:missing]]", "[[cite:]]", "[[bibliography]][[bibliography]]"]
)
def test_invalid_placeholders_do_not_silently_produce_wrong_references(marker):
    source = Document()
    source.add_paragraph(marker)
    with pytest.raises(ValueError, match="文献|占位符"):
        make_docx(PAPERS, "plain", _save(source))


@pytest.mark.parametrize("source", [b"", b"not a zip", b"PK\x03\x04"])
def test_bad_docx_is_a_chinese_validation_error(source):
    with pytest.raises(ValueError, match=r"[一-鿿]"):
        make_docx(PAPERS, "plain", source)


def test_reject_large_unpacked_zip_before_opening_word():
    doc = BytesIO(_save(Document()))
    with (
        ZipFile(doc, "a", compression=ZIP_DEFLATED) as z,
        z.open("word/media/huge.bin", "w") as part,
    ):
        chunk = bytes(1024 * 1024)
        for _ in range(129):
            part.write(chunk)
    with pytest.raises(ValueError, match="过大|解压|大小"):
        make_docx(PAPERS, "plain", doc.getvalue())


def test_wrong_package_type_is_rejected():
    doc = BytesIO()
    with ZipFile(doc, "w") as z:
        z.writestr("word/document.xml", "<bad/>")
    with pytest.raises(ValueError, match="文档|DOCX"):
        make_docx(PAPERS, "plain", doc.getvalue())


def test_reject_duplicate_and_missing_ids_in_template():
    source = _save(Document())
    for papers in ([FIRST, FIRST], [{"title": "孤立项"}]):
        with pytest.raises(ValueError, match="文献 ID"):
            make_docx(papers, "plain", source)


def test_reject_too_many_members_macros_and_oversized_source():
    for names in (["word/vbaProject.bin"], [f"test{i}" for i in range(2049)]):
        source = BytesIO(_save(Document()))
        with ZipFile(source, "a") as package:
            for name in names:
                package.writestr(name, "")
        with pytest.raises(ValueError, match="解压|文档"):
            make_docx(PAPERS, "plain", source.getvalue())
    with pytest.raises(ValueError, match="过大"):
        make_docx(PAPERS, "plain", bytes(32 * 1024 * 1024 + 1))


WORD = Path(__file__).resolve().parents[1] / "word"


def test_word_manifest_and_taskpane_contract():
    manifest = etree.parse(WORD / "manifest.xml")
    assert manifest.find(".//{*}Host").get("Name") == "Document"
    assert manifest.find(".//{*}Set").attrib == {"Name": "WordApi", "MinVersion": "1.3"}
    assert manifest.find(".//{*}Permissions").text == "ReadWriteDocument"
    assert (
        manifest.find(".//{*}SourceLocation").get("DefaultValue")
        == "https://localhost:7343/word/taskpane.html"
    )
    page = etree.parse(WORD / "taskpane.html", etree.HTMLParser())
    assert page.xpath("//head/script/@src")[0].endswith("/office.js")
    assert page.xpath('//input[@type="search"]') and page.xpath("//select")
    client = (WORD / "taskpane.js").read_text("utf-8")
    for value in [
        "/api/papers",
        "/api/styles",
        "/api/citations",
        "X-Pixnix",
        "Office.onReady",
    ]:
        assert value in client
    assert ".innerHTML" not in client


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js not installed")
def test_word_bridge_simulated_host_reuses_controls_and_renumbers():
    # No Word installation required. Exercise JS with actual Python formatter output.
    payload = {
        "first": FIRST["id"],
        "second": SECOND["id"],
        "ieee": format_refs(PAPERS, "ieee"),
        "apa": format_refs(PAPERS, "apa"),
    }
    script = r"""
        import assert from 'node:assert/strict';
        import {updateWord} from './bridge.js';
        const {first, second, ieee, apa} = JSON.parse(process.argv[1]);
        const items = [];
        const control = (tag) => ({tag, text: '原文',
          insertText(s, where) { assert.equal(where, 'Replace'); this.text = s; },
          getRange() { return {compareLocationWith: () => ({value: 'After'}), select() {}}; }
        });
        const insertContentControl = () => { items.unshift(control('')); return items[0]; };
        const caret = {parentContentControlOrNullObject: {load() {}, isNullObject: true}, insertContentControl};
        const body = {
          contentControls: {items, load() {}},
          getRange: () => ({compareLocationWith: () => ({value: 'Contains'})}),
          insertParagraph: () => ({insertContentControl: () => { items.push(control('')); return items.at(-1); }})
        };
        const document = {body, getSelection: () => ({getRange: loc => {assert.equal(loc, 'End'); return caret;}})};
        const word = {run: callback => callback({document, async sync() {}})};
        const render = data => async ids => { assert.deepEqual(ids, [first, second]); return data; };
        const other = control('other');
        const existing = `pixnix:cite:${second}`;
        items.push(control(existing), other, control(existing));
        await assert.rejects(updateWord(word, async () => {throw Error('offline');}, first), /offline/);
        assert.equal(items.length, 3);
        await updateWord(word, render(ieee), first);
        assert.equal(items[0].tag, `pixnix:cite:${first}`);
        assert.deepEqual(items.map(c => c.text), ['[1]', '[2]', '原文', '[2]']);
        await updateWord(word, render(ieee));
        await updateWord(word, render(apa));
        assert.equal(items.length, 5);
        assert.equal(items[4].tag, 'pixnix:bibliography');
        assert.equal(items[4].text, ['参考文献', ...apa.entries].join('\r'));
        assert.deepEqual(items.slice(0, 4).map(c => c.text), [...apa.inline, '原文', apa.inline[1]]);
        items.push(control('pixnix:bibliography'));
        await assert.rejects(updateWord(word, render(ieee)), /参考文献/);
        assert.equal(items[0].text, apa.inline[0]);
    """
    subprocess.run(
        ["node", "--input-type=module", "-e", script, json.dumps(payload)],
        cwd=WORD,
        check=True,
        timeout=10,
    )
