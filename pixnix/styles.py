"""Local, per-library CSL manager. Only bundled IDs or validated XML are used."""

from functools import lru_cache
from hashlib import sha256
from pathlib import Path

import citeproc_styles
from fastapi import Query
from lxml import etree
from pydantic import BaseModel, Field

from .citations import _GB_STYLE, STYLES, format_refs, style_path
from .preferences import read

NS = "{http://purl.org/net/xbiblio/csl}"


class Style(BaseModel):
    id: str = Field("", max_length=180)
    source: str = Field("", max_length=524288)
    pid: str = ""
    includeUrl: bool = False


def parse(raw):
    try:
        root = etree.fromstring(
            raw,
            etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False),
        )
    except etree.XMLSyntaxError as exc:
        raise ValueError(f"CSL 文件无法解析，请检查第 {exc.lineno} 行。") from exc
    if root.tag != NS + "style" or root.getroottree().docinfo.doctype:
        raise ValueError("请选择不含 DTD 的 CSL 样式文件。")
    return root


def details(key, root):
    return {
        "id": key,
        "title": (root.findtext(f"{NS}info/{NS}title") or key).strip(),
        "updated": (root.findtext(f"{NS}info/{NS}updated") or "")[:10],
    }


@lru_cache(maxsize=1)
def catalog():
    directory = Path(citeproc_styles.__file__).parent / "styles"
    items = {}
    for folder in (directory, directory / "dependent"):
        for f in folder.glob("*.csl"):
            if f.stem not in items:
                items[f.stem] = details(f.stem, parse(f.read_bytes()))
    return items


def source(key):
    if key == "plain":
        raise ValueError("简明列表不是 CSL 样式。")
    if key not in STYLES and key not in catalog():
        raise ValueError("样式不存在。")
    try:
        return style_path(key).read_bytes()
    except (
        OSError,
        citeproc_styles.StyleNotFoundError,
        citeproc_styles.StyleDependencyError,
    ) as exc:
        raise ValueError("样式缺少可用的独立父样式。") from exc


def validate(raw):
    root = parse(raw)
    if root.find(NS + "citation") is None or root.find(NS + "bibliography") is None:
        raise ValueError(
            "请导入包含引注和书目的独立 CSL 文件。依赖样式可通过「获取更多样式」添加。"
        )
    # Re-serialize parsed XML: never interpret filenames or URLs as CSL input.
    return etree.tostring(root, encoding="UTF-8")


def installed(shelf):
    with shelf.db() as db:
        return dict(db.execute("SELECT id,title FROM citation_styles ORDER BY rowid"))


def resolve(shelf, key):
    prefs = read(shelf.profile)
    styles = installed(shelf)
    if not key:
        key = prefs.style if prefs.style in styles else next(iter(styles))
    if key not in styles:
        raise ValueError("请先在「设置 → 引用」中添加此样式。")
    raw = None
    if key not in STYLES:
        with shelf.db() as db:
            row = db.execute(
                "SELECT xml FROM citation_styles WHERE id=?", (key,)
            ).fetchone()
        if not row:
            raise ValueError("样式已移除。")
        raw = validate(row[0]) if row[0] else source(key)
    return {"style": key, "csl": raw, "include_url": prefs.includeUrl}


def routes(app, shelf):
    def defaults(db, seen=()):
        for key, title in STYLES.items():
            if key in seen:
                continue
            date = details(key, parse(source(key)))["updated"] if key != "plain" else ""
            db.execute(
                "INSERT OR IGNORE INTO citation_styles VALUES(?,?,?,NULL)",
                (key, title, date),
            )

    with shelf.db(True) as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS citation_styles(id TEXT PRIMARY KEY,title TEXT NOT NULL,updated TEXT,xml BLOB)"
        )
        # Track presets separately: removing a style must survive restarts.
        db.execute("CREATE TABLE IF NOT EXISTS citation_presets(id TEXT PRIMARY KEY)")
        seen = {r[0] for r in db.execute("SELECT id FROM citation_presets")}
        if not seen and db.execute("SELECT 1 FROM citation_styles LIMIT 1").fetchone():
            # Libraries predating tracking were already offered these five.
            seen = {"ieee", "apa", "gb7714", "nature", "plain"}
        defaults(db, seen)
        db.executemany(
            "INSERT OR IGNORE INTO citation_presets VALUES(?)", ((k,) for k in STYLES)
        )

    @app.get("/api/styles")
    def choices():
        return installed(shelf)

    @app.get("/api/styles/installed")
    def rows():
        with shelf.db() as db:
            return [
                dict(r)
                for r in db.execute(
                    "SELECT id,title,updated FROM citation_styles ORDER BY rowid"
                )
            ]

    @app.get("/api/styles/search")
    def search(q: str = Query("", max_length=200), offset: int = Query(0, ge=0)):
        styles = catalog()
        terms = q.casefold().split()
        matches = []
        for key, item in styles.items():
            # Keep the old full catalog ID resolvable, but offer the preset
            # under its existing short ID instead of installing it twice.
            preset = "gb7714" if key == _GB_STYLE else key
            title = STYLES.get(preset, item["title"])
            text = f"{key} {preset} {item['title']} {title}".casefold()
            if all(term in text for term in terms):
                matches.append({**item, "id": preset, "title": title})
        matches.sort(key=lambda r: r["title"].casefold())
        return {
            "items": matches[offset : offset + 60],
            "count": len(styles),
            "matches": len(matches),
        }

    @app.get("/api/styles/{key}/source")
    def text(key: str):
        raw = resolve(shelf, key)["csl"] or source(key)
        return {"source": raw.decode("utf-8-sig")}

    @app.post("/api/styles/preview")
    def preview(item: Style):
        if item.pid:
            with shelf.db() as db:
                paper = shelf.paper(db, item.pid)
        else:
            paper = {
                "title": "示例论文 · Optical circuits",
                "authors": "Lin Wu",
                "journal": "Example Journal",
                "year": "2025",
                "pages": "1-8",
                "url": "https://example.org/paper",
            }
        args = (
            {"style": "preview", "csl": validate(item.source.encode())}
            if item.source
            else resolve(shelf, item.id)
        )
        args["include_url"] = item.includeUrl
        return format_refs([paper], **args)

    @app.post("/api/styles")
    def add(item: Style):
        if item.source:
            raw = validate(item.source.encode())
            key = "user-" + sha256(raw).hexdigest()[:24]
            info = details(key, parse(raw))
        else:
            key = item.id
            if key in STYLES:
                info = {
                    "id": key,
                    "title": STYLES[key],
                    "updated": details(key, parse(source(key)))["updated"]
                    if key != "plain"
                    else "",
                }
            elif key in catalog():
                info = catalog()[key]
            else:
                raise ValueError("未知样式。")
            raw = None
        if key not in STYLES:
            test = format_refs(
                [
                    {
                        "title": "Example",
                        "year": "2026",
                        "authors": "Ling Wang",
                        "journal": "Journal",
                    }
                ],
                key,
                csl=raw or source(key),
            )
            if not test["entries"][0].strip() or not test["inline"][0].strip():
                raise ValueError("无法使用此样式生成引注和书目。")
        with shelf.db(True) as db:
            db.execute(
                "INSERT OR IGNORE INTO citation_styles VALUES(?,?,?,?)",
                (key, info["title"], info["updated"], raw),
            )
        return info

    @app.delete("/api/styles/{key}")
    def remove(key: str):
        with shelf.db(True) as db:
            db.execute("DELETE FROM citation_styles WHERE id=?", (key,))
            if not db.execute("SELECT 1 FROM citation_styles LIMIT 1").fetchone():
                raise ValueError("请至少保留一个样式。")
        return rows()

    @app.post("/api/styles/reset")
    def reset():
        with shelf.db(True) as db:
            db.execute("DELETE FROM citation_styles")
            defaults(db)
        return rows()
