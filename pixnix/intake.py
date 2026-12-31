"""Read-only PDF matching, explicit association and field-level undo."""
import hashlib
import json
import time
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path
from typing import Annotated, Literal

from fastapi import File, Form, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from . import projects
from .discovery import normalize_doi
from .files import attach, content, parse_file
from .store import dump, uid

FIELDS = ('authors', 'journal', 'year', 'volume', 'issue', 'pages', 'published', 'url', 'abstract')


def conflict(message):
    raise HTTPException(409, message)


def title_key(title):
    return ''.join(c for c in unicodedata.normalize('NFKC', title).casefold() if c.isalnum())


def candidates(db, doc, digest):
    key = title_key(doc['title'])
    doi = normalize_doi(doc.get('doi') or '')
    matches = []
    for row in db.execute('''
        SELECT p.id, p.doi, json_extract(p.meta,'$.title') title,
               json_extract(p.meta,'$.authors') authors, json_extract(p.meta,'$.year') year,
               t.pid IS NOT NULL trashed,
               EXISTS(SELECT 1 FROM docs WHERE pid=p.id AND part='main') has_main,
               EXISTS(SELECT 1 FROM docs d JOIN doc_hashes h ON h.did=d.id
                      WHERE d.pid=p.id AND h.digest=?) exact_file
        FROM papers p LEFT JOIN trash t ON p.id=t.pid
        WHERE NOT EXISTS(SELECT 1 FROM library_merges WHERE source=p.id)
        ''', (digest,)):
        title = title_key(row['title'])
        exact = bool(row['exact_file'])
        same_doi = bool(doi and row['doi'] == doi)
        other_doi = bool(doi and row['doi'] and doi != row['doi'])
        divergent = (same_doi and min(len(title), len(key)) >= 18 and
                     SequenceMatcher(None, title[:300], key[:300]).ratio() < .6)
        if exact:
            score, reason = 4, '文件内容相同'
        elif same_doi:
            score, reason = 3, 'DOI 相同，题名差异较大，请核对' if divergent else 'DOI 相同'
        elif key and title == key:
            score, reason = 2, '题名一致，请核对作者与年份'
        elif min(len(key), len(title)) >= 10 and key[:5] == title[:5]:
            score = SequenceMatcher(None, key[:300], title[:300], autojunk=False).ratio()
            if score < .9:
                continue
            reason = '题名相似，请手动核对'
        else:
            continue
        matches.append((score, {
            'id': row['id'], 'title': row['title'], 'authors': row['authors'] or '',
            'year': row['year'] or '', 'doi': row['doi'] or '', 'hasMain': bool(row['has_main']),
            'reason': 'DOI 不同，禁止关联' if other_doi else reason,
            'trashed': bool(row['trashed']), 'exactFile': exact, 'conflict': other_doi,
            'strong': same_doi and not divergent and not exact and not row['trashed'] and not row['has_main'],
        }))
    matches.sort(key=lambda pair: -pair[0])
    return [item for _, item in matches[:12]]


def parse_pdf(file, expected=None):
    name = Path(file.filename or '').name
    if not name.lower().endswith('.pdf'):
        raise ValueError('智能收件箱仅接收 PDF。')
    raw = content(file)
    digest = hashlib.sha256(raw).hexdigest()
    if expected is not None and digest != expected:
        conflict('文件已变化，请重新扫描。')
    return name, raw, digest, parse_file(raw, name)


def change(db, pid, kind, payload):
    db.execute('INSERT INTO library_changes(id,pid,kind,payload,created) VALUES(?,?,?,?,?)',
               (uid(), pid, kind, dump(payload), time.time()))


def missing_fields(db, incoming):
    """A repeated bibliography record is an offer, never an implicit edit."""
    if not incoming.get('doi'):
        return None
    row = db.execute('SELECT id,meta FROM active_papers WHERE doi=?', (incoming['doi'],)).fetchone()
    if not row:
        return None
    current = json.loads(row['meta'])
    fields = {k: incoming[k] for k in FIELDS if incoming.get(k) and not current.get(k)}
    # A BibTeX year alone is not an independently sourced publication date.
    if (fields.get('published') == incoming.get('year') or
            current.get('year') and fields.get('published', '')[:4] != current['year']):
        fields.pop('published', None)
    if fields:
        return {'pid': row['id'], 'doi': incoming['doi'], 'fields': fields}
    return None


def check_identity(db, paper, doc):
    """Apply the same DOI conflict policy to all main versions."""
    pid = paper['id']
    doi = normalize_doi(doc.get('doi') or '')
    if doi and paper['doi'] and doi != paper['doi']:
        conflict('文件与目标的 DOI 不一致。')
    if doi and db.execute('SELECT 1 FROM papers WHERE doi=? AND id<>?', (doi, pid)).fetchone():
        conflict('该 DOI 已属于其他题录，请重新扫描。')


def associate(db, paper, name, raw, doc):
    check_identity(db, paper, doc)
    pid = paper['id']
    did = attach(db, pid, 'main', name, raw, doc)
    change(db, pid, 'attach', {'did': did, 'name': name})
    return did


def check_unused(db, did):
    # Undoing a new association must never silently cascade a later annotation or job.
    used = db.execute('''SELECT EXISTS(SELECT 1 FROM notes WHERE did=:id)
        OR EXISTS(SELECT 1 FROM evidence WHERE did=:id)
        OR EXISTS(SELECT 1 FROM research_sources WHERE did=:id)
        OR EXISTS(SELECT 1 FROM translations WHERE did=:id)
        OR EXISTS(SELECT 1 FROM formulas WHERE did=:id)
        OR EXISTS(SELECT 1 FROM empty_scans WHERE did=:id)
        OR EXISTS(SELECT 1 FROM jobs WHERE doc=:id)
        OR EXISTS(SELECT 1 FROM chats WHERE json_extract(body,'$.doc')=:id)''', {'id': did}).fetchone()
    if used[0]:
        conflict('附件已有证据卡、批注、译文、对话或处理记录，或被研究笔记引用，不能自动撤销。')


class Enrichment(BaseModel):
    model_config = ConfigDict(extra='forbid')
    pid: str
    doi: str
    fields: dict[str, str] = Field(min_length=1, max_length=len(FIELDS))


def routes(app, shelf):
    @app.post('/api/intake/preview')
    def preview(file: Annotated[UploadFile, File()]):
        _, _, digest, doc = parse_pdf(file)
        with shelf.db() as db:
            return {**{k: doc.get(k, '') for k in ('title', 'authors', 'pages')},
                    'doi': normalize_doi(doc.get('doi') or ''),
                    'digest': digest, 'candidates': candidates(db, doc, digest)}

    @app.post('/api/intake/confirm')
    def confirm(file: Annotated[UploadFile, File()], action: Annotated[Literal['create', 'attach'], Form()],
                digest: Annotated[str, Form(min_length=64, max_length=64)], pid: str = Form(''),
                project: str = Form(''),
                expectedDoi: str = Form(''), expectedTitle: str = Form(''), collection: str = Form(''),
                tags: Annotated[list[str] | None, Form()] = None):
        name, raw, digest, doc = parse_pdf(file, digest)
        doi = normalize_doi(doc.get('doi') or '')
        with shelf.db(True) as db:
            if action == 'create':
                pid = shelf.save(db, {'title': doc['title'], 'doi': doi, 'authors': doc.get('authors') or '',
                                      'collection': collection, 'tags': tags or []})['id']
                attach(db, pid, 'main', name, raw, doc)
            else:
                paper = shelf.paper(db, pid)
                if (paper['doi'], paper['title']) != (expectedDoi, expectedTitle):
                    conflict('目标题录已变更，请重新核对。')
                associate(db, paper, name, raw, doc)
            projects.on_import(db, project, [pid])
            return shelf.paper(db, pid)

    @app.post('/api/intake/enrich')
    def enrich(item: Enrichment):
        fields = {k: v.strip() for k, v in item.fields.items()}
        if any(k not in FIELDS or not v for k, v in fields.items()):
            raise ValueError('只能补全非空的出版信息。')
        with shelf.db(True) as db:
            paper = shelf.paper(db, item.pid)
            if not paper['doi'] or normalize_doi(item.doi) != paper['doi']:
                conflict('DOI 已变更，不能应用查询结果。')
            if any(paper.get(k) for k in fields):
                conflict('该字段已有内容，请重新预览。')
            if 'published' in fields:
                year = fields['published'][:4]
                if (paper['year'] or fields.get('year', year)) != year:
                    conflict('出版日期与年份不一致，请手动核对。')
                fields.setdefault('year', paper['year'] or year)
            if 'abstract' in fields and any(d['part'] == 'abstract' for d in paper['docs']):
                conflict('库内保留着已有摘要，请手动核对。')
            saved = shelf.save(db, fields, item.pid)
            delta = {k: saved[k] for k in fields if saved[k] != paper.get(k, '')}
            change(db, item.pid, 'enrich', {'fields': delta})
            return saved

    @app.get('/api/intake/history')
    def history():
        with shelf.db() as db:
            result = []
            for row in db.execute('''SELECT c.*,json_extract(p.meta,'$.title') title
                FROM library_changes c JOIN active_papers p ON c.pid=p.id ORDER BY c.created DESC'''):
                data = json.loads(row['payload'])
                result.append({k: row[k] for k in ('id','pid','title','kind','created')} |
                              {'filename': data.get('name', ''), 'fields': list(data.get('fields', {}))})
            return result

    @app.post('/api/intake/undo/{key}')
    def undo(key: str):
        with shelf.db(True) as db:
            row = db.execute('SELECT * FROM library_changes WHERE id=?', (key,)).fetchone()
            if not row:
                raise HTTPException(404, '该操作已撤销或不存在。')
            pid = row['pid']
            paper = shelf.paper(db, pid)
            payload = json.loads(row['payload'])
            if db.execute('SELECT 1 FROM library_merges WHERE target=?', (pid,)).fetchone():
                conflict('请先撤销该文献的合并。')
            if row['kind'] == 'attach':
                if any(d['part'] == 'version' for d in paper['docs']):
                    conflict('论文已有其他正文版本，不能单独撤销正文。')
                did = payload['did']
                check_unused(db, did)
                if not db.execute('DELETE FROM docs WHERE id=? AND pid=? AND part=\'main\'',
                                  (did, pid)).rowcount:
                    conflict('附件已变化，请手动核对。')
            elif row['kind'] == 'library-ai':
                from .library_ai import restore

                restore(db, pid, payload)
            elif row['kind'] == 'enrich':
                fields = payload['fields']
                if any(paper.get(k) != value for k, value in fields.items()):
                    conflict('补全后字段已经修改，不能覆盖后续编辑。')
                if 'abstract' in fields:
                    for doc in paper['docs']:
                        if doc['part'] == 'abstract':
                            check_unused(db, doc['id'])
                shelf.save(db, dict.fromkeys(fields, ''), pid)
            else:
                conflict('此操作不支持撤销。')
            db.execute('DELETE FROM library_changes WHERE id=?', (key,))
            return shelf.paper(db, pid)
