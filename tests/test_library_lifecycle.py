import hashlib
import sqlite3
import time
from contextlib import closing, contextmanager

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from pixnix.app import create_app
from pixnix.store import Shelf


def test_fresh_library_schema_and_visibility(tmp_path):
    shelf = Shelf(tmp_path)
    with shelf.db(True) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] >= 1
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1

        def columns(table):
            return [r[1] for r in db.execute(f"PRAGMA table_info({table})")]

        assert columns("papers") == [
            "id",
            "meta",
            "normalized",
            "doi",
            "created",
            "opened",
        ]
        assert columns("docs") == [
            "id",
            "pid",
            "part",
            "filename",
            "blocks",
            "pages",
            "raw",
        ]
        assert columns("library_changes") == ["id", "pid", "kind", "payload", "created"]
        assert columns("library_merges") == ["source", "target", "payload", "created"]
        assert db.execute("""SELECT 1 FROM pragma_index_list('doc_hashes') i,
            pragma_index_info(i.name) c WHERE c.name='digest'""").fetchone()
        paper = shelf.save(db, {"title": "Visible", "abstract": "Text"})
        pid = paper["id"]
        assert db.execute("SELECT id FROM active_papers").fetchone()[0] == pid
        assert db.execute("SELECT pid FROM active_docs").fetchone()[0] == pid
        db.execute("INSERT INTO trash VALUES(?,1)", (pid,))
        assert not db.execute("SELECT * FROM active_papers").fetchone()
        assert not db.execute("SELECT * FROM active_docs").fetchone()
        assert db.execute("SELECT id FROM papers").fetchone()[0] == pid
        assert db.execute("SELECT pid FROM docs").fetchone()[0] == pid
    assert list(tmp_path.rglob("*.sqlite3")) == [shelf.path]


@pytest.fixture
def legacy(tmp_path):
    # Keep a writer open: a file copy would omit committed pages still in WAL.
    path = tmp_path / "library.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE papers (
                id TEXT PRIMARY KEY, meta TEXT NOT NULL, normalized TEXT UNIQUE NOT NULL,
                doi TEXT UNIQUE, created REAL, opened REAL DEFAULT 0);
            CREATE TABLE docs (
                id TEXT PRIMARY KEY, pid TEXT REFERENCES papers(id) ON DELETE CASCADE,
                part TEXT, filename TEXT, blocks TEXT, pages INTEGER, raw BLOB,
                UNIQUE(pid, part));
            INSERT INTO papers VALUES('p','{"title":"Old","collection":"A/B"}','old',NULL,1,2);
            INSERT INTO docs VALUES('a','p','abstract','','[]',0,NULL);
        """)
        with db:
            db.executemany(
                "INSERT INTO docs VALUES(?,'p',?,?,'[]',1,?)",
                [
                    ("m", "main", "m.txt", b"main"),
                    ("s", "supp", "s.pdf", b"supplement"),
                ],
            )
        yield db


def test_legacy_migration_takes_one_private_pre_upgrade_snapshot(tmp_path, legacy):
    shelf = Shelf(tmp_path)
    copies = set(tmp_path.rglob("*.sqlite3")) - {shelf.path}
    assert len(copies) == 1
    copy = next(iter(copies))
    assert not copy.stat().st_mode & 0o077
    with closing(sqlite3.connect(copy)) as old:
        assert old.execute("PRAGMA quick_check").fetchone() == ("ok",)
        assert old.execute("PRAGMA user_version").fetchone() == (0,)
        assert not old.execute(
            "SELECT 1 FROM sqlite_master WHERE name='trash'"
        ).fetchone()
        assert (
            old.execute("SELECT * FROM docs ORDER BY id").fetchall()
            == legacy.execute("SELECT * FROM docs ORDER BY id").fetchall()
        )
        assert (
            old.execute("SELECT * FROM papers").fetchall()
            == legacy.execute("SELECT * FROM papers").fetchall()
        )
    assert legacy.execute("PRAGMA user_version").fetchone()[0] >= 1
    assert legacy.execute("SELECT path FROM collections ORDER BY path").fetchall() == [
        ("A",),
        ("A/B",),
    ]
    Shelf(tmp_path)
    assert set(tmp_path.rglob("*.sqlite3")) - {shelf.path} == copies


def test_newer_schema_is_not_downgraded(tmp_path, legacy):
    legacy.execute("PRAGMA user_version=9999")
    with pytest.raises(ValueError, match="版本"):
        Shelf(tmp_path)
    assert legacy.execute("PRAGMA user_version").fetchone() == (9999,)
    assert not legacy.execute(
        "SELECT 1 FROM sqlite_master WHERE name='trash'"
    ).fetchone()


def test_title_collision_different_dois_survives_v1_upgrade(tmp_path, legacy):
    from pixnix.migrations import SCHEMA_V1

    with legacy:
        for stmt in SCHEMA_V1:
            legacy.execute(stmt)
        legacy.execute("PRAGMA user_version=1")
        legacy.execute("INSERT INTO notes VALUES ('n','a','{}',1)")
    shelf = Shelf(tmp_path)
    with shelf.db(True) as db:
        first = shelf.save(db, {"title": "Dual domain", "doi": "10.1000/one"})
        second = shelf.save(db, {"title": "Dual DOMAIN", "doi": "10.1000/two"})
        assert first['id'] != second['id']
        for duplicate in ({'title': 'Dual domain'}, {'title': 'New name', 'doi': '10.1000/ONE'}):
            with pytest.raises(HTTPException) as error:
                shelf.save(db, duplicate)
            assert error.value.status_code == 409
        assert db.execute('PRAGMA foreign_keys').fetchone()[0] == 1
        assert not db.execute('PRAGMA foreign_key_check').fetchall()
        assert shelf.paper(db, 'p')['noteCount'] == 1
        assert db.execute('SELECT count(*) FROM active_docs').fetchone()[0] == 3
    assert len(list(tmp_path.glob('pre-migration-v1-*.sqlite3'))) == 1


def test_legacy_hash_backfill_includes_only_files(tmp_path, legacy):
    raw = bytes(range(256)) * 9000
    with legacy:
        legacy.execute("UPDATE docs SET raw=? WHERE id='m'", (raw,))
    Shelf(tmp_path)
    assert dict(legacy.execute("SELECT did,digest FROM doc_hashes")) == {
        "m": hashlib.sha256(raw).hexdigest(),
        "s": hashlib.sha256(b"supplement").hexdigest(),
    }
    assert legacy.execute("SELECT count(*) FROM active_docs").fetchone()[0] == 3
    assert not legacy.execute("PRAGMA foreign_key_check").fetchall()


def open_client(tmp_path):
    return TestClient(
        create_app(tmp_path),
        base_url="http://localhost:7331",
        headers={"X-Pixnix": "1"},
    )


@pytest.fixture
def client(tmp_path):
    with open_client(tmp_path) as c:
        yield c


@pytest.mark.parametrize("extra", [0, 40, 1000])
def test_paper_list_matches_summaries_without_per_paper_queries(
    tmp_path, client, monkeypatch, extra
):
    shelf = Shelf(tmp_path)
    with shelf.db(True) as db:
        for i in range(extra):
            shelf.save(db, {"title": f"Example {i}", "abstract": "x" if i % 2 else ""})
        db.execute(
            """INSERT INTO papers VALUES('old','{"title":"Old"}','old',NULL,0,10)"""
        )
        db.executemany(
            "INSERT INTO docs VALUES(?,'old',?,?,'[]',1,?)",
            [("s", "supp", "s.txt", b"supp"), ("m", "main", "m.txt", b"main")],
        )
        db.executemany(
            "INSERT INTO notes VALUES(?,?,'{}',0)", [("1", "m"), ("2", "m"), ("3", "s")]
        )
        expected = [
            shelf.paper(db, row[0])
            for row in db.execute(
                "SELECT id FROM papers ORDER BY opened DESC,created DESC"
            )
        ]
    assert [doc["id"] for doc in expected[0]["docs"]] == ["m", "s"]
    assert expected[0]["noteCount"] == 3 and expected[0]["impactYear"] == ""
    queries = []
    connect = Shelf.db

    @contextmanager
    def traced(self, *args, **kwargs):
        with connect(self, *args, **kwargs) as db:
            db.set_trace_callback(queries.append)
            yield db

    monkeypatch.setattr(Shelf, "db", traced)
    assert client.get("/api/papers").raise_for_status().json() == expected
    selects = [q for q in queries if q.lstrip().upper().startswith("SELECT")]
    assert len(selects) == 2


def test_library_lists_serialize_json_values_once(client, monkeypatch):
    """Avoid a second recursive traversal of every scalar in every summary."""
    from fastapi import routing

    p = client.post('/api/papers', json={'title': '原文/α', 'tags': ['光学']}).raise_for_status().json()
    walked = []
    encode = routing.jsonable_encoder

    def track(value, *args, **kwargs):
        if isinstance(value, list):
            walked.append(len(value))
        return encode(value, *args, **kwargs)

    monkeypatch.setattr(routing, 'jsonable_encoder', track)
    for route, expected in [('papers', [p]), ('trash', [])]:
        response = client.get('/api/' + route).raise_for_status()
        assert response.headers['content-type'] == 'application/json'
        assert response.json() == expected
    assert not walked


@pytest.fixture
def annotated(client):
    data = {
        "title": "Reversible",
        "doi": "10.1234/restore",
        "abstract": "Text",
        "collection": "Group/A",
    }
    paper = client.post("/api/papers", json=data).raise_for_status().json()
    did = paper["docs"][0]["id"]
    client.post(
        f"/api/docs/{did}/notes", json={"block": "abstract", "text": "Keep"}
    ).raise_for_status()
    return client.get("/api/papers").raise_for_status().json()[0]


def test_soft_delete_keeps_dependents_but_hides_active_record(
    tmp_path, client, annotated
):
    pid = annotated["id"]
    url = f"/api/papers/{pid}"
    assert client.delete(url).raise_for_status().json() == {"deleted": pid}
    assert client.get("/api/papers").json() == []
    assert client.get(url).status_code == 404
    assert client.patch(url, json={"title": "Hidden"}).status_code == 404
    assert client.delete(url).status_code == 404
    with Shelf(tmp_path).db() as db:
        for table in ("papers", "trash", "docs", "notes"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 1
    for data in ({"title": "Reversible"}, {"title": "Other", "doi": annotated["doi"]}):
        assert client.post("/api/papers", json=data).status_code == 409


def test_trash_lists_newest_first_and_restores_paper_after_reopen(
    tmp_path, client, annotated
):
    pid = annotated["id"]
    original = client.get(f"/api/papers/{pid}").raise_for_status().json()
    other = (
        client.post("/api/papers", json={"title": "Later"}).raise_for_status().json()
    )
    start = time.time()
    for paper in (annotated, other):
        client.delete(f"/api/papers/{paper['id']}").raise_for_status()
    with open_client(tmp_path) as reopened:
        rows = reopened.get("/api/trash").raise_for_status().json()
        assert len(rows) == 2
        assert start <= rows[1]["deleted"] <= rows[0]["deleted"] <= time.time()
        for row in rows:
            row.pop("deleted")
        assert rows == [other, annotated]
        restored = reopened.post(f"/api/trash/{pid}/restore").raise_for_status().json()
        assert restored == annotated
        assert reopened.get(f"/api/papers/{pid}").json() == original
        assert reopened.get("/api/papers").json() == [annotated]
        assert [r["id"] for r in reopened.get("/api/trash").json()] == [other["id"]]
        assert reopened.post(f"/api/trash/{pid}/restore").status_code == 404


def test_purge_requires_matching_body_and_only_deletes_trashed_rows(
    tmp_path, client, annotated
):
    pid = annotated["id"]
    did = annotated["docs"][0]["id"]
    url = f"/api/trash/{pid}"
    confirmation = {"confirm": pid}
    with Shelf(tmp_path).db(True) as db:
        db.execute(
            "INSERT INTO translations VALUES(?,'abstract','文本','manual')", (did,)
        )
        db.execute("INSERT INTO library_changes VALUES('c',?,'test','{}',0)", (pid,))
        db.execute("INSERT INTO doc_hashes VALUES(?,'demo')", (did,))
    assert client.request("DELETE", url, json=confirmation).status_code == 404
    other = client.post("/api/papers", json={"title": "Keep"}).raise_for_status().json()
    client.delete(f"/api/papers/{pid}").raise_for_status()
    for payload in (
        None,
        {},
        {"confirm": other["id"]},
        {"confirm": True},
        {"confirm": pid + " "},
    ):
        response = client.request("DELETE", url, params=confirmation, json=payload)
        assert response.status_code in (400, 422)
        assert client.get("/api/trash").json()[0]["id"] == pid
    assert client.request(
        "DELETE", url, json=confirmation
    ).raise_for_status().json() == {"deleted": pid}
    assert client.request("DELETE", url, json=confirmation).status_code == 404
    assert client.get("/api/trash").json() == []
    assert client.get("/api/papers").json() == [other]
    with Shelf(tmp_path).db() as db:
        for table in [
            "trash",
            "docs",
            "notes",
            "translations",
            "doc_hashes",
            "library_changes",
        ]:
            assert not db.execute(f"SELECT 1 FROM {table}").fetchone()
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
    client.post(
        "/api/papers", json={"title": "Reversible", "doi": annotated["doi"]}
    ).raise_for_status()


@pytest.mark.parametrize("state", ["queued", "running", "stopping"])
def test_active_job_prevents_trash_and_purge(tmp_path, client, annotated, state):
    shelf = Shelf(tmp_path)
    pid = annotated["id"]
    did = annotated["docs"][0]["id"]
    with shelf.db(True) as db:
        db.execute(
            """INSERT INTO jobs(id,doc,kind,model,state,total,created)
            VALUES('job',?,'translate','demo',?,1,0)""",
            (did, state),
        )
    assert client.delete(f"/api/papers/{pid}").status_code == 409
    assert client.get("/api/papers").json() == [annotated]
    with shelf.db(True) as db:
        db.execute("UPDATE jobs SET state='done'")
    client.delete(f"/api/papers/{pid}").raise_for_status()
    with shelf.db(True) as db:
        db.execute("UPDATE jobs SET state=?", (state,))
    url = f"/api/trash/{pid}"
    assert client.request("DELETE", url, json={"confirm": pid}).status_code == 409
    assert client.get("/api/trash").json()[0]["id"] == pid


def test_merged_records_cannot_be_trashed_restored_or_purged(
    tmp_path, client, annotated
):
    source = annotated["id"]
    other = (
        client.post("/api/papers", json={"title": "Target"}).raise_for_status().json()
    )
    target = other["id"]
    with Shelf(tmp_path).db(True) as db:
        db.execute("INSERT INTO library_merges VALUES(?,?,'{}',1)", (source, target))
        db.execute("INSERT INTO trash VALUES(?,1)", (source,))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("DELETE FROM papers WHERE id=?", (target,))
    assert client.get("/api/trash").json() == []
    assert client.get("/api/papers").json() == [other]
    for pid in (source, target):
        response = client.delete(f"/api/papers/{pid}")
        assert response.status_code == 409 and "撤销" in response.json()["detail"]
    assert client.post(f"/api/trash/{source}/restore").status_code == 404
    url = f"/api/trash/{source}"
    assert client.request("DELETE", url, json={"confirm": source}).status_code == 404
    with Shelf(tmp_path).db() as db:
        assert db.execute("SELECT pid FROM trash").fetchone()[0] == source
        assert db.execute("SELECT target FROM library_merges").fetchone()[0] == target
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_missing_id_does_not_return_first_paper(tmp_path):
    shelf = Shelf(tmp_path)
    with shelf.db(True) as db:
        shelf.save(db, {"title": "Example"})
        with pytest.raises(HTTPException) as error:
            shelf.paper(db, None)
        assert error.value.status_code == 404


def test_restoring_paper_recreates_missing_collection(tmp_path, client, annotated):
    pid = annotated["id"]
    client.delete(f"/api/papers/{pid}").raise_for_status()
    with Shelf(tmp_path).db(True) as db:
        db.execute("DELETE FROM collections")
    client.post(f"/api/trash/{pid}/restore").raise_for_status()
    assert client.get("/api/collections").json() == ["Group", "Group/A"]


def test_duplicate_message_redirects_to_trash_without_overwriting(client, annotated):
    pid = annotated["id"]
    client.delete(f"/api/papers/{pid}").raise_for_status()
    response = client.post(
        "/api/papers", json={"title": "Another", "doi": annotated["doi"]}
    )
    assert response.status_code == 409
    assert "回收站" in response.json()["detail"]
    assert client.post(f"/api/trash/{pid}/restore").json() == annotated


def test_invalid_legacy_metadata_does_not_commit_a_partial_migration(tmp_path, legacy):
    with legacy:
        legacy.execute("UPDATE papers SET meta='not-json'")
    with pytest.raises(ValueError, match="元数据"):
        Shelf(tmp_path)
    assert legacy.execute("PRAGMA user_version").fetchone() == (0,)
    assert not legacy.execute(
        "SELECT 1 FROM sqlite_master WHERE name='trash'"
    ).fetchone()
    assert legacy.execute("SELECT raw FROM docs WHERE id='m'").fetchone() == (b"main",)


def test_foreign_key_violation_rolls_back_legacy_migration(tmp_path, legacy):
    with legacy:
        legacy.execute("UPDATE docs SET pid='missing' WHERE id='s'")
    with pytest.raises(ValueError, match="完整性"):
        Shelf(tmp_path)
    assert legacy.execute("PRAGMA user_version").fetchone() == (0,)
    assert not legacy.execute(
        "SELECT 1 FROM sqlite_master WHERE name='doc_hashes'"
    ).fetchone()


def test_snapshot_failure_leaves_legacy_library_untouched(
    tmp_path, legacy, monkeypatch
):
    from pixnix import backups

    def unavailable(shelf, path):
        assert shelf.home == tmp_path
        path.write_bytes(b"partial")
        raise OSError("disk full")

    monkeypatch.setattr(backups, "snapshot", unavailable)
    with pytest.raises(ValueError, match="迁移前快照") as error:
        Shelf(tmp_path)
    assert isinstance(error.value.__cause__, OSError)
    assert legacy.execute("PRAGMA user_version").fetchone() == (0,)
    assert not legacy.execute(
        "SELECT 1 FROM sqlite_master WHERE name='trash'"
    ).fetchone()
    assert list(tmp_path.rglob("*.sqlite3")) == [tmp_path / "library.sqlite3"]
