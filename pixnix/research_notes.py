"""Explicitly saved research drafts. Excerpt numbering survives deletion and merge."""
import re
import time

from fastapi import HTTPException
from pydantic import Field

from .research import Selection, Strict
from .store import uid


class Content(Strict):
    title: str = Field(min_length=1, max_length=160)
    text: str = Field(min_length=1, max_length=40000)

    def check_labels(self, count):
        labels = {f'[S{i}]' for i in range(1, count+1)}
        if not self.title.isprintable() or any(m[0] not in labels for m in re.finditer(r'\[S\d+\]', self.text)):
            raise ValueError('标题或来源编号无效，请核对。')


class Draft(Content, Selection):
    pass


class Update(Content):
    rev: int = Field(ge=1)


_SELECT = '''SELECT s.id,s.position,s.did AS doc,d.pid,s.page,s.block,s.quote,s.offset
             FROM research_sources s JOIN active_docs d ON d.id=s.did'''


def _source(row):
    return {**row, 'side': 'en', 'region': None}


def _detail(db, key):
    row = db.execute('SELECT * FROM research_notes WHERE id=?', (key,)).fetchone()
    if not row:
        raise HTTPException(404, '笔记不存在。')
    sources = [None] * row['count']
    for ref in db.execute(_SELECT + ' WHERE s.note=?', (key,)):
        sources[ref['position']] = _source(ref)
    return {**row, 'sources': sources}


def routes(app, shelf):
    @app.get('/api/research/notes')
    def notes():
        with shelf.db() as db:
            return [dict(r) for r in db.execute('''SELECT id,title,count,rev,updated FROM research_notes
                                                   ORDER BY updated DESC,id''')]

    @app.get('/api/research-source/{key}')
    def source(key: str):
        with shelf.db() as db:
            row = db.execute(_SELECT + ' WHERE s.id=?', (key,)).fetchone()
            if not row:
                raise HTTPException(404, '出处已删除或在回收站中。')
            return _source(row)

    @app.get('/api/research/notes/{key}')
    def detail(key: str):
        with shelf.db() as db:
            db.execute('BEGIN')
            return _detail(db, key)

    @app.post('/api/research/notes')
    def save(item: Draft):
        key = uid()
        item.check_labels(len(item.sources))
        with shelf.db(True) as db:
            item.check(db)
            db.execute('INSERT INTO research_notes(id,title,text,count,updated) VALUES(?,?,?,?,?)',
                       (key, item.title, item.text, len(item.sources), time.time()))
            db.executemany('''INSERT INTO research_sources(id,note,position,did,page,block,quote,offset)
                              VALUES(?,?,?,?,?,?,?,?)''',
                           [(uid(), key, i, s.doc, s.page, s.block, s.quote, s.offset)
                            for i, s in enumerate(item.sources)])
            return _detail(db, key)

    @app.patch('/api/research/notes/{key}')
    def edit(key: str, item: Update):
        with shelf.db(True) as db:
            row = db.execute('SELECT count FROM research_notes WHERE id=? AND rev=?', (key, item.rev)).fetchone()
            if not row:
                raise HTTPException(409, '笔记已变化，请复制当前文字后重新打开。')
            item.check_labels(row[0])
            db.execute('UPDATE research_notes SET title=?,text=?,updated=?,rev=rev+1 WHERE id=?',
                       (item.title, item.text, time.time(), key))
            return _detail(db, key)

    @app.delete('/api/research/notes/{key}')
    def remove(key: str, rev: int):
        with shelf.db(True) as db:
            if not db.execute('DELETE FROM research_notes WHERE id=? AND rev=?', (key, rev)).rowcount:
                raise HTTPException(409, '笔记已变化，请重新打开。')
            return {'deleted': key}
