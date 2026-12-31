"""Local search: a disposable, process-local index over one read-only library."""

import hashlib
import json
import re
import sqlite3
import threading
from contextlib import contextmanager
from typing import Literal

from fastapi import Query

Kind = Literal['all', 'meta', 'original', 'zh', 'note', 'notebook', 'formula', 'chat']


_FILTER = re.compile(r'(?<!\S)(author|journal|year|tag|has|project):(?:"([^"]*)"|(\S+))(?=\s|$)', re.IGNORECASE)


def _filters(query):
    tests, args = [], []

    def collect(m):
        name = m[1].lower()
        value = (m[2] if m[2] is not None else m[3]).strip()
        if not value:
            raise ValueError('请填写筛选值。')
        if name == 'year':
            years = re.fullmatch(r'([0-9]{4})(?:-([0-9]{4}))?', value)
            if not years or (years[2] and years[1] > years[2]):
                raise ValueError('年份格式应为 year:2023 或 year:2020-2025。')
            tests.append("(p.meta->>'$.year') BETWEEN ? AND ?")
            args.extend([years[1], years[2] or years[1]])
        elif name == 'has':
            available = {
                'pdf': "EXISTS(SELECT 1 FROM docs d WHERE d.pid=p.id AND (d.part='main' OR d.part LIKE 'version:%') AND lower(d.filename) LIKE '%.pdf')",
                'notes': "(EXISTS(SELECT 1 FROM notebooks n WHERE n.pid=p.id AND trim(n.source)<>'') OR "
                         "EXISTS(SELECT 1 FROM docs d JOIN notes n ON n.did=d.id WHERE d.pid=p.id))",
            }
            if value.lower() not in available:
                raise ValueError('请使用 has:pdf 或 has:notes。')
            tests.append(available[value.lower()])
        elif name == 'project':
            tests.append("""EXISTS(SELECT 1 FROM active_project_papers m JOIN projects g ON g.id=m.project
                            WHERE m.pid=p.id AND lower(g.name)=lower(?))""")
            args.append(value)
        elif name == 'tag':
            tests.append("EXISTS(SELECT 1 FROM json_each(p.meta,'$.tags') WHERE lower(value)=lower(?))")
            args.append(value)
        else:
            key = 'authors' if name == 'author' else 'journal'
            tests.append(f"instr(lower(p.meta->>'$.{key}'), lower(?))")
            args.append(value)
        return ''

    term = _FILTER.sub(collect, query).strip()
    if tests:
        return term, ' AND pid IN (SELECT p.id FROM active_papers p WHERE ' + ' AND '.join(tests) + ')', args
    return term, '', []


def _snippet(row, term):
    item = dict(row)
    text = item.pop('text')
    pos = text.lower().find(term.lower())
    start = max(0, pos - 54)
    end = pos + len(term) + 75
    item['snippet'] = ('…' if start else '') + text[start:end] + ('…' if end < len(text) else '')
    return item


def _unmapped_pdf(db, did):
    # Legacy bilingual manuscripts have independent text and PDF content.
    import pymupdf

    from .files import parser_lock

    raw = db.execute('SELECT raw FROM docs WHERE id=?', (did,)).fetchone()[0]
    if not raw:
        return []
    try:
        with parser_lock, pymupdf.open(stream=raw, filetype='pdf') as pdf:
            return [' '.join(page.get_text().split()) for page in pdf]
    except (ValueError, RuntimeError, pymupdf.FileDataError):
        # A corrupt or locked original must not hide the readable manuscript.
        return []


def _signatures(db):
    # Only called after another connection committed. Never read PDF blobs here:
    # attachments are immutable and a new file always gets a fresh ID and digest.
    stamps = {}
    for pid, meta in db.execute("SELECT id,json_remove(meta,'$.status','$.favorite') FROM active_papers"):
        stamps[pid] = hashlib.blake2b(meta.encode(), digest_size=16)
    for sql in (
        'SELECT d.pid,d.id,d.filename,d.blocks,h.digest FROM active_docs d LEFT JOIN doc_hashes h ON h.did=d.id',
        'SELECT d.pid,t.did,t.block,t.zh FROM translations t JOIN active_docs d ON d.id=t.did',
        'SELECT d.pid,n.did,n.body FROM notes n JOIN active_docs d ON d.id=n.did',
        'SELECT pid,body FROM chats',
        'SELECT pid,source FROM notebooks',
        'SELECT d.pid,f.did,f.page,f.text FROM formulas f JOIN active_docs d ON d.id=f.did',
    ):
        for row in db.execute(sql):
            if row[0] in stamps:
                stamp = stamps[row[0]]
                stamp.update(sql.encode())
                for field in row[1:]:
                    data = str(field).encode()
                    stamp.update(len(data).to_bytes(8))
                    stamp.update(data)
    return {pid: stamp.digest() for pid, stamp in stamps.items()}


def _passages(db):
    for pid, meta in db.execute('SELECT id,meta FROM active_papers WHERE id IN dirty ORDER BY id'):
        p = json.loads(meta)
        fields = [p.get(k, '') for k in ('title', 'authors', 'journal', 'year', 'published', 'doi', 'url', 'citeKey', 'publisher', 'eprint')]
        yield pid, '', '', None, 'meta', ' · '.join(filter(None, [*fields, *p.get('tags', [])]))
    pages = {}
    translations = {(r[0], r[1]): r[2] for r in db.execute(
        'SELECT t.did,t.block,t.zh FROM translations t JOIN active_docs d ON d.id=t.did WHERE d.pid IN dirty')}
    for pid, did, filename, content in db.execute('SELECT pid,id,filename,blocks FROM active_docs WHERE pid IN dirty ORDER BY pid,id'):
        blocks = json.loads(content)
        if filename.lower().endswith('.pdf') and not any(b.get('page') for b in blocks):
            for page, text in enumerate(_unmapped_pdf(db, did), 1):
                if text:
                    yield pid, did, '', page, 'original', text
        for b in blocks:
            key = b['id']
            if b.get('page'):
                pages[did, key] = b['page']
            for kind, text in [('original', b.get('en')), ('zh', translations.get((did, key), b.get('zh')))]:
                if text:
                    yield pid, did, key, b.get('page'), kind, text

    for pid, did, body in db.execute('''SELECT d.pid,d.id,n.body FROM notes n
            JOIN active_docs d ON d.id=n.did WHERE d.pid IN dirty ORDER BY n.id'''):
        note = json.loads(body)
        block = note.get('block', '')
        page = note.get('pdfPage') or pages.get((did, block))
        yield pid, did, block, page, 'note', _join(note, ('text', 'quote'))
    for pid, body in db.execute('''SELECT c.pid,c.body FROM chats c
            JOIN active_papers p ON p.id=c.pid WHERE c.pid IN dirty ORDER BY c.id'''):
        chat = json.loads(body)
        did, block = chat.get('doc', ''), chat.get('block', '')
        page = chat.get('page') or pages.get((did, block))
        yield pid, did, block, page, 'chat', _join(chat, ('question', 'answer', 'quote'))
    for pid, text in db.execute('SELECT pid,source FROM notebooks JOIN active_papers ON id=pid WHERE pid IN dirty ORDER BY pid'):
        yield pid, '', '', None, 'notebook', text
    for pid, did, page, text in db.execute('''SELECT d.pid,d.id,f.page,f.text FROM formulas f
            JOIN active_docs d ON d.id=f.did WHERE d.pid IN dirty ORDER BY d.id,f.page,f.id'''):
        yield pid, did, '', page, 'formula', text


def _join(item, keys):
    return '\n'.join(item[k] for k in keys if item.get(k))


def _fts(db):
    db.execute('''CREATE VIRTUAL TABLE temp.passages USING fts5(
        pid UNINDEXED,doc UNINDEXED,block UNINDEXED,page UNINDEXED,kind UNINDEXED,
        text,tokenize=trigram)''')


class SearchIndex:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        self.db = None
        self.version = None
        self.stamps = {}

    def close(self):
        with self.lock:
            if self.db is not None:
                self.db.close()
                self.db = self.version = None
                self.stamps = {}

    def _open(self):
        db = sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True, check_same_thread=False)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('CREATE TEMP TABLE dirty(pid TEXT PRIMARY KEY)')
        try:
            _fts(db)
            self.fts = True
        except sqlite3.OperationalError as exc:
            if str(exc) not in ('no such tokenizer: trigram', 'no such module: fts5'):
                db.close()
                raise
            self.fts = False
            db.execute('CREATE TEMP TABLE passages(pid,doc,block,page,kind,text)')
        return db

    @contextmanager
    def snapshot(self, rebuild=False):
        # data_version is meaningful only on the same connection. All library writes
        # come from other connections, including imports, jobs and the Word service.
        with self.lock:
            if self.db is None:
                self.db = self._open()
            db = self.db
            with db:
                db.execute('BEGIN')
                version = db.execute('PRAGMA main.data_version').fetchone()[0]
                stamps = self.stamps
                if rebuild or version != self.version:
                    stamps = _signatures(db)
                    dirty = [pid for pid in stamps.keys() | self.stamps.keys()
                             if rebuild or stamps.get(pid) != self.stamps.get(pid)]
                    if dirty:
                        db.execute('DELETE FROM dirty')
                        db.executemany('INSERT INTO dirty VALUES (?)', ((pid,) for pid in dirty))
                        db.execute('DELETE FROM passages WHERE pid IN dirty')
                        db.executemany('INSERT INTO passages VALUES (?,?,?,?,?,?)', _passages(db))
                yield db
            # Publish only after both the snapshot and the index transaction succeed.
            self.version, self.stamps = version, stamps

    def predicate(self, term):
        use_fts = self.fts and len(term) >= 3
        where = 'text MATCH ?' if use_fts else 'instr(lower(text),lower(?))'
        args = ['"' + term.replace('"', '""') + '"' if use_fts else term]
        return where, args, use_fts

    def routes(self, app):
        @app.post('/api/search/rebuild')
        def rebuild():
            with self.snapshot(rebuild=True) as db:
                return {'passages': db.execute('SELECT count(*) FROM passages').fetchone()[0]}

        @app.get('/api/find')
        def find(q: str):
            # Existing callers filter metadata separately. Keep their ID-only API.
            if not q.strip() or '\x00' in q:
                return []
            with self.snapshot() as db:
                where, args, _ = self.predicate(q)
                rows = db.execute(f"SELECT DISTINCT pid FROM passages WHERE {where} AND kind != 'meta' ORDER BY pid", args)
                return [r[0] for r in rows]

        @app.get('/api/search')
        def search(q: str = Query(min_length=1, max_length=256), kind: Kind = 'all',
                   limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0, le=100000000)):
            if not q.strip() or '\x00' in q:
                raise ValueError('请输入有效的搜索词。')
            term, filters, values = _filters(q)
            with self.snapshot() as db:
                where, args, use_fts = self.predicate(term)
                if not term:
                    # A filter-only query shows one record per work, not every paragraph.
                    where, args = "kind='meta'", []
                    if kind not in ('all', 'meta'):
                        where += ' AND pid IN (SELECT pid FROM passages WHERE kind=?)'
                        args.append(kind)
                elif kind != 'all':
                    where += ' AND kind=?'
                    args.append(kind)
                where += filters
                args.extend(values)
                total = db.execute('SELECT count(*) FROM passages WHERE ' + where, args).fetchone()[0]
                rows = db.execute(f'''SELECT pid,doc,block,page,kind,text,
                        (SELECT meta->>'$.title' FROM papers WHERE id=pid) AS title
                    FROM passages WHERE {where} ORDER BY rowid LIMIT ? OFFSET ?''',
                                  (*args, limit, offset))
                return {'items': [_snippet(row, term) for row in rows], 'total': total,
                        'term': term, 'engine': 'fts5' if use_fts else 'scan'}
