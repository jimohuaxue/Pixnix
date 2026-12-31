"""User-initiated, read-only OpenAlex lookup. Never fetch a returned URL."""

import json
import re
from urllib.parse import quote, urlsplit

import anyio
import httpx
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import preferences
from .discovery import normalize_doi


class Lookup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pid: str = Field(min_length=1, max_length=128)
    doi: str = Field(min_length=1, max_length=512)


def _external(url):
    # Public-looking DNS names only; don't resolve or probe third-party hosts.
    if (
        not isinstance(url, str)
        or len(url) > 4096
        or not url.isprintable()
        or re.search(r"[\s\\]", url)
    ):
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme != "https" or not re.fullmatch(
        r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}(?::443)?",
        parts.netloc,
        re.ASCII | re.IGNORECASE,
    ):
        return None
    if parts.hostname.endswith(
        (".local", ".localhost", ".internal", ".lan", ".home.arpa")
    ):
        return None
    return url


async def _work(doi):
    url = "https://api.openalex.org/works/doi:" + quote(doi, safe="")
    async with (
        httpx.AsyncClient(
            timeout=8, follow_redirects=False, **preferences.network(url)
        ) as client,
        client.stream(
            "GET",
            url,
            params={"select": "doi,open_access,best_oa_location,locations"},
            headers={"User-Agent": "Pixnix/1.2", "Accept-Encoding": "identity"},
        ) as response,
    ):
        if response.status_code == 404:
            return None
        if response.status_code == 429:
            raise HTTPException(429, "OpenAlex 查询次数受限，请稍后重试。")
        response.raise_for_status()
        if response.headers.get("content-encoding", "identity") != "identity":
            raise ValueError
        body = bytearray()
        async for chunk in response.aiter_bytes():
            if len(body) + len(chunk) > 256 * 1024:
                raise ValueError
            body.extend(chunk)
    work = json.loads(body)
    if (
        not isinstance(work, dict)
        or normalize_doi(work.get("doi")) != doi
        or not isinstance(work.get("open_access"), dict)
        or not isinstance(work["open_access"].get("is_oa"), bool)
        or not isinstance(work.get("locations"), list)
    ):
        raise ValueError
    return work


async def _lookup(doi):
    try:
        with anyio.fail_after(12):
            work = await _work(doi)
    except (TimeoutError, httpx.HTTPError, httpx.InvalidURL) as exc:
        raise HTTPException(502, "OpenAlex 请求失败，请检查网络或稍后重试。") from exc
    except (ValueError, RecursionError) as exc:
        raise HTTPException(502, "OpenAlex 返回数据异常，请稍后重试。") from exc
    pdf = page = None
    if work and work["open_access"]["is_oa"]:
        for loc in [work.get("best_oa_location"), *work["locations"]]:
            if not isinstance(loc, dict) or loc.get("is_oa") is not True:
                continue
            pdf = pdf or _external(loc.get("pdf_url"))
            page = page or _external(loc.get("landing_page_url"))
            if page and pdf:
                break
    return {
        "source": "OpenAlex",
        "doi": doi,
        "publisher": "https://doi.org/" + quote(doi),
        "status": "pdf" if pdf else "page" if page else "unavailable",
        "pdf": pdf,
        "page": page,
    }


def routes(app, shelf):
    @app.post("/api/open-access")
    async def query(data: Lookup):
        with shelf.db() as db:
            paper = shelf.paper(db, data.pid)
        doi = normalize_doi(paper.get("doi"))
        if not doi or doi != normalize_doi(data.doi):
            raise HTTPException(409, "DOI 缺失或已更改，请刷新后核对。")
        if any(doc["part"] == "main" for doc in paper["docs"]):
            raise HTTPException(409, "这篇文献已有正文，请刷新文献库。")
        return await _lookup(doi)
