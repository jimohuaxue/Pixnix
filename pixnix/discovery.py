"""Synchronous public Crossref lookups and local bibliography conversion."""

import re
from datetime import date
from urllib.parse import quote, unquote

import bibtexparser
import httpx
import rispy
from bibtexparser.latexenc import latex_to_unicode
from bs4 import BeautifulSoup

from .preferences import network
from .publications import BIB, CROSSREF, KINDS, RIS, THESIS, export_keys, valid_key

_DOI_RESOLVER = re.compile(r"^(?:https?://)?(?:dx\.)?doi\.org/", re.IGNORECASE)


def normalize_doi(text: str) -> str:
    """Normalize a single DOI or resolver URL, not a free-text citation."""
    if not isinstance(text, str):
        return ""
    doi = re.sub(r"^doi:\s*", "", text.strip(), flags=re.IGNORECASE)
    if _DOI_RESOLVER.match(doi):
        doi = unquote(re.split(r"[?#]", _DOI_RESOLVER.sub("", doi), 1)[0])
    if re.fullmatch(r"10\.[0-9]{4,9}/[^\s\x00-\x1f\x7f]+", doi):
        return doi.lower()
    return ""


def _text(value) -> str:
    if isinstance(value, list):
        value = value[0] if value else ""
    return " ".join(str(value).split()) if isinstance(value, (str, int)) else ""


def _plain(value) -> str:
    text = _text(value)
    if "<" not in text and "&" not in text:
        return text
    soup = BeautifulSoup(text, "html.parser")
    for tag in soup.find_all(["p", "jats:p", "jats:title", "br"]):
        tag.insert_after(" ")
    return _text(soup.get_text())


def normalize_date(value: str) -> str:
    """Keep only supplied, valid calendar components, including partial RIS dates."""
    match = re.match(
        r"^([0-9]{4})(?!\d)(?:[-/]([0-9]{1,2})(?!\d)(?:[-/]([0-9]{1,2})(?!\d))?)?",
        value,
    )
    if not match or match[1] == "0000":
        return ""
    year, month, day = match.groups()
    if not month or not 1 <= int(month) <= 12:
        return year
    if day:
        try:
            return date(int(year), int(month), int(day)).isoformat()
        except ValueError:
            pass
    return f"{year}-{month.zfill(2)}"


def _published(work: dict) -> str:
    result = ""
    for key in ("published", "issued", "published-print", "published-online"):
        field = work.get(key)
        parts = field.get("date-parts") if isinstance(field, dict) else None
        if isinstance(parts, list) and parts and isinstance(parts[0], list):
            candidate = normalize_date("-".join(map(_text, parts[0][:3])))
            if candidate.startswith(result):
                result = candidate
    return result


def _work(work: dict) -> dict:
    published = _published(work)
    authors = []
    for author in work.get("author") or []:
        if isinstance(author, dict):
            name = " ".join(_text(author.get(k)) for k in ("given", "family")).strip()
            authors.append(name or _text(author.get("name")))
    return {
        "title": _plain(work.get("title")),
        **({'itemType': CROSSREF.get(work['type'], 'other')} if work.get('type') else {}),
        **({'publisher': _plain(work['publisher'])} if work.get('publisher') else {}),
        "authors": "; ".join(filter(None, authors)),
        "year": published[:4],
        "published": published,
        "url": _text(work.get("URL")),
        "journal": _plain(work.get("container-title")),
        "volume": _text(work.get("volume")),
        "issue": _text(work.get("issue")),
        "pages": _text(work.get("page") or work.get("article-number")),
        "doi": normalize_doi(work.get("DOI")),
        "abstract": _plain(work.get("abstract")),
    }


def _crossref(doi: str = "", **params) -> dict:
    url = "https://api.crossref.org/works"
    if doi:
        url += "/" + quote(doi, safe="")
    try:
        response = httpx.get(
            url,
            params=params,
            timeout=12,
            headers={"User-Agent": "Pixnix/1.0"},
            **network(url),
        )
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        if code == 404 and doi:
            raise ValueError("Crossref 未找到该 DOI，请检查后重试") from exc
        if code == 429:
            raise ValueError("Crossref 请求过于频繁，请稍后重试") from exc
        raise ValueError(f"Crossref 请求失败（HTTP {code}），请稍后重试") from exc
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        raise ValueError("无法连接 Crossref，请检查网络或稍后重试") from exc
    try:
        data = response.json()["message"]
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError("Crossref 返回的数据格式异常") from exc
    if not isinstance(data, dict) or (
        not doi and not isinstance(data.get("items"), list)
    ):
        raise ValueError("Crossref 返回的数据格式异常")
    return data


def _works(rows: int, **params) -> list[dict]:
    # Exclude reference lists and other large, unused fields in search responses.
    data = _crossref(
        rows=rows,
        select=(
            "DOI,URL,title,author,issued,published,published-print,published-online,"
            "container-title,volume,issue,page,article-number,abstract,type,publisher"
        ),
        **params,
    )
    results = []
    seen = set()
    for item in data["items"]:
        if not isinstance(item, dict):
            continue
        paper = _work(item)
        key = paper["doi"] or paper["title"].casefold()
        if paper["title"] and key not in seen:
            results.append(paper)
            seen.add(key)
    return results[:rows]


def _check_limit(limit: int) -> None:
    if not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("检索数量应为 1 至 100 的整数")


def search(query: str, limit: int = 12) -> list[dict]:
    """Look up a public DOI or explicit search terms on Crossref."""
    _check_limit(limit)
    if not isinstance(query, str) or not query.strip():
        raise ValueError("请输入 DOI、题名或关键词")
    query = query.strip()
    doi = normalize_doi(query)
    if doi:
        paper = _work(_crossref(doi))
        if not paper["title"]:
            raise ValueError("Crossref 未提供该文献的题名")
        return [paper]
    if _DOI_RESOLVER.match(query) or re.match(
        r"^(?:doi:|10\.\d+/)", query, re.IGNORECASE
    ):
        raise ValueError("DOI 格式不正确")
    return _works(limit, **{"query.bibliographic": query})


def _references(source: dict, doi: str, limit: int) -> list[dict]:
    # Match the bulk response against the deposited DOIs; the API may reorder it.
    entries = {}
    targets = []
    for ref in source.get("reference") or []:
        if not isinstance(ref, dict):
            continue
        target = normalize_doi(ref.get("DOI"))
        title = _plain(ref.get("article-title"))
        key = target or title.casefold()
        if not key or target == doi or key in entries:
            continue
        if target and "," not in target:  # comma separates Crossref filter terms
            targets.append(target)
        elif not title:
            continue
        entries[key] = {
            "doi": target,
            "title": title,
            "authors": _text(ref.get("author")),
            "journal": _plain(ref.get("journal-title")),
            "year": _text(ref.get("year")),
            "published": normalize_date(_text(ref.get("year"))),
            "url": _text(ref.get("URL")),
            "volume": _text(ref.get("volume")),
            "issue": _text(ref.get("issue")),
            "pages": _text(ref.get("first-page")),
            "abstract": "",
        }
        if len(entries) == limit:
            break
    if targets:
        try:
            works = _works(len(targets), filter=",".join("doi:" + x for x in targets))
        except ValueError:
            # Keep structured citations, or fall back to the public work title.
            if not source.get("title") and not any(
                p["title"] for p in entries.values()
            ):
                raise
        else:
            for paper in works:
                if paper["doi"] in targets:
                    entries[paper["doi"]] = paper
    return [
        dict(p, relation="本文引用的参考文献") for p in entries.values() if p["title"]
    ]


def related(doi: str, title: str, limit: int = 12) -> list[dict]:
    """Prefer outgoing references; label title searches separately.

    With a DOI, never send the local title. Without a DOI, title is an explicit
    public search query: callers must not supply a private manuscript title.
    """
    _check_limit(limit)
    if doi:
        doi = normalize_doi(doi)
        if not doi:
            raise ValueError("DOI 格式不正确")
        source = _crossref(doi)
        title = _plain(source.get("title"))
        papers = _references(source, doi, limit)
        if papers:
            return papers
    title = _text(title)
    if not title:
        raise ValueError("需要有效 DOI 或公开题名才能检索相关文献")
    for field in ("query.title", "query.bibliographic"):
        matches = _works(limit + 1, **{field: title})
        results = [
            dict(p, relation="题名主题匹配（未经引用核实）")
            for p in matches
            if (not doi or p["doi"] != doi)
            and p["title"].casefold() != title.casefold()
        ]
        if results:
            return results[:limit]
    return []


_BIB_ESCAPE = str.maketrans(
    {
        "&": r"\&",
        "%": r"\%",
        "#": r"\#",
        "_": r"\_",
        "$": r"\textdollar{}",
        "\\": r"\textbackslash{}",
        "{": r"\textbraceleft{}",
        "}": r"\textbraceright{}",
        "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
    }
)
_BIB_UNESCAPE = {value: chr(key) for key, value in _BIB_ESCAPE.items()}
_BIB_UNESCAPE.update({r"\$": "$", r"\{": "{", r"\}": "}"})
_BIB_LITERAL = re.compile("(" + "|".join(map(re.escape, _BIB_UNESCAPE)) + ")")


def _bib_text(value: str) -> str:
    # Preserve literal braces; latex_to_unicode normally removes grouping braces.
    return _text(
        "".join(
            _BIB_UNESCAPE[s] if s in _BIB_UNESCAPE else latex_to_unicode(s)
            for s in _BIB_LITERAL.split(value)
        )
    )


def _bib_authors(value: str) -> str:
    # Split only top-level "and", protecting e.g. {Research and Development}.
    names = []
    start = depth = 0
    for match in re.finditer(r"[{}]|\s+and\s+", value, re.IGNORECASE):
        if match[0] == "{":
            depth += 1
        elif match[0] == "}":
            depth -= 1
        elif not depth:
            names.append(value[start : match.start()])
            start = match.end()
    names.append(value[start:])
    return "; ".join(filter(None, map(_bib_text, names)))


_MONTHS = {
    "jan": "01",
    "feb": "02",
    "mar": "03",
    "apr": "04",
    "may": "05",
    "jun": "06",
    "jul": "07",
    "aug": "08",
    "sep": "09",
    "oct": "10",
    "nov": "11",
    "dec": "12",
}


def _extras(kind, key, publisher, archive='', eprint=''):
    values = {'itemType':kind, 'citeKey':key if valid_key(key) else '',
              'publisher':publisher, 'archive':archive, 'eprint':eprint}
    return {k:v for k,v in values.items() if v}


def _thesis(value):
    text = value.lower()
    if 'master' in text or '硕士' in text:
        return 'mastersthesis'
    if 'phd' in text or 'doctor' in text or '博士' in text:
        return 'phdthesis'
    return 'thesis'


def _from_bib(entry: dict) -> dict:
    def field(*keys):
        return _bib_text(next((entry[k] for k in keys if entry.get(k)), ""))

    year, month, url = field("year"), field("month"), field("url")
    month = _MONTHS.get(month[:3].lower(), month)
    published = normalize_date(field("date")) or normalize_date(
        f"{year}-{month}-{field('day')}"
    )
    kind = BIB.get(entry.get('ENTRYTYPE', '').lower(), 'other')
    archive = field('archiveprefix', 'eprinttype')
    if (kind == 'other' or (kind == 'journal' and not field('journal', 'journaltitle'))) and (
        field('eprint') or archive or field('howpublished').lower() == 'preprint'
    ):
        kind = 'preprint'
    if kind == 'thesis':
        kind = _thesis(field('type'))
    extras = _extras(kind, entry.get('ID', ''), field('school', 'institution', 'publisher'),
                     archive, field('eprint'))
    return {
        **extras,
        "title": field("title"),
        "authors": _bib_authors(entry.get("author", "")),
        "year": year[:4] or published[:4],
        "published": published,
        "url": url,
        "journal": field("journal", "journaltitle", "booktitle"),
        "volume": field("volume"),
        "issue": field("number", "issue"),
        "pages": field("pages").replace("--", "-"),
        "doi": normalize_doi(field("doi")) or normalize_doi(url),
        "abstract": field("abstract"),
    }


def _from_ris(entry: dict) -> dict:
    def field(*keys):
        return _text(next((entry[k] for k in keys if entry.get(k)), ""))

    authors = entry.get("authors") or entry.get("first_authors") or []
    start, end = field("start_page"), field("end_page")
    url = field("urls")
    published = max(
        (normalize_date(field(k)) for k in ("date", "publication_year", "year")),
        key=len,
    )
    kind = RIS.get(field('type_of_reference').upper(), 'other')
    if kind == 'thesis':
        kind = _thesis(field('type_of_work'))
    return {
        **_extras(kind, field('label'), field('publisher'),
                  field('name_of_database') if kind == 'preprint' or field('name_of_database').lower() == 'arxiv' else '',
                  field('accession_number') if kind == 'preprint' or field('name_of_database').lower() == 'arxiv' else ''),
        "title": field("title", "primary_title"),
        "authors": "; ".join(filter(None, map(_text, authors))),
        "year": field("year")[:4] or published[:4],
        "published": published,
        "url": url,
        "journal": field(
            "journal_name", "alternate_title3", "secondary_title", "alternate_title2"
        ),
        "volume": field("volume"),
        "issue": field("number"),
        "pages": "-".join(filter(None, (start, end))) if start != end else start,
        "doi": normalize_doi(field("doi")) or normalize_doi(url),
        "abstract": field("abstract", "notes_abstract"),
    }


def _check_format(fmt: str) -> None:
    if fmt not in ("bib", "ris"):
        raise ValueError("仅支持 BibTeX（bib）和 RIS（ris）格式")


def import_records(data: str, fmt: str) -> list[dict]:
    """Parse local references only. Never treat citation keys as database IDs."""
    _check_format(fmt)
    if not isinstance(data, str) or not data.strip():
        raise ValueError("导入的文献内容为空")
    data = data.lstrip("\ufeff").strip()
    try:
        if fmt == "ris":
            # rispy silently drops an unterminated record at EOF.
            entries = rispy.loads(data)
            if len(entries) != len(re.findall(r"^TY  -", data, re.MULTILINE)):
                raise ValueError("缺少 RIS 记录结束标记")
            records = [_from_ris(entry) for entry in entries]
        else:
            parser = bibtexparser.bparser.BibTexParser(ignore_nonstandard_types=False)
            db = bibtexparser.loads(data, parser=parser)
            # bibtexparser can silently demote malformed entries to comments.
            if any(re.search(r"^\s*@\w+\s*[{(]", c, re.MULTILINE) for c in db.comments):
                raise ValueError("BibTeX 条目不完整")
            records = [_from_bib(entry) for entry in db.entries]
    except Exception as exc:
        raise ValueError(
            f"无法解析 {fmt.upper()} 文件，请检查条目格式是否完整"
        ) from exc
    if not records:
        raise ValueError("未读到文献，请检查文件内容与格式是否一致")
    if any(not record["title"] for record in records):
        raise ValueError("存在缺少题名的文献，请补充后再导入")
    return records


def _to_bib(paper: dict, key: str) -> dict:
    kind = paper.pop('itemType') or 'journal'
    if kind in ('conference', 'chapter'):
        paper['booktitle'] = paper.pop('journal')
    if kind in THESIS:
        paper['school'] = paper.pop('publisher')
    if kind == 'report':
        paper['institution'] = paper.pop('publisher')
    if kind == 'preprint':
        paper['howpublished'] = 'Preprint'
    if paper.get('archive'):
        paper['archiveprefix'] = paper.pop('archive')
    fields = {
        key: value.translate(_BIB_ESCAPE) for key, value in paper.items() if value
    }
    if "authors" in fields:
        names = fields.pop("authors").split("; ")
        fields["author"] = " and ".join(
            "{" + name + "}" if re.search(r"\band\b", name, re.IGNORECASE) else name
            for name in names
        )
    if "issue" in fields:
        fields["number"] = fields.pop("issue")
    if "published" in fields:
        fields["date"] = fields.pop("published")
    if "pages" in fields:
        fields["pages"] = re.sub(
            r"(?<=\d)\s*[-–—]\s*(?=[A-Za-z]?\d)", "--", fields["pages"]
        )
    return {"ENTRYTYPE": KINDS[kind].bib, "ID": key, **fields}


class _RisWriter(rispy.RisWriter):
    def set_header(self, count):
        # Omit rispy's optional numbered headings: each record starts with TY.
        return ""


def _to_ris(paper: dict, key: str) -> dict:
    kind = paper['itemType'] or 'journal'
    pages = re.split(r"(?<=\d)\s*(?:--?|[–—])\s*(?=[A-Za-z]?\d)", paper["pages"], 1)
    fields = {
        "type_of_reference": KINDS[kind].ris,
        "type_of_work": THESIS.get(kind, ''),
        "label": key,
        "publisher": paper["publisher"],
        "name_of_database": paper["archive"],
        "accession_number": paper["eprint"],
        "title": paper["title"],
        "authors": paper["authors"].split("; ") if paper["authors"] else [],
        "year": paper["year"],
        "date": paper["published"].replace("-", "/"),
        "urls": [paper["url"]] if paper["url"] else [],
        ("journal_name" if kind == "journal" else "secondary_title"): paper["journal"],
        "volume": paper["volume"],
        "number": paper["issue"],
        "start_page": pages[0],
        "end_page": pages[1] if len(pages) == 2 else "",
        "doi": paper["doi"],
        "abstract": paper["abstract"],
    }
    return {key: value for key, value in fields.items() if value}


def export_records(papers: list[dict], fmt: str) -> str:
    """Serialize publication metadata, not local IDs, files, notes or tags."""
    _check_format(fmt)
    if not papers:
        raise ValueError("请选择要导出的文献")
    records = []
    for index, paper in enumerate(papers, 1):
        if not isinstance(paper, dict) or not _text(paper.get("title")):
            raise ValueError(f"第 {index} 条文献缺少题名")
        if (paper.get('itemType') or 'journal') not in KINDS:
            raise ValueError(f"第 {index} 条文献类型不受支持")
    for paper, key in zip(papers, export_keys(papers), strict=True):
        keys = (
            "title",
            "authors",
            "year",
            "published",
            "url",
            "journal",
            "volume",
            "issue",
            "pages",
            "doi",
            "abstract",
            "itemType", "publisher", "archive", "eprint",
        )
        record = {key: _text(paper.get(key)) for key in keys}
        record["year"] = record["year"] or record["published"][:4]
        record["authors"] = "; ".join(
            filter(None, map(str.strip, record["authors"].split(";")))
        )
        record["doi"] = normalize_doi(record["doi"])
        records.append(_to_bib(record, key) if fmt == "bib" else _to_ris(record, key))
    if fmt == "ris":
        return rispy.dumps(records, implementation=_RisWriter)
    db = bibtexparser.bibdatabase.BibDatabase()
    db.entries = records
    writer = bibtexparser.bwriter.BibTexWriter()
    writer.order_entries_by = None
    return bibtexparser.dumps(db, writer=writer)
