import json
import re
import tempfile
import time
from pathlib import Path
from typing import Annotated, Literal

from fastapi import HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from .backups import snapshot
from .journal_catalog import CATALOG
from .store import uid

Fraction = Annotated[float, Field(ge=0, le=1)]


class Annotation(BaseModel):
    block: str
    bookmark: bool = False
    bookOffset: Fraction = 0
    pdfPage: int | None = Field(None, ge=1)
    pdfRects: list[tuple[Fraction, Fraction, Fraction, Fraction]] = Field(default_factory=list, max_length=1500)
    side: Literal["en", "zh"] = "en"
    quote: str = Field("", max_length=32000)
    start: int = Field(0, ge=0)
    end: int = Field(0, ge=0)
    text: str = Field("", max_length=20000)
    color: Literal["gold", "rose", "blue", "mint"] = "gold"


def detail(db, doc):
    did = doc["id"]
    blocks = json.loads(
        db.execute("SELECT blocks FROM docs WHERE id=?", (did,)).fetchone()[0]
    )
    translations = {
        r["block"]: r
        for r in db.execute("SELECT * FROM translations WHERE did=?", (did,))
    }
    for b in blocks:
        if t := translations.get(b["id"]):
            b.update(zh=t["zh"], model=t["model"])
    notes = [
        dict(json.loads(r["body"]), id=r["id"], created=r["created"])
        for r in db.execute("SELECT * FROM notes WHERE did=? ORDER BY created", (did,))
    ]
    return dict(doc, blocks=blocks, notes=notes)


def local_references(db, paper):
    from .discovery import normalize_doi

    by_doi, by_title = {}, {}

    def remember(title, pid):
        # A title alone cannot disambiguate different editions.
        if by_title.setdefault(title, pid) != pid:
            by_title[title] = None

    for row in db.execute(
        "SELECT id,doi,normalized FROM active_papers WHERE id<>?", (paper["id"],)
    ):
        if row["doi"]:
            by_doi[row["doi"]] = row["id"]
        remember(row["normalized"], row["id"])
    for row in db.execute('''SELECT p.normalized, m.target FROM library_merges m
                             JOIN papers p ON p.id=m.source WHERE m.target<>?''', (paper['id'],)):
        remember(row['normalized'], row['target'])
    hits, seen = [], set()
    revised = any(d["part"] == "revision" for d in paper["docs"])
    for doc in paper["docs"]:
        if doc["part"] == "version" or (revised and doc["part"] == "main"):
            continue
        blocks = db.execute(
            "SELECT blocks FROM docs WHERE id=?", (doc["id"],)
        ).fetchone()[0]
        for block in json.loads(blocks):
            if block["kind"] != "reference":
                continue
            text = block["en"]
            match = re.search(r'(?<!\d)10\.\d{4,9}/[^\s<>"”]+', text)
            doi = normalize_doi(match[0].rstrip(".,;。；，")) if match else ""
            quoted = re.search(r'[“"]([^”"]+)[”"]', text)
            title = (
                " ".join(quoted[1].casefold().split()).rstrip(".,，。")
                if quoted
                else ""
            )
            pid = by_doi.get(doi) if doi else by_title.get(title)
            key = pid or doi or text
            if key in seen:
                continue
            seen.add(key)
            hits.append(
                {
                    "doc": doc["id"],
                    "block": block["id"],
                    "text": text,
                    "doi": doi,
                    "pid": pid,
                }
            )
    return hits


def routes(app, shelf):
    @app.get('/api/journal-catalog')
    def journal_catalog():
        return list(CATALOG.values())

    @app.get('/api/papers/{pid}/cover/{key}')
    def cover(pid: str, key: str):
        with shelf.db() as db:
            row = db.execute('''SELECT c.image FROM paper_covers c JOIN active_papers p ON p.id=c.pid
                WHERE c.pid=? AND c.id=?''', (pid, key)).fetchone()
        if not row:
            raise HTTPException(404, '封面已更改或文献不可用。')
        return Response(row[0], media_type='image/jpeg')

    @app.get("/api/papers/{pid}/references")
    def references(pid: str):
        with shelf.db() as db:
            return local_references(db, shelf.paper(db, pid))

    @app.get("/api/papers/{pid}")
    def book(pid: str):
        with shelf.db() as db:
            paper = shelf.paper(db, pid)
            paper["docs"] = [detail(db, d) for d in paper["docs"]]
            paper["chats"] = [
                dict(json.loads(r["body"]), id=r["id"], created=r["created"])
                for r in db.execute(
                    "SELECT * FROM chats WHERE pid=? ORDER BY created", (pid,)
                )
            ]
            return paper

    @app.post("/api/papers/{pid}/open")
    def opened(pid: str):
        with shelf.db(True) as db:
            p = shelf.paper(db, pid)
            if p["status"] == "未读":
                db.execute(
                    "UPDATE papers SET meta=json_set(meta,'$.status','在读') WHERE id=?",
                    (pid,),
                )
            db.execute("UPDATE papers SET opened=? WHERE id=?", (time.time(), pid))
            return shelf.paper(db, pid)

    @app.post("/api/docs/{did}/notes")
    def note(did: str, item: Annotation):
        with shelf.db(True) as db:
            row = db.execute("SELECT blocks FROM active_docs WHERE id=?", (did,)).fetchone()
            if not row or not any(b["id"] == item.block for b in json.loads(row[0])):
                raise HTTPException(404, "段落不存在")
            if not item.text.strip() and not item.quote.strip():
                raise ValueError("请输入批注或选择文字")
            nid, created = uid(), time.time()
            db.execute(
                "INSERT INTO notes VALUES(?,?,?,?)",
                (nid, did, item.model_dump_json(), created),
            )
            return dict(item.model_dump(), id=nid, created=created)

    @app.patch("/api/notes/{nid}")
    def edit(nid: str, data: dict):
        with shelf.db(True) as db:
            row = db.execute("SELECT * FROM notes WHERE id=? AND did IN (SELECT id FROM active_docs)", (nid,)).fetchone()
            if not row:
                raise HTTPException(404, "批注已删除")
            item = Annotation.model_validate({**json.loads(row["body"]), **data})
            db.execute(
                "UPDATE notes SET body=? WHERE id=?", (item.model_dump_json(), nid)
            )
            return dict(item.model_dump(), id=nid, created=row["created"])

    @app.delete("/api/notes/{nid}")
    def erase(nid: str):
        with shelf.db(True) as db:
            if not db.execute("DELETE FROM notes WHERE id=? AND did IN (SELECT id FROM active_docs)", (nid,)).rowcount:
                raise HTTPException(404, "批注不存在或已移至回收站")
            return {"deleted": nid}

    @app.get("/api/backup")
    def backup():
        with tempfile.NamedTemporaryFile(delete=False, suffix=".sqlite3") as f:
            path = Path(f.name)
        try:
            snapshot(shelf, path)
            return FileResponse(
                path, filename="Pixnix.sqlite3", background=BackgroundTask(path.unlink)
            )
        except Exception:
            path.unlink(missing_ok=True)
            raise
