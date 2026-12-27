"""Publish completed documents only for meetings explicitly queued for this archive."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread

from ..audio import NO_WINDOW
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
        if action not in {
            "list", "get", "save", "retry", "listen", "cancel", "trash", "restore", "reprocess",
            "versions", "revert", "calendarWrite", "people", "addPerson", "updatePerson",
            "summarySettings", "summaryDefault", "saveSummaryPrompt", "removeSummaryItem",
            "promptHistory", "events", "summarize", "drive",
            "setEventTags", "setTagColor", "renameRecordingTag", "mergeRecordings",
        } or not isinstance(data, dict):
            raise ValueError("Invalid archive command")
        with self.lock:
            target = self.store.settings().get("processing", {})
            if not target.get("username"):
                raise ValueError("Sign in to the server in Settings.")
            client = self.connection(target)
            try:
                timeout = {"mergeRecordings": 560, "summarize": 160, "drive": 160}.get(action, 20)
                result = client.request("/api/" + action, data, timeout=timeout)
            except Exception:
                self.account = None
                raise
            if action == "list":
                result["issues"] = self.issues.copy()
            if action in {"people", "versions", "promptHistory"}:
                return result["items"]
            return result

    def document(self, job, summary):
        key = job["id"]
        with self.jobs.material_lock:
            segments = self.jobs.transcripts.transcript(key)["segments"]
            return {
                "id": key, "title": job["title"],
                "segments": [{k: s[k] for k in ("start", "end", "text", "speaker")}
                             for s in segments],
                "summary": self.summaries.markdown(key) if summary and summary.get("available")
                else "",
            }

    def export(self, id, url, username):
        if not re.fullmatch("[0-9a-f]{32}", id):
            raise ValueError("Invalid meeting.")
        target = self.store.settings().get("processing", {})
        if (target.get("text_only") or not target.get("username") or target["url"] != url
                or target["username"] != username):
            raise ValueError("Check the server archive settings.")
        job = self.store.job(id)
        if job["state"] not in {"review", "ready"}:
            raise ValueError("Wait for the transcript to finish.")
        folder = self.jobs.paths.recordings_dir.resolve()
        audio = folder / id / "audio_16k_mono.wav"
        if not audio.is_file() or audio.resolve() != audio:
            raise ValueError("The recording is unavailable.")
        client = Remote.for_target(target)
        payload = self.document(job, self.summaries.get(id))
        payload.update(started=job["started"], tags=self.store.recording_tags().get(id, []))
        if job.get("model"):
            payload["model"] = job["model"]
        with TemporaryDirectory() as temp:
            flac = Path(temp) / "audio.flac"
            subprocess.run([
                "ffmpeg", "-v", "error", "-nostdin", "-protocol_whitelist", "file",
                "-f", "wav", "-i", str(audio), "-map_metadata", "-1", "-f", "flac", str(flac),
            ], check=True, creationflags=NO_WINDOW, stderr=subprocess.DEVNULL, timeout=3600)
            payload["audio"] = client.upload(flac, "audio", lambda _: None)
        client.request("/api/import", payload)
        return {"id": id}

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
            if (not remote.get("archive") or not target.get("archive")
                    or remote.get("text_only") != target.get("text_only")
                    or not (remote.get("text_only") or remote.get("audio"))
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
        audio = remote.get("audio", "")
        stamp = [result.stat().st_mtime_ns, job["title"], audio]
        if summary and summary.get("available"):
            stamp.append(Path(summary["path"]).stat().st_mtime_ns)
        mark = hashlib.sha256(json.dumps(stamp).encode()).hexdigest()
        if remote.get("published") == mark:
            return
        payload = {**self.document(job, summary), "audio": audio}
        if remote.get("text_only"):
            payload.update(started=job["started"], text_only=True)
        with self.lock:
            if self.store.settings().get("processing") != target:
                return
            endpoint = "/api/import" if remote.get("text_only") else "/api/sync"
            self.connection(target).request(endpoint, payload)
        with self.store.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = conn.execute("SELECT remote FROM jobs WHERE id=?", (key,)).fetchone()
            if current and json.loads(current[0]) == remote:
                self.store._patch(conn, key, {"remote": {**remote, "published": mark}})
