"""Library paths are metadata, never filesystem paths."""

from fastapi import HTTPException
from pydantic import BaseModel, Field

from .ebooks import SUFFIXES


def clean_path(path: str) -> str:
    parts = [p.strip() for p in path.split("/")]
    if not path.strip():
        return ""
    if len(path) > 1024 or any(
        p in ("", ".", "..") or not p.isprintable() or len(p) > 120 for p in parts
    ):
        raise ValueError("请用 / 分隔分类，每级 1 至 120 字，不能使用 . 或 ..")
    return "/".join(parts)


def register(db, path):
    parts = path.split("/")
    db.executemany(
        "INSERT OR IGNORE INTO collections(path) VALUES(?)",
        [("/".join(parts[:i]),) for i in range(1, len(parts) + 1) if parts[i - 1]],
    )


def initialize(db):
    # v1.7 used the paper folder for books too. Transfer only that legacy field;
    # preserve real paper folders, explicit book choices, and all document data.
    filenames = ' OR '.join('lower(d.filename) LIKE ?' for _ in SUFFIXES)
    params = tuple('%' + suffix for suffix in SUFFIXES)
    legacy = f"""SELECT d.pid FROM docs d JOIN papers p ON p.id=d.pid
                 WHERE d.part='main' AND ({filenames})
                 AND json_type(p.meta,'$.bookCollection') IS NULL
                 AND json_extract(p.meta,'$.collection')<>''"""
    if db.execute(legacy, params).fetchone():
        db.execute("""UPDATE papers SET meta=json_set(meta,'$.bookCollection',
                      json_extract(meta,'$.collection'),'$.collection','')
                      WHERE id IN (""" + legacy + ")", params)
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='collections'"
    ).fetchone():
        return
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    db.execute("CREATE TABLE IF NOT EXISTS collections(path TEXT PRIMARY KEY)")
    for (path,) in db.execute(
        "SELECT DISTINCT json_extract(meta,'$.collection') FROM papers"
    ):
        if path:
            register(db, path)


class Folder(BaseModel):
    path: str

    def validated(self):
        path = clean_path(self.path)
        if not path:
            raise ValueError("分类名称不能为空")
        return path


class Move(Folder):
    target: str


class Selection(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=5000)
    collection: str | None = None
    bookCollection: str | None = None
    add: list[str] = Field(default_factory=list)
    remove: list[str] = Field(default_factory=list)


def routes(app, shelf):
    def paths(db):
        return [r[0] for r in db.execute("SELECT path FROM collections ORDER BY path")]

    def subtree(db, path):
        matches = [s for s in paths(db) if s == path or s.startswith(path + "/")]
        if path not in matches:
            raise HTTPException(404, "分类已不存在，请刷新")
        return matches

    @app.get("/api/collections")
    def folders():
        with shelf.db() as db:
            return paths(db)

    @app.post("/api/collections")
    def create(item: Folder):
        path = item.validated()
        with shelf.db(True) as db:
            if path in paths(db):
                raise HTTPException(409, "该分类已存在")
            register(db, path)
            return paths(db)

    @app.patch("/api/collections")
    def move(item: Move):
        path = item.validated()
        target = Folder(path=item.target).validated()
        with shelf.db(True) as db:
            old = subtree(db, path)
            if target.startswith(path + "/") or target in paths(db):
                raise HTTPException(409, "不能移入自身、子分类或已有分类")
            for name in old:
                new = clean_path(target + name[len(path) :])
                register(db, new)
                db.execute(
                    "UPDATE papers SET meta=json_set(meta,'$.collection',?) WHERE json_extract(meta,'$.collection')=?",
                    (new, name),
                )
            db.executemany("DELETE FROM collections WHERE path=?", [(s,) for s in old])
            return paths(db)

    @app.delete("/api/collections")
    def delete(item: Folder):
        path = item.validated()
        with shelf.db(True) as db:
            if (
                len(subtree(db, path)) > 1
                or db.execute(
                    "SELECT 1 FROM active_papers WHERE json_extract(meta,'$.collection')=?",
                    (path,),
                ).fetchone()
            ):
                raise HTTPException(409, "请先移出文献和子分类，只有空分类可以删除")
            db.execute("DELETE FROM collections WHERE path=?", (path,))
            return paths(db)

    @app.post("/api/organize")
    def organize(item: Selection):
        with shelf.db(True) as db:
            for pid in dict.fromkeys(item.ids):
                paper = shelf.paper(db, pid)
                changes = {}
                book = any(d['part'] == 'main' and (d['filename'] or '').lower().endswith(SUFFIXES)
                           for d in paper['docs'])
                if item.bookCollection is not None:
                    if item.collection is not None or not book:
                        raise ValueError('书籍分类仅适用于电子书。')
                    changes['bookCollection'] = item.bookCollection
                if item.collection is not None:
                    if book:
                        raise ValueError('请将文献和电子书分开移动。')
                    changes["collection"] = item.collection
                if item.add or item.remove:
                    changes["tags"] = [
                        t for t in paper["tags"] if t not in item.remove
                    ] + item.add
                shelf.save(db, changes, pid)
        return {"ok": True}
