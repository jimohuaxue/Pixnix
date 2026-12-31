"""Select a library at startup. Configuration and credentials stay in the profile."""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from pydantic import BaseModel, Field

from .backups import snapshot
from .preferences import atomic_text
from .store import Shelf


class Location(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    action: str = ""


def location(profile):
    f = profile / "library-location.json"
    return (
        json.loads(f.read_text())
        if f.is_file()
        else {"path": str(profile), "pending": None}
    )


def check(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("未找到可用的文献库文件。")
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            tables = {
                r[0]
                for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if (
                not {"papers", "docs", "notes", "chats", "translations", "assets"}
                <= tables
            ):
                raise ValueError("目标文件不是 Pixnix 文献库。")
            if (
                db.execute("PRAGMA integrity_check").fetchone() != ("ok",)
                or db.execute("PRAGMA foreign_key_check").fetchone()
            ):
                raise ValueError("完整性检查未通过，请保留原件并检查备份。")
            return {
                "papers": db.execute("SELECT count(*) FROM papers").fetchone()[0],
                "documents": db.execute("SELECT count(*) FROM docs").fetchone()[0],
            }
    except sqlite3.Error as exc:
        raise ValueError("无法验证数据库，请检查文件与目录权限。") from exc


def destination(value, source):
    folder = Path(value).expanduser()
    if not folder.is_absolute() or not folder.is_dir():
        raise ValueError("请先创建文件夹，并填写已有目录的绝对路径。")
    folder = folder.resolve()
    if folder == source or not os.access(folder, os.W_OK | os.X_OK):
        raise ValueError("请选用不同的、可写的目录。")
    path = folder / "library.sqlite3"
    if path.exists():
        check(path)
        return folder, "open"
    if any(folder.iterdir()):
        raise ValueError("请选择空目录，或包含有效 Pixnix 文献库的目录。")
    return folder, "copy"


def open_library(profile):
    profile = profile.resolve()
    info = location(profile)
    folder = Path(info["path"])
    # Never silently create an empty library on a disconnected drive.
    if folder != profile and not (folder / "library.sqlite3").is_file():
        raise ValueError("找不到自定义文献目录，请先挂载磁盘。")
    shelf = Shelf(folder)
    if info["pending"]:
        try:
            folder, action = destination(info["pending"], shelf.home)
            if action != info["action"]:
                raise ValueError("目标目录内容已变化，请重新确认。")
            if action == "copy":
                with tempfile.TemporaryDirectory(dir=folder) as tmp:
                    candidate = Path(tmp) / "library.sqlite3"
                    snapshot(shelf, candidate)
                    check(candidate)
                    candidate.chmod(0o600)
                    # Create exclusively; never replace a concurrent destination.
                    os.link(candidate, folder / candidate.name)
            new = Shelf(folder)
            check(new.path)
            atomic_text(
                profile / "library-location.json",
                json.dumps({"path": str(folder), "pending": None}),
            )
            shelf = new
        except (ValueError, OSError, sqlite3.Error) as exc:
            info["error"] = (
                str(exc)
                if isinstance(exc, ValueError)
                else "无法完成切换，请检查磁盘空间和目录权限。"
            )
            info["pending"] = None
            atomic_text(profile / "library-location.json", json.dumps(info))
    shelf.profile = profile
    return shelf


def routes(app, shelf):
    profile = shelf.profile
    pointer = profile / "library-location.json"

    @app.get("/api/storage")
    def info():
        return {
            **location(profile),
            "profile": str(profile),
            "bytes": shelf.path.stat().st_size,
        }

    @app.post("/api/storage/check")
    def integrity():
        return check(shelf.path)

    @app.post("/api/storage/open")
    def show():
        try:
            if sys.platform == 'win32':
                os.startfile(str(shelf.home))
                return {"opened": True}
            subprocess.run(
                ["open" if sys.platform == 'darwin' else "xdg-open", str(shelf.home)],
                timeout=8,
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError("无法打开文件管理器，请复制数据目录路径。") from exc
        return {"opened": True}

    @app.post("/api/storage/inspect")
    def inspect(item: Location):
        folder, action = destination(item.path, shelf.home)
        return {"pending": str(folder), "action": action}

    @app.put("/api/storage")
    def schedule(item: Location):
        state = inspect(item)
        if item.action and item.action != state["action"]:
            raise ValueError("目录内容已变化，请再次确认切换方式。")
        atomic_text(pointer, json.dumps({**state, "path": str(shelf.home)}))
        return info()

    @app.delete("/api/storage")
    def cancel():
        atomic_text(pointer, json.dumps({"path": str(shelf.home), "pending": None}))
        return info()
