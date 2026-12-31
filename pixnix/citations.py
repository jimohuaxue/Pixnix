"""Local, input-ordered references for Pixnix and Microsoft Word."""

import re
from bisect import bisect_right
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from citeproc import (
    Citation,
    CitationItem,
    CitationStylesBibliography,
    CitationStylesStyle,
    formatter,
)
from citeproc.source.json import CiteProcJSON
from citeproc_styles import get_style_filepath
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from docx.text.paragraph import Paragraph

from .publications import KINDS, THESIS

STYLES = {
    "ieee": "IEEE",
    "apa": "APA 第 7 版",
    "gb7714": "GB/T 7714—2015（顺序编码）",
    "china-national-standard-gb-t-7714-2015-author-date": "GB/T 7714—2015（著者-出版年）",
    "china-national-standard-gb-t-7714-2025-numeric": "GB/T 7714—2025（顺序编码）",
    "china-national-standard-gb-t-7714-2025-author-date": "GB/T 7714—2025（著者-出版年）",
    "nature": "Nature",
    "science": "Science",
    "optica": "Optica",
    "optics-express": "Optics Express",
    "optics-letters": "Optics Letters",
    "spie-journals": "SPIE 期刊",
    "american-physics-society": "APS · Physical Review",
    "association-for-computing-machinery": "ACM",
    "american-chemical-society": "ACS",
    "elsevier-with-titles": "Elsevier（顺序编码，含题名）",
    "nlm-citation-sequence": "Vancouver · NLM（顺序编码）",
    "harvard-cite-them-right": "Harvard · Cite Them Right",
    "chicago-author-date": "Chicago 第 18 版（作者-年份）",
    "modern-language-association": "MLA 第 9 版",
    "plain": "简明列表",
}
_GB_STYLE = "china-national-standard-gb-t-7714-2015-numeric"
_SUPERSCRIPT = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")
_TOKEN = re.compile(r"\[\[(?:cite:([^\[\]\x00]*)|bibliography)\]\]")
_XML_INVALID = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_MIB = 1024 * 1024


def style_path(key: str) -> Path:
    """Resolve a known preset or an ID checked against the offline catalog."""
    return Path(get_style_filepath(_GB_STYLE if key == "gb7714" else key))


def _fields(paper: dict) -> dict:
    if not isinstance(paper, dict):
        raise ValueError("文献信息格式错误")  # noqa: TRY004 - public validation contract
    values = {
        k: " ".join(str(paper.get(k) or "").split())
        for k in (
            "title",
            "authors",
            "year",
            "journal",
            "volume",
            "issue",
            "pages",
            "doi",
            "url",
            "published",
            "itemType", "publisher", "archive", "eprint",
        )
    }
    if any(_XML_INVALID.search(v) for v in values.values()):
        raise ValueError("文献信息包含 Word 不支持的控制字符，请检查题名等字段")
    values["title"] = values["title"] or "无题名"
    values["doi"] = re.sub(
        r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)",
        "",
        values["doi"],
        flags=re.IGNORECASE,
    )
    return values


def _plain(p: dict) -> str:
    volume = p["volume"] + (f"({p['issue']})" if p["issue"] else "")
    doi = f"https://doi.org/{p['doi']}" if p["doi"] else ""
    parts = [p["authors"], p["title"], p["journal"], p["year"], volume, p["pages"], doi]
    return " · ".join(filter(None, parts))


def _name(author: str) -> dict:
    if "," in author:
        family, given = author.split(",", 1)
    else:
        given, _, family = author.rpartition(" ")
    name = {"family": family.strip()}
    if given.strip():
        name["given"] = given.strip()
    return name


def _record(paper: dict, key: str) -> dict:
    kind = paper.get('itemType') or 'journal'
    record = {"id": key, "type": KINDS[kind].csl, "title": paper["title"]}
    if kind in THESIS:
        record['genre'] = THESIS[kind]
    if kind == 'preprint':
        record['genre'] = 'Preprint'
        if paper.get('eprint'):
            record['archive_location'] = paper['eprint']
            record['number'] = paper['eprint']
        if paper.get('archive'):
            record['archive'] = paper['archive']
    if paper.get('publisher'):
        record['publisher'] = paper['publisher']
    for field, variable in [
        ("journal", "container-title"),
        ("volume", "volume"),
        ("issue", "issue"),
        ("pages", "page"),
        ("doi", "DOI"),
    ]:
        if paper.get(field):
            record[variable] = paper[field]
    authors = [
        _name(s.strip()) for s in re.split("[;；]", paper["authors"]) if s.strip()
    ]
    if authors:
        record["author"] = authors
    if re.fullmatch(r"[0-9]{4}(-[0-9]{2}){0,2}", paper["published"]):
        record["issued"] = {
            "date-parts": [[int(n) for n in paper["published"].split("-")]]
        }
    elif re.fullmatch(r"[0-9]{4}", paper["year"]):
        record["issued"] = {"date-parts": [[int(paper["year"])]]}
    return record


def _entry(text: str, record: dict, style: str, aligned: bool) -> str:
    # Plain text loses the gap between the label and the second column.
    if aligned:
        text = re.sub(r"^(\[\d+\]|\(\d+\)|\d+\.)\s*", r"\1 ", text)
    if "author" not in record:
        # citeproc can repeat a substitute title in its regular position.
        if style == "apa":
            text = re.sub(r"^(.+?[.!?]) (\([^)]+\)\.) \1(?= |$)", r"\1 \2", text)
        elif style in ("chicago-author-date", "modern-language-association"):
            text = re.sub(
                r"^(.+?\.)( (?:\d{4}[a-z]?\.|n\.d\.))? \1(?= |$)", r"\1\2", text
            )
        elif style == "optics-letters" and "container-title" not in record:
            # The abbreviated journal style otherwise gives only a number and year.
            text = text.replace(". ", ". " + record["title"] + ", ", 1)
    return text.strip()


def format_refs(papers: list[dict], style: str, *, csl=None, include_url=False) -> dict:
    """Return parallel plain-text arrays. Never sort or accept a CSL path."""
    if not isinstance(style, str) or (style not in STYLES and not csl):
        raise ValueError("不支持的引用样式")
    if not papers:
        return {"entries": [], "inline": []}
    fields = [_fields(p) for p in papers]
    if style == "plain":
        inline = [f"[{n}]" for n in range(1, len(papers) + 1)]
        result = {
            "entries": [f"{i} {_plain(p)}" for i, p in zip(inline, fields)],
            "inline": inline,
        }
    else:
        try:
            result = _csl_refs(fields, style, csl)
        except Exception as exc:
            raise ValueError("无法生成引用，请检查文献元数据和本地 CSL 样式") from exc
    for i, field in enumerate(fields):
        url = field["url"]
        entry = result["entries"][i]
        if (
            (include_url or not field["pages"])
            and url.startswith(("https://", "http://"))
            and url not in entry
            and not (
                field["doi"] and field["doi"] in entry and url.endswith(field["doi"])
            )
        ):
            result["entries"][i] = entry + " " + url
    return result


def _bibliography(bib, records):
    # Use a single numbering registry for bilingual CSL-M styles with an English
    # layout and a default Chinese fallback.
    root = bib.style.root
    layouts = root.bibliography.findall("{*}layout")
    if (not root.get("default-locale", "").startswith("zh") or len(layouts) != 2
            or layouts[0].get("locale") != "en" or layouts[1].get("locale")):
        return bib.bibliography()
    # Pixnix has no language field; infer it from the article title.
    english = [not re.search(r"[\u3400-\u9fff]", r["title"]) for r in records]
    entries = [None] * len(records)
    for is_en, layout, locale in [
        (False, layouts[1], "zh-CN"),
        (True, layouts[0], "en-US"),
    ]:
        indices = [i for i, flag in enumerate(english) if flag == is_en]
        if indices:
            root.set_locale_list(locale, validate=False)
            values = layout.render_bibliography([bib.items[i] for i in indices])
            for i, value in zip(indices, values, strict=True):
                entries[i] = value
    return entries


def _csl_refs(fields: list[dict], style: str, source=None) -> dict:
    # Per-call instances: registration and disambiguation are stateful.
    records = [_record(p, str(i)) for i, p in enumerate(fields)]
    path = BytesIO(source) if source else style_path(style)
    csl = CitationStylesStyle(path, validate=False)
    # Use the document's own ID for editor previews and re-imported styles too.
    style_id = csl.root.findtext("{*}info/{*}id", "").rsplit("/", 1)[-1]
    if style_id.startswith("china-national-standard-gb-t-7714-"):
        # citeproc suppresses literal-only [J] groups for print articles.
        for marker in csl.root.findall(".//{*}text[@macro]"):
            if marker.get("macro") in ("type-id", "entry-type-id"):
                del marker.attrib["macro"]
                marker.set("variable", "genre")
        for record in records:
            record["genre"] = next(k.marker for k in KINDS.values() if k.csl == record["type"])
    bib = CitationStylesBibliography(csl, CiteProcJSON(records), formatter.plain)
    citations = [Citation([CitationItem(r["id"])]) for r in records]
    for citation in citations:
        bib.register(citation)
    inline = [str(bib.cite(citation, None)).strip() for citation in citations]
    if csl.root.citation.layout.get("vertical-align") == "sup":
        inline = [s.translate(_SUPERSCRIPT) if s.isdecimal() else s for s in inline]
    aligned = bool(csl.root.bibliography.get("second-field-align"))
    rendered = _bibliography(bib, records)
    entries = [
        _entry(str(s), r, style_id, aligned)
        for s, r in zip(rendered, records, strict=True)
    ]
    return {"entries": entries, "inline": inline}


def _hanging(paragraph):
    fmt = paragraph.paragraph_format
    fmt.left_indent = Cm(1.27)
    fmt.first_line_indent = Cm(-1.27)
    fmt.space_after = Pt(6)


def _open_docx(source: bytes):
    if len(source) > 32 * _MIB:
        raise ValueError("Word 文档过大，限 32 MiB")
    try:
        with ZipFile(BytesIO(source)) as package:
            parts = package.infolist()
            names = set(package.namelist())
            if len(parts) > 2048 or sum(p.file_size for p in parts) > 128 * _MIB:
                raise OverflowError("DOCX size")
            if len(names) != len(parts) or any(
                p.flag_bits & 1
                or p.compress_type not in (ZIP_DEFLATED, ZIP_STORED)
                or p.filename.lower().endswith("vbaproject.bin")
                for p in parts
            ):
                raise BadZipFile("parts")
            if not {"[Content_Types].xml", "_rels/.rels", "word/document.xml"} <= names:
                raise BadZipFile("type")
            if package.testzip() is not None:
                raise BadZipFile("crc")
        doc = Document(BytesIO(source))
        if doc.element.body is None or doc.element.getroottree().docinfo.doctype:
            raise BadZipFile("body")
        return doc
    except OverflowError as exc:
        raise ValueError("DOCX 解压后过大，限 128 MiB、2048 个文件") from exc
    except Exception as exc:
        # Different ZIP, XML and OPC readers expose different exception types.
        raise ValueError(
            "无法读取文档，请使用完整、未加密且不含宏的 DOCX 文件"
        ) from exc


def _replace(nodes, starts, match, value):
    """Change only affected w:t nodes; run.text would destroy inline drawings."""
    a = bisect_right(starts, match.start()) - 1
    b = bisect_right(starts, match.end() - 1) - 1
    prefix = nodes[a].text[: match.start() - starts[a]]
    suffix = nodes[b].text[match.end() - starts[b] :]
    if a != b:
        for node in nodes[a + 1 : b]:
            node.text = ""
        nodes[b].text = suffix
        nodes[b].set(qn("xml:space"), "preserve")
        suffix = ""
    node = nodes[a]
    for i, line in enumerate((prefix + value + suffix).split("\n")):
        if i:
            br = OxmlElement("w:br")
            node.addnext(br)
            node = OxmlElement("w:t")
            br.addnext(node)
        node.text = line
        node.set(qn("xml:space"), "preserve")


def _fill(doc, inline: dict, entries: list[str]) -> bool:
    has_bibliography = False
    budget = 8 * _MIB - sum(map(len, entries))
    for p in doc.element.body.iter(qn("w:p")):  # includes nested table cells
        nodes, starts, chunks = [], [], []
        offset = 0
        for child in p.xpath("./w:r/* | ./w:hyperlink/w:r/*"):
            if child.tag == qn("w:rPr"):
                continue
            if child.tag == qn("w:t"):
                if not child.text:
                    continue
                nodes.append(child)
                starts.append(offset)
                chunks.append(child.text)
            else:
                chunks.append("\x00")  # don't match across a break, drawing or field
            offset += len(chunks[-1])
        text = "".join(chunks)
        # Work backwards so original offsets to the left stay valid.
        for match in reversed(list(_TOKEN.finditer(text))):
            pid = match.group(1)
            if pid is not None:
                if pid not in inline:
                    raise ValueError(f"引用占位符中的文献未选中或不存在：{pid[:64]}")
                value = inline[pid]
                budget -= len(value)
                if budget < 0:
                    raise ValueError("引用内容过大，请分批导出")
            else:
                if has_bibliography:
                    raise ValueError("文档中只能有一个 [[bibliography]] 占位符")
                has_bibliography = True
                if text.strip() == match.group():
                    paragraph = Paragraph(p, doc)
                    for entry in entries[:-1]:
                        _hanging(paragraph.insert_paragraph_before(entry))
                    _hanging(paragraph)
                    value = entries[-1]
                else:
                    value = "\n".join(entries)
            _replace(nodes, starts, match, value)
    return has_bibliography


def make_docx(
    papers: list[dict],
    style: str,
    source: bytes | None = None,
    *,
    aliases: dict[str, str] | None = None,
    csl=None,
    include_url=False,
) -> bytes:
    """Build a bibliography in memory; never modify a file in place."""
    if not papers:
        raise ValueError("请至少选择一篇文献")
    doc = Document() if source is None else _open_docx(source)
    refs = format_refs(papers, style, csl=csl, include_url=include_url)
    entries = refs["entries"]
    if sum(map(len, entries)) > 8 * _MIB:
        raise ValueError("参考文献内容过大，请分批导出")
    has_list = False
    if source is not None:
        inline = {p.get("id"): label for p, label in zip(papers, refs["inline"])}
        if not all(inline) or len(inline) != len(papers):
            raise ValueError("文献 ID 缺失或重复")
        for old, current in (aliases or {}).items():
            if current in inline:
                inline[old] = inline[current]
        has_list = _fill(doc, inline, entries)
    if not has_list:
        if "Heading 1" in doc.styles:
            doc.add_heading("参考文献", level=1)
        else:
            doc.add_paragraph().add_run("参考文献").bold = True
        for entry in entries:
            _hanging(doc.add_paragraph(entry))
    output = BytesIO()
    doc.save(output)
    return output.getvalue()
