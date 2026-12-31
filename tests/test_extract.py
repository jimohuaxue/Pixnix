"""Offline extraction checks with in-memory documents."""

from collections import Counter
from io import BytesIO
from zipfile import Path as ZipPath
from zipfile import ZipFile

import pymupdf
import pytest
from docx import Document
from PIL import Image

from pixnix.extract import extract_document, read_review


def check_document(doc):
    assert all(isinstance(doc[key], str) for key in ("title", "authors", "doi"))
    assert doc["title"] and isinstance(doc["pages"], int)
    blocks = doc["blocks"]
    assert blocks and len({b["id"] for b in blocks}) == len(blocks)
    for b in blocks:
        assert all(
            isinstance(b[key], str) for key in ("id", "kind", "en", "zh", "label")
        )
        assert b["id"] and b["label"]
        assert b["kind"] in ("heading", "text", "figure", "reference", "title", "page")
        if b["kind"] == "heading":
            assert b["level"] in (1, 2) and b["nav"]
        if "page" in b:
            assert 1 <= b["page"] <= doc["pages"]


def test_bilingual_review_from_memory():
    pane = """<div id="doc-view-{part}">
        <div class="section-hdr" id="sec-3"><h2>Results</h2><span class="zh-sec">结果</span></div>
        <article class="block" data-id="Title">
        <div class="col-en"><div class="title-en">Title of {part}</div>
        <div class="authors-line">A. Example<sup>1</sup> and B. Author<sup>2</sup><br>1. Institute</div></div>
        <div class="col-zh"><div class="title-zh">标题</div></div></article>
        <article class="block" data-id="3.1.P1">
        <div class="col-en"><p>A <b>test</b>.</p><div class="eq-wrap">$$x=1$$</div><p>End.</p></div>
        <div class="col-zh"><p>正文。</p><p>结束。</p></div></article></div>"""
    with ZipFile(BytesIO(), "w") as files:
        files.writestr(
            "test/review.html", pane.format(part="main") + pane.format(part="supp")
        )
        main, supp, images = read_review(ZipPath(files, "test/review.html"))
    assert not images
    assert [main["title"], supp["title"]] == ["Title of main", "Title of supp"]
    for doc in (main, supp):
        check_document(doc)
        assert Counter(b["kind"] for b in doc["blocks"]) == {"heading": 1, "title": 1, "text": 1}
        assert doc["authors"] == "A. Example; B. Author"
        assert [b["id"] for b in doc["blocks"]] == ["sec-3", "Title", "3.1.P1"]
        assert doc["blocks"][-1]["en"] == "A test.\n\n$$x=1$$\n\nEnd."
        assert doc["blocks"][-1]["zh"] == "正文。\n\n结束。"


def test_markdown_sections_and_raw_math():
    text = r"""# Paper about $A$
DOI: https://doi.org/10.1234/Example.A.
## 3. Results
### 3.1 Experiments
A wrapped
paragraph with $f(x)$.

$$
f(x) = \sum_i a_i
$$
## References
[1] First work.
[2] Second work.
"""
    doc = extract_document(text.encode("utf-8-sig"), "NOTES.MD")
    check_document(doc)
    assert doc["title"] == "Paper about $A$"
    assert doc["doi"] == "10.1234/Example.A"
    assert doc["pages"] == 0
    blocks = doc["blocks"]
    assert [b["kind"] for b in blocks] == [
        "title",
        "text",
        "heading",
        "heading",
        "text",
        "text",
        "heading",
        "reference",
        "reference",
    ]
    assert (blocks[2]["level"], blocks[3]["level"]) == (1, 2)
    assert blocks[4]["label"] == "3.1.P1"
    assert blocks[4]["en"] == "A wrapped paragraph with $f(x)$."
    assert blocks[5]["en"] == "$$\nf(x) = \\sum_i a_i\n$$"
    assert all(b["zh"] == "" for b in blocks)


def test_plain_text_sections_paragraphs_and_cited_doi():
    raw = "研究笔记\r\n\r\n1. 引言\n熵与信息。\n\n另一段。\n参考文献\n[1] DOI: 10.5555/citation"
    doc = extract_document(raw.encode("utf-16"), "notes.txt")
    check_document(doc)
    assert doc["title"] == "研究笔记" and not doc["doi"]
    assert [b["en"] for b in doc["blocks"]] == [s for s in raw.splitlines() if s]
    assert [b["kind"] for b in doc["blocks"]][1:] == [
        "heading",
        "text",
        "text",
        "heading",
        "reference",
    ]


@pytest.mark.parametrize(
    ("data", "name"),
    [
        (b"", "empty.md"),
        (b"\n  ", "empty.txt"),
        (b"abc\x00def", "binary.txt"),
        (b"abc", "file.exe"),
    ],
)
def test_invalid_input(data, name):
    with pytest.raises(ValueError):
        extract_document(data, name)


def test_html_reads_text_only_in_order():
    data = """<html><head><title>Site name</title><meta name="citation_title" content="Article">
        <meta name="citation_author" content="A. A"><meta name="citation_author" content="B. B">
        <meta name="citation_doi" content="10.5555/1"><style>body {display:none}</style></head>
        <body onload="malicious()"><h1>Article</h1><script>malicious()</script>
        <div>Loose <strong>text</strong>.<h2>Methods</h2>
        <p>Text with <a href="javascript:malicious()">a link</a> &amp; $x &lt; y$.</p>
        <table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>
        <div hidden>hidden</div><iframe src="file:///secret">secret</iframe>
        <img src="https://invalid.example/p.png" onerror="malicious()">
        <p>After <span>table</span>.</p></div></body></html>"""
    doc = extract_document(data.encode(), "report.html")
    check_document(doc)
    assert (doc["title"], doc["authors"], doc["doi"]) == (
        "Article",
        "A. A; B. B",
        "10.5555/1",
    )
    assert [b["en"] for b in doc["blocks"]] == [
        "Article",
        "Loose text.",
        "Methods",
        "Text with a link & $x < y$.",
        "A | B\n1 | 2",
        "After table.",
    ]
    assert doc["blocks"][2]["level"] == 1


def test_docx_document_order_and_metadata():
    src = Document()
    src.core_properties.author = "A. Example"
    src.add_heading("A study", 0)
    src.add_heading("1. Setup", 1)
    p = src.add_paragraph("An ")
    p.add_run("emphasized").bold = True
    p.add_run(" word.")
    row = src.add_table(rows=1, cols=2).rows[0]
    row.cells[0].text, row.cells[1].text = "A", "B"
    src.add_heading("1.1 Details", 2)
    src.add_paragraph("中文测试。")
    data = BytesIO()
    src.save(data)
    doc = extract_document(data.getvalue(), "file.docx")
    check_document(doc)
    assert doc["authors"] == "A. Example" and doc["title"] == "A study"
    assert [b["en"] for b in doc["blocks"]] == [
        "A study",
        "1. Setup",
        "An emphasized word.",
        "A | B",
        "1.1 Details",
        "中文测试。",
    ]
    assert [b["level"] for b in doc["blocks"] if b["kind"] == "heading"] == [1, 2]
    assert doc["blocks"][-1]["label"] == "1.1.P1"


def test_docx_rejects_invalid_package():
    with pytest.raises(ValueError, match="DOCX"):
        extract_document(b"not a ZIP", "file.docx")


def test_pdf_reading_order_reflow_and_page_fallback():
    with pymupdf.open() as pdf:
        pdf.set_metadata({"author": "A. Example; B. Example"})
        first = pdf.new_page(width=600, height=800)
        first.insert_text((40, 20), "Journal running header", fontsize=9)
        first.insert_text((155, 70), "Scattering measurements", fontsize=22)
        first.insert_text((180, 95), "in optical systems", fontsize=22)
        # Deliberately interleave the two columns in the PDF content stream.
        first.insert_text((320, 140), "3.1 Samples", fontsize=14)
        first.insert_text((40, 140), "3. Methods", fontsize=16)
        first.insert_text((320, 162), "Right column starts here and")
        first.insert_text((40, 162), "We measure the inter-")
        first.insert_text((320, 176), "continues on another line.")
        first.insert_text((40, 176), "ference pattern for each sample.")
        first.insert_text((40, 204), "A separate paragraph on the left.")
        first.insert_text((320, 204), "A separate paragraph on the right.")
        first.insert_text(
            (40, 245), "4. A full-width section after both columns", fontsize=16
        )
        first.insert_text(
            (40, 270),
            "These results span the full width of the page and belong after the previous section.",
        )
        first.insert_text((290, 780), "1", fontsize=9)

        second = pdf.new_page(width=600, height=800)
        second.insert_text((40, 20), "Journal running header", fontsize=9)
        second.insert_text((40, 120), "References", fontsize=14)
        second.insert_text((40, 150), "[1] A long citation that")
        second.insert_text((40, 164), "continues here. DOI: 10.1111/cited")
        second.insert_text((40, 178), "[2] Another citation.")
        second.insert_text((290, 780), "2", fontsize=9)

        scan = pdf.new_page(width=600, height=800)
        image = BytesIO()
        Image.new("RGB", (60, 80), "gray").save(image, "PNG")
        scan.insert_image(scan.rect, stream=image.getvalue())
        scan.insert_text((290, 780), "3", fontsize=9)
        doc = extract_document(pdf.tobytes(), "paper.pdf")

    check_document(doc)
    assert doc["pages"] == 3 and doc["doi"] == ""
    assert doc["authors"] == "A. Example; B. Example"
    assert doc["title"] == "Scattering measurements in optical systems"
    blocks = doc["blocks"]
    assert [(b["page"], b["kind"], b["en"]) for b in blocks] == [
        (1, "title", doc["title"]),
        (1, "heading", "3. Methods"),
        (1, "text", "We measure the interference pattern for each sample."),
        (1, "text", "A separate paragraph on the left."),
        (1, "heading", "3.1 Samples"),
        (1, "text", "Right column starts here and continues on another line."),
        (1, "text", "A separate paragraph on the right."),
        (1, "heading", "4. A full-width section after both columns"),
        (
            1,
            "text",
            "These results span the full width of the page and belong after the previous section.",
        ),
        (2, "heading", "References"),
        (2, "reference", "[1] A long citation that continues here. DOI: 10.1111/cited"),
        (2, "reference", "[2] Another citation."),
        (3, "page", ""),
    ]
    assert blocks[4]["level"] == 2 and blocks[5]["label"] == "3.1.P1"


def test_pdf_source_metadata_and_indented_paragraphs():
    with pymupdf.open() as pdf:
        pdf.set_metadata({"title": "Source title", "subject": "DOI 10.1111/ABC"})
        page = pdf.new_page()
        page.insert_text((50, 88), "Methods", fontsize=11)
        page.insert_text((50, 106), "First line of the paragraph,")
        page.insert_text((50, 120), "followed by more text.")
        page.insert_text((68, 134), "Next paragraph is indented.")
        page.insert_text((50, 180), "Fig. 1. Caption.")
        doc = extract_document(pdf.tobytes(), "article.PDF")
    check_document(doc)
    assert (doc["title"], doc["doi"]) == ("Source title", "10.1111/ABC")
    assert [b["kind"] for b in doc["blocks"]] == ["heading", "text", "text", "figure"]
    assert (
        doc["blocks"][1]["en"] == "First line of the paragraph, followed by more text."
    )


def test_pdf_rejects_invalid_data():
    with pytest.raises(ValueError, match="PDF"):
        extract_document(b"not a PDF", "file.pdf")


def test_small_pdf_does_not_use_long_title_as_body_size():
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((50, 50), "A very long study of optical circuits", fontsize=16)
        page.insert_text((50, 71), "Short paragraph.")
        doc = extract_document(pdf.tobytes(), "demo.pdf")
    assert doc["title"] == "A very long study of optical circuits"
    assert doc["blocks"][1]["en"] == "Short paragraph."


def test_plain_numbered_pdf_references_are_not_section_headings():
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((50, 50), "References", fontsize=16)
        page.insert_text((50, 71), "1. A brief article")
        page.insert_text((50, 85), "2. More authors")
        doc = extract_document(pdf.tobytes(), "demo.pdf")
    assert [b["kind"] for b in doc["blocks"]] == ["heading", "reference", "reference"]


def test_pdf_sparsely_labelled_scan_keeps_original_page_and_text():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=600, height=800)
        image = BytesIO()
        Image.new("RGB", (60, 80), "white").save(image, "PNG")
        page.insert_image(page.rect, stream=image.getvalue())
        page.insert_text((50, 100), "Digitized copy")
        doc = extract_document(pdf.tobytes(), "scan.pdf")
    check_document(doc)
    assert doc["blocks"][0]["kind"] == "page"
    assert doc["blocks"][0]["en"] == "Digitized copy"


def test_pdf_does_not_drop_all_text_as_running_header():
    with pymupdf.open() as pdf:
        for i in (1, 2):
            pdf.new_page().insert_text((50, 50), f"Content of page {i}.")
        doc = extract_document(pdf.tobytes(), "notes.pdf")
    assert [b["en"] for b in doc["blocks"]] == [
        "Content of page 1.",
        "Content of page 2.",
    ]


def test_pdf_print_production_title_and_doi_footer():
    with pymupdf.open() as pdf:
        pdf.set_metadata({'title':'Test-12345 1..6'})
        page=pdf.new_page(width=600,height=800)
        page.insert_text((48,88),'An interferometer for',fontsize=18)
        page.insert_text((48,109),'optical spectroscopy',fontsize=18)
        for index in range(18):
            page.insert_text((50,144+index*24),'A paragraph of optical text.',fontsize=10)
        page.insert_text((38,770),'https://doi.org/10.1364/OE.123456',fontsize=9)
        d=extract_document(pdf.tobytes(),'input.pdf')
        assert d['title']=='An interferometer for optical spectroscopy'
        assert d['doi']=='10.1364/OE.123456'


def test_pdf_title_and_publication_doi_ignore_parallel_columns():
    with pymupdf.open() as pdf:
        pdf.set_metadata({'title': 'Science Journals — AAAS'})
        page = pdf.new_page(width=600, height=800)
        page.insert_text((36, 91), 'Optical imaging with', fontsize=18)
        page.insert_text((491, 97), 'Copyright notice', fontsize=7)
        page.insert_text((36, 111), 'neural networks', fontsize=18)
        for i in range(6):
            page.insert_text((36, 155 + i*14), 'Optical text.', fontsize=10)
        page = pdf.new_page(width=600, height=800)
        page.insert_text((303, 550), 'Published 14 June 2024', fontsize=7)
        page.insert_text((36, 555), '10.1111/another-paper', fontsize=7)
        page.insert_text((303, 559), '10.1126/sciadv.example', fontsize=7)
        result = extract_document(pdf.tobytes(), 'input.pdf')
        assert result['title'] == 'Optical imaging with neural networks'
        assert result['doi'] == '10.1126/sciadv.example'


@pytest.mark.parametrize(('metadata', 'lines', 'expected'), [
    ('', ['Forward-', 'Only Mesh'], 'Forward-Only Mesh'),
    ('Through amultimode fiber', ['Through', 'a multimode fiber'], 'Through a multimode fiber'),
    ('A waveguide', ['A wave', 'guide'], 'A waveguide'),
])
def test_pdf_title_spacing(metadata, lines, expected):
    with pymupdf.open() as pdf:
        pdf.set_metadata({'title': metadata})
        page = pdf.new_page()
        for i, text in enumerate(lines):
            page.insert_text((36, 90 + i*21), text, fontsize=18)
        for i in range(6):
            page.insert_text((36, 155 + i*14), 'An optical observation.', fontsize=10)
        assert extract_document(pdf.tobytes(), 'paper.pdf')['title'] == expected


def test_equation_fragments_and_plot_letters_are_not_pdf_sections():
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 70), 'A study of light', fontsize=20)
        for i, label in enumerate(['1 +', 'a', 'b c', '2. 光学', '3 Results']):
            page.insert_text((40, 140 + 40*i), label, fontsize=14,
                             fontname='china-s' if '光学' in label else 'helv')
        for i in range(12):
            page.insert_text((40, 360 + 15*i), 'A paragraph of observations.', fontsize=10)
        blocks = extract_document(pdf.tobytes(), 'plots.pdf')['blocks']
    assert [b['en'] for b in blocks if b['kind'] == 'heading'] == ['2. 光学', '3 Results']
    assert any('1 +' in b['en'] for b in blocks)


def test_pdf_never_claims_cited_doi():
    with pymupdf.open() as pdf:
        page=pdf.new_page()
        page.insert_text((30,70),'Optical tests',fontsize=21)
        page.insert_text((30,150),'References',fontsize=15)
        page.insert_text((30,178),'[1] Another paper. https://doi.org/10.1111/test',fontsize=10)
        assert extract_document(pdf.tobytes(),'input.pdf')['doi']==''
