"""Exercise the offline overlay against actual extraction, without a shelf."""

import json
import re
from copy import deepcopy
from io import BytesIO
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

from pixnix import layout
from pixnix.extract import extract_document


def test_unpaged_manuscript_keeps_order_without_parsing_companion_pdf():
    blocks = [{"id": "title", "en": "Title"}, {"id": "fig", "en": "Fig. 1."}]
    original = deepcopy(blocks)
    assert layout.analyze(b"", blocks) == {
        "order": ["title", "fig"],
        "figures": [],
        "equations": [],
    }
    assert blocks == original


def test_reorder_interleaved_columns_between_spanning_blocks_preserves_ids():
    with pymupdf.open() as pdf:
        p = pdf.new_page(width=600, height=800)
        p.insert_text(
            (80, 60),
            "Full width heading stretching across the center of this page",
            fontsize=16,
        )
        for i in range(3):
            p.insert_text(
                (45, 120 + 50 * i), f"Left paragraph {i} has some more words."
            )
            p.insert_text((395, 127 + 50 * i), f"Right paragraph {i} is here.")
        p.insert_text(
            (80, 340),
            "A full width paragraph extending well beyond the middle of the page into the far right margin.",
        )
        pdf.new_page().insert_text((80, 70), "Next page.")
        raw = pdf.tobytes()
    blocks = extract_document(raw, "demo.pdf")["blocks"]
    original = deepcopy(blocks)
    assert [b["en"].split()[0] for b in blocks] == [
        "Full",
        "Left",
        "Right",
        "Left",
        "Right",
        "Left",
        "Right",
        "A",
        "Next",
    ]
    result = layout.analyze(raw, blocks)
    assert result["order"] == [blocks[i]["id"] for i in [0, 1, 3, 5, 2, 4, 6, 7, 8]]
    assert blocks == original


def _example(rotation):
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=600, height=800)
        page.set_mediabox(pymupdf.Rect(20, 30, 620, 830))
        page.draw_rect((150, 170, 450, 290), fill=(1, 0, 0))
        page.insert_text((130, 315), "Figure 1. A vector diagram.")
        page.set_cropbox(pymupdf.Rect(60, 70, 520, 700))
        page.set_rotation(rotation)
        return pdf.tobytes()


@pytest.mark.parametrize("angle", [0, 90, 180, 270])
def test_text_anchors_point_to_actual_caption_on_rendered_page(angle):
    raw = _example(angle)
    blocks = extract_document(raw, "cropped.pdf")["blocks"]
    result = layout.analyze(raw, blocks)
    anchor = result["anchors"][blocks[0]["id"]]
    # Text begins at (130,315) on a 600 x 800 MediaBox, below the drawing.
    x, y = 135 / 600, 312 / 800
    for _ in range(angle // 90):
        x, y = 1 - y, x
    left, top, right, bottom = anchor
    assert 0 <= left < x < right <= 1 and 0 <= top < y < bottom <= 1
    assert (right - left) * (bottom - top) < 0.02


def test_render_uses_rotated_media_box_and_limits_size():
    raw = _example(90)
    image = Image.open(
        BytesIO(layout.render_crop(raw, 1, [510 / 800, 0.25, 630 / 800, 0.75]))
    )
    assert image.format == "PNG" and image.width / image.height == pytest.approx(
        0.4, abs=0.01
    )
    assert image.getpixel((image.width // 2, image.height // 2)) == (255, 0, 0)
    full = Image.open(BytesIO(layout.render_crop(raw, 1, [0, 0, 1, 1])))
    assert max(full.size) <= 1600
    for page, region in [
        (0, [0, 0, 1, 1]),
        (1, [0, 0, 1, float("nan")]),
        (1, [0, 0.5, 1, 0.4]),
    ]:
        with pytest.raises(ValueError):
            layout.render_crop(raw, page, region)


@pytest.mark.parametrize(
    "angle,expected",
    [
        (0, (150 / 600, 170 / 800, 450 / 600, 290 / 800)),
        (90, (510 / 800, 150 / 600, 630 / 800, 450 / 600)),
        (180, (150 / 600, 510 / 800, 450 / 600, 630 / 800)),
        (270, (170 / 800, 150 / 600, 290 / 800, 450 / 600)),
    ],
)
def test_vector_caption_on_cropped_rotated_page(angle, expected):
    raw = _example(angle)
    blocks = extract_document(raw, "cropped.pdf")["blocks"]
    (figure,) = layout.analyze(raw, blocks)["figures"]
    assert figure["block"] == blocks[0]["id"] and figure["page"] == 1
    assert figure["region"] == pytest.approx(expected, abs=0.012)
    image = Image.open(BytesIO(layout.render_crop(raw, 1, figure["region"])))
    assert image.getpixel((image.width // 2, image.height // 2)) == (255, 0, 0)


QA = Path(__file__).resolve().parents[1] / "qa" / "optics"


@pytest.fixture(scope="module", params=["matrix", "mesh", "laser"])
def sample(request):
    saved = QA / f"{request.param}-vision.json"
    if not saved.is_file():
        pytest.skip("Local optics reference is absent")
    ref = json.loads(saved.read_text())
    path = QA / (ref["pmcid"] + ".pdf")
    if not path.is_file():
        pytest.skip("Local optics PDF is absent")
    raw = path.read_bytes()
    blocks = extract_document(raw, path.name)["blocks"]
    result = layout.analyze(raw, blocks)
    assert sorted(result["order"]) == sorted(b["id"] for b in blocks)
    return raw, ref, blocks, result


def test_real_figures_land_on_distinct_rasters_without_journal_headers(sample):
    raw, ref, blocks, result = sample
    captions = {b["id"]: b["en"] for b in blocks}
    figs = [f for f in result["figures"] if f["page"] == ref["page"]]
    with pymupdf.open(stream=raw, filetype="pdf") as pdf:
        page = pdf[ref["page"] - 1]
        images = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
        targets = sorted((im for im in images if im.height > 50), key=lambda im: im.x0)
        assert len(figs) == len(targets) > 0
        for fig, target in zip(figs, targets):
            assert re.match(r"Fig(?:ure)?\.? \d+\.", captions[fig["block"]])
            expected = [
                v / size
                for v, size in zip(target, [page.rect.width, page.rect.height] * 2)
            ]
            assert fig["region"] == pytest.approx(expected, abs=0.012)


def test_numbered_and_unnumbered_math_keep_mixed_prose_and_skip_citations():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=600, height=800)
        page.insert_text((50, 80), "An ordinary condition is given by")
        page.insert_text((120, 95), "x = a + b")
        page.insert_text((500, 95), "(6)")
        page.insert_text((50, 125), "where our variables are chosen as follows.")
        page.insert_text((160, 175), "z = y / 2")
        page.insert_text((50, 220), "See Eq. (6) and compare the two results.")
        page.insert_text((50, 250), "A citation is written like this.")
        page.insert_text((500, 250), "(7)")
        raw = pdf.tobytes()
    blocks = extract_document(raw, "mixed.pdf")["blocks"]
    assert blocks[0]["en"].endswith("x = a + b (6)")
    numbered, plain = layout.analyze(raw, blocks)["equations"]
    assert numbered["number"] == "6" and numbered["block"] == blocks[0]["id"]
    assert numbered["blocks"] == []
    assert 80 / 800 < numbered["region"][1] < 90 / 800
    assert plain["number"] == "" and plain["blocks"] == [blocks[2]["id"]]


def test_typeset_finds_only_the_math_inside_a_paragraph_in_print_order():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=600, height=800)
        for y, text in [
            (80, "First we have the identity:"),
            (110, "where we also have:"),
            (140, "and here we continue."),
        ]:
            page.insert_text((50, y), text)
        for y, text, tag in [(95, "x = a + b", "(6)"), (125, "z = y / 2", "(7)")]:
            page.insert_text((150, y), text)
            page.insert_text((500, y), tag)
        raw = pdf.tobytes()
    blocks = extract_document(raw, "mixed.pdf")["blocks"]
    eqs = layout.analyze(raw, blocks)["equations"]
    assert len(blocks) == 1
    assert [e["parts"] for e in eqs] == [
        [{"block": blocks[0]["id"], "text": text}]
        for text in ["x = a + b (6)", "z = y / 2 (7)"]
    ]
    assert all(e["blocks"] == [] for e in eqs)
    assert "where" not in str(eqs[0]["symbols"]) and "x = a + b" in str(
        eqs[0]["symbols"]
    )


def test_typeset_leaves_short_intro_in_the_paragraph():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=600, height=800)
        page.insert_text((55, 100), "given by:")
        page.insert_text((150, 120), "x = a + b")
        page.insert_text((500, 120), "(4)")
        raw = pdf.tobytes()
    blocks = extract_document(raw, "short.pdf")["blocks"]
    (eq,) = layout.analyze(raw, blocks)["equations"]
    assert [p["text"] for p in eq["parts"]] == ["x = a + b (4)"]


def test_typeset_follows_stacked_rows_across_block_breaks():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=600, height=800)
        page.insert_text((55, 120), "The following system is defined by:")
        page.insert_text((140, 145), "T = a + b")
        page.insert_text((155, 168), "+ c + d")
        page.insert_text((510, 168), "(7)")
        page.insert_text((55, 194), "We now continue with the derivation.")
        raw = pdf.tobytes()
    blocks = extract_document(raw, "stack.pdf")["blocks"]
    (eq,) = layout.analyze(raw, blocks)["equations"]
    assert [p["text"] for p in eq["parts"]] == ["T = a + b", "+ c + d (7)"]
    assert eq["block"] == blocks[1]["id"]


def test_reference_equations_match_saved_tags_and_keep_prose(sample):
    raw, ref, blocks, result = sample
    equations = [e for e in result["equations"] if e["page"] == ref["page"]]
    assert [e["number"] for e in equations] == re.findall(
        r"\\tag\{(\d+)\}", ref["text"]
    )
    text = {b["id"]: b["en"] for b in blocks}
    hidden = [key for e in equations for key in e["blocks"]]
    assert len(hidden) == len(set(hidden))
    assert all(len(text[k]) < 100 and "given by" not in text[k] for k in hidden)
    with pymupdf.open(stream=raw, filetype="pdf") as pdf:
        page = pdf[ref["page"] - 1]
        for eq in equations:
            assert eq["block"] in text
            x0, y0, x1, y1 = eq["region"]
            assert 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1
            clip = pymupdf.Rect(
                x0 * page.rect.width,
                y0 * page.rect.height,
                x1 * page.rect.width,
                y1 * page.rect.height,
            )
            # Include both rows of the matrix, the outer radicals, and each
            # denominator. Merely finding the tag and equals sign misses cuts.
            envelope = {
                "PMC11146662": [
                    (216, 117, 494, 159),
                    (261, 213, 493, 235),
                    (193, 304, 493, 327),
                ],
                "PMC13495938": [
                    (64, 330, 290, 353),
                    (66, 664, 290, 690),
                    (329, 114, 554, 136),
                ],
                "PMC11023065": [
                    (73, 326, 286, 364),
                    (353, 540, 549, 562),
                    (393, 692, 549, 700),
                ],
            }
            assert pymupdf.Rect(envelope[ref["pmcid"]][int(eq["number"]) - 1]) in clip
            contents = page.get_text(clip=clip)
            assert f"({eq['number']})" in contents and "=" in contents
            assert not re.search(
                r"\b(where|given|illustrated|follows|allows|arbitrary|frequency|the)\b",
                contents,
                re.IGNORECASE,
            )
            assert layout.render_crop(raw, ref["page"], eq["region"]).startswith(
                b"\x89PNG"
            )


def test_full_paper_keeps_numbered_matrix_formulas_outside_sample_page(sample):
    raw, _, _, result = sample
    with pymupdf.open(stream=raw, filetype="pdf") as pdf:
        markers = [
            (p.number + 1, match[1])
            for p in pdf
            for match in re.finditer(r"(?m)^\(([A-Z]?\d+)\)$", p.get_text())
        ]
    assert sorted(
        (e["page"], e["number"]) for e in result["equations"] if e["number"]
    ) == sorted(markers)


def test_inline_prose_with_a_trailing_equation_reference_is_not_a_display():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=600, height=800)
        page.insert_text(
            (60, 180),
            "We selected the measured value x = 5 based on our prior equation (1)",
        )
        page.insert_text((60, 230), "where")
        page.insert_text((160, 245), "a = b + 1")
        page.insert_text((480, 245), "(7)")
        raw = pdf.tobytes()
    blocks = extract_document(raw, "math.pdf")["blocks"]
    (eq,) = layout.analyze(raw, blocks)["equations"]
    assert eq["number"] == "7" and blocks[1]["id"] not in eq["blocks"]


def test_figure_groups_only_nearby_short_labels_and_keeps_prose():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=600, height=800)
        page.insert_text((30, 55), "Short intro.")
        page.draw_rect((90, 90, 400, 250), fill=(0.1, 0.4, 0.7))
        page.insert_text((115, 125), "(a) Input")
        page.insert_text((115, 180), "Real prose survives.")
        page.insert_text((115, 265), "Step 1 Step 2")
        page.insert_text((95, 288), "Fig. 1. Optical mesh.")
        page.insert_text((105, 350), "Step 3")
        raw = pdf.tobytes()
    blocks = extract_document(raw, "labels.pdf")["blocks"]
    original = deepcopy(blocks)
    plan = layout.analyze(raw, blocks)
    (figure,) = plan["figures"]
    assert [b["en"] for b in blocks if b["id"] in figure["labels"]] == [
        "(a) Input",
        "Step 1 Step 2",
    ]
    assert figure["region"][3] > 265 / 800
    assert blocks == original


def test_side_by_side_rasters_with_only_captions():
    png = BytesIO()
    Image.new("RGB", (200, 130), "green").save(png, format="PNG")
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=600, height=800)
        for i, x in enumerate([50, 330], 1):
            page.insert_image((x, 80, x + 200, 210), stream=png.getvalue())
            page.insert_text((x, 230), f"Fig. {i}. Plot.")
        raw = pdf.tobytes()
    blocks = extract_document(raw, "rasters.pdf")["blocks"]
    left, right = layout.analyze(raw, blocks)["figures"]
    assert left["region"][2] < 0.5 < right["region"][0]


def test_equation_clips_include_vector_glyphs_and_both_alternatives(sample):
    raw, _, _, result = sample
    for eq in result["equations"]:
        image = Image.open(BytesIO(layout.render_crop(raw, eq["page"], eq["region"])))
        left, top, right, bottom = (
            image.convert("L").point(lambda v: int(v < 195)).getbbox()
        )
        assert min(left, top, image.width - right, image.height - bottom) > 0, eq
