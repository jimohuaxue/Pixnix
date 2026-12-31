"""Research projects are independent of folders and never own documents."""
import unicodedata
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .store import dump, uid


class Name(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)

    @field_validator('name')
    @classmethod
    def clean(cls, value):
        if not value.isprintable():
            raise ValueError('项目名称不能包含控制字符。')
        return ' '.join(value.split())

    def write(self, db, key):
        norm = unicodedata.normalize('NFKC', self.name).casefold()
        if db.execute('SELECT 1 FROM projects WHERE normalized=? AND id<>?', (norm, key)).fetchone():
            raise HTTPException(409, '已有同名研究项目。')
        db.execute('''INSERT INTO projects VALUES(?,?,?) ON CONFLICT(id) DO UPDATE
                      SET name=excluded.name, normalized=excluded.normalized''', (key, self.name, norm))
        return {'id': key, 'name': self.name}


class Membership(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['add', 'remove']
    ids: list[str] = Field(min_length=1, max_length=5000)


def require(db, key):
    row = db.execute('SELECT name FROM projects WHERE id=?', (key,)).fetchone()
    if not row:
        raise HTTPException(404, '研究项目已不存在，请刷新。')
    return row[0]


def add(db, key, ids):
    # Don't create a second membership on a merge target when the source already belongs.
    db.execute("""INSERT INTO project_papers(project,pid)
        SELECT :key,value FROM json_each(:ids)
        EXCEPT SELECT project,pid FROM active_project_papers WHERE project=:key""",
               {'key': key, 'ids': dump(ids)})


def on_import(db, key, ids):
    if key:
        if not isinstance(key, str):
            raise ValueError('无效的项目。')
        require(db, key)
        add(db, key, ids)


def routes(app, shelf):
    @app.get('/api/projects')
    def projects():
        with shelf.db() as db:
            rows = db.execute('''SELECT p.id,p.name,m.pid FROM projects p
                LEFT JOIN active_project_papers m ON m.project=p.id ORDER BY p.normalized,m.pid''')
            result = {}
            for key, name, pid in rows:
                group = result.setdefault(key, {'id': key, 'name': name, 'ids': []})
                if pid is not None:
                    group['ids'].append(pid)
            return list(result.values())

    @app.post('/api/projects')
    def create(item: Name):
        with shelf.db(True) as db:
            return item.write(db, uid())

    @app.patch('/api/projects/{key}')
    def rename(key: str, item: Name):
        with shelf.db(True) as db:
            require(db, key)
            return item.write(db, key)

    @app.delete('/api/projects/{key}')
    def delete(key: str, data: dict):
        with shelf.db(True) as db:
            if data != {'confirm': require(db, key)}:
                raise HTTPException(409, '项目名称有变化，请刷新后确认。')
            db.execute('DELETE FROM projects WHERE id=?', (key,))
            return {'deleted': key}

    @app.post('/api/projects/{key}/members')
    def change(key: str, item: Membership):
        with shelf.db(True) as db:
            require(db, key)
            ids = list(dict.fromkeys(item.ids))
            params = {'key': key, 'ids': dump(ids)}
            if db.execute("""SELECT value FROM json_each(:ids)
                    EXCEPT SELECT id FROM active_papers LIMIT 1""", params).fetchone():
                raise HTTPException(409, '所选文献有变化，请刷新后重试。')
            if item.action == 'add':
                add(db, key, ids)
            else:
                db.execute("""DELETE FROM project_papers WHERE project=:key AND pid IN (
                    SELECT value FROM json_each(:ids) UNION SELECT source FROM library_merges
                    WHERE target IN (SELECT value FROM json_each(:ids)))""", params)
            return {'ok': True}
