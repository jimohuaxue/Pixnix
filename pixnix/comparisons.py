"""Saved comparison views pin row identities and column order, not copies of evidence."""
import json
import sqlite3
import unicodedata
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .store import dump, uid


class Columns(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)
    metrics: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(min_length=1, max_length=100)
    method: Literal['', '实验', '仿真', '理论', '未分类'] = ''

    @field_validator('metrics')
    @classmethod
    def unique(cls, metrics):
        if len(set(metrics)) != len(metrics):
            raise ValueError('同一指标只能出现一次。')
        return metrics

    def values(self):
        if not self.name.isprintable():
            raise ValueError('表名不能含有控制字符。')
        normalized = unicodedata.normalize('NFKC', self.name).casefold()
        return self.name, normalized, dump(self.metrics), self.method


class Create(Columns):
    ids: list[str] = Field(default_factory=list, max_length=1000)
    template: bool = False


class Update(Columns):
    rev: int = Field(ge=1)


def _views(db):
    # Project-style alias resolution preserves both original rows on undo.
    views = {}
    for row in db.execute('''SELECT c.*,r.pid AS original, p.id AS active FROM comparisons c
            LEFT JOIN comparison_papers r ON r.cid=c.id
            LEFT JOIN library_merges m ON m.source=r.pid
            LEFT JOIN active_papers p ON p.id=coalesce(m.target,r.pid)
            ORDER BY c.normalized,r.position'''):
        key = row['id']
        if key not in views:
            views[key] = {'id': key, 'name': row['name'], 'metrics': json.loads(row['metrics']),
                          'method': row['method'], 'rev': row['rev'], 'template': bool(row['template']),
                          'ids': [], 'missing': 0}
        view = views[key]
        if row['original'] and not row['active']:
            view['missing'] += 1
        elif row['active'] and row['active'] not in view['ids']:
            view['ids'].append(row['active'])
    return views


def _require(db, key, rev):
    row = db.execute('SELECT rev FROM comparisons WHERE id=?', (key,)).fetchone()
    if not row or row['rev'] != rev:
        raise HTTPException(409, '对比表或模板已变化，请重新打开。')


def routes(app, shelf):
    @app.get('/api/comparisons')
    def views():
        with shelf.db() as db:
            return list(_views(db).values())

    @app.post('/api/comparisons')
    def save(item: Create):
        if item.template == bool(item.ids) or len(item.ids) != len(set(item.ids)):
            raise ValueError('对比表需要选择文献，指标模板不保存文献。')
        key = uid()
        with shelf.db(True) as db:
            count = db.execute('SELECT count(*) FROM active_papers WHERE id IN (SELECT value FROM json_each(?))',
                               (dump(item.ids),)).fetchone()[0]
            if count != len(item.ids):
                raise HTTPException(409, '所选文献已变化，请重新选择。')
            try:
                db.execute('''INSERT INTO comparisons(id,name,normalized,metrics,method,template)
                              VALUES(?,?,?,?,?,?)''', (key, *item.values(), item.template))
            except sqlite3.IntegrityError:
                raise HTTPException(409, '已有同名对比表或模板。') from None
            db.executemany('INSERT INTO comparison_papers(cid,pid,position) VALUES(?,?,?)',
                           [(key, pid, i) for i, pid in enumerate(item.ids)])
            return _views(db)[key]

    @app.patch('/api/comparisons/{key}')
    def update(key: str, item: Update):
        with shelf.db(True) as db:
            _require(db, key, item.rev)
            try:
                db.execute('''UPDATE comparisons SET name=?,normalized=?,metrics=?,method=?,rev=rev+1
                              WHERE id=?''', (*item.values(), key))
            except sqlite3.IntegrityError:
                raise HTTPException(409, '已有同名对比表或模板。') from None
            return _views(db)[key]

    @app.delete('/api/comparisons/{key}')
    def delete(key: str, rev: int):
        with shelf.db(True) as db:
            _require(db, key, rev)
            db.execute('DELETE FROM comparisons WHERE id=?', (key,))
            return {'deleted': key}
