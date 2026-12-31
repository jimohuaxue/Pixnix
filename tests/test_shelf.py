import pytest
from fastapi.testclient import TestClient

API = {'mode':'api', 'base':'https://example.org/v1', 'model':'reader'}


@pytest.fixture
def client(tmp_path):
    from pixnix.app import create_app

    with TestClient(
        create_app(tmp_path),
        base_url="http://localhost:7331",
        headers={"X-Pixnix": "1"},
    ) as c:
        yield c


def test_local_shelf(client):
    p = (
        client.post(
            "/api/papers",
            json={
                "title": "Experimental waveguide",
                "authors": "A. Zhang",
                "tags": ["mesh"],
            },
        )
        .raise_for_status()
        .json()
    )
    assert client.get("/api/papers").json() == [p]
    assert client.post("/api/papers", json={"title": p["title"]}).status_code == 409
    client.patch(
        "/api/papers/" + p["id"], json={"favorite": True, "collection": "lab"}
    ).raise_for_status()
    assert client.get("/api/papers").json()[0]["favorite"]
    assert client.get("/api/papers", headers={"Host": "other.site"}).status_code == 403
    assert (
        client.delete(
            "/api/papers/" + p["id"], headers={"Origin": "https://other.site"}
        ).status_code
        == 403
    )
    client.delete("/api/papers/" + p["id"]).raise_for_status()
    assert client.get("/api/papers").json() == []


def test_reading_state(client):
    pid = client.post(
        "/api/papers", json={"title": "Read me", "abstract": "This is a laser."}
    ).json()["id"]
    book = client.get(f"/api/papers/{pid}").raise_for_status().json()
    assert book["docs"][0]["blocks"][0]["en"] == "This is a laser."
    did = book["docs"][0]["id"]
    n = {
        "block": "abstract",
        "side": "en",
        "quote": "laser",
        "start": 10,
        "end": 15,
        "text": "check",
        "color": "gold",
    }
    note = client.post("/api/docs/" + did + "/notes", json=n).raise_for_status().json()
    client.patch("/api/notes/" + note["id"], json={"text": "verify"}).raise_for_status()
    assert (
        client.get(f"/api/papers/{pid}").json()["docs"][0]["notes"][0]["text"]
        == "verify"
    )
    assert pid in client.get("/api/find", params={"q": "verify"}).json()
    client.delete("/api/notes/" + note["id"]).raise_for_status()
    assert client.get("/api/papers").json()[0]["noteCount"] == 0
    assert client.get("/api/backup").content.startswith(b"SQLite format 3")


def test_pronunciation(client):
    output = client.post(
        "/api/speak", json={"text": "interferometer"}
    ).raise_for_status()
    assert output.content.startswith(b"RIFF") and len(output.content) > 2500
    assert client.post("/api/speak", json={"text": ""}).is_error


def test_speech_from_deep_install_directory(tmp_path, monkeypatch, client):
    from pathlib import Path

    import espeakng_loader

    # Simulate a deeply nested virtual environment without copying voice data.
    packages = tmp_path / ("nested-" * 24) / "site-packages"
    packages.mkdir(parents=True)
    (packages / "espeakng_loader").symlink_to(
        Path(espeakng_loader.__file__).parent, target_is_directory=True
    )
    monkeypatch.setenv("PYTHONPATH", str(packages))
    data = {"text": "waveguide"}
    ipa = client.post("/api/phonetics", json=data).raise_for_status().json()
    assert "eɪ" in ipa["ipa"]
    wav = client.post("/api/speak", json=data).raise_for_status().content
    assert wav.startswith(b"RIFF") and len(wav) > 2500


def test_api_translation_and_chat_persistence(client, monkeypatch):
    import re

    from pixnix import ai

    client.put('/api/settings', json=API).raise_for_status()
    calls = []
    def respond(cfg, messages, limit):
        calls.append(cfg.model)
        return '光穿过玻璃。'
    monkeypatch.setattr(ai, 'complete', respond)
    pid = client.post(
        "/api/papers",
        json={"title": "Light", "abstract": "Light travels through glass."},
    ).json()["id"]
    did = client.get("/api/papers/" + pid).json()["docs"][0]["id"]
    assert client.get("/api/settings").json()["mode"] == "api"
    item = {**API, "doc": did, "block": "abstract"}
    zh = client.post("/api/translate", json=item).raise_for_status().json()["zh"]
    print("翻译", zh)
    assert re.search("[一-鿿]", zh)
    assert client.get("/api/papers/" + pid).json()["docs"][0]["blocks"][0]["zh"] == zh
    answer = (
        client.post(
            "/api/ask",
            json={
                **item,
                "question": "根据这句话，光穿过什么？",
                "quote": "Light travels through glass.",
            },
        )
        .raise_for_status()
        .json()
    )
    print("回答", answer["answer"])
    assert calls==['reader','reader']
    assert answer["answer"] and client.get("/api/papers/" + pid).json()["chats"] == [
        answer
    ]
    client.delete("/api/papers/" + pid + "/chats").raise_for_status()
    assert not client.get("/api/papers/" + pid).json()["chats"]


def test_endpoint_secret(client):
    c = {
        "mode": "api",
        "base": "https://example.org/v1",
        "key": "unit-test-not-a-key",
        "model": "test",
    }
    client.put("/api/settings", json=c).raise_for_status()
    assert c["key"] not in client.get("/api/settings").text
    assert client.put(
        "/api/settings", json={**c, "key": "", "base": "http://insecure.org/v1"}
    ).is_error


def test_explicit_lan_endpoint(client, monkeypatch):
    base = "http://192.0.2.20:8000/v1"
    setting = {"mode": "api", "base": base, "model": "test"}
    monkeypatch.delenv("PIXNIX_HTTP_BASE", raising=False)
    assert client.put("/api/settings", json=setting).status_code == 400
    monkeypatch.setenv("PIXNIX_HTTP_BASE", base)
    response = client.put("/api/settings", json=setting)
    assert response.status_code == 200
    assert client.get("/api/settings").json()["base"] == base
    for other in [
        "http://192.0.2.20:8001/v1",
        "http://192.0.2.21:8000/v1",
        base + "/extra",
    ]:
        assert (
            client.put("/api/settings", json={**setting, "base": other}).status_code
            == 400
        )


def test_file_routes(client):
    import io

    import docx

    raw = b"# Optics note\n\nLight travels through glass."
    p = (
        client.post("/api/files", files={"file": ("paper.md", raw)})
        .raise_for_status()
        .json()
    )
    pid = p["id"]
    assert client.get("/api/docs/" + p["docs"][0]["id"] + "/file").content == raw
    data = (
        client.post(
            "/api/files",
            data={"pid": pid, "part": "supp"},
            files={"file": ("note.txt", b"Supplement data")},
        )
        .raise_for_status()
        .json()
    )
    assert len(data["docs"]) == 2
    assert (
        client.post(
            "/api/files",
            data={"pid": pid, "part": "supp"},
            files={"file": ("note.txt", b"Supplement data")},
        ).status_code
        == 409
    )
    assert "apa" in client.get("/api/styles").json()
    r = (
        client.post("/api/citations", json={"ids": [pid], "style": "ieee"})
        .raise_for_status()
        .json()
    )
    assert len(r["entries"]) == len(r["inline"]) == 1
    result = client.post(
        "/api/word", data={"ids": pid, "style": "ieee"}
    ).raise_for_status()
    assert any(
        p["title"].lower() in x.text.lower()
        for x in docx.Document(io.BytesIO(result.content)).paragraphs
    )
    bib = client.post("/api/export/bib", json={"ids": [pid]}).raise_for_status().content
    assert b"@" in bib
    assert (
        client.post("/api/import", files={"file": ("items.bib", bib)})
        .raise_for_status()
        .json()["skipped"]
        == 1
    )


def test_updated_abstract_drops_obsolete_translation(tmp_path):
    from pixnix.store import Shelf

    shelf = Shelf(tmp_path)
    with shelf.db(True) as db:
        paper = shelf.save(db, {"title": "Study", "abstract": "Initial text"})
        did = paper["docs"][0]["id"]
        db.execute(
            "INSERT INTO translations VALUES(?,?,?,?)",
            (did, "abstract", "初始内容", "manual"),
        )
        shelf.save(db, {"favorite": True}, paper["id"])
        assert db.execute("SELECT count(*) FROM translations").fetchone()[0] == 1
        shelf.save(db, {"abstract": "Updated text"}, paper["id"])
        assert db.execute("SELECT count(*) FROM translations").fetchone()[0] == 0


def test_local_optics_terms(client):
    p = client.post(
        "/api/papers",
        json={
            "title": "Silicon photonics",
            "abstract": "A waveguide with crosstalk and a phase shifter.",
        },
    ).json()
    item = {"doc": p["docs"][0]["id"], "block": "abstract"}
    for word, expected in [
        ("waveguide", "波导"),
        ("Crosstalk", "串扰"),
        ("phase shifter", "移相器"),
    ]:
        result = (
            client.post("/api/translate", json={**item, "quote": word})
            .raise_for_status()
            .json()
        )
        assert result == {"zh": expected, "model": "本地光子学术语表"}
    assert not client.get("/api/papers/" + p["id"]).json()["docs"][0]["blocks"][0]["zh"]


def test_local_references_match_by_doi_or_exact_quoted_title(client):
    one = client.post("/api/papers", json={"title": "One", "doi": "10.1234/ABC"}).json()
    two = client.post("/api/papers", json={"title": "Paper without DOI"}).json()
    data = """# Local notes

Main text. https://doi.org/10.1234/skip

## References

[1] A. Writer, One. https://doi.org/10.1234/ABC.

[2] B. Writer, “Paper without DOI,” 2020.

[3] A. Writer, One. doi:10.1234/abc

[4] Another source. https://doi.org/10.4567/not-in-library

[5] Unrelated work.
"""
    p = (
        client.post("/api/files", files={"file": ("notes.md", data.encode())})
        .raise_for_status()
        .json()
    )
    hits = client.get(f"/api/papers/{p['id']}/references").raise_for_status().json()
    assert [(r["pid"], r["doi"]) for r in hits] == [
        (one["id"], "10.1234/abc"),
        (two["id"], ""),
        (None, "10.4567/not-in-library"),
        (None, ""),
    ]
    assert hits[0]["block"] == "ref-1" and hits[0]["doc"] == p["docs"][0]["id"]
    assert client.get("/api/papers/missing/references").status_code == 404


def test_ask_uses_saved_chinese_terms_for_retrieval(client, tmp_path, monkeypatch):
    from pixnix import ai
    from pixnix.store import Shelf

    client.put('/api/settings', json=API).raise_for_status()
    monkeypatch.setattr(ai, 'complete', lambda *_:'silicon')
    p = client.post(
        "/api/files",
        files={
            "file": (
                "guide.md",
                b"# A guide\n\nIntroduction.\n\nThe waveguide is made of silicon.",
            )
        },
    ).json()
    did = p["docs"][0]["id"]
    with Shelf(tmp_path).db(True) as db:
        db.execute(
            "INSERT INTO translations VALUES(?,?,?,?)",
            (did, "b-3", "波导由硅制成。", "manual"),
        )
    r = (
        client.post(
            "/api/ask",
            json={**API, "doc": did, "block": "b-2", "question": "该波导是什么材料做的？"},
        )
        .raise_for_status()
        .json()
    )
    assert r["sources"] == ["b-2", "b-3"]


def test_changed_abstract_rejects_in_flight_translation(client, monkeypatch):
    from pixnix import ai

    p = client.post(
        "/api/papers",
        json={"title": "Light", "abstract": "Light travels through glass."},
    ).json()
    did = p["docs"][0]["id"]
    client.put('/api/settings', json=API).raise_for_status()

    def edit_while_running(*args):
        client.patch(
            "/api/papers/" + p["id"], json={"abstract": "The Earth is round."}
        ).raise_for_status()
        return '光穿过玻璃。'

    monkeypatch.setattr(ai, "complete", edit_while_running)
    response = client.post("/api/translate", json={**API, "doc": did, "block": "abstract"})
    assert response.status_code == 409
    b = client.get("/api/papers/" + p["id"]).json()["docs"][0]["blocks"][0]
    assert b["en"] == "The Earth is round." and not b["zh"]
