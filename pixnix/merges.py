"""Conservative, reversible two-record merges. Documents never change ID."""
import json
import time
from collections import defaultdict
from difflib import SequenceMatcher

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict

from .intake import FIELDS, conflict, title_key
from .organize import register
from .store import dump


class Pair(BaseModel):
    model_config = ConfigDict(extra='forbid')
    target: str
    source: str
    expected: dict[str, list[str]] | None = None


def aliases(db):
    return dict(db.execute('SELECT source,target FROM library_merges'))


def duplicates(db):
    """Block by normalized prefix; never compare every pair in a large library."""
    exact = {}
    groups = defaultdict(list)
    seen = set()
    results = []

    def offer(a, b, reason):
        pair = tuple(sorted((a, b)))
        if a != b and pair not in seen:
            seen.add(pair)
            results.append({'a': a, 'b': b, 'reason': reason})

    for pid, digest in db.execute('''SELECT d.pid,h.digest FROM active_docs d
            JOIN doc_hashes h ON h.did=d.id WHERE d.part='main' ORDER BY d.id'''):
        offer(exact.setdefault(digest, pid), pid, '正文文件相同')
    exact.clear()
    for pid, title in db.execute('SELECT id,normalized FROM active_papers ORDER BY created,id'):
        key = title_key(title)
        if not key:
            continue
        if key in exact:
            offer(exact[key], pid, '忽略标点和空格后题名相同')
            continue
        exact[key] = pid
        if len(key) < 12:
            continue
        group = groups[key[:8]]
        for previous, other in reversed(group[-12:]):
            if abs(len(other)-len(key)) > max(len(other),len(key)) * .12:
                continue
            if SequenceMatcher(None, key, other).ratio() >= .93:
                offer(previous, pid, '题名高度相似，请核对作者和年份')
                break
        group.append((pid, key))
    return results


def idle(db, a, b):
    if db.execute('''SELECT 1 FROM jobs j JOIN docs d ON j.doc=d.id
        WHERE d.pid IN (?,?) AND j.state IN ('queued','running','stopping')''', (a,b)).fetchone():
        conflict('请先停止这两篇论文的后台任务。')


def merge(db, shelf, item):
    src, dst = item.source, item.target
    if src == dst:
        raise ValueError('请选择两篇不同的文献。')
    if db.execute('''SELECT 1 FROM library_merges WHERE source IN (?,?) OR target IN (?,?)''',
                  (src,dst,src,dst)).fetchone():
        conflict('条目已参与合并，请先在整理记录中撤销旧合并。')
    idle(db, src, dst)
    a, b = shelf.paper(db, dst), shelf.paper(db, src)
    if item.expected is not None:
        for p in (a, b):
            if item.expected.get(p['id']) != [p['title'], p['doi'], *[d['id'] for d in p['docs']]]:
                conflict('题名、DOI 或附件已变化，请刷新后重新核对。')
    if b['doi']:
        conflict('两条 DOI 不同，不能合并。' if a['doi'] else '请保留含 DOI 的条目。')
    parts = {d['part'] for d in a['docs']}
    moving = [d['id'] for d in b['docs']]
    if any(d['part'] in parts for d in b['docs']):
        conflict('存在同类附件或两份摘要，不能安全合并。两条均已保留。')
    if 'revision' in parts or any(d['part'] == 'revision' for d in b['docs']):
        conflict('含历史版本的文献暂不支持合并。')
    notebooks = {r[0] for r in db.execute('SELECT pid FROM notebooks WHERE pid IN (?,?)', (src,dst))}
    if len(notebooks) > 1:
        conflict('两篇都有独立的 Typst 笔记，请先手动整理。')
    delta = {k:b[k] for k in (*FIELDS,'collection') if not a.get(k) and b.get(k)}
    if 'published' in delta and a.get('year') and a['year'] != delta['published'][:4]:
        delta.pop('published')
    if 'published' in delta:
        delta['year'] = a['year'] or delta.get('year') or delta['published'][:4]
    if b['favorite']:
        delta['favorite'] = True
    delta['tags'] = list(dict.fromkeys(a['tags'] + b['tags']))
    db.execute('UPDATE docs SET pid=? WHERE pid=?', (dst,src))
    db.execute('UPDATE chats SET pid=? WHERE pid=?', (dst,src))
    if src in notebooks:
        db.execute('UPDATE notebooks SET pid=? WHERE pid=?', (dst,src))
    saved = shelf.save(db, delta, dst)
    payload = {'docs':moving,'notebook':src in notebooks,
               'fields':{k:[a.get(k,''),saved[k]] for k in delta if a.get(k) != saved[k]}}
    now = time.time()
    db.execute('INSERT INTO trash(pid,deleted) VALUES(?,?)', (src,now))
    db.execute('INSERT INTO library_merges(source,target,payload,created) VALUES(?,?,?,?)',
               (src,dst,dump(payload),now))
    return saved


def undo(db, shelf, src):
    row = db.execute('SELECT * FROM library_merges WHERE source=?', (src,)).fetchone()
    if not row:
        raise HTTPException(404, '找不到此合并记录。')
    dst, payload = row['target'], json.loads(row['payload'])
    idle(db, src, dst)
    current = shelf.paper(db, dst)
    # Never overwrite a later field edit. Notes and translations follow the document.
    changes = {k:before for k,(before,after) in payload['fields'].items() if current[k] == after}
    if 'abstract' in payload['fields'] and 'abstract' not in changes:
        conflict('合并后摘要已变化，请先核对原摘要。')
    if 'published' in changes and 'year' not in changes:
        changes['year'] = current['year']
    for did in payload['docs']:
        if not db.execute('UPDATE docs SET pid=? WHERE id=? AND pid=?',(src,did,dst)).rowcount:
            conflict('附件已变化，无法自动拆分。')
        db.execute("UPDATE chats SET pid=? WHERE pid=? AND json_extract(body,'$.doc')=?",(src,dst,did))
    if payload['notebook']:
        db.execute('UPDATE notebooks SET pid=? WHERE pid=?',(src,dst))
    db.execute('DELETE FROM library_merges WHERE source=?',(src,))
    db.execute('DELETE FROM trash WHERE pid=?',(src,))
    shelf.save(db, changes, dst)
    restored = shelf.paper(db, src)
    register(db, restored['collection'])
    return restored


def routes(app, shelf):
    @app.get('/api/duplicates')
    def find():
        with shelf.db() as db:
            return duplicates(db)

    @app.post('/api/merge')
    def commit(item: Pair):
        with shelf.db(True) as db:
            return merge(db, shelf, item)

    @app.get('/api/merges')
    def history():
        with shelf.db() as db:
            return [dict(r) for r in db.execute('''SELECT m.source,m.target,m.created,
                json_extract(s.meta,'$.title') oldTitle,json_extract(t.meta,'$.title') title
                FROM library_merges m JOIN papers s ON m.source=s.id JOIN papers t ON m.target=t.id
                ORDER BY m.created DESC''')]

    @app.post('/api/merge/{source}/undo')
    def restore(source: str):
        with shelf.db(True) as db:
            return undo(db, shelf, source)
