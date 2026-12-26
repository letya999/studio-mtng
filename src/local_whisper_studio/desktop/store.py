from __future__ import annotations

import json
import os
import sqlite3
import sys
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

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
    "remote",
    "retry_at",
    "lease_owner",
    "lease_until",
}
_JOB_JSON = {"attendees", "attendee_contacts", "names", "overrides", "remote"}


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
        kernel32.QueryFullProcessImageNameW.argtypes = (
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, wintypes.LPDWORD,
        )
        # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION; services allow only the second.
        handle = kernel32.OpenProcess(0x00101000, False, pid) or kernel32.OpenProcess(
            0x1000, False, pid
        )
        if not handle:
            return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED
        try:
            # An exited process can keep its handle and PID until the last reference closes.
            if kernel32.WaitForSingleObject(handle, 0) == 0:  # WAIT_OBJECT_0
                return False
            image = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(len(image))
            if not kernel32.QueryFullProcessImageNameW(handle, 0, image, ctypes.byref(size)):
                return True
            # Windows reuses PIDs, so an unrelated program can hold a stopped engine's PID.
            return Path(image.value).name.casefold() == Path(sys.executable).name.casefold()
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
        self.owner = uuid4().hex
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
                CREATE TABLE IF NOT EXISTS people (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, is_self INTEGER NOT NULL DEFAULT 0
                );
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
                    end REAL NOT NULL, embedding TEXT, quality REAL,
                    PRIMARY KEY (job_id, person_id, start, end)
                );
                CREATE TABLE IF NOT EXISTS excluded_voice_examples (
                    job_id TEXT NOT NULL, person_id TEXT NOT NULL,
                    start REAL NOT NULL, end REAL NOT NULL,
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
                CREATE TABLE IF NOT EXISTS calendar_links (
                    copy TEXT PRIMARY KEY, original TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS disconnected_calendars (
                    account TEXT NOT NULL, calendar TEXT NOT NULL,
                    removed INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (account, calendar)
                );
                CREATE INDEX IF NOT EXISTS event_dates ON events(start, end);
                CREATE TABLE IF NOT EXISTS meeting_files (id TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS meeting_panels (id TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS event_tags (id TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS recording_tags (id TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS tag_colors (tag TEXT PRIMARY KEY, color TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS tag_catalog (key TEXT PRIMARY KEY, name TEXT NOT NULL);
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
            stored_tags = conn.execute(
                "SELECT data FROM recording_tags UNION SELECT data FROM event_tags"
            )
            self._remember_tags(
                conn, (tag for row in stored_tags for tag in json.loads(row["data"]))
            )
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
                "remote": "ALTER TABLE jobs ADD COLUMN remote TEXT NOT NULL DEFAULT '{}'",
                "retry_at": "ALTER TABLE jobs ADD COLUMN retry_at INTEGER NOT NULL DEFAULT 0",
                "lease_owner": "ALTER TABLE jobs ADD COLUMN lease_owner TEXT",
                "lease_until": "ALTER TABLE jobs ADD COLUMN lease_until INTEGER",
            }
            for column, sql in migrations.items():
                if column not in columns:
                    conn.execute(sql)
            calendar_columns = conn.execute("PRAGMA table_info(disconnected_calendars)")
            if "removed" not in {row["name"] for row in calendar_columns}:
                conn.execute(
                    "ALTER TABLE disconnected_calendars ADD COLUMN removed "
                    "INTEGER NOT NULL DEFAULT 0"
                )
            if "is_self" not in {row["name"] for row in conn.execute("PRAGMA table_info(people)")}:
                conn.execute("ALTER TABLE people ADD COLUMN is_self INTEGER NOT NULL DEFAULT 0")
            voice_info = conn.execute("PRAGMA table_info(voice_examples)")
            voice_columns = {row["name"] for row in voice_info}
            if "quality" not in voice_columns:
                conn.execute("ALTER TABLE voice_examples ADD COLUMN quality REAL")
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

    def _patch(
        self, conn: sqlite3.Connection, job_id: str, values: Record, expected: str | None = None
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
            if expected == "running" and values.get("state") != "cancelled":
                sql += " AND (lease_owner IS NULL OR lease_owner = ?)"
                params.append(self.owner)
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

    def recover(self, *, stopped: int | None = None) -> None:
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute("""
                SELECT id, state, diarization_state, worker_pid, lease_owner,
                    lease_until <= unixepoch() AS expired FROM jobs
                WHERE state = 'running' OR diarization_state = 'running'
            """).fetchall()
            for row in rows:
                interrupted = row["worker_pid"] == stopped and row["lease_owner"] == self.owner
                if not interrupted and not row["expired"] and pid_alive(row["worker_pid"]):
                    continue
                patches = {"worker_pid": None, "lease_owner": None, "lease_until": None}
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

    def summaries_due(self) -> list[str]:
        with self.connection() as conn:
            return [row["id"] for row in conn.execute("""
                SELECT id FROM jobs
                WHERE summary_requested = 1 AND state IN ('ready', 'review')
                    AND diarization_state IN ('off', 'ready', 'failed')
            """)]

    def renew_lease(self) -> None:
        with self.connection() as conn:
            conn.execute("""
                UPDATE jobs SET lease_until = unixepoch() + 120
                WHERE lease_owner = ? AND (state = 'running' OR diarization_state = 'running')
            """, (self.owner,))

    def has_foreign_work(self) -> bool:
        own = os.getpid()
        with self.connection() as conn:
            rows = conn.execute("""
                SELECT worker_pid, lease_owner FROM jobs
                WHERE (state = 'running' OR diarization_state = 'running')
                AND (lease_until IS NULL OR lease_until > unixepoch())
            """).fetchall()
        return any(
            (row["lease_owner"] != self.owner if row["lease_owner"] else row["worker_pid"] != own)
            and pid_alive(row["worker_pid"]) for row in rows
        )

    def wait_for_server(self, id: str, *, diarizing: bool = False) -> None:
        column = "diarization_state" if diarizing else "state"
        with self.connection() as conn:
            conn.execute(f"""
                UPDATE jobs SET {column} = 'queued', worker_pid = NULL,
                    stage = 'offline', retry_at = unixepoch() + 30
                WHERE id = ? AND {column} = 'running' AND lease_owner = ?
            """, (id, self.owner))

    def process_here(self, id: str) -> None:
        with self.connection() as conn:
            changed = conn.execute("""
                UPDATE jobs SET remote = '{}', retry_at = 0, stage = NULL
                WHERE id = ? AND stage = 'offline'
                    AND (state = 'queued' OR diarization_state = 'queued')
            """, (id,))
            if not changed.rowcount:
                raise ValueError("The task is no longer waiting for a server.")

    def claim(self) -> Record | None:
        with self.connection() as conn:
            row = conn.execute("""
                UPDATE jobs SET state = 'running', progress = 0, error = NULL, worker_pid = ?,
                    lease_owner = ?, lease_until = unixepoch() + 120
                WHERE id = (
                    SELECT id FROM jobs WHERE state = 'queued' AND retry_at <= unixepoch()
                    ORDER BY started LIMIT 1
                ) AND NOT EXISTS (
                    SELECT 1 FROM jobs WHERE state = 'running' OR diarization_state = 'running'
                ) RETURNING *
            """, (os.getpid(), self.owner)).fetchone()
        return self.job_data(row) if row else None

    def claim_diarization(self) -> Record | None:
        with self.connection() as conn:
            row = conn.execute("""
                UPDATE jobs SET diarization_state = 'running', diarization_progress = 0,
                    diarization_error = NULL, worker_pid = ?,
                    lease_owner = ?, lease_until = unixepoch() + 120
                WHERE id = (
                    SELECT id FROM jobs WHERE diarization_state = 'queued'
                    AND retry_at <= unixepoch()
                    ORDER BY started LIMIT 1
                ) AND NOT EXISTS (
                    SELECT 1 FROM jobs WHERE state = 'running' OR diarization_state = 'running'
                ) RETURNING *
            """, (os.getpid(), self.owner)).fetchone()
        return self.job_data(row) if row else None

    def patch_diarization(
        self, job_id: str, *, expected: str | None = None, **values: Any
    ) -> bool:
        allowed = {
            "diarization_state", "diarization_error", "diarization_progress", "state", "result",
            "speaker_count", "diarize", "names", "overrides", "stage",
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
            if expected == "running" and values.get("diarization_state") != "cancelled":
                sql += " AND (lease_owner IS NULL OR lease_owner = ?)"
                params.append(self.owner)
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

    @staticmethod
    def _remember_tags(conn: sqlite3.Connection, tags: Iterable[str]) -> dict[str, str]:
        conn.executemany(
            "INSERT OR IGNORE INTO tag_catalog VALUES (?, ?)",
            ((tag.casefold(), tag) for tag in tags),
        )
        rows = conn.execute("SELECT key, name FROM tag_catalog")
        return {row["key"]: row["name"] for row in rows}

    def tag_catalog(self) -> list[str]:
        with self.connection() as conn:
            rows = conn.execute("SELECT name FROM tag_catalog ORDER BY key")
            return [row["name"] for row in rows]

    def set_event_tags(self, id: str, tags: list[str]) -> list[str]:
        with self.connection() as conn:
            catalog = self._remember_tags(conn, tags)
            tags = [catalog[tag.casefold()] for tag in tags]
            if tags:
                conn.execute(
                    "INSERT OR REPLACE INTO event_tags VALUES (?, ?)", (id, json.dumps(tags))
                )
            else:
                conn.execute("DELETE FROM event_tags WHERE id = ?", (id,))
            return tags

    def recording_tags(self) -> dict[str, list[str]]:
        with self.connection() as conn:
            return {
                row["id"]: json.loads(row["data"])
                for row in conn.execute("SELECT id, data FROM recording_tags")
            }

    def set_recording_tags(self, id: str, tags: list[str]) -> list[str]:
        with self.connection() as conn:
            catalog = self._remember_tags(conn, tags)
            tags = [catalog[tag.casefold()] for tag in tags]
            # An empty selection overrides inherited calendar tags across restarts.
            conn.execute(
                "INSERT OR REPLACE INTO recording_tags VALUES (?, ?)", (id, json.dumps(tags))
            )
            return tags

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

    def rename_recording_tag(self, old: str, new: str) -> int | None:
        changed = 0
        old_key, new_key = old.casefold(), new.casefold()
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute("SELECT 1 FROM tag_catalog WHERE key = ?", (old_key,)).fetchone():
                return None
            if old_key != new_key and conn.execute(
                "SELECT 1 FROM tag_catalog WHERE key = ?", (new_key,)
            ).fetchone():
                raise ValueError("A tag with this name already exists.")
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
            conn.execute(
                "UPDATE tag_catalog SET key = ?, name = ? WHERE key = ?", (new_key, new, old_key)
            )
            if old_key != new_key:
                conn.execute(
                    "INSERT OR IGNORE INTO tag_colors "
                    "SELECT ?, color FROM tag_colors WHERE tag = ?",
                    (new_key, old_key),
                )
                conn.execute("DELETE FROM tag_colors WHERE tag = ?", (old_key,))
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
            conn.execute("DELETE FROM excluded_voice_examples WHERE job_id = ?", (job["id"],))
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
            "accounts", "events", "destinations", "uploads", "meeting_files", "meeting_panels"
        } | _SUMMARY_TABLES:
            raise ValueError("Unknown collection")
        with self.connection() as conn:
            row = conn.execute(f"SELECT data FROM {table} WHERE id = ?", (key,)).fetchone()
        if row is None:
            raise ValueError("Item not found")
        return json.loads(row["data"])

    def put(self, table: str, data: Record) -> None:
        if table not in {
            "accounts", "destinations", "uploads", "meeting_files", "meeting_panels",
            *_SUMMARY_TABLES,
        }:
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
            conn.execute("DELETE FROM excluded_voice_examples WHERE job_id = ?", (job["id"],))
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

    def sync_calendars(
        self, account: str, calendars: list[Record], *, require_account: bool = False
    ) -> bool:
        with self.connection() as conn:
            updated = conn.execute(
                "UPDATE accounts SET data = json_remove(data, '$.sync_error') WHERE id = ? "
                "AND (? = 0 OR NOT EXISTS (SELECT 1 FROM disconnected_calendars "
                "WHERE account = accounts.id AND calendar = ''))",
                (account, require_account),
            )
            if require_account and not updated.rowcount:
                return False
            previous = {
                row["id"]: json.loads(row["data"])
                for row in conn.execute(
                    "DELETE FROM calendars WHERE account = ? RETURNING id, data", (account,)
                )
            }
            removed = {row["calendar"] for row in conn.execute(
                "SELECT calendar FROM disconnected_calendars WHERE account = ? AND removed",
                (account,),
            )}
            conn.executemany(
                "INSERT INTO calendars VALUES (?, ?, ?)",
                [
                    (account, row["id"], json.dumps({**previous.get(row["id"], {}), **row}))
                    for row in calendars if "" not in removed and row["id"] not in removed
                ],
            )
        return True

    def require_google_sign_in(self, account: str) -> None:
        with self.connection() as conn:
            conn.execute(
                "UPDATE accounts SET data = json_set(data, '$.needs_sign_in', json('true')) "
                "WHERE id = ?",
                (account,),
            )

    def calendar_sync_error(self, account: str, reason: str, calendar: str | None = None) -> None:
        with self.connection() as conn:
            if calendar is None:
                conn.execute(
                    "UPDATE accounts SET data = json_set(data, '$.sync_error', ?) WHERE id = ?",
                    (reason, account),
                )
            conn.execute(
                "UPDATE calendars SET data = json_set(data, '$.sync_error', ?) "
                "WHERE account = ? AND (? IS NULL OR id = ?)",
                (reason, account, calendar, calendar),
            )

    def disconnected_calendars(self) -> set[tuple[str, str]]:
        with self.connection() as conn:
            return {tuple(row) for row in conn.execute(
                "SELECT account, calendar FROM disconnected_calendars"
            )}

    def removed_calendars(self) -> set[tuple[str, str]]:
        with self.connection() as conn:
            return {tuple(row) for row in conn.execute(
                "SELECT account, calendar FROM disconnected_calendars WHERE removed"
            )}

    def set_calendar_connected(self, account: str, calendar: str, connected: bool) -> None:
        with self.connection() as conn:
            if connected:
                conn.execute(
                    "DELETE FROM disconnected_calendars WHERE account = ? AND calendar = ? "
                    "AND NOT removed",
                    (account, calendar),
                )
            else:
                conn.execute(
                    "INSERT OR IGNORE INTO disconnected_calendars (account, calendar) "
                    "VALUES (?, ?)",
                    (account, calendar),
                )

    def remove_calendar_connection(self, account: str, calendar: str) -> None:
        with self.connection() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO disconnected_calendars (account, calendar, removed) "
                "VALUES (?, ?, 1)",
                (account, calendar),
            )
            conn.execute(
                "DELETE FROM calendars WHERE account = ? AND (? = '' OR id = ?)",
                (account, calendar, calendar),
            )

    def reconnect_calendar_account(self, account: str, *, add: bool) -> None:
        with self.connection() as conn:
            conn.execute(
                "DELETE FROM disconnected_calendars WHERE account = ? "
                "AND ((calendar = '' AND NOT removed) OR (? AND removed))",
                (account, add),
            )

    def sync_events(
        self, account: str, calendar: str, start: str, end: str, events: list[Record],
        *, require_calendar: bool = False,
    ) -> None:
        with self.connection() as conn:
            updated = conn.execute(
                "UPDATE calendars SET data = json_set(json_remove(data, '$.sync_error'), "
                "'$.last_synced_at', ?, '$.sync_event_count', ?) WHERE account = ? AND id = ? "
                "AND (? = 0 OR NOT EXISTS (SELECT 1 FROM disconnected_calendars "
                "WHERE account = calendars.account AND calendar IN ('', calendars.id)))",
                (datetime.now(UTC).isoformat(), len(events), account, calendar, require_calendar),
            )
            if require_calendar and not updated.rowcount:
                return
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

    def remove_account(self, account: str) -> None:
        with self.connection() as conn:
            conn.execute("DELETE FROM accounts WHERE id = ?", (account,))
            conn.execute("DELETE FROM calendars WHERE account = ?", (account,))
            conn.execute("DELETE FROM events WHERE account = ?", (account,))
            conn.execute("DELETE FROM disconnected_calendars WHERE account = ?", (account,))
            for row in conn.execute("SELECT id, data FROM destinations").fetchall():
                if json.loads(row["data"]).get("account") == account:
                    conn.execute("DELETE FROM destinations WHERE id = ?", (row["id"],))

    def calendar_links(self) -> dict[str, str]:
        with self.connection() as conn:
            return dict(conn.execute("SELECT copy, original FROM calendar_links").fetchall())

    def link_calendar_copy(self, copy: str, original: str) -> None:
        with self.connection() as conn:
            conn.execute("INSERT OR IGNORE INTO calendar_links VALUES (?, ?)", (copy, original))

    def save_calendar_event(self, event: Record, original: str = "") -> None:
        with self.connection() as conn:
            conn.execute("INSERT OR REPLACE INTO events VALUES (?, ?, ?, ?, ?, ?)", (
                event["account"], event["calendar"], event["id"],
                event["start"], event["end"], json.dumps(event, ensure_ascii=False),
            ))
            if original:
                conn.execute("INSERT OR IGNORE INTO calendar_links VALUES (?, ?)", (
                    event["id"], original,
                ))

    def remove_calendar_event(self, id: str, replacement: str = "") -> None:
        with self.connection() as conn:
            if replacement:
                conn.execute("UPDATE jobs SET event_key = ? WHERE event_key = ?", (replacement, id))
            conn.execute("DELETE FROM events WHERE id = ?", (id,))

    def people(self) -> list[Record]:
        with self.connection() as conn:
            emails: dict[str, list[str]] = {}
            for row in conn.execute("SELECT email, person_id FROM person_emails ORDER BY email"):
                emails.setdefault(row["person_id"], []).append(row["email"])
            return [{**row, "is_self": bool(row["is_self"]), "emails": emails.get(row["id"], [])}
                    for row in conn.execute("SELECT id, name, is_self FROM people ORDER BY name")]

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
            conn.execute("INSERT OR IGNORE INTO people (id, name) VALUES (?, ?)", (id, name))
            if email:
                self._link_person_email(conn, id, email)
            return dict(conn.execute("SELECT id, name FROM people WHERE id = ?", (id,)).fetchone())

    @staticmethod
    def _link_person_email(
        conn: sqlite3.Connection, id: str, email: str, previous: str | None = None,
    ) -> None:
        owner = conn.execute(
            "SELECT p.id, p.name FROM person_emails e JOIN people p ON e.person_id = p.id "
            "WHERE email = ?",
            (email,),
        ).fetchone()
        if previous is not None and (not owner or owner["id"] != previous):
            raise ValueError("The email owner changed. Refresh People before transferring it.")
        if owner and owner["id"] != id and previous is None:
            raise ValueError(
                f"This email is already linked to {owner['name']}. "
                "Remove it from that profile first."
            )
        conn.execute(
            "INSERT INTO person_emails VALUES (?, ?) ON CONFLICT(email) "
            "DO UPDATE SET person_id = excluded.person_id", (email, id),
        )

    def link_person_email(self, id: str, email: str, previous: str | None = None) -> None:
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute("SELECT 1 FROM people WHERE id = ?", (id,)).fetchone():
                raise ValueError("Choose a person from People.")
            self._link_person_email(conn, id, email, previous)

    def update_person(
        self, id: str, name: str, emails: list[str], is_self: bool | None = None,
        transfers: dict[str, str] | None = None,
    ) -> None:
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
            if is_self is True:
                conn.execute("UPDATE people SET is_self = 0 WHERE is_self = 1")
            if is_self is not None:
                conn.execute("UPDATE people SET is_self = ? WHERE id = ?", (is_self, id))
            conn.execute("DELETE FROM person_emails WHERE person_id = ?", (id,))
            for email in emails:
                self._link_person_email(conn, id, email, (transfers or {}).get(email))

    def save_transcript_people(self, id: str, people: set[str], clips: list) -> None:
        with self.connection() as conn:
            conn.execute("DELETE FROM recording_people WHERE job_id = ?", (id,))
            conn.executemany("INSERT INTO recording_people VALUES (?, ?)",
                             [(id, person) for person in people])
            self._save_voice_examples(conn, id, clips)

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

    def save_speaker_names(self, id: str, names: Record, overrides: Record) -> None:
        with self.connection() as conn:
            conn.executemany("INSERT OR IGNORE INTO people (id, name) VALUES (?, ?)", [
                (self._person_id(conn, person_key(name)), name)
                for name in {*names.values(), *overrides.values()}
            ])
            self._patch(conn, id, dict(names=names, overrides=overrides, state="ready"))

    @staticmethod
    def _save_voice_examples(conn: sqlite3.Connection, id: str, clips: list) -> None:
        current = {(person, start, end): quality for person, start, end, quality in clips}
        previous = {tuple(row) for row in conn.execute(
            "SELECT person_id, start, end FROM voice_examples WHERE job_id = ?", (id,)
        )}
        conn.executemany(
            "DELETE FROM voice_examples WHERE job_id = ? AND person_id = ? "
            "AND start = ? AND end = ?",
            [(id, *clip) for clip in previous - current.keys()],
        )
        conn.executemany(
            "INSERT INTO voice_examples (job_id, person_id, start, end, quality) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(job_id, person_id, start, end) DO UPDATE SET quality = excluded.quality",
            [(id, *clip, quality) for clip, quality in current.items()],
        )

    def exclude_voice_example(self, id: str, person_id: str, start: float, end: float) -> None:
        with self.connection() as conn:
            clip = conn.execute(
                "SELECT 1 FROM voice_examples WHERE job_id = ? AND person_id = ? "
                "AND start = ? AND end = ?",
                (id, person_id, start, end),
            ).fetchone()
            if not clip:
                raise ValueError("This voice sample has changed. Open the profile again.")
            conn.execute("INSERT OR IGNORE INTO excluded_voice_examples VALUES (?, ?, ?, ?)",
                         (id, person_id, start, end))

    def excluded_voice_examples(self, id: str) -> list[Record]:
        with self.connection() as conn:
            return [dict(row) for row in conn.execute(
                "SELECT person_id, start, end FROM excluded_voice_examples WHERE job_id = ?", (id,)
            )]

    def voice_examples(
        self, *, exclude: str, limit: int, embedded_only: bool = False
    ) -> list[Record]:
        with self.connection() as conn:
            rows = conn.execute("""
                WITH samples AS (
                  SELECT v.*, p.name, row_number() OVER (
                    PARTITION BY v.person_id, v.job_id ORDER BY v.quality DESC, v.start
                  ) AS sample_rank, j.started AS meeting_date
                  FROM voice_examples v
                  JOIN people p ON p.id = v.person_id JOIN jobs j ON j.id = v.job_id
                  WHERE v.job_id != ? AND j.result IS NOT NULL
                    AND (NOT ? OR v.embedding IS NOT NULL) AND NOT EXISTS (
                    SELECT 1 FROM excluded_voice_examples e
                    WHERE e.job_id = v.job_id AND e.person_id = v.person_id
                      AND min(e.end, v.end) - max(e.start, v.start) >= (v.end - v.start) * 0.5
                  )
                ), balanced AS (
                  SELECT *, row_number() OVER (
                    PARTITION BY person_id ORDER BY sample_rank, quality DESC, meeting_date DESC
                  ) AS person_rank FROM samples
                )
                SELECT * FROM balanced WHERE person_rank <= ?
                ORDER BY person_id, person_rank
            """, (exclude, embedded_only, limit)).fetchall()
        return [
            {**row, "embedding": json.loads(row["embedding"]) if row["embedding"] else None}
            for row in rows
        ]

    def voice_example_times(self) -> list[Record]:
        with self.connection() as conn:
            return [dict(row) for row in conn.execute("""
                SELECT v.job_id, v.person_id, v.start, v.end, v.quality,
                    v.embedding IS NOT NULL AS prepared, EXISTS (
                  SELECT 1 FROM excluded_voice_examples e
                  WHERE e.job_id = v.job_id AND e.person_id = v.person_id
                    AND min(e.end, v.end) - max(e.start, v.start) >= (v.end - v.start) * 0.5
                ) AS excluded FROM voice_examples v
                JOIN jobs j ON j.id = v.job_id WHERE j.result IS NOT NULL
                ORDER BY excluded, v.quality DESC, v.start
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
