"""Publish completed documents only for meetings explicitly queued for this archive."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from threading import Event, Lock, Thread

from .remote import ArchiveConflict, Remote


class ArchiveSync:
    def __init__(self, jobs, summaries):
        self.jobs = jobs
        self.store = jobs.store
        self.summaries = summaries
        self.closed = Event()
        self.lock = Lock()
        self.client = None
        self.account = None
        self.issues = {}

    def start(self):
        Thread(target=self.run, daemon=True, name="archive").start()

    def connection(self, target):
        identity = (target["url"], target["username"])
        if self.account != identity:
            self.client = Remote.for_target(target)
            self.account = identity
            self.issues.clear()
        return self.client

    def request(self, action, data):
        if action not in {"list", "get", "save", "retry", "listen"} or not isinstance(data, dict):
            raise ValueError("Invalid archive command")
        with self.lock:
            target = self.store.settings().get("processing", {})
            if not target.get("archive"):
                raise ValueError("Enable the server archive in Settings.")
            client = self.connection(target)
            try:
                result = client.request("/api/" + action, data)
            except Exception:
                self.account = None
                raise
            if action == "list":
                result["issues"] = self.issues.copy()
            return result

    def run(self):
        while not self.closed.is_set():
            try:
                target = self.store.settings().get("processing", {})
                if target.get("archive"):
                    self.scan(target)
            except Exception as exc:
                self.jobs.emit("archiveUnavailable", {"errorType": type(exc).__name__})
            self.closed.wait(12)

    def scan(self, target):
        for job in self.store.jobs():
            remote = job.get("remote") or {}
            if self.closed.is_set():
                return
            if (not remote.get("audio") or not remote.get("archive")
                    or job["state"] not in {"ready", "review"}
                    or job["diarization_state"] in {"queued", "running"}
                    or any(remote.get(k) != target.get(k) for k in ("username", "url"))):
                continue
            key = job["id"]
            try:
                self.publish(job, target)
                self.issues.pop(key, None)
            except ArchiveConflict:
                self.issues[key] = "conflict"
            except Exception:
                self.account = None
                self.issues[key] = "pending"

    def publish(self, job, target):
        key = job["id"]
        remote = job["remote"]
        summary = self.summaries.get(key)
        if summary and summary.get("status") == "running":
            return
        result = Path(job["result"])
        stamp = [result.stat().st_mtime_ns, job["title"], remote["audio"]]
        if summary and summary.get("available"):
            stamp.append(Path(summary["path"]).stat().st_mtime_ns)
        mark = hashlib.sha256(json.dumps(stamp).encode()).hexdigest()
        if remote.get("published") == mark:
            return
        with self.jobs.material_lock:
            lines = self.jobs.transcripts.transcript(key)["segments"]
            payload = {
                "id": key, "title": job["title"], "audio": remote["audio"],
                "segments": [{k: row[k] for k in ("start", "end", "text", "speaker")}
                             for row in lines],
            }
            if summary and summary.get("available"):
                payload["summary"] = self.summaries.markdown(key)
        with self.lock:
            if self.store.settings().get("processing") != target:
                return
            self.connection(target).request("/api/sync", payload)
        with self.store.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = conn.execute("SELECT remote FROM jobs WHERE id=?", (key,)).fetchone()
            if current and json.loads(current[0]) == remote:
                self.store._patch(conn, key, {"remote": {**remote, "published": mark}})
