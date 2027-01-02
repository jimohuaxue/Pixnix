import hashlib
import io
import sqlite3
import threading
import time
from pathlib import Path
from typing import Annotated
from urllib.parse import quote, urlsplit
from zipfile import BadZipFile, ZipFile

from fastapi import File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field

from . import ebooks
from .store import dump, uid

parser_lock = threading.Lock()


def attach(db, pid, part, filename, raw, doc, images=None):
    did = uid()
    if not doc.get("blocks"):
        raise ValueError("未能提取文字，请检查文件或先使用 OCR。")
    digest = hashlib.sha256(raw).hexdigest() if raw else None
    if (
        digest and part in ("main", "version") and filename.lower().endswith(".pdf")
        and db.execute("SELECT 1 FROM doc_hashes WHERE digest=?", (digest,)).fetchone()
    ):
        raise HTTPException(409, "相同 PDF 已在文献库或回收站内。")
    if digest and part in ('main', 'version', 'supp') and db.execute(
        'SELECT 1 FROM doc_hashes h JOIN docs d ON h.did=d.id WHERE h.digest=? AND d.pid=?',
        (digest, pid),
    ).fetchone():
        raise HTTPException(409, '本篇已有相同文件，不会重复保存。')
    # Existing main, supp, revision and abstract slots remain untouched.
    if part == 'version' or (part == 'supp' and db.execute(
        "SELECT 1 FROM docs WHERE pid=? AND part='supp'", (pid,)
    ).fetchone()):
        part = f'{part}:{did}'
    try:
        db.execute(
            "INSERT INTO docs VALUES(?,?,?,?,?,?,?)",
            (did, pid, part, filename, dump(doc["blocks"]), doc.get("pages", 0), raw),
        )
    except sqlite3.IntegrityError:
        raise HTTPException(409, "已有同类附件，不会覆盖原文件与批注。") from None
    if digest:
        db.execute("INSERT INTO doc_hashes(did,digest) VALUES(?,?)", (did, digest))
    for img in {b.get("img") for b in doc["blocks"]}:
        if img and images and img in images:
            db.execute("INSERT INTO assets VALUES(?,?,?)", (did, img, images[img]))
    return did


def content(f, limit=95):
    raw = f.file.read(limit * 1024 * 1024 + 1)
    if not 0 < len(raw) <= limit * 1024 * 1024:
        raise ValueError(f"请上传不超过 {limit} MB 的非空文件")
    if Path(f.filename or "").suffix.lower() == ".docx":
        try:
            with ZipFile(io.BytesIO(raw)) as z:
                if (
                    len(z.infolist()) > 5000
                    or sum(r.file_size for r in z.infolist()) > 200 * 1024 * 1024
                ):
                    raise ValueError("Word 文档解压后过大")
        except BadZipFile:
            raise ValueError("不是有效的 docx 文件") from None
    return raw


def download(raw, name, mime="application/octet-stream"):
    return Response(
        raw,
        media_type=mime,
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''"
            + quote(name, safe="")
        },
    )


class Primary(BaseModel):
    doc: str
    expected: str


def verify_source(source):
    if not source:
        return
    try:
        url = urlsplit(source)
        if (url.scheme in ('https','http') and url.hostname and url.username is None
                and url.port != 0 and not any(c.isspace() or c == chr(92) for c in source)):
            return
    except ValueError:
        pass
    raise ValueError('来源需为不含账号的 HTTP 或 HTTPS 网址。')


class Selection(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=2000)
    style: str = ""


def render_page(raw, number, scale=1800):
    import pymupdf

    try:
        with parser_lock, pymupdf.open(stream=raw, filetype='pdf') as pdf:
            if not 1 <= number <= len(pdf):
                raise ValueError
            page = pdf[number - 1]
            # Match the original page preview's MediaBox, including rotation.
            media = page.mediabox
            page.set_cropbox(pymupdf.Rect(media.x0, 0, media.x1, media.height))
            ratio = scale / max(page.rect.width, page.rect.height)
            return page.get_pixmap(matrix=pymupdf.Matrix(ratio, ratio)).tobytes('png')
    except (ValueError, RuntimeError, ZeroDivisionError, pymupdf.FileDataError):
        raise ValueError("不能预览，请直接打开 PDF 文件") from None


def parse_file(raw, name):
    from .extract import extract_document

    try:
        with parser_lock:
            if Path(name).suffix.lower() in ebooks.SUFFIXES:
                return ebooks.extract_book(raw, name)
            return extract_document(raw, name)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("解析失败，请检查文件是否损坏或有密码。") from exc


def routes(app, shelf):
    from . import intake, merges, projects

    intake.routes(app, shelf)
    merges.routes(app, shelf)

    @app.post("/api/papers/{pid}/primary")
    def primary(pid: str, item: Primary):
        with shelf.db(True) as db:
            paper = shelf.paper(db, pid)
            slots = {d['id']: d['part'] for d in paper['docs']}
            if slots.get(item.expected) != 'main' or slots.get(item.doc) != 'version':
                intake.conflict('正文版本已变化，请刷新后核对。')
            if 'revision' in slots.values() or db.execute(
                'SELECT 1 FROM library_merges WHERE target=?', (pid,)
            ).fetchone():
                intake.conflict('历史校订稿或合并中的文献不能切换默认版本。')
            merges.idle(db, pid, pid)
            # The bytes, anchors and dependent rows never move between document IDs.
            db.execute("UPDATE docs SET part='version:'||id WHERE id=?", (item.expected,))
            db.execute("UPDATE docs SET part='main' WHERE id=?", (item.doc,))
            return shelf.paper(db, pid)

    @app.post("/api/files")
    def upload(
        file: Annotated[UploadFile, File()],
        pid: str = Form(""),
        part: str = Form("main"),
        expectedMain: str = Form(""),
        label: str = Form("", max_length=100),
        source: str = Form("", max_length=2048),
        project: str = Form(""),
        collection: str = Form(""),
        bookCollection: str = Form(""),
        tags: Annotated[list[str] | None, Form()] = None,
    ):
        name = Path(file.filename or "").name
        if part not in ("main", "supp", "version") or (part != "main" and not pid):
            raise ValueError("请为版本或补充材料指定文献")
        if Path(name).suffix.lower() not in (
            ".pdf",
            ".docx",
            ".md",
            ".txt",
            ".html",
            ".htm",
            *ebooks.SUFFIXES,
        ):
            raise ValueError("仅接受 PDF、DOCX、Markdown、TXT、HTML、EPUB（含 EQUB）、MOBI 或 CBZ")
        verify_source(source.strip())
        if label.strip() and not label.strip().isprintable():
            raise ValueError('版本名不能包含控制字符。')
        raw = content(file)
        doc = parse_file(raw, name)
        existing = bool(pid)
        book = Path(name).suffix.lower() in ebooks.SUFFIXES
        with shelf.db(True) as db:
            if not pid:
                pid = shelf.save(
                    db,
                    {
                        "title": doc.get("title") or Path(name).stem,
                        "itemType": doc.get("itemType", "journal"),
                        "publisher": doc.get("publisher", ""),
                        "published": doc.get("published", ""),
                        "authors": doc.get("authors") or "",
                        "doi": doc.get("doi") or "",
                        "collection": "" if book else collection,
                        "bookCollection": (bookCollection or collection) if book else "",
                        "tags": tags or [],
                    },
                )["id"]
            else:
                paper = shelf.paper(db, pid)
                if part == 'version':
                    main = next((d['id'] for d in paper['docs'] if d['part'] == 'main'), None)
                    if not main or (expectedMain and expectedMain != main):
                        intake.conflict('正文不存在或版本已变化，请刷新后核对。')
                    if db.execute('SELECT 1 FROM library_merges WHERE target=?', (pid,)).fetchone():
                        intake.conflict('添加其他版本前请先撤销合并。')
                    intake.check_identity(db, paper, doc)
            if part == 'main' and name.lower().endswith('.pdf') and existing:
                did = intake.associate(db, paper, name, raw, doc)
            else:
                did = attach(db, pid, part, name, raw, doc, doc.get("images"))
            if existing and book and part == 'main' and paper.get('collection'):
                db.execute("""UPDATE papers SET meta=json_set(meta,'$.bookCollection',?,'$.collection','')
                              WHERE id=?""", (paper.get('bookCollection') or paper['collection'], pid))
            if label or source or part in ('version', 'supp'):
                db.execute('INSERT INTO doc_editions VALUES(?,?,?,?)',
                           (did, label.strip(), source.strip(), time.time()))
            projects.on_import(db, project, [pid])
            return shelf.paper(db, pid)

    @app.get("/api/docs/{did}/file")
    def original(did: str):
        with shelf.db() as db:
            d = db.execute(
                "SELECT filename,raw FROM active_docs WHERE id=?", (did,)
            ).fetchone()
            if not d or not d["filename"]:
                raise HTTPException(404, "未附原始文件")
            if d["filename"].lower().endswith(".pdf") and b"%PDF-" in d["raw"][:1024]:
                return Response(d["raw"], media_type="application/pdf")
            return download(d["raw"], d["filename"])

    @app.get("/api/docs/{did}/book-cover")
    def book_cover(did: str):
        with parser_lock, shelf.db() as db:
            db.execute('BEGIN')
            doc = db.execute('''SELECT d.rowid,d.filename,length(d.raw) FROM docs d
                JOIN active_papers p ON p.id=d.pid WHERE d.id=?''', (did,)).fetchone()
            if not doc:
                raise HTTPException(404, '未找到附件')
            rowid, filename, size = doc
            suffix = Path(filename or '').suffix.lower()
            if suffix not in ebooks.SUFFIXES:
                return Response(status_code=204)
            if suffix != '.cbz' and size and size <= 95 * 1024 * 1024:
                with db.blobopen('docs', 'raw', rowid, readonly=True) as raw:
                    preview = ebooks.book_cover(raw, suffix)
                if preview:
                    return Response(preview, media_type='image/jpeg')
            # Modern books number assets in reading order. Only inspect blocks for
            # legacy names, and never parse the text of a book with no assets.
            asset = db.execute('''SELECT data FROM assets WHERE did=? AND name GLOB 'img-1.*'
                AND length(data)<=? LIMIT 1''', (did, ebooks.MAX_IMAGE)).fetchone()
            if not asset and db.execute('SELECT 1 FROM assets WHERE did=? LIMIT 1', (did,)).fetchone():
                asset = db.execute('''SELECT data FROM assets WHERE did=? AND length(data)<=? AND name=(
                    SELECT json_extract(b.value,'$.img') FROM docs d, json_each(d.blocks) b
                    WHERE d.id=? AND json_valid(d.blocks) AND b.type='object'
                    AND json_extract(b.value,'$.img') IS NOT NULL LIMIT 1)''', (did, ebooks.MAX_IMAGE, did)).fetchone()
            if asset and (preview := ebooks.book_cover(asset[0])):
                return Response(preview, media_type='image/jpeg')
            return Response(status_code=204)

    @app.get("/api/docs/{did}/image/{name}")
    def image(did: str, name: str):
        with shelf.db() as db:
            img = db.execute(
                "SELECT data FROM assets JOIN active_docs ON id=did WHERE did=? AND name=?", (did, name)
            ).fetchone()
            if not img:
                raise HTTPException(404, "未找到图片")
            mime = {'.jpg': 'image/jpeg', '.gif': 'image/gif', '.webp': 'image/webp'}
            return Response(img[0], media_type=mime.get(Path(name).suffix.lower(), 'image/png'))

    @app.get("/api/docs/{did}/page/{number}")
    def render(did: str, number: int):
        with shelf.db() as db:
            d = db.execute(
                "SELECT pages,raw,filename FROM active_docs WHERE id=?", (did,)
            ).fetchone()
            if (
                not d
                or not d["filename"].lower().endswith(".pdf")
                or not 1 <= number <= d["pages"]
            ):
                raise HTTPException(404, "找不到该页")
        return Response(render_page(d["raw"], number), media_type="image/png")

    @app.post("/api/import")
    def records(
        file: Annotated[UploadFile, File()],
        project: str = Form(""),
        collection: str = Form(""),
        tags: Annotated[list[str] | None, Form()] = None,
    ):
        from .discovery import import_records

        fmt = Path(file.filename).suffix[1:].lower()
        papers = import_records(content(file, 10).decode("utf-8-sig"), fmt)
        if not papers:
            raise ValueError("没有可导入的条目")
        added = []
        suggestions = []
        with shelf.db(True) as db:
            for p in papers:
                try:
                    added.append(
                        shelf.save(
                            db,
                            dict(
                                p,
                                collection=collection,
                                tags=p.get("tags", []) + (tags or []),
                            ),
                        )["id"]
                    )
                except HTTPException as err:
                    if err.status_code != 409:
                        raise
                    if offer := intake.missing_fields(db, p):
                        suggestions.append(offer)
            projects.on_import(db, project, added)
        return {"ids": added, "skipped": len(papers) - len(added), "suggestions": suggestions}

    @app.post("/api/discover")
    def discover(data: dict):
        from .discovery import related, search

        if data.get("pid"):
            with shelf.db() as db:
                p = shelf.paper(db, data["pid"])
            return related(p["doi"], p["title"])
        q = str(data.get("query", "")).strip()
        if not q or len(q) > 1000:
            raise ValueError("请输入 DOI 或关键词")
        return search(q)

    def selected(ids):
        with shelf.db() as db:
            db.execute('BEGIN')
            aliases = merges.aliases(db)
            ordered = [aliases.get(pid, pid) for pid in dict.fromkeys(ids)]
            papers = [shelf.paper(db, pid) for pid in dict.fromkeys(ordered)]
            return papers, ordered, aliases

    @app.post("/api/citations")
    def cite(item: Selection):
        from .citations import format_refs
        from .styles import resolve

        papers, ordered, _ = selected(item.ids)
        result = format_refs(papers, **resolve(shelf, item.style))
        if len(ordered) > len(papers):
            labels = dict(zip(dict.fromkeys(ordered), result['inline'], strict=True))
            result.update(inline=[labels[pid] for pid in ordered], canonical=ordered)
        return result

    @app.post("/api/export/{fmt}")
    def export(fmt: str, item: Selection):
        from .discovery import export_records

        if fmt not in ("bib", "ris"):
            raise ValueError("未知格式")
        papers, _, _ = selected(item.ids)
        return download(export_records(papers, fmt), "Pixnix." + fmt)

    @app.post("/api/word")
    def word(
        ids: str = Form(),
        style: str = Form(""),
        file: Annotated[UploadFile | None, File()] = None,
    ):
        from .citations import make_docx
        from .styles import resolve

        if file and not file.filename.lower().endswith(".docx"):
            raise ValueError("请选择 docx 文件")
        item = Selection(ids=ids.split(","), style=style)
        papers, _, aliases = selected(item.ids)
        result = make_docx(
            papers,
            aliases=aliases,
            source=content(file, 45) if file else None,
            **resolve(shelf, style),
        )
        return download(
            result,
            "Pixnix-References.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
