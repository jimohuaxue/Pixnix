import sqlite3

import pytest
from fastapi.testclient import TestClient

from pixnix.app import create_app


@pytest.fixture
def library(tmp_path):
    with TestClient(
        create_app(tmp_path),
        base_url="http://localhost:7331",
        headers={"X-Pixnix": "1"},
    ) as c:
        yield c


def test_tree_keeps_empty_paths_and_moves_subtrees(library, tmp_path):
    c = library
    url = "/api/collections"
    c.post(url, json={"path": "器件/耦合/环"}).raise_for_status()
    p = c.post(
        "/api/papers",
        json={
            "title": "Ring",
            "collection": "器件/耦合",
            "tags": [" 重点 ", "重点", ""],
        },
    ).json()
    assert p["tags"] == ["重点"]
    c.post(
        "/api/papers", json={"title": "Other", "collection": "器件库"}
    ).raise_for_status()
    assert set(c.get(url).json()) == {"器件", "器件/耦合", "器件/耦合/环", "器件库"}
    for target in ["器件/耦合/嵌套", "器件库", "../档案", "a//b"]:
        assert c.patch(url, json={"path": "器件", "target": target}).is_error
    c.patch(url, json={"path": "器件", "target": "光学/无源"}).raise_for_status()
    assert c.get("/api/papers/" + p["id"]).json()["collection"] == "光学/无源/耦合"
    assert c.request("DELETE", url, json={"path": "光学"}).status_code == 409
    c.request("DELETE", url, json={"path": "光学/无源/耦合/环"}).raise_for_status()
    assert set(c.get(url).json()) == {"光学", "光学/无源", "光学/无源/耦合", "器件库"}
    # Simulate opening a pre-tree library with papers and no explicit folders.
    with sqlite3.connect(tmp_path / "library.sqlite3") as db:
        db.execute("DROP TABLE collections")
    with TestClient(create_app(tmp_path), base_url="http://localhost:7331") as reopened:
        assert (
            set(reopened.get(url).json())
            == set(c.get(url).json())
            == {"光学", "光学/无源", "光学/无源/耦合", "器件库"}
        )


def test_bulk_organize_atomic_and_backup(library, tmp_path):
    c = library
    ids = [
        c.post("/api/papers", json={"title": n, "tags": ["保留", "旧"]}).json()["id"]
        for n in ("a", "b")
    ]
    change = {
        "ids": ids + ["gone"],
        "collection": "课程/光学",
        "add": ["期末", "期末"],
        "remove": ["旧"],
    }
    assert c.post("/api/organize", json=change).is_error
    assert not c.get("/api/collections").json()
    c.post("/api/organize", json={**change, "ids": ids}).raise_for_status()
    for p in c.get("/api/papers").json():
        assert p["tags"] == ["保留", "期末"] and p["collection"] == "课程/光学"
    c.post("/api/collections", json={"path": "空分类"}).raise_for_status()
    snapshot = tmp_path / "backup.sqlite3"
    snapshot.write_bytes(c.get("/api/backup").content)
    with sqlite3.connect(snapshot) as db:
        assert db.execute("SELECT count(*) FROM collections").fetchone()[0] == 3


def test_drop_under_tag(library):
    c = library
    for route, name, text in [
        ("files", "a.txt", b"New optics paper"),
        ("import", "b.bib", b"@article{b,title={Second study}}"),
    ]:
        c.post(
            "/api/" + route,
            files={"file": (name, text)},
            data={"tags": ["review"], "collection": "A/B"},
        ).raise_for_status()
    assert len(c.get("/api/papers").json()) == 2
    assert all(
        "review" in p["tags"] and p["collection"] == "A/B"
        for p in c.get("/api/papers").json()
    )


def test_collection_rename_does_not_move_unrelated_or_wipe_notes(library):
    c = library
    p = c.post(
        "/api/papers",
        json={"title": "x", "collection": "Course/Light", "abstract": "hello"},
    ).json()
    c.post(
        "/api/docs/" + p["docs"][0]["id"] + "/notes",
        json={"block": "abstract", "text": "review"},
    ).raise_for_status()
    c.post(
        "/api/papers", json={"title": "y", "collection": "Coursework"}
    ).raise_for_status()
    c.patch(
        "/api/collections", json={"path": "Course", "target": "研究/光学"}
    ).raise_for_status()
    fresh = c.get("/api/papers/" + p["id"]).json()
    assert fresh["docs"][0]["notes"][0]["text"] == "review"
    assert fresh["collection"] == "研究/光学/Light"
    assert "Coursework" in c.get("/api/collections").json()
