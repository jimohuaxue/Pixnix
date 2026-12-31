"""Offline document extraction. All strings are plain text, never executable markup."""

import re
from collections import Counter
from dataclasses import dataclass
from html import unescape
from io import BytesIO
from itertools import groupby, pairwise, takewhile
from pathlib import Path
from zipfile import BadZipFile, ZipFile

import pymupdf
from bs4 import BeautifulSoup, NavigableString, Tag
from docx import Document
from docx.table import Table
from lxml.etree import XMLSyntaxError


def _block(key: str, kind: str, en: str, zh: str = "", **fields) -> dict:
    return dict(id=key, kind=kind, en=en, zh=zh, label=key, **fields)


def _html_tree(text: str) -> BeautifulSoup:
    tree = BeautifulSoup(text, "lxml")
    for node in tree.select(
        "script, style, noscript, iframe, object, embed, template, button, [hidden]"
    ):
        node.decompose()
    return tree


def _inline(node: Tag) -> str:
    # Join inline elements before folding whitespace: preserve [1], punctuation and TeX.
    return " ".join(node.get_text().split())


def _table(table: Tag) -> str:
    return "\n".join(
        " | ".join(
            _inline(cell) for cell in row.find_all(["td", "th"], recursive=False)
        )
        for row in table.find_all("tr")
    )


def _review_column(column: Tag) -> str:
    parts = []
    for child in column.find_all(recursive=False):
        if child.name == "ol":
            parts.extend(
                f"{i}. {_inline(li)}" for i, li in enumerate(child.find_all("li"), 1)
            )
        elif "authors-line" in child.get("class", []):
            for sup in child.find_all("sup"):
                sup.replace_with(f"[{_inline(sup)}]")
            for br in child.find_all("br"):
                br.replace_with("\n")
            parts.append(
                "\n".join(
                    " ".join(line.split())
                    for line in child.get_text().splitlines()
                    if line.strip()
                )
            )
        else:
            parts.append(_inline(child))
    return "\n\n".join(parts)


def _review_article(article: Tag, folder: Path, images: dict[str, bytes]) -> dict:
    key = article["data-id"]
    en, zh = (
        _review_column(article.select_one(".col-" + lang)) for lang in ("en", "zh")
    )
    if article.table:
        rows = _table(article.table)
        en += "\n\n" + rows
        zh += "\n\n" + rows
    if article.img:
        match = re.fullmatch(
            r"review_assets/([\w.-]+\.(?:png|jpe?g|webp))",
            article.img.get("src", ""),
            re.IGNORECASE,
        )
        if not match or folder.is_symlink() or (folder / match[1]).is_symlink():
            raise ValueError("Invalid review image path")
        name = match[1]
        images[name] = (folder / name).read_bytes()
        return _block(key, "figure", en, zh, img=name)
    return _block(key, "title" if article.select_one(".title-en") else "text", en, zh)


def _review_pane(pane: Tag, nav: dict, folder: Path, images: dict[str, bytes]) -> dict:
    if not pane or not pane.select_one(".title-en"):
        raise ValueError("Missing bilingual review pane or title")
    title = _inline(pane.select_one(".title-en"))
    byline = pane.select_one(".col-en .authors-line")
    # The author names are direct text nodes; superscripts and e-mail are elements.
    first_line = (
        takewhile(lambda node: node.name != "br", byline.children) if byline else ()
    )
    names = (
        "".join(node for node in first_line if type(node) is NavigableString)
        .partition("|")[0]
        .strip()
    )
    authors = "; ".join(re.split(r",\s*(?:and\s+)?|\s+and\s+", names))
    blocks = []
    for node in pane.select(
        ".section-hdr, .subsec-hdr, .part-banner, article.block, li.ref-item"
    ):
        if node.name == "article":
            blocks.append(_review_article(node, folder, images))
        elif node.name == "li":
            number = _inline(node.select_one(".ref-num"))
            body = node.select_one(".ref-body")
            for link in body.select("a.ref-doi[href]"):
                if link["href"].startswith(("https://", "http://")):
                    link.replace_with(link["href"])
            ref = _block(node["id"], "reference", number + " " + _inline(body))
            ref["label"] = number
            blocks.append(ref)
        else:
            key = node["id"]
            if banner := node.select_one(".part-banner-title"):
                en, _, zh = _inline(banner).partition(" · ")
                en = en.removeprefix("📑 ")
            else:
                en = _inline(node.find(["h2", "h3"]))
                zh = _inline(node.select_one(".zh-sec, .zh-sub"))
            blocks.append(
                _block(
                    key,
                    "heading",
                    en,
                    zh,
                    level=2 if node.h3 else 1,
                    nav=nav.get(key, en),
                )
            )
    if len({b["id"] for b in blocks}) != len(blocks):
        raise ValueError("Duplicate review block ID")
    return {"title": title, "authors": authors, "doi": "", "blocks": blocks, "pages": 0}


def read_review(path: Path) -> tuple[dict, dict, dict[str, bytes]]:
    """Read a local bilingual review and its adjacent review_assets, never following links."""
    tree = _html_tree(path.read_text(encoding="utf-8-sig"))
    nav = {
        a["href"][1:]: _inline(a.span)
        for a in tree.select('ul.toc a[href^="#"]')
        if a.span
    }
    images = {}
    folder = path.parent / "review_assets"
    main = _review_pane(tree.find(id="doc-view-main"), nav, folder, images)
    supp = _review_pane(tree.find(id="doc-view-supp"), nav, folder, images)
    return main, supp, images


_SECTION = re.compile(r"^(?:Note\s+)?([Ss]?\d{1,2}(?:\.\d+)*)(?:[.)、])?\s+(?=\D)")
_REFS = re.compile(
    r"(?:references|bibliography|参考文献)(?:\s*\(\d+\))?[:：]?", re.IGNORECASE
)
_HEADINGS = re.compile(
    r"abstract|introduction|background|related work|(?:materials and )?methods?|methodology|"
    r"experiments?|results(?: and discussion)?|discussion|conclusions?|acknowledg[e]?ments?|"
    r"摘要|引言|简介|背景|相关工作|方法|实验|结果|讨论|结论|致谢",
    re.IGNORECASE,
)
_REF_ITEM = re.compile(r"^(?:\[\d+\]|\d+[.)])\s*")
_DOI = re.compile(r"\b10\.[0-9]{4,9}/[-._;()/:a-z0-9]+", re.IGNORECASE)


def _heading(text: str) -> int:
    if _HEADINGS.fullmatch(text) or _REFS.fullmatch(text):
        return 1
    if (
        len(text) < 120
        and not text.endswith((".", "。", "?", "!"))
        and (section := _SECTION.match(text))
    ):
        return 2 if "." in section[1] else 1
    return 0


def _doi(text: str) -> str:
    if match := _DOI.search(text):
        value = match[0].rstrip(".;")
        if value.endswith(")") and value.count(")") > value.count("("):
            value = value[:-1]
        return value
    return ""


class _Document:
    """Block IDs follow reading order; display labels follow section numbering."""

    def __init__(self):
        self.title = self.authors = self.doi = self.section = ""
        self.pages = 0
        self.blocks = []
        self.references = False
        self.counts = Counter()

    def add(self, text: str, kind: str = "text", *, level: int = 0, page: int = 0):
        text = text.strip()
        if not text and kind != "page":
            return
        fields = {"page": page} if page else {}
        if level:
            kind = "heading"
            fields.update(
                level=min(level, 2), nav=text if len(text) <= 65 else text[:64] + "…"
            )
            number = _SECTION.match(text)
            self.section = number[1] if number else ""
            self.references = bool(_REFS.fullmatch(_SECTION.sub("", text)))
        elif kind == "title" and not self.title:
            self.title = text
        elif kind == "text" and self.references:
            kind = "reference"
        elif kind == "text" and re.match(
            r"^(?:Fig(?:ure)?\.?\s+|图\s*)S?\d+[.:：\s]", text, re.IGNORECASE
        ):
            kind = "figure"
        self.counts[kind] += 1
        n = self.counts[kind]
        key = f"ref-{n}" if kind == "reference" else f"b-{len(self.blocks) + 1}"
        block = _block(key, kind, text, **fields)
        if kind == "text":
            prefix = self.section + "." if self.section else ""
            self.counts[prefix] += 1
            block["label"] = f"{prefix}P{self.counts[prefix]}"
        else:
            block["label"] = {
                "heading": self.section or f"H{n}",
                "reference": f"[{n}]",
                "title": "Title",
                "figure": f"Fig.{n}",
                "page": f"Page {page}",
            }[kind]
        self.blocks.append(block)

    def result(self, filename: str) -> dict:
        if not self.blocks:
            raise ValueError("未提取到可阅读的内容")
        if not self.doi:
            for b in self.blocks[:8]:
                if b["kind"] == "reference" or b.get("page", 1) > 1:
                    break
                self.doi = _doi(b["en"][:1500])
                if self.doi:
                    break
        return {
            "title": self.title or Path(filename).stem,
            "authors": self.authors,
            "doi": self.doi,
            "blocks": self.blocks,
            "pages": self.pages,
        }


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = data.decode("utf-16")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("gb18030")
    if "\0" in text:
        raise ValueError("无法读取二进制文本")
    return text


def _plain_text(doc: _Document, text: str, markdown: bool):
    lines = text.strip().splitlines()
    pending = []
    fence = ""

    def flush():
        if pending:
            sep = "\n" if pending[0].startswith(("|", "```", "~~~", "$$")) else " "
            doc.add(sep.join(pending))
            pending.clear()

    for i, raw in enumerate(lines):
        line = raw.strip()
        if fence:
            pending.append(raw)
            if line.endswith(fence):
                fence = ""
                flush()
            continue
        if not line:
            flush()
        elif markdown and line.startswith(("```", "~~~", "$$")):
            flush()
            fence = "$$" if line.startswith("$$") else line[:3]
            pending.append(line)
            if line[len(fence) :].endswith(fence):
                fence = ""
                flush()
        elif markdown and (match := re.match(r"^(#{1,6})\s+(.+)", line)):
            flush()
            if len(match[1]) == 1 and not doc.blocks:
                doc.add(match[2], "title")
            else:
                doc.add(match[2], level=max(1, len(match[1]) - bool(doc.title)))
        elif doc.references and _REF_ITEM.match(line):
            flush()
            pending.append(line)
        elif level := _heading(line):
            flush()
            doc.add(line, level=level)
        elif (
            not markdown
            and i == 0
            and len(line) <= 160
            and (len(lines) == 1 or not lines[1].strip())
        ):
            doc.add(line, "title")
        else:
            if markdown and re.match(r"^[-+*]\s+", line):
                flush()
            pending.append(line)
    flush()


def _html(doc: _Document, text: str):
    tree = _html_tree(text)
    meta = {}
    for tag in tree.select("meta[name][content]"):
        meta.setdefault(tag["name"].lower(), []).append(tag["content"].strip())
    doc.title = meta.get("citation_title", [""])[0]
    doc.authors = "; ".join(meta.get("citation_author") or meta.get("author", []))
    doc.doi = _doi(meta.get("citation_doi", [""])[0])
    if tree.head:
        fallback = _inline(tree.title) if tree.title else ""
        tree.head.decompose()
    else:
        fallback = ""
    for br in tree.find_all("br"):
        br.replace_with("\n")

    def visit(parent):
        # Keep loose text next to its inline markup without emitting wrappers twice.
        pending = []

        def flush():
            doc.add(" ".join("".join(pending).split()))
            pending.clear()

        for child in parent.children:
            if isinstance(child, NavigableString):
                if type(child) is NavigableString:  # not comments, declarations, etc.
                    pending.append(child)
                continue
            name = child.name
            if name in (
                "div",
                "main",
                "section",
                "article",
                "ol",
                "ul",
                "li",
                "figure",
                "blockquote",
                "header",
                "footer",
                "aside",
                "dl",
            ):
                flush()
                visit(child)
            elif name in ("p", "dt", "dd", "figcaption", "pre", "table"):
                flush()
                if name == "table":
                    doc.add(_table(child))
                elif name == "pre":
                    doc.add(child.get_text())
                else:
                    doc.add(
                        _inline(child), "figure" if name == "figcaption" else "text"
                    )
            elif re.fullmatch("h[1-6]", name):
                flush()
                if name == "h1" and not doc.counts["title"]:
                    doc.add(_inline(child), "title")
                else:
                    doc.add(
                        _inline(child),
                        level=max(1, int(name[1]) - bool(doc.counts["title"])),
                    )
            else:
                pending.append(child.get_text())
        flush()

    visit(tree.body or tree)
    doc.title = doc.title or fallback


def _docx(doc: _Document, data: bytes):
    try:
        with ZipFile(BytesIO(data)) as archive:
            if sum(entry.file_size for entry in archive.infolist()) > 256 * 1024**2:
                raise ValueError("DOCX 解压后过大")
        word = Document(BytesIO(data))
        doc.title = word.core_properties.title.strip()
        author = word.core_properties.author.strip()
        doc.authors = "" if author == "python-docx" else author
        doc.doi = _doi(word.core_properties.identifier)
        for item in word.iter_inner_content():
            if isinstance(item, Table):
                doc.add(
                    "\n".join(
                        " | ".join(cell.text.strip() for cell in row.cells)
                        for row in item.rows
                    )
                )
                continue
            style = item.style.name if item.style else ""
            if style == "Title":
                doc.add(item.text, "title")
            elif heading := re.fullmatch(r"Heading ([1-9])", style):
                doc.add(item.text, level=int(heading[1]))
            else:
                doc.add(
                    item.text,
                    level=_heading(item.text.strip()) if not doc.references else 0,
                )
    except (
        BadZipFile,
        KeyError,
        XMLSyntaxError,
        RuntimeError,
        IndexError,
        AttributeError,
    ) as exc:
        raise ValueError("无法读取 DOCX 文件") from exc


@dataclass(slots=True)
class _Line:
    text: str
    x: float
    right: float
    y: float
    size: float
    bold: bool
    margin: str = ""


def _pdf_lines(page) -> list[_Line]:
    # Do not decode or retain embedded images in the text layer. Expand ligatures.
    flags = pymupdf.TEXTFLAGS_DICT & ~(
        pymupdf.TEXT_PRESERVE_IMAGES | pymupdf.TEXT_PRESERVE_LIGATURES
    )
    lines = []
    height = page.cropbox.height
    for block in page.get_text("dict", flags=flags)["blocks"]:
        for line in block.get("lines", []):
            spans = line["spans"]
            text = " ".join("".join(s["text"] for s in spans).split())
            if not text:
                continue
            font = max(spans, key=lambda s: len(s["text"].strip()))
            x, _, right, _ = line["bbox"]
            y = font["origin"][1]
            margin = ""
            if y < height * 0.075 or y > height * 0.925:
                if re.fullmatch(
                    r"[-–—]?\s*(?:page\s*)?\d+(?:\s*(?:/|of)\s*\d+)?\s*[-–—]?",
                    text,
                    re.IGNORECASE,
                ):
                    continue
                margin = re.sub(r"\d+", "#", text)
            lines.append(
                _Line(
                    text,
                    x,
                    right,
                    y,
                    round(font["size"], 1),
                    bool(font["flags"] & pymupdf.TEXT_FONT_BOLD),
                    margin,
                )
            )
    return sorted(lines, key=lambda line: (line.y, line.x))


def _columns(lines: list[_Line], width: float):
    """Find an aligned right column; spanning lines divide the page into bands."""
    starts = Counter(
        round(line.x / 4) * 4 for line in lines if 0.46 * width < line.x < 0.65 * width
    )
    if not starts or max(starts.values()) < 2:
        yield lines
        return
    split = starts.most_common(1)[0][0] - 4
    for wide, group in groupby(lines, key=lambda line: line.x < split < line.right):
        band = list(group)
        if wide:
            yield band
            continue
        left = [line for line in band if line.x < split]
        right = [line for line in band if line.x >= split]
        # A few centered lines in a single-column paper do not imply columns.
        if left and right and left[-1].y >= right[0].y and right[-1].y >= left[0].y:
            yield left
            yield right
        else:
            yield band


def _join_wrapped(lines: list[_Line], *, title: bool = False) -> str:
    words = []
    for line in lines:
        if words:
            prev = words[-1]
            if prev.endswith("\u00ad") or (
                re.search(r"[a-zA-Z]{2}-$", prev) and line.text[0].islower()
            ):
                words[-1] = prev[:-1]
            elif not (
                (title and prev.endswith("-") and line.text[0].isupper())
                or ("\u3000" <= prev[-1] <= "\u9fff" and "\u3000" <= line.text[0] <= "\u9fff")
            ):
                words.append(" ")
        words.append(line.text)
    return "".join(words)


def _reflow(
    doc: _Document, lines: list[_Line], body: float, page: int, title: _Line | None
):
    pending = []
    kind, level = "text", 0

    def flush():
        if pending:
            doc.add(_join_wrapped(pending), kind, level=level, page=page)
            pending.clear()

    for line in lines:
        text = line.text
        if pending:
            prev = pending[-1]
            gap = line.y - prev.y
            same_style = abs(line.size - prev.size) <= 0.5 and line.bold == prev.bold
            if kind == "title" or level:
                if (
                    same_style
                    and (prev.size > body or prev.bold)
                    and 0 < gap <= prev.size * 1.65
                    and not _heading(text)
                    and not _REF_ITEM.match(text)
                ):
                    pending.append(line)
                    continue
                flush()
        kind = "text"
        level = 0 if doc.references and _REF_ITEM.match(text) else _heading(text)
        if line is title:
            kind, level = "title", 0
        elif (
            not level
            and not doc.references
            and len(text) < 135
            and not text.endswith((".", "。"))
            and (line.size >= 1.12 * body or (line.bold and line.size >= body))
        ):
            level = 1 if line.size >= 1.25 * body else 2
        # Plot labels and equation fragments can be large or start with a number.
        if level and not re.search(r"[^\W\d_]{2}|[\u3400-\u9fff]", text):
            level = 0
        if pending:
            indent = line.x - prev.x > 0.85 * body and prev.text.endswith(
                (".", "!", "?", "。", "！", "？")
            )
            if (
                kind == "title"
                or level
                or gap > 1.65 * max(prev.size, line.size)
                or indent
                or (doc.references and _REF_ITEM.match(text))
            ):
                doc.add(_join_wrapped(pending), page=page)
                pending.clear()
        pending.append(line)
    flush()


def _printed_doi(pages):
    # Inspect publisher bylines and footers before repeated margins are removed.
    # Do not scan arbitrary links on later pages or in the bibliography.
    for number, (_, height, lines, _) in enumerate(pages[:2]):
        for line in lines:
            text = line.text
            if _REFS.fullmatch(_SECTION.sub("", text)):
                return ""
            if _REF_ITEM.match(text):
                continue
            labelled = re.search(r"(?:^|\[)doi\s*:\s*10\.", text, re.IGNORECASE)
            link = re.match(r"[| ]*https?://(?:dx\.)?doi\.org/10\.", text, re.IGNORECASE)
            if labelled or (link and (not number or line.y > height * 0.92)):
                doi = _doi(text)
                if doi:
                    return doi
    # Some journals put the article identifier after the publication dates.
    end = pages[-1][2]
    for i, prev in enumerate(end):
        if not re.match(r"Published\s+\d", prev.text):
            continue
        # Lines from the other column may be interleaved in vertical order.
        for line in end[i + 1:]:
            if line.y - prev.y > 2 * prev.size:
                break
            if abs(line.x - prev.x) <= prev.size:
                if _DOI.fullmatch(line.text):
                    return _doi(line.text)
                break
    return ""


def _pdf(doc: _Document, data: bytes):
    try:
        with pymupdf.open(stream=data, filetype="pdf") as pdf:
            if pdf.needs_pass:
                raise ValueError("请先解除 PDF 密码保护")
            if not pdf.is_pdf or not pdf.page_count:
                raise ValueError("无效的 PDF 文件")
            doc.pages = pdf.page_count
            metadata = pdf.metadata or {}
            doc.title = unescape(metadata.get("title") or "").strip()
            if re.fullmatch(r"\S+\s+\d+\.\.\d+|Science Journals\s*[—-]\s*AAAS",doc.title):
                doc.title = ""
            doc.authors = (metadata.get("author") or "").strip()
            doc.doi = _doi(
                " ".join(
                    metadata.get(key) or "" for key in ("subject", "keywords", "title")
                )
            )
            pages = []
            margins, sizes = Counter(), Counter()
            for page in pdf:
                lines = _pdf_lines(page)
                margins.update({line.margin for line in lines if line.margin})
                sizes.update(
                    line.size
                    for line in lines
                    if not line.margin and not _heading(line.text)
                )
                # A page-sized raster with only a watermark or scan label is still a scan.
                scan = 0 < sum(len(line.text) for line in lines) < 80 and any(
                    pymupdf.Rect(img["bbox"]).get_area()
                    >= page.cropbox.get_area() * 0.6
                    for img in page.get_image_info()
                )
                pages.append((page.cropbox.width, page.cropbox.height, lines, scan))
    except RuntimeError as exc:
        raise ValueError("无法读取 PDF 文件") from exc

    doc.doi = doc.doi or _printed_doi(pages)
    body = max(sizes, key=lambda size: (sizes[size], -size), default=11)
    for number, (width, height, raw, scan) in enumerate(pages, 1):
        lines = [line for line in raw if margins[line.margin] < 2] or raw
        if scan or not any(line.text.strip("\ufffd ") for line in lines):
            doc.add(
                "\n".join(line.text for line in lines) if scan else "",
                "page",
                page=number,
            )
            continue
        title = None
        if number == 1:
            candidates = [
                line
                for line in lines[:28]
                if line.y < 0.4 * height
                and not _heading(line.text)
                and not re.fullmatch(r"(?:NIH(?:-PA)? )?(?:Public Access|Author Manuscript)",line.text)
                and (line.size >= body * 1.28 or line.text == doc.title)
            ]
            title = max(candidates, key=lambda line: line.size, default=None)
            if title:
                group = [title]
                for other in lines[lines.index(title) + 1:]:
                    if other.y - group[-1].y > title.size * 1.65:
                        break
                    # Skip sidebars such as copyright notices beside a wrapped title.
                    if other.right <= title.x or other.x >= title.right:
                        continue
                    if abs(other.size - title.size) > 0.5 or other.y <= group[-1].y:
                        break
                    group.append(other)
                printed = _join_wrapped(group, title=True).replace("\xad", "")
                if not doc.title or printed.startswith(doc.title + " "):
                    doc.title = printed
                elif printed != doc.title and printed.replace(" ", "") == doc.title.replace(" ", ""):
                    # Trust explicit spaces within a printed line, not an inferred line break.
                    words = set(doc.title.split())
                    if any(a + b in words for line in group for a, b in pairwise(line.text.split())):
                        doc.title = printed
        for column in _columns(lines, width):
            _reflow(doc, column, body, number, title)


def extract_document(data: bytes, filename: str) -> dict:
    """Extract source text into `en`; leave `zh` empty for later translation."""
    doc = _Document()
    suffix = Path(filename).suffix.lower()
    if suffix in (".md", ".markdown", ".txt"):
        _plain_text(doc, _decode(data), suffix != ".txt")
    elif suffix in (".html", ".htm"):
        _html(doc, _decode(data))
    elif suffix == ".docx":
        _docx(doc, data)
    elif suffix == ".pdf":
        _pdf(doc, data)
    else:
        raise ValueError("不支持的文档格式")
    return doc.result(filename)
