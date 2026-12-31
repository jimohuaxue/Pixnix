"""No real library or network access: only the public metadata transport is replaced."""

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from pixnix import preferences
from pixnix.store import Shelf

DOI = "10.1234/mesh"
PDF = "https://repo.example.org/paper.pdf"
PUBLISHER = "https://doi.org/" + DOI
ENDPOINT = "/api/open-access"


@pytest.fixture
def desk(tmp_path, monkeypatch):
    from pixnix import open_access

    shelf = Shelf(tmp_path)
    with shelf.db(True) as db:
        paper = shelf.save(
            db, {"doi": DOI, "title": "Local title", "abstract": "Private text"}
        )
    app = FastAPI()
    open_access.routes(app, shelf)
    calls, replies = [], []

    def respond(request):
        calls.append(request)
        response = replies.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def network(url):
        assert url.startswith("https://api.openalex.org/")
        return {"trust_env": False, "transport": httpx.MockTransport(respond)}

    monkeypatch.setattr(preferences, "network", network)
    with TestClient(app) as client:
        yield client, shelf, {"pid": paper["id"], "doi": DOI}, calls, replies


def work(**fields):
    return httpx.Response(
        200,
        json={
            "doi": PUBLISHER,
            "open_access": {"is_oa": True},
            "locations": [],
            **fields,
        },
    )


def test_explicit_doi_only_and_read_only(desk):
    client, shelf, body, calls, replies = desk
    with shelf.db() as db:
        before = shelf.paper(db, body["pid"])
    replies.append(work(locations=[{"is_oa": True, "pdf_url": PDF}]))
    result = client.post(ENDPOINT, json=body).raise_for_status().json()
    assert result == {
        "doi": DOI,
        "status": "pdf",
        "source": "OpenAlex",
        "pdf": PDF,
        "page": None,
        "publisher": PUBLISHER,
    }
    (request,) = calls
    assert request.method == "GET" and request.content == b""
    assert (
        str(request.url).split("?")[0]
        == "https://api.openalex.org/works/doi:10.1234%2Fmesh"
    )
    assert set(request.url.params) == {"select"}
    assert not {"authorization", "cookie", "x-pixnix"}.intersection(request.headers)
    assert 0 < request.extensions["timeout"]["read"] <= 12
    with shelf.db() as db:
        assert shelf.paper(db, body["pid"]) == before


def test_only_send_for_current_active_doi_without_main(desk):
    client, shelf, body, calls, replies = desk
    replies.extend(work() for _ in range(8))
    pid = body["pid"]
    assert client.post(ENDPOINT, json={**body, "doi": "10.1234/old"}).status_code == 409
    assert client.post(ENDPOINT, json={**body, "doi": "not-a-doi"}).is_error
    assert client.post(ENDPOINT, json={**body, "doi": ""}).is_error
    assert client.post(ENDPOINT, json={**body, "url": PDF}).is_error
    assert client.post(ENDPOINT, json={"pid": pid}).is_error
    with shelf.db(True) as db:
        other = shelf.save(db, {"title": "No DOI"})
        db.execute("INSERT INTO docs(id,pid,part) VALUES('m',?,'main')", (pid,))
    assert client.post(ENDPOINT, json={**body, "pid": other["id"]}).status_code == 409
    assert client.post(ENDPOINT, json=body).status_code == 409
    with shelf.db(True) as db:
        db.execute("INSERT INTO trash VALUES(?,1)", (pid,))
    assert client.post(ENDPOINT, json=body).status_code == 404
    assert calls == []


def test_open_access_provenance_and_availability(desk):
    client, _, body, calls, replies = desk
    page = "https://repo.example.org/article"
    open_page = {"is_oa": True, "landing_page_url": page}
    replies.extend(
        [
            work(
                best_oa_location=open_page, locations=[{"is_oa": False, "pdf_url": PDF}]
            ),
            work(
                best_oa_location=open_page, locations=[{"is_oa": True, "pdf_url": PDF}]
            ),
            work(
                open_access={"is_oa": False},
                locations=[{"is_oa": True, "pdf_url": PDF}],
            ),
            work(open_access={"is_oa": True, "oa_url": PDF}),
        ]
    )
    for status, pdf, landing in [
        ("page", None, page),
        ("pdf", PDF, page),
        ("unavailable", None, None),
        ("unavailable", None, None),
    ]:
        result = client.post(ENDPOINT, json=body).raise_for_status().json()
        assert (result["status"], result["pdf"], result["page"]) == (
            status,
            pdf,
            landing,
        )
        assert result["publisher"] == PUBLISHER
    assert len(calls) == 4  # no probes of the links


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(0)",
        "file:///tmp/secret",
        "http://repo.example.org/x",
        "//repo.example.org",
        "https://user@repo.example.org/x",
        "https://localhost/path",
        "https://printer.local/foo",
        "https://127.0.0.1/",
        "https://[::1]/",
        "https://127.1/",
        "https://2130706433/",
        "https://0x7f.0x1/",
        "https://localhost\\@repo.example.org/",
        "https://%31%32%37.1/",
        "https://repo.example.org:bad/",
        "https://repo.example.org/\nhi",
        "https://[bad",
        123,
    ],
)
def test_unsafe_locations_are_never_offered(desk, url):
    client, _, body, _, replies = desk
    replies.append(
        work(locations=[{"is_oa": True, "pdf_url": url, "landing_page_url": url}])
    )
    result = client.post(ENDPOINT, json=body).raise_for_status().json()
    assert (
        result["status"] == "unavailable" and not result["pdf"] and not result["page"]
    )


def test_not_indexed_gives_publisher_only(desk):
    client, _, body, calls, replies = desk
    replies.append(httpx.Response(404))
    result = client.post(ENDPOINT, json=body).raise_for_status().json()
    assert result["status"] == "unavailable" and result["publisher"] == PUBLISHER
    assert len(calls) == 1


@pytest.mark.parametrize(
    "reply,code",
    [
        (work(doi="10.1234/other", locations=[{"is_oa": True, "pdf_url": PDF}]), 502),
        (httpx.Response(200, text="private error body"), 502),
        (httpx.Response(200, json={}), 502),
        (work(open_access=None), 502),
        (work(locations="broken"), 502),
        (httpx.Response(302, headers={"Location": PDF}), 502),
        (httpx.Response(429), 429),
        (httpx.Response(503), 502),
        (httpx.ReadTimeout("private error body"), 502),
        (work(extra="x" * 300_000), 502),
    ],
    ids=[
        "wrong-doi",
        "html",
        "incomplete",
        "missing-oa",
        "bad-locations",
        "redirect",
        "limited",
        "offline",
        "timeout",
        "size",
    ],
)
def test_failed_lookup_is_not_a_miss_and_can_be_retried(desk, reply, code):
    client, _, body, calls, replies = desk
    replies.extend([reply, work(best_oa_location={"is_oa": True, "pdf_url": PDF})])
    response = client.post(ENDPOINT, json=body)
    assert response.status_code == code and len(calls) == 1
    assert "重试" in response.json()["detail"] and "private" not in response.text
    assert client.post(ENDPOINT, json=body).raise_for_status().json()["pdf"] == PDF
    assert len(calls) == 2
