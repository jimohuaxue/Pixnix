"""Exercise the messages sent for scientific translation without a live provider."""

import pytest
from fastapi.testclient import TestClient

from pixnix import ai, typeset, vision
from pixnix.app import create_app
from pixnix.files import attach
from pixnix.store import Shelf


@pytest.fixture
def paper(tmp_path):
    with TestClient(
        create_app(tmp_path),
        base_url="http://localhost:7331",
        headers={"X-Pixnix": "1"},
    ) as client:
        cfg = {"mode": "api", "model": "reader", "base": "https://example.org/v1"}
        client.put("/api/settings", json=cfg).raise_for_status()
        shelf = Shelf(tmp_path)
        blocks = [
            ("title", "Sine–cosine fractal meshes for multiport interferometers"),
            ("heading", "3.1 Matrix fidelity"),
            ("text", r"The MZI realizes $U_{ij}$ [14]."),
            ("figure", "Figure 1: (a) SCF mesh. (b) A pruned mesh."),
            ("text", "An unrelated sentence."),
        ]
        with shelf.db(True) as db:
            pid = shelf.save(db, {"title": blocks[0][1]})["id"]
            did = attach(
                db,
                pid,
                "main",
                "notes.md",
                None,
                {
                    "blocks": [
                        {"id": str(i), "kind": kind, "en": text, "zh": ""}
                        for i, (kind, text) in enumerate(blocks)
                    ]
                },
            )
        yield client, did, cfg


def test_scientific_translation_protects_math_and_uses_caption_rules(
    paper, monkeypatch
):
    client, did, cfg = paper
    calls = []

    def translate(config, messages, limit):
        calls.append((messages[0]["content"], messages[-1]["content"]))
        return messages[-1]["content"].replace("realizes", "实现")

    monkeypatch.setattr(ai, "complete", translate)
    for key in ("2", "3", "1"):
        client.post(
            "/api/translate", json={**cfg, "doc": did, "block": key}
        ).raise_for_status()
    prompt, body = calls[0]
    assert all(word in prompt for word in ("酉矩阵", "SCF", "剪枝", "保真度", "分束比"))
    assert "U_{ij}" not in body and "[14]" in body
    assert "An unrelated sentence" not in prompt + body
    assert "图注" in calls[1][0] and "(a)" in calls[1][0]
    assert "章节编号" in calls[2][0]
    saved = client.get(f"/api/docs/{did}/translations").json()
    assert saved["2"]["zh"] == r"The MZI 实现 $U_{ij}$ [14]."
    assert saved["2"]["model"] == cfg["model"]


def test_missing_math_marker_never_replaces_a_translation(paper, monkeypatch):
    client, did, cfg = paper
    monkeypatch.setattr(ai, "complete", lambda cfg, ms, limit: ms[-1]["content"])
    req = {**cfg, "doc": did, "block": "2"}
    client.post("/api/translate", json=req).raise_for_status()
    before = client.get(f"/api/docs/{did}/translations").json()
    monkeypatch.setattr(ai, "complete", lambda *args: "MZI 实现了错误的结果 [14]。")
    response = client.post("/api/translate", json=req)
    assert response.status_code == 400 and "公式" in response.json()["detail"]
    assert client.get(f"/api/docs/{did}/translations").json() == before


def test_translation_chunks_keep_markers_intact_and_in_order():
    from pixnix import prompts

    text = "x" * 31 + r"\(N^2\) and \[a=b\]"
    masked, formulas = prompts.protect(text)
    chunks = list(ai.chunks(masked, 32))
    assert "⟦M0⟧" in chunks[1]
    with pytest.raises(ValueError, match="公式"):
        prompts.restore("⟦M1⟧ and ⟦M0⟧", formulas)


def test_formula_transcription_prompts_check_both_sides_and_fraction_scope():
    for prompt in (typeset.PROMPT, vision.PROMPT):
        assert "matrix order" in prompt and "fraction bar" in prompt
        assert "NO_FORMULA" in prompt
