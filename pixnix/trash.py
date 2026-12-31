"""Reversible removal; only an explicitly confirmed purge deletes a paper."""

import time

from fastapi import HTTPException
from fastapi.responses import JSONResponse

from .jobs import ACTIVE
from .organize import register


def _check_merge(db, pid):
    if db.execute(
        "SELECT 1 FROM library_merges WHERE source=? OR target=?", (pid, pid)
    ).fetchone():
        raise HTTPException(409, "这篇文献已参与合并，请先撤销合并。")


def _require_trashed(db, pid):
    if not db.execute("SELECT 1 FROM trashed_papers WHERE id=?", (pid,)).fetchone():
        raise HTTPException(404, "回收站中找不到这篇文献")
    _check_merge(db, pid)


def _check_jobs(db, pid):
    if db.execute(
        """SELECT 1 FROM jobs j JOIN docs d ON d.id=j.doc
           WHERE d.pid=? AND j.state IN (?,?,?)""",
        (pid, *ACTIVE),
    ).fetchone():
        raise HTTPException(409, "请先停止这篇文献的处理任务，或等待任务完成。")


def routes(app, shelf):
    @app.delete("/api/papers/{pid}")
    def remove(pid: str):
        with shelf.db(True) as db:
            _check_merge(db, pid)
            shelf.paper(db, pid)
            _check_jobs(db, pid)
            db.execute("INSERT INTO trash VALUES(?,?)", (pid, time.time()))
            return {"deleted": pid}

    @app.get("/api/trash")
    def trashed():
        with shelf.db() as db:
            rows = shelf.list_papers(db, trash=True)
        return JSONResponse(rows)

    @app.post("/api/trash/{pid}/restore")
    def restore(pid: str):
        with shelf.db(True) as db:
            _require_trashed(db, pid)
            db.execute("DELETE FROM trash WHERE pid=?", (pid,))
            paper = shelf.paper(db, pid)
            register(db, paper.get("collection") or "")
            return paper

    @app.delete("/api/trash/{pid}")
    def purge(pid: str, data: dict):
        if data != {"confirm": pid}:
            raise HTTPException(400, "请提供对应文献的 ID 以确认永久删除。")
        with shelf.db(True) as db:
            _require_trashed(db, pid)
            _check_jobs(db, pid)
            db.execute("DELETE FROM papers WHERE id=?", (pid,))
            return {"deleted": pid}
