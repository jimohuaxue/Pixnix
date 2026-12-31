"""Per-paper Typst source. Only explicit preview and PDF requests compile it."""

import shutil
import struct
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from fastapi import HTTPException, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field


class Source(BaseModel):
    source: str = Field(max_length=250_000)


class Revision(Source):
    version: int = Field(strict=True, ge=0)


URL = "/api/papers/{pid}/notebook"


def _current(db, pid):
    row = db.execute(
        """SELECT coalesce(n.source, '') source, coalesce(n.version, 0) version,
                  n.updated FROM active_papers p LEFT JOIN notebooks n ON p.id=n.pid
           WHERE p.id=?""",
        (pid,),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "找不到这篇文献")
    return dict(row)


_slots = threading.BoundedSemaphore(2)
_TIMEOUT = 10
_UNAVAILABLE = "无法启动离线编译，请检查 Typst、bubblewrap、prlimit 及用户命名空间。"


def _compile(source, page):
    tools = [shutil.which(name) for name in ("prlimit", "bwrap", "typst", "env")]
    if not all(tools):
        raise HTTPException(503, _UNAVAILABLE)
    limit, sandbox, typst, env = tools
    with tempfile.TemporaryDirectory(prefix="pixnix-typst-") as tmp:
        root = Path(tmp)
        note, out = root / "note.typ", root / "out"
        note.write_text(source, encoding="utf-8")
        out.mkdir()
        # Only the input file is mounted under Typst's root. No host home, cache,
        # sockets or network. The only writable mount receives one output file.
        # fmt: off
        args = [
            limit, "--cpu=6", "--as=1073741824", "--fsize=16777216", "--core=0",
            "--nofile=64", "--", sandbox, "--unshare-all", "--die-with-parent",
            "--new-session", "--clearenv", "--ro-bind", typst, "/typst",
            "--ro-bind", env, "/env", "--ro-bind", "/usr/lib", "/usr/lib",
            "--ro-bind-try", "/lib", "/lib", "--ro-bind-try", "/lib64", "/lib64",
            "--ro-bind-try", "/usr/share/fonts", "/fonts",
            "--ro-bind", str(note), "/work/note.typ", "--bind", str(out), "/out",
            "--dir", "/empty", "--chdir", "/work", "--remount-ro", "/",
            "/env", "-i", "/typst", "compile", "--root", "/work", "--jobs", "1",
            "--ignore-system-fonts", "--font-path", "/fonts", "--package-path", "/empty",
            "--package-cache-path", "/empty", "--diagnostic-format", "short",
        ]
        # fmt: on
        if page:
            args.extend(
                ["--pages", str(page), "--ppi", "120", "note.typ", "/out/{p}-{t}.png"]
            )
        else:
            args.extend(["note.typ", "/out/note.pdf"])
        # prlimit also bounds stderr on disk. Never buffer arbitrary diagnostics.
        with (root / "stderr").open("w+b") as errors:
            result = subprocess.run(
                args,
                check=False,
                cwd=root,
                env={},
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=errors,
                timeout=_TIMEOUT,
            )
            if result.returncode:
                errors.seek(0)
                detail = errors.read(2048).decode("utf-8", "replace").strip()
                if detail.startswith(("bwrap:", "prlimit:", "/env:", "/typst:")):
                    raise HTTPException(503, _UNAVAILABLE)
                if result.returncode != 1 or not detail:
                    raise HTTPException(
                        422, "Typst 编译中断，请缩小页面或简化内容后重试。"
                    )
                raise HTTPException(
                    422, f"Typst 编译失败，离线模式不支持外部文件和包。\n{detail}"
                )
        if page:
            image = next(out.glob("*.png"), None)
            if not image:
                raise HTTPException(422, "预览页不存在，请从第一页重新预览。")
            data = image.read_bytes()
            width, height = struct.unpack(">II", data[16:24])
            if width * height > 16_000_000 or max(width, height) > 16384:
                raise HTTPException(422, "预览页面过大，请减小纸张尺寸。")
            return Response(
                data,
                media_type="image/png",
                headers={"X-Page-Count": image.stem.split("-")[-1]},
            )
        return Response(
            (out / "note.pdf").read_bytes(),
            media_type="application/pdf",
            headers={"Content-Disposition": 'attachment; filename="note.pdf"'},
        )


def _render(source, page=None):
    if not _slots.acquire(blocking=False):
        raise HTTPException(429, "正在编译其他笔记，请稍后重试。")
    try:
        return _compile(source, page)
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(504, "Typst 编译超时，请简化笔记后重试。") from exc
    except OSError as exc:
        raise HTTPException(503, _UNAVAILABLE) from exc
    finally:
        _slots.release()


def routes(app, shelf):
    with shelf.db(True) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS notebooks (
            pid TEXT NOT NULL PRIMARY KEY REFERENCES papers(id) ON DELETE CASCADE,
            source TEXT NOT NULL, version INTEGER NOT NULL, updated REAL NOT NULL
        )""")

    @app.get(URL)
    def notebook(pid: str):
        with shelf.db() as db:
            return _current(db, pid)

    @app.get(URL + "/source.typ")
    def export_source(pid: str):
        return Response(
            notebook(pid)["source"],
            media_type="text/plain",
            headers={"Content-Disposition": 'attachment; filename="note.typ"'},
        )

    @app.post(URL + "/preview")
    def preview(pid: str, item: Source, page: int = Query(1, ge=1, le=1_000_000)):
        notebook(pid)
        return _render(item.source, page)

    @app.post(URL + "/pdf")
    def pdf(pid: str, item: Source):
        notebook(pid)
        return _render(item.source)

    @app.put(URL)
    def save(pid: str, item: Revision):
        with shelf.db(True) as db:
            # BEGIN IMMEDIATE serializes the revision check and write, even on insert.
            current = _current(db, pid)
            if current["version"] != item.version:
                return JSONResponse(
                    {"detail": "笔记已有新版本，请比较后再保存。", "current": current},
                    status_code=409,
                )
            db.execute(
                """INSERT INTO notebooks VALUES(?,?,?,?) ON CONFLICT(pid) DO UPDATE
                   SET source=excluded.source, version=excluded.version,
                       updated=excluded.updated""",
                (pid, item.source, item.version + 1, time.time()),
            )
            return _current(db, pid)
