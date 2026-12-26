from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any

from .database import _JOB_JSON, Database, Record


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


class JobStore(Database):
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
