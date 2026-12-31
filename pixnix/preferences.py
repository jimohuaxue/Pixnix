"""Application defaults and request-local network routing for a Pixnix profile."""

import ipaddress
import os
import tempfile
from contextvars import ContextVar
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    startup: Literal["library", "recent"] = "recent"
    sort: Literal["最近打开", "添加时间", "发表时间", "标题"] = "最近打开"
    layout: Literal["双栏", "上下", "原文", "中文"] = "双栏"
    size: int = Field(18, ge=14, le=24)
    resume: bool = True
    style: str = Field("ieee", min_length=1, max_length=180)
    citeMode: Literal["last", "library", "list"] = "last"
    includeUrl: bool = False
    proxyMode: Literal["system", "direct", "manual"] = "system"
    proxy: str = Field("", max_length=400)

    @model_validator(mode="after")
    def validate_proxy(self):
        if self.proxy or self.proxyMode == "manual":
            u = urlsplit(self.proxy)
            if (
                u.scheme not in ("http", "https")
                or not u.hostname
                or not u.port
                or u.username is not None
                or u.path not in ("", "/")
                or u.query
                or u.fragment
                or any(c.isspace() or c == "\\" for c in self.proxy)
            ):
                raise ValueError(
                    "请填入 HTTP 或 HTTPS 代理地址和端口，不要包含账号、密码或路径。"
                )
        return self


def atomic_text(path: Path, text: str):
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            f.write(text.encode())
            f.flush()
            os.fsync(f.fileno())
        # Windows requires closing the temporary file before renaming it.
        tmp.replace(path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def read(profile):
    path = profile / "preferences.json"
    return (
        Preferences.model_validate_json(path.read_bytes())
        if path.exists()
        else Preferences()
    )


active: ContextVar[Preferences | None] = ContextVar("network", default=None)


def network(url):
    u = urlsplit(url)
    host = (u.hostname or "").lower().rstrip(".")
    local = host in ("localhost", "") or host.endswith((".localhost", ".local"))
    try:
        local = not ipaddress.ip_address(host).is_global
    except ValueError:
        pass
    pref = active.get() or Preferences()
    if u.scheme != "https" or local or pref.proxyMode == "direct":
        return {"trust_env": False}
    if pref.proxyMode == "manual":
        return {"trust_env": False, "proxy": pref.proxy}
    return {"trust_env": True}


def routes(app, shelf):
    from .styles import installed

    def current():
        pref = read(shelf.profile)
        choices = installed(shelf)
        if pref.style not in choices:
            pref.style = next(iter(choices))
        return pref

    @app.get("/api/preferences")
    def preferences():
        return current()

    @app.put("/api/preferences")
    def save(data: dict):
        prefs = Preferences.model_validate({**current().model_dump(), **data})
        if prefs.style not in installed(shelf):
            raise ValueError("请先添加所选的引用样式。")
        atomic_text(shelf.profile / "preferences.json", prefs.model_dump_json())
        return prefs
