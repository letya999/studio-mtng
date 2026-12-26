from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

Record = dict[str, Any]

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


class Database:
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

    @staticmethod
    def _remember_tags(conn: sqlite3.Connection, tags: Iterable[str]) -> dict[str, str]:
        conn.executemany(
            "INSERT OR IGNORE INTO tag_catalog VALUES (?, ?)",
            ((tag.casefold(), tag) for tag in tags),
        )
        rows = conn.execute("SELECT key, name FROM tag_catalog")
        return {row["key"]: row["name"] for row in rows}
