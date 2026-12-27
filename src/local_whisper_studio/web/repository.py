"""A single personal workspace. PostgreSQL in Compose, SQLite for standalone use."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path


class Conflict(Exception):
    pass


class Repository:
    def __init__(self, path: Path, postgres: dict | None = None):
        self.path = path
        self.postgres = postgres
        with self.transaction() as run:
            run("""CREATE TABLE IF NOT EXISTS meetings (
                id TEXT PRIMARY KEY, started TEXT NOT NULL, state TEXT NOT NULL,
                revision INTEGER NOT NULL, info TEXT NOT NULL, content TEXT NOT NULL
            )""")
            run("""CREATE TABLE IF NOT EXISTS workspace (
                kind TEXT NOT NULL, id TEXT NOT NULL, version INTEGER NOT NULL,
                payload TEXT NOT NULL, PRIMARY KEY (kind, id)
            )""")
            run("CREATE INDEX IF NOT EXISTS queue ON meetings (state, started)")
            run("""CREATE TABLE IF NOT EXISTS revisions (
                id TEXT NOT NULL, revision INTEGER NOT NULL, info TEXT NOT NULL,
                content TEXT NOT NULL, PRIMARY KEY (id, revision)
            )""")

    @contextmanager
    def transaction(self):
        if self.postgres:
            import psycopg
            with psycopg.connect(**self.postgres, connect_timeout=5) as db:
                yield lambda sql, args=(): db.execute(sql.replace("?", "%s"), args)
        else:
            with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
                yield db.execute

    def current(self, item):
        with self.transaction() as run:
            return bool(run("SELECT 1 FROM meetings WHERE id=? AND revision=?",
                            (item["id"], item["revision"])).fetchone())

    def pending(self):
        with self.transaction() as run:
            found = run("SELECT id FROM meetings WHERE state IN ('queued','running') "
                        "ORDER BY started, id LIMIT 1").fetchone()
            return found[0] if found else None

    def list(self):
        with self.transaction() as run:
            rows = run("SELECT info FROM meetings ORDER BY started DESC, id").fetchall()
        return [json.loads(info) for info, in rows]

    def get(self, key):
        with self.transaction() as run:
            row = run("SELECT info, content FROM meetings WHERE id=?", (key,)).fetchone()
        if not row:
            raise KeyError(key)
        return {**json.loads(row[0]), **json.loads(row[1])}

    def save(self, item):
        with self.transaction() as run:
            return self.write(run, item)

    @staticmethod
    def write(run, item):
        info = item.copy()
        info["people"] = sorted({s["person_id"] for s in item["segments"] if s.get("person_id")})
        previous = info["revision"]
        info["revision"] += 1
        content = {k: info.pop(k) for k in ("segments", "summary")}
        if "notes" in info:
            content["notes"] = info.pop("notes")
        info["hasSummary"] = bool(content["summary"])
        values = (info["state"], info["revision"], json.dumps(info, ensure_ascii=False),
                  json.dumps(content, ensure_ascii=False, allow_nan=False), info["id"])
        if previous:
            if item["state"] == "ready":
                run("""INSERT INTO revisions (id, revision, info, content)
                    SELECT id, revision, info, content FROM meetings
                    WHERE id=? AND revision=? AND state='ready'
                    ON CONFLICT DO NOTHING""", (item["id"], previous))
            cursor = run("""UPDATE meetings SET state=?, revision=?, info=?, content=?
                WHERE id=? AND revision=?""", (*values, previous))
        else:
            cursor = run("""INSERT INTO meetings (state, revision, info, content, id, started)
                VALUES (?,?,?,?,?,?) ON CONFLICT DO NOTHING""", (*values, info["started"]))
        if cursor.rowcount != 1:
            raise Conflict
        return {**info, **content}
