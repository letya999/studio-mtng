from __future__ import annotations

import os
import re
import time
from pathlib import Path
from threading import Thread
from urllib.error import URLError
from uuid import NAMESPACE_URL, uuid5

from ..settings import SUPPORTED_EXTENSIONS
from .google import Google, GoogleError
from .materials import Materials
from .media_files import copy_safe, material_name, md5_file
from .meeting_data import (
    utcnow,
)
from .remote import Remote, digest
from .store import Record

DRIVE_KINDS = {"video", "transcript", "summary"}


def calendar_drive(
    store, calendar: str, destination: str = "", kinds: list | None = None,
    *, server_calendars: tuple[str, ...] = (),
) -> None:
    calendars = store.records("calendars")
    connected = {f"{row['account']}/{row['id']}" for row in calendars}
    if calendar not in server_calendars and calendar not in connected:
        raise ValueError("Choose a connected calendar.")
    preferences = store.settings().get("calendar_drive", {})
    if not destination:
        preferences.pop(calendar, None)
    else:
        folder = store.record("destinations", destination)
        if folder["type"] != "drive" or not isinstance(kinds, list) or not kinds or any(
            not isinstance(kind, str) or kind not in DRIVE_KINDS for kind in kinds
        ):
            raise ValueError("Choose a Google Drive folder and at least one material.")
        destinations = {}
        same_folder = {row["kind"]: row for row in store.records("destinations")
                       if row.get("account") == folder["account"]
                       and row.get("folder") == folder["folder"]}
        for kind in dict.fromkeys(kinds):
            row = same_folder.get(kind) or {**folder, "kind": kind, "id": uuid5(
                NAMESPACE_URL, f"{folder['account']}/{folder['folder']}/{kind}"
            ).hex}
            store.put("destinations", row)
            destinations[kind] = row["id"]
        preferences[calendar] = {"folder": destination, "destinations": destinations}
    store.save_settings({"calendar_drive": preferences})


class Exports:
    def __init__(self, library: Materials, google: Google) -> None:
        self.library = library
        self.google = google
        self.jobs = library.jobs
        self.store = library.store
        self.uploading: set[str] = set()

    def local_folder(self, path: str, kind: str, label: str = "") -> Record:
        directory = Path(path).resolve(strict=True)
        if kind not in {"video", "transcript", "summary"} or not directory.is_dir():
            raise ValueError("Choose a destination folder.")
        dest = {
            "id": uuid5(NAMESPACE_URL, f"{directory}/{kind}").hex,
            "type": "local",
            "kind": kind,
            "label": label or directory.name or str(directory),
            "folder": str(directory),
        }
        self.store.put("destinations", dest)
        return dest

    def calendar_drive(
        self, calendar: str, destination: str = "", kinds: list | None = None
    ) -> None:
        calendar_drive(self.store, calendar, destination, kinds)

    def export_calendar(self, id: str, destination: str, allow_cross_account: bool = False) -> None:
        job = self.store.job(id)
        event = self.store.record("events", job["event_key"] or "")
        policy = self.store.settings().get("calendar_drive", {}).get(
            f"{event['account']}/{event['calendar']}", {}
        )
        if not policy or policy["folder"] != destination:
            raise ValueError("The calendar's Drive folder changed. Review it before uploading.")
        sources = {"video": job.get("source"), "transcript": job.get("result")}
        summary = self.library.summaries.get(id)
        sources["summary"] = summary.get("path") if summary and summary.get("available") else None
        ready = [target for kind, target in policy["destinations"].items()
                 if sources[kind] and Path(sources[kind]).is_file()]
        if not ready:
            raise ValueError("The calendar's selected materials are not ready to upload.")
        for target in ready:
            self.export(id, target, allow_cross_account=allow_cross_account)

    def resume_exports(self) -> None:
        for row in self.store.records("uploads"):
            if not row.get("pending"):
                continue
            try:
                job = self.store.job(row["job"])
                if job["event_key"] != row.get("event_key"):
                    raise ValueError("Review the folder again because the linked meeting changed.")
                self.export(row["job"], row["destination"],
                            allow_cross_account=row.get("allow_cross_account") is True)
            except (KeyError, ValueError) as exc:
                self.store.put("uploads", {**row, "pending": False, "error": str(exc)})

    def export(
        self,
        id: str,
        destination: str,
        remove_video: bool = False,
        allow_cross_account: bool = False,
        move_original: bool = False,
    ) -> None:
        with self.jobs.material_lock:
            self._start_export(id, destination, remove_video, allow_cross_account, move_original)

    def _start_export(
        self,
        id: str,
        destination: str,
        remove_video: bool,
        allow_cross_account: bool,
        move_original: bool,
    ) -> None:
        job = self.store.job(id)
        dest = self.store.record("destinations", destination)
        if job["state"] not in {"ready", "review"}:
            raise ValueError("Wait for processing to finish before exporting.")
        if self.jobs.inference.recognition_pending(id) or job["diarization_state"] in {
            "queued",
            "running",
        }:
            raise ValueError("Wait for speaker processing to finish before exporting.")
        if type(move_original) is not bool or (move_original and dest["type"] != "local"):
            raise ValueError("Choose a folder on this PC to move the original.")
        if remove_video and dest["type"] != "drive":
            raise ValueError("Use Move original to change the location of a local recording.")
        if dest["type"] == "drive" and job["event_key"] and allow_cross_account is not True:
            try:
                account = self.store.record("events", job["event_key"])["account"]
            except ValueError:
                account = None
            if account != dest["account"]:
                raise ValueError("Confirm the destination account before exporting to Drive.")
        kind = dest["kind"]
        video = kind == "video"
        if kind == "summary":
            summary = self.library.summaries.get(id)
            if not summary or not summary.get("available") or not summary.get("path"):
                raise ValueError("The Markdown summary is missing.")
            path = Path(summary["path"])
        else:
            filename = job["source"] if video else job["result"]
            if not filename:
                raise ValueError("The local file is missing.")
            path = Path(filename)
        if not path.is_file():
            raise ValueError("The local file is missing.")
        if remove_video and not (video and self.library.removable_video(job)):
            raise ValueError("Cleanup is available for video recordings managed by studio-mtng.")
        key = uuid5(NAMESPACE_URL, f"{id}/{destination}").hex
        if key in self.uploading:
            return
        if dest["type"] == "drive":
            self.store.put("uploads", {
                **self._upload_record(key), "id": key, "job": id, "destination": destination,
                "kind": kind, "pending": True, "error": "", "event_key": job["event_key"],
                "allow_cross_account": allow_cross_account is True,
            })
        self.uploading.add(key)
        self.library.export_progress[key] = {"id": id, "destination": destination, "progress": 0}

        def progress(value: float) -> None:
            self.library.export_progress[key] = {
                "id": id,
                "destination": destination,
                "progress": value,
            }

        def run() -> None:
            remote = {}
            try:
                name = material_name(job, path.suffix, kind)
                if dest["type"] == "drive":
                    remote = self.google.upload(path, dest, key, progress, name=name)
                    result = {
                        "url": remote.get("webViewLink")
                        or f"https://drive.google.com/open?id={remote['id']}"
                    }
                else:
                    output = Path(dest["folder"]) / name
                    same = output.exists() and output.resolve() == path.resolve()
                    if output.exists() and not same and md5_file(output) != md5_file(path):
                        output = output.with_stem(f"{output.stem} — {id[:8]}")
                    if not output.exists():
                        copy_safe(path, output)
                    if md5_file(output) != md5_file(path):
                        raise RuntimeError(
                        "The exported copy did not match the source. It was kept."
                    )
                    result = {"path": str(output)}
                moved = False
                if move_original and Path(result["path"]).resolve() != path.resolve():
                    target = Path(result["path"])
                    if md5_file(target) != md5_file(path):
                        raise RuntimeError("The moved file did not match the source. It was kept.")
                    if video:
                        self.store.patch(id, source=str(target))
                    elif kind == "transcript":
                        self.store.patch(id, result=str(target))
                    else:
                        row = self.store.record("meeting_summaries", id)
                        row["path"] = str(target)
                        row["updated_at"] = utcnow()
                        self.store.put("meeting_summaries", row)
                    path.unlink()
                    moved = True
                self.store.put(
                    "uploads",
                    {
                        **self._upload_record(key),
                        **result,
                        "id": key,
                        "job": id,
                        "destination": destination,
                        "kind": kind,
                        "name": name,
                        "complete": True,
                        "pending": False,
                        "error": "",
                        **({"verified_digest": remote.get("md5Checksum"),
                            "verified_size": path.stat().st_size} if remote else {}),
                        "updated_at": utcnow(),
                    },
                )
                if video and remove_video and not moved:
                    if md5_file(path) != remote["md5Checksum"]:
                        raise RuntimeError("The local video changed. It was kept.")
                    path.unlink()
                self.library.emit("exported", {"id": id, **result})
            except Exception as exc:
                retry = isinstance(exc, (URLError, TimeoutError, ConnectionError)) or (
                    isinstance(exc, GoogleError) and (exc.status in {408, 429} or exc.status >= 500)
                )
                self.store.put("uploads", {
                    **self._upload_record(key), "id": key, "job": id,
                    "destination": destination, "kind": kind,
                    "pending": dest["type"] == "drive" and retry,
                    "error": str(exc), "updated_at": utcnow(),
                })
                self.library.emit("failure", {"message": str(exc), "id": id})
            finally:
                with self.jobs.material_lock:
                    self.uploading.discard(key)
                    self.library.export_progress.pop(key, None)
                    self.library.refresh_material_names(id)

        Thread(target=run, daemon=True).start()

    def _upload_record(self, key: str) -> Record:
        try:
            return self.store.record("uploads", key)
        except ValueError:
            return {}

    def remove_drive_original(self, id: str, destination: str) -> None:
        with self.jobs.material_lock:
            job = self.store.job(id)
            dest = self.store.record("destinations", destination)
            key = uuid5(NAMESPACE_URL, f"{id}/{destination}").hex
            saved = self._upload_record(key)
            kind = dest["kind"]
            if (dest["type"] != "drive" or not saved.get("complete") or saved.get("pending")
                    or saved.get("kind") != kind or saved.get("account") != dest["account"]
                    or not saved.get("verified_digest") or not saved.get("file_id")):
                raise ValueError("Upload to Drive and wait for verification before deleting.")
            if (
                job["state"] not in {"ready", "review"}
                or job["diarization_state"] in {"queued", "running"}
                or self.jobs.inference.recognition_pending(id)
                or any(
                    upload["id"] == id for upload in self.library.export_progress.copy().values()
                )
            ):
                raise ValueError("Wait for processing and uploads to finish.")
            summary = self.library.summaries.get(id) or {}
            if kind == "summary" and summary.get("status") == "running":
                raise ValueError("Wait for the summary to finish.")
            materials = {"video": job.get("source"), "transcript": job.get("result"),
                         "summary": summary.get("path")}
            path = Path(materials[kind] or "")
            extensions = SUPPORTED_EXTENSIONS if kind == "video" else {".md"}
            if (not path.is_absolute() or path.is_symlink() or path.is_junction()
                    or path.resolve() != path or not path.is_file()
                    or path.suffix.lower() not in extensions
                    or (kind == "video" and job["origin"] == "history")):
                raise ValueError("This local original cannot be removed from Studio.")
            other_paths = [value for name, value in materials.items() if name != kind]
            other_paths.extend(value for item in self.store.jobs() if item["id"] != id
                               for value in (item.get("source"), item.get("result")))
            other_paths.extend(item.get("path") for item in self.store.records("meeting_summaries")
                               if item["id"] != id)
            if any(Path(value).resolve() == path for value in other_paths if value):
                raise ValueError("Another meeting uses this file. The local original was kept.")
            before = path.stat()
            digest = md5_file(path)
            remote = self.google.verified_copy(dest, saved)
            current = path.stat()
            if (not remote or remote.get("md5Checksum") != digest
                    or int(remote.get("size", -1)) != before.st_size
                    or before.st_size != current.st_size
                    or before.st_mtime_ns != current.st_mtime_ns
                    or not os.path.samestat(before, current) or path.resolve() != path):
                raise ValueError("The Drive file could not be verified against the local original. "
                                 "Upload the current file again before deleting it.")
            self.store.put("uploads", {**saved, "original_removed_at": utcnow()})
            path.unlink()

    def location(self, id: str, kind: str, destination: str = "") -> str:
        job = self.store.job(id)
        if destination:
            key = uuid5(NAMESPACE_URL, f"{id}/{destination}").hex
            item = self._upload_record(key)
            path = item.get("path") if item.get("complete") else None
            if not path or not Path(path).is_file():
                raise ValueError("The local file is missing.")
            return path
        if kind == "summary":
            summary = self.library.summaries.get(id)
            if not summary or not summary.get("path") or not Path(summary["path"]).exists():
                raise ValueError("The local file is missing.")
            return summary["path"]
        if kind not in {"source", "result"} or not job.get(kind) or not Path(job[kind]).exists():
            raise ValueError("The local file is missing.")
        return job[kind]

    def verified_videos(self) -> list[str]:
        policy = self.store.settings().get("processing", {})
        if not policy.get("days") or not policy.get("video") or self.uploading:
            return []
        jobs = self.store.jobs()
        ready = []
        for job in jobs:
            receipt = job["remote"]
            key = receipt.get("original")
            if (not key or not receipt.get("days") or receipt.get("url") != policy["url"]
                    or receipt.get("username") != policy.get("username")
                    or job["origin"] != "native" or job["capture_state"] != "complete"
                    or job["state"] not in {"ready", "review"} or not job.get("result")
                    or job["diarization_state"] not in {"off", "ready"}
                    or not re.fullmatch(r"[a-f0-9]{32}", job["id"])
                    or not self.library.removable_video(job)
                    or not Path(job["result"]).is_file()
                    or time.time() < receipt["verified"] + max(
                        policy["days"], receipt["days"]
                    ) * 86400):
                continue
            path = Path(job["source"])
            folder = self.library.paths.recordings_dir.resolve() / job["id"]
            if path.resolve() != path or path.parent != folder or any(
                other["id"] != job["id"] and self.jobs.recordings.media_path(other) == path
                for other in jobs
            ):
                continue
            before = path.stat()
            server = Remote.for_target(policy)
            if (server.request("/files/video/" + key, timeout=90).get("sha256") != key
                    or digest(path) != key):
                continue
            after = path.stat()
            if (os.path.samestat(before, after) and before.st_mtime_ns == after.st_mtime_ns
                    and before.st_size == after.st_size and not path.is_symlink()
                    and not self.uploading and self.store.job(job["id"]) == job
                    and self.store.settings().get("processing") == policy):
                ready.append(str(path))
                break
        return ready
