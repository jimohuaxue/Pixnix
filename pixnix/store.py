import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import journal
from .journal_catalog import CATALOG
from .journal_catalog import key as journal_key
from .migrations import migrate
from .organize import clean_path, initialize, register
from .publications import KINDS, valid_key


def uid():
    return uuid.uuid4().hex


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class Paper(BaseModel):
    model_config = ConfigDict(
        str_strip_whitespace=True, coerce_numbers_to_str=True, str_max_length=50000
    )
    title: str = Field(min_length=1, max_length=2000)
    authors: str = ""
    journal: str = ""
    itemType: str = 'journal'
    citeKey: str = ''
    publisher: str = ''
    eprint: str = ''
    archive: str = ''

    @field_validator('itemType')
    @classmethod
    def publication_type(cls, value):
        if value not in KINDS:
            raise ValueError('不支持的文献类型。')
        return value

    @field_validator('citeKey')
    @classmethod
    def citation_key(cls, value):
        if value and not valid_key(value):
            raise ValueError('引用键限 180 字，仅允许字母、数字、下划线和 . : + / -')
        return value

    doi: str = ""
    url: str = ""
    year: str = ""
    published: str = ""
    impactFactor: str = ""
    impactYear: str = ""
    impactSource: str = Field('', max_length=500)
    volume: str = ""
    issue: str = ""
    pages: str = ""
    abstract: str = ""
    favorite: bool = False
    collection: str = ""
    bookCollection: str = ""
    tags: list[str] = Field(default_factory=list, max_length=100)
    status: str = Field("未读", pattern="^(未读|在读|已读)$")

    @field_validator("published")
    @classmethod
    def validate_published(cls, value):
        if value:
            from .discovery import normalize_date

            if normalize_date(value) != value:
                raise ValueError("发表日期应为有效的 YYYY、YYYY-MM 或 YYYY-MM-DD")
        return value

    @model_validator(mode="after")
    def fill_year(self):
        if self.published and not self.year:
            self.year = self.published[:4]
        return self

    @field_validator("collection", "bookCollection")
    @classmethod
    def validate_path(cls, value):
        return clean_path(value)

    @field_validator("tags")
    @classmethod
    def unique_tags(cls, value):
        return list(dict.fromkeys(t for t in value if t))

    @field_validator("doi")
    @classmethod
    def clean_doi(cls, v):
        if not v:
            return ""
        from .discovery import normalize_doi

        doi = normalize_doi(v)
        if not doi:
            raise ValueError("DOI 格式不正确")
        return doi


class Shelf:
    def __init__(self, home: Path):
        self.home = home
        self.home.mkdir(mode=0o700, exist_ok=True, parents=True)
        self.path = home / "library.sqlite3"
        with self.db() as db:
            migrate(self, db)
            db.execute("PRAGMA journal_mode=WAL")
            initialize(db)

    @contextmanager
    def db(self, write=False):
        db = sqlite3.connect(self.path, timeout=8)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def save(self, db, data, pid=None):
        old = None
        cover = data.get('coverEdit')
        if pid:
            old = self.paper(db, pid)
            if 'abstract' in data and old.get('abstract', '') != data['abstract'] and db.execute(
                """SELECT 1 FROM library_merges WHERE target=?
                   AND json_type(payload, '$.fields.abstract') IS NOT NULL""", (pid,)
            ).fetchone():
                raise HTTPException(409, '该摘要随合并移入，请先撤销合并再编辑摘要。')
            if data.get("published") and "year" not in data:
                old["year"] = ""
            data = {**old, **data}
        paper = Paper.model_validate(data).model_dump()
        journal.validate(old, paper, cover)
        if pid and db.execute('''SELECT 1 FROM docs d JOIN evidence e ON e.did=d.id
                WHERE d.pid=? AND d.part='abstract' AND json_extract(d.blocks,'$[0].en') IS NOT ?''',
                (pid, paper['abstract'])).fetchone():
            raise HTTPException(409, '摘要已有证据卡，请先核对并移除相关卡片再修改摘要。')
        args = (
            dump(paper),
            " ".join(paper["title"].casefold().split()),
            paper["doi"].casefold() or None,
        )
        try:
            if pid:
                db.execute(
                    "UPDATE papers SET meta=?, normalized=?, doi=? WHERE id=?",
                    (*args, pid),
                )
            else:
                pid = uid()
                db.execute(
                    "INSERT INTO papers(meta,normalized,doi,id,created) VALUES(?,?,?,?,?)",
                    (*args, pid, time.time()),
                )
        except sqlite3.IntegrityError as exc:
            if db.execute(
                "SELECT 1 FROM trashed_papers WHERE normalized=? OR doi=?", args[1:]
            ).fetchone():
                raise HTTPException(
                    409, "回收站中已有相同标题或 DOI，请先恢复原条目。"
                ) from exc
            raise HTTPException(
                409, "文献库中已有相同标题或 DOI，可在原条目上添加附件。"
            ) from exc
        if cover is not None:
            journal.save_cover(db, pid, cover)
        register(db, paper["collection"])
        if paper["abstract"]:
            blocks = dump(
                [
                    {
                        "id": "abstract",
                        "label": "Abstract",
                        "kind": "text",
                        "en": paper["abstract"],
                        "zh": "",
                    }
                ]
            )
            db.execute(
                "INSERT OR IGNORE INTO docs VALUES(?,?,'abstract','',?,0,NULL)",
                (uid(), pid, blocks),
            )
            db.execute(
                "DELETE FROM translations WHERE did IN (SELECT id FROM docs WHERE pid=? AND part='abstract' AND blocks<>?)",
                (pid, blocks),
            )
            db.execute(
                "UPDATE docs SET blocks=? WHERE pid=? AND part='abstract'",
                (blocks, pid),
            )
        elif not db.execute(
            "SELECT 1 FROM docs JOIN notes ON did=docs.id WHERE pid=? AND part='abstract'",
            (pid,),
        ).fetchone():
            db.execute("DELETE FROM docs WHERE pid=? AND part='abstract'", (pid,))
        return self.paper(db, pid)

    @staticmethod
    def _summary(row):
        # Older libraries lack these optional keys. Reading never rewrites a row.
        metadata = json.loads(row["meta"])
        metadata.setdefault('itemType', 'journal')
        for key in ("url", "published", "impactFactor", "impactYear", "impactSource", "citeKey", "publisher", "archive", "eprint"):
            metadata.setdefault(key, "")
        return dict(
            metadata,
            journalInfo=CATALOG.get(journal_key(metadata.get('journal', ''))) if metadata['itemType'] == 'journal' else None,
            id=row["id"],
            created=row["created"],
            opened=row["opened"],
            coverId=row['cover_id'] or '',
            coverKind=row['cover_kind'] or '',
            docs=[],
            noteCount=0,
        )

    def list_papers(self, db, *, pid=None, trash=False):
        # Hold one read snapshot for metadata and document counts. No raw files,
        # extracted text or note bodies need to be loaded for these summaries.
        if not db.in_transaction:
            db.execute("BEGIN")
        source = "active_papers"
        cols = "p.id,p.meta,p.created,p.opened,c.id AS cover_id,c.kind AS cover_kind"
        order = "p.opened DESC,p.created DESC"
        if trash:
            source = "trashed_papers"
            cols += ",p.deleted"
            order = "p.deleted DESC"
        where = "WHERE p.id=?" if pid is not None else ""
        args = (pid,) if pid is not None else ()
        papers = {}
        for row in db.execute(
            f"SELECT {cols} FROM {source} p LEFT JOIN paper_covers c ON c.pid=p.id {where} ORDER BY {order}", args
        ):
            paper = self._summary(row)
            if trash:
                paper["deleted"] = row["deleted"]
            papers[row["id"]] = paper
        for doc in db.execute(
            f"""SELECT d.pid,d.id,d.part,d.filename,d.pages,count(n.did) AS notes,
                       coalesce(e.label,'') AS label,coalesce(e.source,'') AS source,e.created AS added
                FROM {source} p JOIN docs d ON d.pid=p.id
                LEFT JOIN doc_editions e ON e.did=d.id
                LEFT JOIN notes n ON n.did=d.id {where}
                GROUP BY d.id
                ORDER BY d.pid,CASE WHEN d.part='main' THEN 0 WHEN d.part LIKE 'version:%' THEN 1
                    WHEN d.part='supp' OR d.part LIKE 'supp:%' THEN 2 ELSE 3 END,e.created,d.part""",
            args,
        ):
            paper = papers[doc["pid"]]
            entry = {key: doc[key] for key in ("id", "filename", "pages", "label", "source", "added")}
            entry["part"] = doc["part"].partition(":")[0]
            paper["docs"].append(entry)
            paper["noteCount"] += doc["notes"]
        return list(papers.values())

    def paper(self, db, pid):
        papers = self.list_papers(db, pid=pid) if pid is not None else []
        if not papers:
            raise HTTPException(404, "找不到这篇文献")
        return papers[0]
