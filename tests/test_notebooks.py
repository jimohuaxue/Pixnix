import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from pixnix.backups import snapshot
from pixnix.store import Shelf


def client(shelf):
    from pixnix import notebooks

    app = FastAPI()
    notebooks.routes(app, shelf)
    return TestClient(app, base_url="http://localhost", headers={"X-Pixnix": "1"})


@pytest.fixture
def library(tmp_path):
    shelf = Shelf(tmp_path / "library")
    with shelf.db(True) as db:
        ids = [shelf.save(db, {"title": title})["id"] for title in ("光学", "磁学")]
    with client(shelf) as c:
        yield c, shelf, [f"/api/papers/{pid}/notebook" for pid in ids]


def test_persistence_isolation_and_backup(library, tmp_path):
    c, shelf, (a, b) = library
    blank = c.get(a).json()
    assert blank["source"] == "" and blank["version"] == 0
    source = '  = 中文笔记\n#panic("保存时禁止执行")\n\n'
    saved = c.put(a, json={"source": source, "version": 0}).json()
    assert saved["source"] == source and saved["version"] == 1
    assert c.get(b).json() == blank
    with client(Shelf(shelf.home)) as reopened:
        assert reopened.get(a).json() == saved
    backup = tmp_path / "copy.sqlite3"
    snapshot(shelf, backup)
    with sqlite3.connect(backup) as db:
        assert db.execute("SELECT source FROM notebooks").fetchall() == [(source,)]
    with shelf.db(True) as db:
        db.execute("DELETE FROM papers WHERE id=?", (a.split("/")[3],))
        assert not db.execute("SELECT * FROM notebooks").fetchall()
    assert c.get(a).status_code == 404
    assert c.put(a, json={"source": "x", "version": 0}).status_code == 404


def test_only_one_writer_per_version(library):
    c, _, (url, _) = library
    for version in (0, 1):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [
                pool.submit(c.put, url, json={"source": s, "version": version})
                for s in ("one", "two")
            ]
        winner, loser = sorted(
            (f.result() for f in results), key=lambda r: r.status_code
        )
        assert winner.status_code == 200 and loser.status_code == 409
        assert c.get(url).json() == winner.json() == loser.json()["current"]
        assert winner.json()["version"] == version + 1
    assert c.put(url, json={"source": "", "version": 2}).json()["source"] == ""
    for version in (-1, True, "1", None):
        assert c.put(url, json={"source": "x", "version": version}).status_code == 422
    assert c.put(url, json={"source": "x"}).status_code == 422
    assert c.put(url, json={"source": "x" * 250001, "version": 3}).status_code == 422
    assert c.get(url).json()["version"] == 3


def test_real_preview_and_pdf_compile_the_draft_only(library):
    import pymupdf

    c, _, (url, _) = library
    source = "= 光学\n$ x^2 $\n#pagebreak()\n#str(6 * 7)"
    data = {"source": source}
    first = c.post(url + "/preview", json=data)
    assert first.status_code == 200, first.text[:200] if first.is_error else ""
    assert first.headers["content-type"] == "image/png"
    assert first.headers["X-Page-Count"] == "2"
    assert first.content.startswith(b"\x89PNG\r\n\x1a\n")
    second = c.post(url + "/preview?page=2", json=data)
    assert second.status_code == 200 and second.content != first.content
    assert c.post(url + "/preview?page=3", json=data).status_code == 422
    pdf = c.post(url + "/pdf", json=data)
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.headers["content-disposition"].startswith("attachment")
    with pymupdf.open(stream=pdf.content, filetype="pdf") as doc:
        assert len(doc) == 2 and "42" in doc[1].get_text()
    assert c.get(url).json()["version"] == 0
    c.put(url, json={**data, "version": 0}).raise_for_status()
    raw = c.get(url + "/source.typ")
    assert raw.headers["content-disposition"].endswith('note.typ"')
    assert raw.content == source.encode()
    for suffix in ("/preview", "/pdf"):
        assert (
            c.post("/api/papers/gone/notebook" + suffix, json=data).status_code == 404
        )


@pytest.mark.parametrize(
    "source",
    [
        "#let x = ",
        '#read("../outside.txt")',
        '#import "@local/absent:1.0.0": *',
        '#import "@preview/pixnix-offline:0.0.1": *',
    ],
)
def test_sandbox_and_diagnostics(library, source):
    c, _, (url, _) = library
    response = c.post(url + "/preview", json={"source": source})
    assert response.status_code == 422
    assert "note.typ:1:" in response.json()["detail"]


def test_unavailable_or_timed_out_compiler_preserves_source(library, monkeypatch):
    from pixnix import notebooks

    c, _, (url, _) = library
    data = {"source": "= draft"}
    with monkeypatch.context() as m:
        m.setattr(notebooks, "_TIMEOUT", 0)
        assert c.post(url + "/pdf", json=data).status_code == 504
    monkeypatch.setenv("PATH", "")
    assert c.post(url + "/preview", json=data).status_code == 503
    c.put(url, json={**data, "version": 0}).raise_for_status()
    assert c.get(url + "/source.typ").text == data["source"]
