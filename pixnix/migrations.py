"""Versioned SQLite schema for the library."""

import hashlib
import os
import sqlite3
import tempfile
from pathlib import Path

VERSION = 8

SCHEMA_V1 = (
    """CREATE TABLE IF NOT EXISTS papers (
        id TEXT PRIMARY KEY, meta TEXT NOT NULL, normalized TEXT UNIQUE NOT NULL,
        doi TEXT UNIQUE, created REAL, opened REAL DEFAULT 0)""",
    """CREATE TABLE IF NOT EXISTS docs (
        id TEXT PRIMARY KEY, pid TEXT REFERENCES papers(id) ON DELETE CASCADE,
        part TEXT, filename TEXT, blocks TEXT, pages INTEGER, raw BLOB,
        UNIQUE(pid, part))""",
    """CREATE TABLE IF NOT EXISTS assets (
        did TEXT REFERENCES docs(id) ON DELETE CASCADE, name TEXT, data BLOB, PRIMARY KEY(did,name))""",
    """CREATE TABLE IF NOT EXISTS notes (
        id TEXT PRIMARY KEY, did TEXT REFERENCES docs(id) ON DELETE CASCADE, body TEXT, created REAL)""",
    "CREATE INDEX IF NOT EXISTS notes_did ON notes(did)",
    """CREATE TABLE IF NOT EXISTS chats (
        id TEXT PRIMARY KEY, pid TEXT REFERENCES papers(id) ON DELETE CASCADE, body TEXT, created REAL)""",
    """CREATE TABLE IF NOT EXISTS translations (
        did TEXT REFERENCES docs(id) ON DELETE CASCADE, block TEXT, zh TEXT, model TEXT,
        PRIMARY KEY(did,block))""",
    """CREATE TABLE IF NOT EXISTS trash (
        pid TEXT PRIMARY KEY REFERENCES papers(id) ON DELETE CASCADE,
        deleted REAL NOT NULL)""",
    """CREATE VIEW IF NOT EXISTS active_papers AS
        SELECT p.* FROM papers p WHERE NOT EXISTS (SELECT 1 FROM trash WHERE pid=p.id)""",
    """CREATE VIEW IF NOT EXISTS active_docs AS
        SELECT d.* FROM docs d JOIN active_papers p ON d.pid=p.id""",
    """CREATE TABLE IF NOT EXISTS doc_hashes (
        did TEXT PRIMARY KEY REFERENCES docs(id) ON DELETE CASCADE,
        digest TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS doc_hashes_digest ON doc_hashes(digest)",
    """CREATE TABLE IF NOT EXISTS library_merges (
        source TEXT PRIMARY KEY REFERENCES papers(id) ON DELETE CASCADE,
        target TEXT NOT NULL REFERENCES papers(id) ON DELETE RESTRICT,
        payload TEXT NOT NULL, created REAL NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS library_merges_target ON library_merges(target)",
    """CREATE VIEW IF NOT EXISTS trashed_papers AS
        SELECT p.*,t.deleted FROM trash t JOIN papers p ON t.pid=p.id
        WHERE NOT EXISTS (SELECT 1 FROM library_merges m WHERE m.source=p.id)""",
    """CREATE TABLE IF NOT EXISTS library_changes (
        id TEXT PRIMARY KEY, pid TEXT NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
        kind TEXT NOT NULL, payload TEXT NOT NULL, created REAL NOT NULL)""",
)


def _snapshot(shelf, version):
    # The writer owns the migration lock. Back up through a second connection:
    # sqlite3_backup cannot read from its own open write transaction.
    from .backups import snapshot
    from .store import uid

    with tempfile.TemporaryDirectory(dir=shelf.home) as tmp:
        path = Path(tmp) / f"pre-migration-v{version}-{uid()}.sqlite3"
        snapshot(shelf, path)
        path.chmod(0o600)
        os.link(path, shelf.home / path.name)


def _backfill_hashes(db):
    for rowid, did in db.execute("SELECT rowid,id FROM docs WHERE raw IS NOT NULL"):
        digest = hashlib.sha256()
        with db.blobopen("docs", "raw", rowid, readonly=True) as raw:
            while chunk := raw.read(1024 * 1024):
                digest.update(chunk)
        db.execute(
            "INSERT OR REPLACE INTO doc_hashes VALUES(?,?)", (did, digest.hexdigest())
        )


def _allow_distinct_editions(db):
    # SQLite cannot remove a UNIQUE table constraint in place. Only rebuild the
    # small parent table; keep all referencing rows and the original paper IDs.
    if [r[1] for r in db.execute('PRAGMA table_info(papers)')] != [
        'id', 'meta', 'normalized', 'doi', 'created', 'opened'
    ] or db.execute("SELECT 1 FROM sqlite_schema WHERE tbl_name='papers' AND type IN ('index','trigger') AND sql IS NOT NULL").fetchone():
        raise ValueError('题录表有未知字段、索引或触发器，已取消升级。')
    db.execute('DROP VIEW IF EXISTS active_docs')
    db.execute('DROP VIEW IF EXISTS active_papers')
    db.execute('DROP VIEW IF EXISTS trashed_papers')
    db.execute('''CREATE TABLE papers_v2 (
        id TEXT PRIMARY KEY, meta TEXT NOT NULL, normalized TEXT NOT NULL,
        doi TEXT UNIQUE, created REAL, opened REAL DEFAULT 0)''')
    db.execute('INSERT INTO papers_v2 SELECT id,meta,normalized,doi,created,opened FROM papers')
    db.execute('DROP TABLE papers')
    db.execute('ALTER TABLE papers_v2 RENAME TO papers')
    db.execute('CREATE INDEX papers_by_title ON papers(normalized)')
    for statement in SCHEMA_V1:
        if statement.startswith('CREATE VIEW'):
            db.execute(statement)
    # Only two non-empty, distinct DOIs disambiguate an identical normalized title.
    for event, name in [('INSERT', 'insert'), ('UPDATE OF normalized,doi', 'update')]:
        db.execute(f'''CREATE TRIGGER paper_title_{name} BEFORE {event} ON papers
            WHEN EXISTS (SELECT 1 FROM papers WHERE normalized=NEW.normalized
                AND id<>NEW.id AND (doi IS NULL OR NEW.doi IS NULL))
            BEGIN SELECT RAISE(ABORT,'ambiguous paper title'); END''')


def migrate(shelf, db):
    if db.execute("PRAGMA user_version").fetchone()[0] == VERSION:
        return
    # Foreign key enforcement must be disabled before BEGIN to avoid cascades
    # during the parent swap. Check every relationship before committing.
    db.execute('PRAGMA foreign_keys=OFF')
    try:
        _upgrade(shelf, db)
    finally:
        db.execute('PRAGMA foreign_keys=ON')


def _upgrade(shelf, db):
    with db:
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == VERSION:
            return  # Another process finished while we waited for the lock.
        if version not in (0, 1, 2, 3, 4, 5, 6, 7):
            raise ValueError("文献库版本不受支持，请检查 Pixnix 版本。")
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
            try:
                _snapshot(shelf, version)
            except (OSError, sqlite3.Error, ValueError) as exc:
                raise ValueError(
                    "无法创建或验证迁移前快照，已取消升级。请检查库文件、目录权限和剩余空间。"
                ) from exc
        if version == 0:
            for statement in SCHEMA_V1:
                db.execute(statement)
        if db.execute("SELECT 1 FROM papers WHERE NOT json_valid(meta)").fetchone():
            raise ValueError("文献元数据损坏，请检查原库或从备份恢复。")
        if version == 0:
            _backfill_hashes(db)
        if version < 2:
            _allow_distinct_editions(db)
        if version < 3:
            db.execute('''CREATE TABLE projects (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, normalized TEXT NOT NULL UNIQUE)''')
            db.execute('''CREATE TABLE project_papers (
                project TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                pid TEXT NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
                PRIMARY KEY(project,pid))''')
            db.execute('CREATE INDEX projects_by_paper ON project_papers(pid)')
            # Keep the original links while merged, so unmerge restores their provenance.
            db.execute('''CREATE VIEW active_project_papers AS
                SELECT DISTINCT m.project,p.id AS pid FROM project_papers m
                LEFT JOIN library_merges a ON a.source=m.pid
                JOIN active_papers p ON p.id=coalesce(a.target,m.pid)''')
        db.execute("""CREATE TABLE IF NOT EXISTS doc_editions (
            did TEXT PRIMARY KEY REFERENCES docs(id) ON DELETE CASCADE,
            label TEXT NOT NULL, source TEXT NOT NULL, created REAL NOT NULL)""")
        db.execute('''CREATE TABLE IF NOT EXISTS evidence (
            id TEXT PRIMARY KEY, did TEXT NOT NULL REFERENCES docs(id) ON DELETE CASCADE,
            anchor TEXT NOT NULL, body TEXT NOT NULL, rev INTEGER NOT NULL DEFAULT 1,
            created REAL NOT NULL)''')
        db.execute('CREATE INDEX IF NOT EXISTS evidence_by_doc ON evidence(did)')
        db.execute('''CREATE TABLE IF NOT EXISTS comparisons (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, normalized TEXT UNIQUE NOT NULL,
            metrics TEXT NOT NULL, method TEXT NOT NULL, template INTEGER NOT NULL,
            rev INTEGER NOT NULL DEFAULT 1)''')
        db.execute('''CREATE TABLE IF NOT EXISTS comparison_papers (
            cid TEXT NOT NULL REFERENCES comparisons(id) ON DELETE CASCADE,
            pid TEXT NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
            position INTEGER NOT NULL, PRIMARY KEY(cid,pid))''')
        db.execute('CREATE INDEX IF NOT EXISTS comparisons_by_paper ON comparison_papers(pid)')
        db.execute('''CREATE TABLE IF NOT EXISTS research_notes (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, text TEXT NOT NULL, count INTEGER NOT NULL,
            updated REAL NOT NULL, rev INTEGER NOT NULL DEFAULT 1)''')
        db.execute('''CREATE TABLE IF NOT EXISTS research_sources (
            id TEXT PRIMARY KEY, note TEXT NOT NULL REFERENCES research_notes(id) ON DELETE CASCADE,
            position INTEGER NOT NULL, did TEXT NOT NULL REFERENCES docs(id) ON DELETE CASCADE,
            page INTEGER, block TEXT NOT NULL, quote TEXT NOT NULL, offset INTEGER, UNIQUE(note,position))''')
        db.execute('CREATE INDEX IF NOT EXISTS research_by_doc ON research_sources(did)')
        db.execute('''CREATE TABLE IF NOT EXISTS paper_covers (
            pid TEXT PRIMARY KEY REFERENCES papers(id) ON DELETE CASCADE,
            id TEXT NOT NULL UNIQUE, kind TEXT NOT NULL CHECK(kind IN ('journal','issue')),
            image BLOB NOT NULL)''')
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("文献库外键完整性检查未通过，已取消升级。")
        db.execute(f"PRAGMA user_version={VERSION}")
