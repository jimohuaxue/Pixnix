import httpx
from fastapi.testclient import TestClient

from pixnix.app import create_app


def test_catalog_fallback_pagination_context_and_key_isolation(tmp_path, monkeypatch):
    calls = []

    def reply(req):
        calls.append(
            (req.url.host, req.url.path, bool(req.headers.get("authorization")))
        )
        if req.url.path == "/models":
            return httpx.Response(404)
        if req.url.path == "/v1/models/Local/B":
            return httpx.Response(
                200,
                json={"id": "Local/B", "config": {"max_position_embeddings": 16384}},
            )
        if req.url.params.get("after") == "Alias/A":
            return httpx.Response(
                200,
                json={
                    "data": [{"id": "Local/B", "max_tokens": 500}, {"id": "Alias/A"}],
                    "has_more": False,
                },
            )
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "Alias/A",
                        "context_window": 922000,
                        "max_output_tokens": 128000,
                        "tool_call": True,
                    }
                ],
                "has_more": True,
                "last_id": "Alias/A",
            },
        )

    with TestClient(
        create_app(tmp_path),
        base_url="http://localhost:7331",
        headers={"X-Pixnix": "1"},
    ) as c:
        from pixnix import catalog

        original = httpx.Client
        monkeypatch.setattr(
            catalog,
            "model_client",
            lambda base: original(transport=httpx.MockTransport(reply)),
        )
        saved = {
            "mode": "api",
            "key": "unit-test-only",
            "base": "https://example.org/v1",
            "model": "Alias/A",
        }
        c.put("/api/settings", json=saved).raise_for_status()
        before = c.get("/api/settings").json()
        data = (
            c.post("/api/models", json={"base": saved["base"]})
            .raise_for_status()
            .json()
        )
        assert calls[0][-1] and len(data["models"]) == 2
        one, two = data["models"]
        assert (
            one["id"] == "Alias/A"
            and one["context"] == 922000
            and one["output"] == 128000
        )
        assert two["context"] is None
        info = (
            c.post("/api/model-info", json={"base": saved["base"], "model": "Local/B"})
            .raise_for_status()
            .json()
        )
        assert info["context"] == 16384
        other = c.post(
            "/api/models", json={"base": "https://different.example"}
        ).raise_for_status()
        assert other.json()["base"] == "https://different.example/v1"
        assert all(not auth for host, _, auth in calls if host == "different.example")
        assert (
            saved["key"] not in other.text and c.get("/api/settings").json() == before
        )
        c.put(
            "/api/settings",
            json={**saved, "key": "", "context": 922000, "output": 128000},
        ).raise_for_status()
        cfg = c.get("/api/settings").json()
        assert cfg["hasKey"] and cfg["context"] == 922000 and cfg["output"] == 128000


def test_opt_in_model_profile_is_read_only_and_follows_changes(tmp_path, monkeypatch):
    main, sample = tmp_path / 'main', tmp_path / 'sample'
    args = {'base_url': 'http://localhost:7331', 'headers': {'X-Pixnix': '1'}}
    with TestClient(create_app(main), **args) as primary:
        chosen = {'mode':'api', 'base':'https://provider.example/v1', 'model':'selected'}
        primary.put('/api/settings', json=chosen).raise_for_status()
        monkeypatch.setenv('PIXNIX_MODEL_HOME', str(main))
        with TestClient(create_app(sample), **args) as secondary:
            info = secondary.get('/api/settings').json()
            assert info['active'] == 'selected' and info['shared']
            assert secondary.put('/api/settings', json={'mode':'local'}).status_code == 409
            assert not (sample / 'provider.json').exists()
            primary.put('/api/settings', json={**chosen, 'model':'new'}).raise_for_status()
            assert secondary.get('/api/settings').json()['active'] == 'new'
            assert secondary.get('/api/papers').json() == []


def test_legacy_mode_never_loads_a_local_engine(monkeypatch):
    import sys
    from types import SimpleNamespace

    import pytest

    from pixnix import ai

    def unexpected(*args, **kwargs):
        pytest.fail('No local or remote inference should start')

    monkeypatch.setitem(sys.modules, 'llama_cpp', SimpleNamespace(Llama=unexpected))
    monkeypatch.setattr(ai.httpx, 'post', unexpected)
    cfg = ai.Config(mode='local', base='https://example.org/v1', model='inactive')
    with pytest.raises(ValueError, match='配置 API'):
        ai.complete(cfg, ai.chat('test', 'test'), 10)


def test_small_context_limits_excerpts_and_history():
    from pixnix.ai import Config, fit_messages

    cfg = Config(mode="api", model="small", context=2048, output=512)
    current = {"role": "user", "content": "问题：材料？"}
    messages = [
        {"role": "system", "content": "任务"},
        {"role": "user", "content": "很长" * 3000},
        {"role": "assistant", "content": "回答"},
        current,
    ]
    assert fit_messages(cfg, messages, 640) == [messages[0], current]
    assert len(messages) == 4


def test_manual_output_bound_is_sent_to_provider(monkeypatch):
    import pytest

    from pixnix import ai

    observed = []

    def receive(url, **kwargs):
        observed.append(kwargs["json"])
        raise httpx.ConnectError("no inference needed")

    monkeypatch.setattr(ai.httpx, "post", receive)
    cfg = ai.Config(
        mode="api",
        base="https://example.org/v1",
        model="custom",
        context=8192,
        output=300,
        manual=True,
    )
    with pytest.raises(ValueError, match="模型服务"):
        ai.complete(cfg, ai.chat("翻译", "light"), 640)
    assert observed[0].get("max_tokens") == 300


def test_metadata_missing_and_auth_failure_do_not_replace_config(tmp_path, monkeypatch):
    from pixnix import catalog

    def reply(req):
        if req.url.host == "empty.example":
            return httpx.Response(200, json={"data": []})
        if req.url.host == "bad.example":
            return httpx.Response(401, json={"error": "do not echo upstream messages"})
        return httpx.Response(
            200,
            json={
                "data": [{"id": "NoWindow", "max_tokens": 4096}],
                "has_more": True,
                "last_id": "loop",
            },
        )

    original = httpx.Client
    monkeypatch.setattr(
        catalog,
        "model_client",
        lambda base: original(transport=httpx.MockTransport(reply)),
    )
    with TestClient(
        create_app(tmp_path),
        base_url="http://localhost:7331",
        headers={"X-Pixnix": "1"},
    ) as c:
        assert (
            c.post("/api/models", json={"base": "https://empty.example"}).json()[
                "models"
            ]
            == []
        )
        r = c.post("/api/models", json={"base": "https://bad.example"})
        assert r.status_code == 400 and "upstream" not in r.text
        assert (
            c.post("/api/models", json={"base": "https://broken.example"}).status_code
            == 400
        )
        assert not c.get("/api/settings").json()["configured"]
    assert catalog.metadata({"id": "Unknown", "max_tokens": 8192})["context"] is None
