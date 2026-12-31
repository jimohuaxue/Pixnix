from io import BytesIO

import httpx
from docx import Document
from fastapi.testclient import TestClient

from pixnix.app import create_app


def client(path):
    return TestClient(
        create_app(path), base_url="http://localhost:7331", headers={"X-Pixnix": "1"}
    )


def test_preferences_survive_restart_and_route_lookups(tmp_path, monkeypatch):
    with client(tmp_path) as c:
        pref = c.get("/api/preferences").raise_for_status().json()
        assert pref["style"] == "ieee" and pref["proxyMode"] == "system"
        url = "http://127.0.0.1:8080"
        updates = {
            "layout": "上下",
            "size": 20,
            "startup": "library",
            "sort": "发表时间",
            "style": "apa",
            "citeMode": "library",
            "proxyMode": "manual",
            "proxy": url,
        }
        c.put("/api/preferences", json=updates).raise_for_status()
        for bad in [
            {"size": 90},
            {"style": "../invalid"},
            {"proxy": "file:///temp"},
            {"proxy": "http://name@localhost:8080"},
        ]:
            assert c.put("/api/preferences", json=bad).is_error
    with client(tmp_path) as c:
        prefs = c.get("/api/preferences").json()
        assert all(prefs[k] == v for k, v in updates.items())
        observed = []

        def receive(endpoint, **kw):
            observed.append(kw)
            return httpx.Response(
                200,
                request=httpx.Request("GET", endpoint),
                json={"message": {"items": []}},
            )

        monkeypatch.setattr(httpx, "get", receive)
        c.post("/api/discover", json={"query": "optics"}).raise_for_status()
        assert observed[-1]["proxy"] == url and not observed[-1]["trust_env"]
        c.put("/api/preferences", json={"proxyMode": "direct"}).raise_for_status()
        c.post("/api/discover", json={"query": "optics"}).raise_for_status()
        assert not observed[-1].get("proxy") and not observed[-1]["trust_env"]
        assert c.get("/api/preferences").json()["style"] == "apa"


def test_select_library_on_restart(tmp_path):
    profile = tmp_path / "home"
    target = tmp_path / "文献 数据"
    target.mkdir()
    with client(profile) as c:
        p = c.post("/api/papers", json={"title": "Original"}).json()
        assert c.get("/api/storage").raise_for_status().json()["path"] == str(profile)
        assert c.post("/api/storage/check").json()["papers"] == 1
        assert c.put("/api/storage", json={"path": str(target)}).json()[
            "pending"
        ] == str(target)
        c.post("/api/papers", json={"title": "After scheduling"}).raise_for_status()
        assert not (target / "library.sqlite3").exists()
    with client(profile) as c:
        assert c.get("/api/storage").json()["path"] == str(target)
        assert c.post("/api/storage/check").json()["papers"] == 2
        c.patch("/api/papers/" + p["id"], json={"title": "Copy"}).raise_for_status()
        assert c.put("/api/storage", json={"path": str(tmp_path)}).is_error
        assert c.put("/api/storage", json={"path": str(profile)}).is_success
    with client(profile) as c:
        assert c.get("/api/papers/" + p["id"]).json()["title"] == "Original"
        assert c.get("/api/storage").json()["path"] == str(profile)
        assert c.put("/api/storage", json={"path": "relative"}).is_error
        assert c.put("/api/storage", json={"path": str(target)}).is_success
        assert c.delete("/api/storage").json()["pending"] is None
    with client(profile) as c:
        assert c.get("/api/storage").json()["path"] == str(profile)


def test_custom_style_and_url_in_word(tmp_path):
    with client(tmp_path) as c:
        result = (
            c.get("/api/styles/search", params={"q": "optics express"})
            .raise_for_status()
            .json()
        )
        assert result["count"] > 10000
        row = next(r for r in result["items"] if r["id"] == "optics-express")
        assert row["updated"]
        assert row["id"] in c.get("/api/styles").json()
        extra = "optics-and-laser-technology"
        assert extra not in c.get("/api/styles").json()
        c.post("/api/styles", json={"id": extra}).raise_for_status()
        assert extra in c.get("/api/styles").json()
        source = c.get("/api/styles/ieee/source").raise_for_status().json()["source"]
        r = (
            c.post(
                "/api/styles",
                json={"source": source.replace("<title>", "<title>Research ")},
            )
            .raise_for_status()
            .json()
        )
        assert r["id"].startswith("user-") and "Research" in r["title"]
        assert c.post(
            "/api/styles", json={"source": "<!DOCTYPE style><style/>"}
        ).is_error
        assert c.post("/api/styles", json={"id": "../../bad"}).is_error
        assert c.post("/api/styles/preview", json={"id": "optics-express"}).json()[
            "entries"
        ][0]
        assert c.post("/api/styles/preview", json={"id": r["id"]}).json()["inline"] == [
            "[1]"
        ]
        paper = c.post(
            "/api/papers",
            json={
                "title": "Test",
                "pages": "10-20",
                "url": "https://example.org/paper",
            },
        ).json()
        c.put("/api/preferences", json={"style": r["id"]}).raise_for_status()
        assert (
            "example.org"
            not in c.post("/api/citations", json={"ids": [paper["id"]]}).text
        )
        c.put("/api/preferences", json={"includeUrl": True}).raise_for_status()
        data = c.post("/api/word", data={"ids": paper["id"]}).raise_for_status().content
        assert "example.org/paper" in Document(BytesIO(data)).paragraphs[-1].text
        assert c.delete("/api/styles/" + r["id"]).is_success
        assert c.get("/api/preferences").json()["style"] == "ieee"
        c.post("/api/styles/reset").raise_for_status()
        defaults = c.get("/api/styles").json()
        assert "optics-express" in defaults and extra not in defaults


def test_upgrade_adds_only_new_presets_once_and_preserves_user_choices(tmp_path):
    from pixnix.citations import STYLES
    from pixnix.store import Shelf
    from pixnix.styles import source

    # A library from before preset tracking: APA was removed, Optica was
    # manually installed, and the saved default is a custom style.
    with Shelf(tmp_path).db(True) as db:
        db.execute(
            "CREATE TABLE citation_styles(id TEXT PRIMARY KEY, title TEXT NOT NULL, updated TEXT, xml BLOB)"
        )
        db.executemany(
            "INSERT INTO citation_styles VALUES(?,?,?,?)",
            [
                ("ieee", "IEEE", "", None),
                ("optica", "Optica", "", None),
                ("user-test", "My style", "", source("ieee")),
            ],
        )
    (tmp_path / "preferences.json").write_text('{"style":"user-test"}')
    with client(tmp_path) as c:
        styles = c.get("/api/styles").json()
        skipped = {"apa", "gb7714", "nature", "plain"}
        assert styles.keys() == (STYLES.keys() - skipped) | {"user-test"}
        assert c.get("/api/preferences").json()["style"] == "user-test"
        assert c.post("/api/styles/preview", json={}).json()["inline"] == ["[1]"]
        c.delete("/api/styles/science").raise_for_status()
    with client(tmp_path) as c:
        after = c.get("/api/styles").json()
        assert after.keys() == styles.keys() - {"science"}
        c.post("/api/styles/reset").raise_for_status()
        assert c.get("/api/styles").json() == STYLES


def test_catalog_uses_the_installed_gb_id_and_can_readd_it(tmp_path):
    with client(tmp_path) as c:
        query = {"q": "7714 2015 numeric"}
        items = c.get("/api/styles/search", params=query).json()["items"]
        assert [s["id"] for s in items] == ["gb7714"]
        c.delete("/api/styles/gb7714").raise_for_status()
        c.post("/api/styles", json={"id": items[0]["id"]}).raise_for_status()
        assert c.get("/api/styles").json()["gb7714"] == "GB/T 7714—2015（顺序编码）"


def test_gb_style_search_and_editor_match_installed_previews(tmp_path):
    with client(tmp_path) as c:
        found = c.get("/api/styles/search", params={"q": "7714 著者"}).json()
        keys = {s["id"] for s in found["items"]}
        assert "china-national-standard-gb-t-7714-2025-author-date" in keys
        for key in ["gb7714", *keys]:
            source = c.get(f"/api/styles/{key}/source").raise_for_status().json()
            saved = c.post("/api/styles/preview", json={"id": key}).json()
            assert "[J]" in saved["entries"][0]
            assert c.post("/api/styles/preview", json=source).json() == saved


def test_restored_notebook_search_and_csl(tmp_path):
    with client(tmp_path / "original") as c:
        pid = c.post("/api/papers", json={"title": "Circuit"}).json()["id"]
        note = f"/api/papers/{pid}/notebook"
        body = {"source": "= 模式耦合\n$ n^2 $", "version": 0}
        c.put(note, json=body).raise_for_status()
        style = c.get("/api/styles/ieee/source").json()["source"]
        key = c.post("/api/styles", json={"source": style}).json()["id"]
        folder = tmp_path / "restored"
        folder.mkdir()
        (folder / "library.sqlite3").write_bytes(c.get("/api/backup").content)
    with client(folder) as restored:
        assert restored.get(note).json()["source"] == body["source"]
        assert restored.get("/api/find", params={"q": "模式耦合"}).json() == [pid]
        assert restored.post(
            "/api/citations", json={"ids": [pid], "style": key}
        ).json()["inline"] == ["[1]"]
        assert not restored.get("/api/settings").json()["hasKey"]


def test_proxy_guards_local_endpoints(tmp_path, monkeypatch):
    with client(tmp_path) as c:
        pref = {"proxyMode": "manual", "proxy": "http://localhost:8080"}
        c.put("/api/preferences", json=pref).raise_for_status()
        seen = []

        def fake_post(endpoint, **kw):
            seen.append((kw.get("proxy"), kw["trust_env"]))
            return httpx.Response(
                200,
                request=httpx.Request("POST", endpoint),
                json={"choices": [{"message": {"content": "ok"}}]},
            )

        monkeypatch.setattr(httpx, "post", fake_post)
        for url in [
            "http://127.0.0.1:9876/v1",
            "https://192.0.2.10/v1",
            "https://api.example.org/v1",
        ]:
            c.put(
                "/api/settings", json={"mode": "api", "base": url, "model": "test"}
            ).raise_for_status()
            c.post("/api/test-model", json={}).raise_for_status()
        assert seen == [(None, False), (None, False), (pref["proxy"], False)]
