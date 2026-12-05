from __future__ import annotations

import json
import os
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .speakers import person_key

Record = dict[str, Any]
_SUMMARY_TABLES = {"summary_prompts", "summary_agents", "meeting_summaries"}

_JOB_COLUMNS = {
    "source",
    "renamed_to",
    "title",
    "description",
    "attendees",
    "attendee_contacts",
    "event_key",
    "meeting_url",
    "state",
    "progress",
    "stage",
    "error",
    "model",
    "diarize",
    "speaker_count",
    "result",
    "started",
    "ended",
    "origin",
    "stem",
    "names",
    "overrides",
    "track",
    "audio_duration",
    "audio_processed",
    "fingerprint",
    "batch_id",
    "capture_id",
    "capture_state",
    "diarization_state",
    "diarization_error",
    "diarization_progress",
    "summary_requested",
    "worker_pid",
}
_JOB_JSON = {"attendees", "attendee_contacts", "names", "overrides"}


def pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED
        try:
            # An exited process can keep its handle and PID until the last reference closes.
            return kernel32.WaitForSingleObject(handle, 0) == 258  # WAIT_TIMEOUT
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, source TEXT NOT NULL, renamed_to TEXT,
                    title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
                    attendees TEXT NOT NULL DEFAULT '[]', event_key TEXT, meeting_url TEXT,
                    state TEXT NOT NULL DEFAULT 'inbox', progress REAL NOT NULL DEFAULT 0,
                    stage TEXT, error TEXT, model TEXT, diarize INTEGER DEFAULT 1,
                    speaker_count INTEGER, result TEXT, started TEXT NOT NULL, ended TEXT,
                    origin TEXT NOT NULL, stem TEXT, names TEXT NOT NULL DEFAULT '{}',
                    overrides TEXT NOT NULL DEFAULT '{}', track INTEGER,
                    audio_duration REAL, audio_processed REAL NOT NULL DEFAULT 0,
                    fingerprint TEXT, batch_id TEXT, capture_id TEXT,
                    capture_state TEXT NOT NULL DEFAULT 'complete',
                    diarization_state TEXT NOT NULL DEFAULT 'off',
                    diarization_error TEXT, diarization_progress REAL NOT NULL DEFAULT 0,
                    summary_requested INTEGER NOT NULL DEFAULT 0,
                    worker_pid INTEGER
                );
                CREATE INDEX IF NOT EXISTS jobs_state ON jobs(state, started);
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS people (id TEXT PRIMARY KEY, name TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS person_names (
                    alias TEXT PRIMARY KEY, person_id TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS person_emails (
                    email TEXT PRIMARY KEY, person_id TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS recording_people (
                    job_id TEXT NOT NULL, person_id TEXT NOT NULL, PRIMARY KEY (job_id, person_id)
                );
                CREATE TABLE IF NOT EXISTS voice_examples (
                    job_id TEXT NOT NULL, person_id TEXT NOT NULL, start REAL NOT NULL,
                    end REAL NOT NULL, embedding TEXT,
                    PRIMARY KEY (job_id, person_id, start, end)
                );
                CREATE TABLE IF NOT EXISTS accounts (id TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS calendars (
                    account TEXT NOT NULL, id TEXT NOT NULL, data TEXT NOT NULL,
                    PRIMARY KEY (account, id)
                );
                CREATE TABLE IF NOT EXISTS events (
                    account TEXT NOT NULL, calendar TEXT NOT NULL, id TEXT PRIMARY KEY,
                    start TEXT NOT NULL, end TEXT NOT NULL, data TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS event_dates ON events(start, end);
                CREATE TABLE IF NOT EXISTS meeting_files (id TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS event_tags (id TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS recording_tags (id TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS tag_colors (tag TEXT PRIMARY KEY, color TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS destinations (id TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS uploads (
                    id TEXT PRIMARY KEY, data TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS summary_prompts (
                    id TEXT PRIMARY KEY, data TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS prompt_versions (
                    prompt_id TEXT NOT NULL, version INTEGER NOT NULL, name TEXT NOT NULL,
                    body TEXT NOT NULL, created_at TEXT NOT NULL,
                    PRIMARY KEY (prompt_id, version)
                );
                CREATE TABLE IF NOT EXISTS summary_agents (
                    id TEXT PRIMARY KEY, data TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS meeting_summaries (
                    id TEXT PRIMARY KEY, data TEXT NOT NULL
                );
            """)
            conn.execute("""
                INSERT OR IGNORE INTO recording_tags (id, data)
                SELECT jobs.id, event_tags.data FROM jobs
                JOIN event_tags ON event_tags.id = jobs.event_key
            """)
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(jobs)")}
            migrations = {
                "attendee_contacts": "ALTER TABLE jobs ADD COLUMN attendee_contacts TEXT "
                    "NOT NULL DEFAULT '[]'",
                "audio_duration": "ALTER TABLE jobs ADD COLUMN audio_duration REAL",
                "audio_processed": "ALTER TABLE jobs ADD COLUMN audio_processed REAL "
                    "NOT NULL DEFAULT 0",
                "fingerprint": "ALTER TABLE jobs ADD COLUMN fingerprint TEXT",
                "batch_id": "ALTER TABLE jobs ADD COLUMN batch_id TEXT",
                "capture_id": "ALTER TABLE jobs ADD COLUMN capture_id TEXT",
                "capture_state": "ALTER TABLE jobs ADD COLUMN capture_state TEXT NOT NULL "
                    "DEFAULT 'complete'",
                "diarization_state": "ALTER TABLE jobs ADD COLUMN diarization_state TEXT NOT NULL "
                    "DEFAULT 'off'",
                "diarization_error": "ALTER TABLE jobs ADD COLUMN diarization_error TEXT",
                "diarization_progress": "ALTER TABLE jobs ADD COLUMN diarization_progress REAL "
                    "NOT NULL DEFAULT 0",
                "summary_requested": "ALTER TABLE jobs ADD COLUMN summary_requested INTEGER "
                    "NOT NULL DEFAULT 0",
                "worker_pid": "ALTER TABLE jobs ADD COLUMN worker_pid INTEGER",
            }
            for column, sql in migrations.items():
                if column not in columns:
                    conn.execute(sql)
            conn.execute("CREATE INDEX IF NOT EXISTS jobs_fingerprint ON jobs(fingerprint)")
            conn.execute("CREATE INDEX IF NOT EXISTS jobs_batch ON jobs(batch_id, started)")
            conn.execute(
                "UPDATE jobs SET diarization_state = 'ready' "
                "WHERE state = 'review' AND diarization_state = 'off'"
            )

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    @staticmethod
    def job_data(row: sqlite3.Row) -> Record:
        data = dict(row)
        for name in _JOB_JSON:
            data[name] = json.loads(data[name])
        return data

    def add_job(
        self,
        *,
        id: str,
        source: str,
        title: str,
        started: str,
        ended: str | None,
        origin: str,
        **metadata: Any,
    ) -> bool:
        with self.connection() as conn:
            cursor = conn.execute(
                """INSERT OR IGNORE INTO jobs(id, source, title, started, ended, origin)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (id, source, title, started, ended, origin),
            )
            if cursor.rowcount and metadata:
                self._patch(conn, id, metadata)
            return bool(cursor.rowcount)

    @staticmethod
    def _patch(
        conn: sqlite3.Connection, job_id: str, values: Record, expected: str | None = None
    ) -> bool:
        if not values.keys() <= _JOB_COLUMNS:
            raise ValueError("Unknown job field")
        assignments = ", ".join(f"{column} = ?" for column in values)
        sql = f"UPDATE jobs SET {assignments} WHERE id = ?"
        params = [
            json.dumps(v, ensure_ascii=False) if k in _JOB_JSON else v for k, v in values.items()
        ]
        params.append(job_id)
        if expected:
            sql += " AND state = ?"
            params.append(expected)
        return bool(conn.execute(sql, params).rowcount)

    def patch(self, job_id: str, *, expected: str | None = None, **values: Any) -> bool:
        with self.connection() as conn:
            return self._patch(conn, job_id, values, expected)

    def job(self, job_id: str) -> Record:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            raise ValueError("Recording not found")
        return self.job_data(row)

    def jobs(self) -> list[Record]:
        with self.connection() as conn:
            rows = conn.execute("SELECT * FROM jobs ORDER BY started DESC").fetchall()
        return [self.job_data(row) for row in rows]

    def batch_jobs(self, batch_id: str) -> list[Record]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE batch_id = ? ORDER BY started", (batch_id,)
            ).fetchall()
        return [self.job_data(row) for row in rows]

    def find_fingerprint(self, fingerprint: str) -> Record | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE fingerprint = ? ORDER BY started LIMIT 1", (fingerprint,)
            ).fetchone()
        return self.job_data(row) if row else None

    def backfill_fingerprint(self, job_id: str, fingerprint: str) -> bool:
        with self.connection() as conn:
            return bool(conn.execute(
                "UPDATE jobs SET fingerprint = ? WHERE id = ? AND fingerprint IS NULL",
                (fingerprint, job_id),
            ).rowcount)

    def find_source(self, source: str) -> Record | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE source = ? OR renamed_to = ? ORDER BY started LIMIT 1",
                (source, source),
            ).fetchone()
        return self.job_data(row) if row else None

    def find_capture(self, capture_id: str) -> Record | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE capture_id = ? OR id = ?", (capture_id, capture_id)
            ).fetchone()
        return self.job_data(row) if row else None

    def recover(self) -> None:
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute("""
                SELECT id, state, diarization_state, worker_pid FROM jobs
                WHERE state = 'running' OR diarization_state = 'running'
            """).fetchall()
            for row in rows:
                if pid_alive(row["worker_pid"]):
                    continue
                patches = {"worker_pid": None}
                if row["state"] == "running":
                    patches.update(state="queued", progress=0, audio_processed=0)
                if row["diarization_state"] == "running":
                    patches.update(diarization_state="queued", diarization_progress=0)
                self._patch(conn, row["id"], patches)

    def has_active_work(self) -> bool:
        with self.connection() as conn:
            return bool(conn.execute("""
                SELECT 1 FROM jobs
                WHERE state IN ('queued', 'running')
                   OR diarization_state IN ('queued', 'running')
                LIMIT 1
            """).fetchone())

    def has_foreign_work(self) -> bool:
        own = os.getpid()
        with self.connection() as conn:
            rows = conn.execute("""
                SELECT worker_pid FROM jobs
                WHERE state = 'running' OR diarization_state = 'running'
            """).fetchall()
        return any(pid_alive(row["worker_pid"]) and row["worker_pid"] != own for row in rows)

    def claim(self) -> Record | None:
        with self.connection() as conn:
            row = conn.execute("""
                UPDATE jobs SET state = 'running', progress = 0, error = NULL, worker_pid = ?
                WHERE id = (
                    SELECT id FROM jobs WHERE state = 'queued' ORDER BY started LIMIT 1
                ) RETURNING *
            """, (os.getpid(),)).fetchone()
        return self.job_data(row) if row else None

    def claim_diarization(self) -> Record | None:
        with self.connection() as conn:
            row = conn.execute("""
                UPDATE jobs SET diarization_state = 'running', diarization_progress = 0,
                    diarization_error = NULL, worker_pid = ?
                WHERE id = (
                    SELECT id FROM jobs WHERE diarization_state = 'queued'
                    ORDER BY started LIMIT 1
                ) RETURNING *
            """, (os.getpid(),)).fetchone()
        return self.job_data(row) if row else None

    def patch_diarization(
        self, job_id: str, *, expected: str | None = None, **values: Any
    ) -> bool:
        allowed = {
            "diarization_state", "diarization_error", "diarization_progress", "state", "result",
            "speaker_count", "diarize", "names", "overrides",
        }
        if not values.keys() <= allowed:
            raise ValueError("Unknown diarization field")
        assignments = ", ".join(f"{column} = ?" for column in values)
        params = [
            json.dumps(value, ensure_ascii=False) if key in _JOB_JSON else value
            for key, value in values.items()
        ]
        params.append(job_id)
        sql = f"UPDATE jobs SET {assignments} WHERE id = ?"
        if expected:
            sql += " AND diarization_state = ?"
            params.append(expected)
        with self.connection() as conn:
            return bool(conn.execute(sql, params).rowcount)

    def settings(self) -> Record:
        with self.connection() as conn:
            rows = conn.execute("SELECT key, value FROM settings").fetchall()
        return {row["key"]: json.loads(row["value"]) for row in rows}

    def event_tags(self) -> dict[str, list[str]]:
        with self.connection() as conn:
            return {
                row["id"]: json.loads(row["data"])
                for row in conn.execute("SELECT id, data FROM event_tags")
            }

    def set_event_tags(self, id: str, tags: list[str]) -> None:
        with self.connection() as conn:
            if tags:
                conn.execute(
                    "INSERT OR REPLACE INTO event_tags VALUES (?, ?)", (id, json.dumps(tags))
                )
            else:
                conn.execute("DELETE FROM event_tags WHERE id = ?", (id,))

    def recording_tags(self) -> dict[str, list[str]]:
        with self.connection() as conn:
            return {
                row["id"]: json.loads(row["data"])
                for row in conn.execute("SELECT id, data FROM recording_tags")
            }

    def set_recording_tags(self, id: str, tags: list[str]) -> None:
        with self.connection() as conn:
            if tags:
                conn.execute(
                    "INSERT OR REPLACE INTO recording_tags VALUES (?, ?)", (id, json.dumps(tags))
                )
            else:
                conn.execute("DELETE FROM recording_tags WHERE id = ?", (id,))

    def tag_colors(self) -> Record:
        with self.connection() as conn:
            rows = conn.execute("SELECT tag, color FROM tag_colors")
            return {row["tag"]: row["color"] for row in rows}

    def set_tag_color(self, tag: str, color: str) -> None:
        with self.connection() as conn:
            conn.execute("INSERT OR REPLACE INTO tag_colors VALUES (?, ?)", (tag.casefold(), color))

    def copy_event_tags_to_recording(self, id: str, event_key: str) -> None:
        with self.connection() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO recording_tags (id, data) "
                "SELECT ?, data FROM event_tags WHERE id = ?",
                (id, event_key),
            )

    def rename_recording_tag(self, old: str, new: str) -> int:
        changed = 0
        with self.connection() as conn:
            for table in ("recording_tags", "event_tags"):
                rows = conn.execute(f"SELECT id, data FROM {table}").fetchall()
                for row in rows:
                    tags = json.loads(row["data"])
                    if not any(tag.casefold() == old.casefold() for tag in tags):
                        continue
                    merged = []
                    seen = set()
                    for tag in tags:
                        value = new if tag.casefold() == old.casefold() else tag
                        key = value.casefold()
                        if key not in seen:
                            seen.add(key)
                            merged.append(value)
                    conn.execute(
                        f"INSERT OR REPLACE INTO {table} VALUES (?, ?)",
                        (row["id"], json.dumps(merged, ensure_ascii=False)),
                    )
                    if table == "recording_tags":
                        changed += 1
            if changed and old.casefold() != new.casefold():
                conn.execute(
                    "INSERT OR IGNORE INTO tag_colors "
                    "SELECT ?, color FROM tag_colors WHERE tag = ?",
                    (new.casefold(), old.casefold()),
                )
                conn.execute("DELETE FROM tag_colors WHERE tag = ?", (old.casefold(),))
        return changed

    def remove_transcript(self, job: Record, keep_recording: bool) -> None:
        with self.connection() as conn:
            has_summary = conn.execute(
                "SELECT 1 FROM meeting_summaries WHERE id = ?", (job["id"],)
            ).fetchone()
            if keep_recording or has_summary:
                changed = self._patch(
                    conn, job["id"], dict(state="inbox", result=None, names={}, overrides={},
                    stage=None, progress=0, audio_processed=0, error=None), expected=job["state"],
                )
            else:
                changed = conn.execute(
                    "DELETE FROM jobs WHERE id = ? AND state = ?", (job["id"], job["state"])
                ).rowcount
                if changed:
                    conn.execute("DELETE FROM recording_tags WHERE id = ?", (job["id"],))
            if not changed:
                raise ValueError("The transcript changed. Refresh the library and try again.")
            conn.execute("DELETE FROM voice_examples WHERE job_id = ?", (job["id"],))
            conn.execute("DELETE FROM recording_people WHERE job_id = ?", (job["id"],))
            conn.execute(
                "DELETE FROM uploads WHERE json_extract(data, '$.job') = ? "
                "AND json_extract(data, '$.kind') = 'transcript'", (job["id"],),
            )

    def save_settings(self, values: Record) -> None:
        with self.connection() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO settings VALUES (?, ?)",
                [(key, json.dumps(value, ensure_ascii=False)) for key, value in values.items()],
            )

    def records(self, table: str) -> list[Record]:
        collections = {"accounts", "calendars", "events", "destinations", "uploads"}
        if table not in collections | _SUMMARY_TABLES:
            raise ValueError("Unknown collection")
        with self.connection() as conn:
            rows = conn.execute(f"SELECT data FROM {table}").fetchall()
        return [json.loads(row["data"]) for row in rows]

    def record(self, table: str, key: str) -> Record:
        if table not in {
            "accounts", "events", "destinations", "uploads", "meeting_files"
        } | _SUMMARY_TABLES:
            raise ValueError("Unknown collection")
        with self.connection() as conn:
            row = conn.execute(f"SELECT data FROM {table} WHERE id = ?", (key,)).fetchone()
        if row is None:
            raise ValueError("Item not found")
        return json.loads(row["data"])

    def put(self, table: str, data: Record) -> None:
        if table not in {"accounts", "destinations", "uploads", "meeting_files", *_SUMMARY_TABLES}:
            raise ValueError("Unknown collection")
        with self.connection() as conn:
            conn.execute(
                f"INSERT OR REPLACE INTO {table} VALUES (?, ?)",
                (
                    data["id"],
                    json.dumps(data, ensure_ascii=False),
                ),
            )

    def remove_meeting_file(self, id: str) -> None:
        with self.connection() as conn:
            conn.execute("DELETE FROM meeting_files WHERE id = ?", (id,))

    def prompt_versions(self, id: str, *, latest: bool = False) -> list[Record]:
        with self.connection() as conn:
            return [dict(row) for row in conn.execute(
                "SELECT version, name, body, created_at FROM prompt_versions "
                "WHERE prompt_id = ? ORDER BY version DESC LIMIT ?", (id, 1 if latest else -1),
            )]

    def save_prompt_revision(self, item: Record, body: str) -> Record:
        metadata = {key: item[key] for key in ("id", "name", "filename")}
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            prior = conn.execute(
                "SELECT version, name, body FROM prompt_versions WHERE prompt_id = ? "
                "ORDER BY version DESC LIMIT 1", (item["id"],),
            ).fetchone()
            version = prior["version"] if prior else 0
            if not prior or (prior["name"], prior["body"]) != (item["name"], body):
                version += 1
                conn.execute(
                    "INSERT INTO prompt_versions VALUES (?, ?, ?, ?, ?)",
                    (item["id"], version, item["name"], body, datetime.now(UTC).isoformat()),
                )
            conn.execute(
                "INSERT INTO summary_prompts VALUES (?, ?) ON CONFLICT(id) DO UPDATE "
                "SET data = excluded.data WHERE summary_prompts.data != excluded.data",
                (item["id"], json.dumps(metadata, ensure_ascii=False)),
            )
        return {**metadata, "version": version, "body": body, "builtin": item["id"] == "meeting"}

    def delete_job(self, job: Record) -> None:
        with self.connection() as conn:
            changed = conn.execute(
                "DELETE FROM jobs WHERE id = ? AND state = ?", (job["id"], job["state"])
            ).rowcount
            if not changed:
                raise ValueError("The task changed. Refresh and try again.")
            conn.execute(
                "DELETE FROM uploads WHERE json_extract(data, '$.job') = ?", (job["id"],)
            )
            conn.execute("DELETE FROM meeting_summaries WHERE id = ?", (job["id"],))
            conn.execute("DELETE FROM recording_tags WHERE id = ?", (job["id"],))
            conn.execute("DELETE FROM voice_examples WHERE job_id = ?", (job["id"],))
            conn.execute("DELETE FROM recording_people WHERE job_id = ?", (job["id"],))

    def remove_summary_item(self, table: str, key: str) -> None:
        queries = {
            "summary_agents": "DELETE FROM summary_agents WHERE id = ?",
            "summary_prompts": "DELETE FROM summary_prompts WHERE id = ?",
            "meeting_summaries": "DELETE FROM meeting_summaries WHERE id = ?",
        }
        if table not in queries:
            raise ValueError("Unknown collection")
        with self.connection() as conn:
            conn.execute(queries[table], (key,))

    def sync_calendars(self, account: str, calendars: list[Record]) -> None:
        with self.connection() as conn:
            previous = {
                row["id"]: json.loads(row["data"])
                for row in conn.execute(
                    "DELETE FROM calendars WHERE account = ? RETURNING id, data", (account,)
                )
            }
            conn.executemany(
                "INSERT INTO calendars VALUES (?, ?, ?)",
                [
                    (account, row["id"], json.dumps({**previous.get(row["id"], {}), **row}))
                    for row in calendars
                ],
            )

    def require_google_sign_in(self, account: str) -> None:
        with self.connection() as conn:
            conn.execute(
                "UPDATE accounts SET data = json_set(data, '$.needs_sign_in', json('true')) "
                "WHERE id = ?",
                (account,),
            )

    def calendar_sync_error(self, account: str, reason: str, calendar: str | None = None) -> None:
        with self.connection() as conn:
            conn.execute(
                "UPDATE calendars SET data = json_set(data, '$.sync_error', ?) "
                "WHERE account = ? AND (? IS NULL OR id = ?)",
                (reason, account, calendar, calendar),
            )

    def sync_events(
        self, account: str, calendar: str, start: str, end: str, events: list[Record]
    ) -> None:
        with self.connection() as conn:
            conn.execute(
                """
                DELETE FROM events WHERE account = ? AND calendar = ? AND start < ? AND end > ?
            """,
                (account, calendar, end, start),
            )
            conn.executemany(
                "INSERT OR REPLACE INTO events VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (
                        account,
                        calendar,
                        row["id"],
                        row["start"],
                        row["end"],
                        json.dumps(row, ensure_ascii=False),
                    )
                    for row in events
                ],
            )
            conn.execute(
                "UPDATE calendars SET data = json_set(json_remove(data, '$.sync_error'), "
                "'$.last_synced_at', ?) WHERE account = ? AND id = ?",
                (datetime.now(UTC).isoformat(), account, calendar),
            )

    def remove_account(self, account: str) -> None:
        with self.connection() as conn:
            conn.execute("DELETE FROM accounts WHERE id = ?", (account,))
            conn.execute("DELETE FROM calendars WHERE account = ?", (account,))
            conn.execute("DELETE FROM events WHERE account = ?", (account,))
            for row in conn.execute("SELECT id, data FROM destinations").fetchall():
                if json.loads(row["data"]).get("account") == account:
                    conn.execute("DELETE FROM destinations WHERE id = ?", (row["id"],))

    def people(self) -> list[Record]:
        with self.connection() as conn:
            emails: dict[str, list[str]] = {}
            for row in conn.execute("SELECT email, person_id FROM person_emails ORDER BY email"):
                emails.setdefault(row["person_id"], []).append(row["email"])
            return [{**row, "emails": emails.get(row["id"], [])}
                    for row in conn.execute("SELECT id, name FROM people ORDER BY name")]

    def person_aliases(self) -> dict[str, str]:
        with self.connection() as conn:
            rows = conn.execute("SELECT alias, person_id FROM person_names")
            return {row["alias"]: row["person_id"] for row in rows}

    @staticmethod
    def _person_id(conn: sqlite3.Connection, key: str) -> str:
        found = conn.execute(
            "SELECT person_id FROM person_names WHERE alias = ?", (key,)
        ).fetchone()
        return found["person_id"] if found else key

    def remember_person(self, name: str, email: str | None = None) -> Record:
        key = person_key(name)
        if not key:
            raise ValueError("Enter a speaker name.")
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            id = self._person_id(conn, key)
            if email and conn.execute("SELECT 1 FROM people WHERE id = ?", (id,)).fetchone():
                raise ValueError("Choose the existing person explicitly to link this email.")
            conn.execute("INSERT OR IGNORE INTO people VALUES (?, ?)", (id, name))
            if email:
                self._link_person_email(conn, id, email)
            return dict(conn.execute("SELECT id, name FROM people WHERE id = ?", (id,)).fetchone())

    @staticmethod
    def _link_person_email(conn: sqlite3.Connection, id: str, email: str) -> None:
        owner = conn.execute(
            "SELECT p.id, p.name FROM person_emails e JOIN people p ON e.person_id = p.id "
            "WHERE email = ?",
            (email,),
        ).fetchone()
        if owner and owner["id"] != id:
            raise ValueError(
                f"This email is already linked to {owner['name']}. "
                "Remove it from that profile first."
            )
        conn.execute("INSERT OR IGNORE INTO person_emails VALUES (?, ?)", (email, id))

    def link_person_email(self, id: str, email: str) -> None:
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute("SELECT 1 FROM people WHERE id = ?", (id,)).fetchone():
                raise ValueError("Choose a person from People.")
            self._link_person_email(conn, id, email)

    def update_person(self, id: str, name: str, emails: list[str]) -> None:
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            old = conn.execute("SELECT name FROM people WHERE id = ?", (id,)).fetchone()
            if not old:
                raise ValueError("Choose a person from People.")
            key = person_key(name)
            other = self._person_id(conn, key)
            if other != id and conn.execute(
                "SELECT 1 FROM people WHERE id = ?", (other,)
            ).fetchone():
                raise ValueError("A person with this name already exists.")
            conn.executemany("INSERT OR IGNORE INTO person_names VALUES (?, ?)",
                             [(person_key(old["name"]), id), (key, id)])
            conn.execute("UPDATE people SET name = ? WHERE id = ?", (name, id))
            conn.execute("DELETE FROM person_emails WHERE person_id = ?", (id,))
            for email in emails:
                self._link_person_email(conn, id, email)

    def save_transcript_people(self, id: str, people: set[str], clips: list) -> None:
        with self.connection() as conn:
            conn.execute("DELETE FROM recording_people WHERE job_id = ?", (id,))
            conn.executemany("INSERT INTO recording_people VALUES (?, ?)",
                             [(id, person) for person in people])
            self._save_voice_examples(conn, id, set(clips))

    def recording_people(self) -> list[tuple[str, str]]:
        with self.connection() as conn:
            rows = conn.execute("SELECT job_id, person_id FROM recording_people")
            return [tuple(row) for row in rows]

    def update_material_paths(self, id: str, paths: Record, summary: Record | None) -> None:
        with self.connection() as conn:
            if paths:
                self._patch(conn, id, paths)
            if summary:
                conn.execute("UPDATE meeting_summaries SET data = ? WHERE id = ?",
                             (json.dumps(summary, ensure_ascii=False), id))

    def save_speaker_names(self, id: str, names: Record, overrides: Record, examples: list) -> None:
        with self.connection() as conn:
            conn.executemany("INSERT OR IGNORE INTO people VALUES (?, ?)", [
                (self._person_id(conn, person_key(name)), name)
                for name in {*names.values(), *overrides.values()}
            ])
            clips = {
                (self._person_id(conn, person_key(name)), start, end)
                for name, start, end in examples
            }
            self._save_voice_examples(conn, id, clips)
            self._patch(conn, id, dict(names=names, overrides=overrides, state="ready"))

    @staticmethod
    def _save_voice_examples(conn: sqlite3.Connection, id: str, clips: set) -> None:
        previous = {tuple(row) for row in conn.execute(
            "SELECT person_id, start, end FROM voice_examples WHERE job_id = ?", (id,)
        )}
        conn.executemany(
            "DELETE FROM voice_examples WHERE job_id = ? AND person_id = ? "
            "AND start = ? AND end = ?",
            [(id, *clip) for clip in previous - clips],
        )
        conn.executemany(
            "INSERT INTO voice_examples (job_id, person_id, start, end) VALUES (?, ?, ?, ?)",
            [(id, *clip) for clip in clips - previous],
        )

    def voice_examples(self, *, exclude: str, limit: int) -> list[Record]:
        with self.connection() as conn:
            rows = conn.execute("""
                SELECT v.*, p.name FROM voice_examples v
                JOIN people p ON p.id = v.person_id JOIN jobs j ON j.id = v.job_id
                WHERE v.job_id != ? AND j.result IS NOT NULL
                ORDER BY v.embedding IS NULL, j.started DESC, v.start LIMIT ?
            """, (exclude, limit)).fetchall()
        return [
            {**row, "embedding": json.loads(row["embedding"]) if row["embedding"] else None}
            for row in rows
        ]

    def voice_example_times(self) -> list[Record]:
        with self.connection() as conn:
            return [dict(row) for row in conn.execute("""
                SELECT v.job_id, v.person_id, v.start, v.end FROM voice_examples v
                JOIN jobs j ON j.id = v.job_id WHERE j.result IS NOT NULL ORDER BY v.start
            """)]

    def cache_voice_example(self, reference: Record, embedding: list[float]) -> None:
        with self.connection() as conn:
            conn.execute(
                "UPDATE voice_examples SET embedding = ? WHERE job_id = ? AND person_id = ? "
                "AND start = ? AND end = ?",
                (
                    json.dumps(embedding, allow_nan=False), reference["job_id"],
                    reference["person_id"], reference["start"], reference["end"],
                ),
            )
