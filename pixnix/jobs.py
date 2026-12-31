"""Serial document jobs. Results and progress survive closing the browser."""
import json
import logging
import sys
import threading
import time
from collections import deque
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

from . import ai, preferences, storage, typeset, vision
from .store import uid

ACTIVE = ('queued', 'running', 'stopping')


def _lock(lease):
    if sys.platform == 'win32':
        import msvcrt

        lease.seek(0)
        try:
            msvcrt.locking(lease.fileno(), msvcrt.LK_NBLCK, 1)
        except PermissionError as exc:
            raise BlockingIOError from exc
    else:
        import fcntl

        fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)


class Start(BaseModel):
    doc: str = Field(min_length=1, max_length=64)
    kind: Literal['translate', 'scan', 'typeset']
    equation: int | None = Field(None, ge=0)
    mode: Literal['api', 'local']
    model: str = Field(max_length=200)
    base: str = Field(max_length=1000)

    def check(self, cfg):
        if (self.mode, self.model, self.base) != (cfg.mode, cfg.model, cfg.base):
            raise HTTPException(409, '模型或端点已变更，请刷新后重新确认。')


def remaining(db, doc):
    row = db.execute('SELECT blocks FROM active_docs WHERE id=?', (doc,)).fetchone()
    if not row:
        raise HTTPException(404, '附件已删除')
    translated = {r[0] for r in db.execute('SELECT block FROM translations WHERE did=?', (doc,))}
    return [b for b in json.loads(row[0]) if b['id'] not in translated and not b.get('zh')
            and b.get('en', '').strip() and b['kind'] not in ('reference', 'page')]


class Queue:
    def __init__(self, shelf, config, plan):
        self.plan = plan
        self.shelf = shelf
        self.config = config
        self.lock = threading.Lock()
        self.pending = deque()
        self.lease = None
        with shelf.db(True) as db:
            db.execute('''CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, doc TEXT NOT NULL REFERENCES docs(id) ON DELETE CASCADE,
                kind TEXT NOT NULL, model TEXT NOT NULL, state TEXT NOT NULL, total INTEGER NOT NULL,
                done INTEGER DEFAULT 0, error TEXT DEFAULT '', created REAL NOT NULL, UNIQUE(doc,kind))''')
        # Acquire only on demand, so a second service (e.g. Word) can share the shelf.
        if self.acquire():
            self.release()

    def acquire(self):
        lease = (self.shelf.home / '.jobs.lock').open('a')
        try:
            _lock(lease)
        except BlockingIOError:
            lease.close()
            return False
        with self.shelf.db(True) as db:
            db.execute("UPDATE jobs SET state='stopped',error='服务中断，已保留完成的部分' "
                       "WHERE state IN (?,?,?)", ACTIVE)
        self.lease = lease
        return True

    def release(self):
        self.lease.close()
        self.lease = None

    def submit(self, item):
        cfg = self.config()
        item.check(cfg)
        skip = set()
        if item.kind == 'typeset':
            equations = self.plan(item.doc)['equations']
            if item.equation is not None and item.equation >= len(equations):
                raise ValueError('找不到对应公式。')
        if item.kind == 'translate':
            with self.shelf.db() as db:
                pdf = db.execute("SELECT 1 FROM docs WHERE id=? AND lower(filename) LIKE '%.pdf'",
                                 (item.doc,)).fetchone()
            if pdf:
                overlay = self.plan(item.doc)
                skip = {bid for eq in overlay['equations'] for bid in eq['blocks']}
        with self.lock:
            idle = self.lease is None
            if idle and not self.acquire():
                raise HTTPException(409, '另一服务正在处理此库，请在该服务中排队。')
            try:
                with self.shelf.db(True) as db:
                    if not db.execute('SELECT 1 FROM active_docs WHERE id=?', (item.doc,)).fetchone():
                        raise HTTPException(404, '附件已删除')
                    found = db.execute('SELECT state FROM jobs WHERE doc=? AND kind=?',
                                       (item.doc, item.kind)).fetchone()
                    if found and found[0] in ACTIVE:
                        raise HTTPException(409, '此附件已有相同任务')
                    if item.kind == 'scan':
                        if cfg.mode != 'api':
                            raise ValueError('请先选择支持图片的 API 模型')
                        units = vision.unscanned(db, item.doc)
                    elif item.kind == 'typeset':
                        units = typeset.available(db, item.doc, equations)
                        if item.equation is not None:
                            units = [eq for eq in units if eq is equations[item.equation]]
                    else:
                        units = [b for b in remaining(db, item.doc) if b['id'] not in skip]
                    if not units:
                        raise ValueError('没有待处理的内容')
                    key = uid()
                    db.execute('INSERT OR REPLACE INTO jobs (id,doc,kind,model,state,total,created) '
                               'VALUES (?,?,?,?,?,?,?)', (key, item.doc, item.kind, cfg.public()['active'],
                                                          'queued', len(units), time.time()))
                    record = dict(db.execute('SELECT * FROM jobs WHERE id=?', (key,)).fetchone())
            except Exception:
                if idle:
                    self.release()
                raise
            self.pending.append((key, item, units))
            if idle:
                threading.Thread(target=self.drain, name='pixnix-documents', daemon=True).start()
            return record

    def drain(self):
        while True:
            with self.lock:
                if not self.pending:
                    self.release()
                    return
                key, item, units = self.pending.popleft()
            try:
                self.run(key, item, units)
            except (HTTPException, ValueError) as exc:
                detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
                self.finish(key, 'failed', detail[:300])
            except Exception:
                logging.getLogger(__name__).exception('Document job failed: %s', key)
                self.finish(key, 'failed', '处理失败，已保留完成的部分')

    def finish(self, key, state, error=''):
        with self.shelf.db(True) as db:
            db.execute('UPDATE jobs SET state=?,error=? WHERE id=?', (state, error, key))

    def run(self, key, item, units):
        unclear = []
        for index, block in enumerate(units):
            with self.shelf.db(True) as db:
                active = db.execute("UPDATE jobs SET state='running' WHERE id=? AND state IN ('queued','running')",
                                    (key,)).rowcount
                if not active:
                    db.execute("UPDATE jobs SET state='stopped' WHERE id=?", (key,))
                    return
            if storage.location(self.shelf.profile)['path'] != str(self.shelf.home):
                raise ValueError('文献库位置已变更，任务已停止。')
            cfg = self.config()
            item.check(cfg)
            token = preferences.active.set(preferences.read(self.shelf.profile))
            try:
                if item.kind == 'scan':
                    vision.scan_page(self.shelf, item.doc, block, cfg)
                elif item.kind == 'typeset':
                    try:
                        typeset.transcribe(self.shelf, item.doc, block, cfg, self.plan(item.doc)['equations'])
                    except typeset.UnclearFormula as exc:
                        unclear.append(str(exc))
                        continue
                else:
                    request = ai.Request(doc=item.doc, block=block['id'])
                    _, blocks, current = ai.context(self.shelf, request)
                    if block != current:
                        raise ValueError('原文已修改，请重新确认。')
                    with self.shelf.db() as db:
                        exists = db.execute('SELECT 1 FROM translations WHERE did=? AND block=?',
                                            (item.doc, request.block)).fetchone()
                    if not exists:
                        ai.translate_block(self.shelf, request, blocks, block, cfg, missing_only=True)
            finally:
                preferences.active.reset(token)
            with self.shelf.db(True) as db:
                db.execute('UPDATE jobs SET done=? WHERE id=?', (index + 1 - len(unclear), key))
        if unclear:
            self.finish(key, 'failed', f'{len(unclear)} 条未排版。{unclear[0]}')
        else:
            self.finish(key, 'done')


def routes(app, shelf, config, plan):
    queue = Queue(shelf, config, plan)

    @app.get('/api/jobs')
    def status():
        with shelf.db() as db:
            return [dict(r) for r in db.execute('''SELECT jobs.*, docs.pid, docs.part, docs.filename, e.label,
                json_extract(papers.meta,'$.title') AS title FROM jobs
                JOIN docs ON jobs.doc=docs.id JOIN active_papers papers ON docs.pid=papers.id
                LEFT JOIN doc_editions e ON e.did=docs.id ORDER BY jobs.created DESC''')]

    @app.post('/api/jobs', status_code=202)
    def submit(item: Start):
        return queue.submit(item)

    @app.post('/api/jobs/{key}/stop')
    def stop(key: str):
        with shelf.db(True) as db:
            db.execute("""UPDATE jobs SET state=CASE state WHEN 'queued' THEN 'stopped' ELSE 'stopping' END
                          WHERE id=? AND state IN ('queued','running')""", (key,))
            row = db.execute('SELECT * FROM jobs WHERE id=? AND doc IN (SELECT id FROM active_docs)', (key,)).fetchone()
            if not row:
                raise HTTPException(404, '任务不存在')
            return dict(row)

    @app.get('/api/docs/{did}/translations')
    def translations(did: str):
        with shelf.db() as db:
            return {r['block']: {'zh': r['zh'], 'model': r['model']} for r in db.execute(
                'SELECT block,zh,model FROM translations WHERE did=? AND did IN (SELECT id FROM active_docs)', (did,))}
