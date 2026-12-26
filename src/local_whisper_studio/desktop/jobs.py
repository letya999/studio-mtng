from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import tempfile
import time
import wave
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event, Lock, Thread
from uuid import NAMESPACE_URL, uuid4, uuid5

from ..audio import (
    extract_audio_16k_mono,
    has_audible_audio,
    media_duration,
    preview_filename,
    wav_duration,
)
from ..diarization import SpeakerTimeline, split_speaker_segment
from ..settings import DEFAULT_MODEL, DEFAULT_QUANTIZATION, SUPPORTED_EXTENSIONS, AppPaths
from ..storage import transcript_from_dict, transcript_to_dict, write_outputs
from ..timecode import format_range
from ..transcriber import load_asr_model, transcribe_audio
from .calendar import infer_media_interval, moment, utc
from .diarization_runner import run_diarization_process
from .dictation_models import bundled_catalog, import_package, model_path, refresh_packages
from .dictation_models import catalog as dictation_catalog
from .speakers import (
    carry_line_edits,
    carry_names,
    clean_email,
    clean_name,
    person_key,
    prepare_voice_profiles,
    voice_clips,
    voice_suggestions,
)
from .store import Record, Store

SPEECH_MODELS = bundled_catalog()[1]
AUX_MODELS = {
    "silero-vad": "vad",
    "sherpa-onnx-pyannote-segmentation-3-0": "segmentation",
    "wespeaker_en_voxceleb_resnet34_LM.onnx": "embedding",
}
SILENT_AUDIO = "This audio track is silent. Check the microphone or choose another audio track."


class Cancelled(Exception):
    pass


def media_stem(job: Record) -> str:
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", job["title"])
    stem = " ".join(title.split())[:96].rstrip(" .") or "Recording"
    reserved = Path(stem).is_reserved() or stem.casefold() in {"speech", "diarized"}
    return "_" + stem if reserved else stem


def material_name(job: Record, suffix: str, kind: str) -> str:
    label = " — Summary" if kind == "summary" else ""
    return media_stem(job) + label + suffix


def rename_material(source: Path, name: str, root: Path) -> Path:
    target = source.with_name(name)
    if source.name == name or source.parent.resolve() != root.resolve() or not source.is_file():
        return source
    if source.is_symlink() or source.is_junction() or root.is_symlink() or root.is_junction():
        return source
    if target.exists() and not target.samefile(source):
        raise FileExistsError(f"A meeting file named {name} already exists.")
    if not target.exists() and target.is_symlink():
        raise FileExistsError(f"A meeting file named {name} already exists.")
    source.rename(target)
    return target


def copy_safe(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{uuid4().hex}.part")
    try:
        shutil.copy2(source, temporary)
        try:
            target.hardlink_to(temporary)
        except FileExistsError:
            raise
        except OSError:
            with target.open("xb") as dest:
                try:
                    with temporary.open("rb") as ready:
                        shutil.copyfileobj(ready, dest)
                except BaseException:
                    dest.close()
                    target.unlink(missing_ok=True)
                    raise
    finally:
        temporary.unlink(missing_ok=True)


def md5_file(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, lambda: hashlib.md5(usedforsecurity=False)).hexdigest()


def replace_text(target: Path, text: str) -> None:
    temporary = target.with_name(f".{uuid4().hex}.part")
    try:
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def media_fingerprint(path: Path) -> str:
    return f"{path.stat().st_size}:{md5_file(path)}"


class Jobs:
    def __init__(self, store: Store, paths: AppPaths, emit: Callable) -> None:
        self.store, self.paths, self.emit = store, paths, emit
        self.wake = Event()
        self.voice_profiles_dirty = Event()
        self.voice_profiles_dirty.set()
        self.model_lock = Lock()
        self.material_lock = Lock()
        self.processing: set[str] = set()
        self.process_lock = Lock()
        self.diarization_processes = set()
        self.recognition_jobs: set[str] = set()
        self.preview_tasks = {}
        self.downloading: set[str] = set()
        self.model_importing = False
        self.model_catalog_refreshing = False
        self.store.recover()
        self._restore_pending_transcripts()
        self._recover_interrupted_transcripts()
        for job in self.store.jobs():
            if job["audio_duration"] is None:
                audio = self.paths.recordings_dir / job["id"] / "audio_16k_mono.wav"
                duration = wav_duration(audio)
                if duration:
                    self._remember_duration(job, duration)
        self.thread = Thread(target=self._work, daemon=True)

    def start(self) -> None:
        for marker in self.paths.recordings_dir.glob("*/capture.json"):
            try:
                if marker.with_name("source.webm").is_file():
                    self.native_finished(marker.parent.name)
                elif marker.with_name("source.webm.part").is_file():
                    self.native_interrupted(marker.parent.name)
            except (OSError, ValueError, KeyError):
                continue
        Thread(target=self._backfill_fingerprints, daemon=True).start()
        self.thread.start()

    def close(self) -> None:
        with self.process_lock:
            processes = list(self.diarization_processes)
        for process in processes:
            with contextlib.suppress(OSError, ProcessLookupError):
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=2)
            except Exception:
                with contextlib.suppress(OSError, ProcessLookupError):
                    process.kill()

    def _metadata_fields(self, metadata: Record) -> Record:
        fields: Record = {}
        event_key = metadata.get("event_key")
        if isinstance(event_key, str) and event_key and not event_key.startswith("local:"):
            try:
                event = self.store.record("events", event_key)
            except ValueError:
                event = {}
            for key in ("description", "attendees", "attendee_contacts", "meeting_url"):
                if event.get(key) not in (None, ""):
                    fields[key] = event[key]
            if event.get("title"):
                fields["title"] = event["title"]
        limits = {"title": 160, "description": 32000, "meeting_url": 2048, "event_key": 40}
        for key, limit in limits.items():
            value = metadata.get(key)
            if isinstance(value, str) and len(value) <= limit and (value or key == "event_key"):
                fields[key] = value or None
        people = metadata.get("attendees")
        if isinstance(people, list) and len(people) <= 100:
            fields["attendees"] = [str(person)[:160] for person in people]
        fields["summary_requested"] = int(metadata.get("summarize") is True)
        if type(metadata.get("diarize")) is bool:
            fields["diarize"] = int(metadata["diarize"])
        return fields

    def _auto_queue(self, id: str) -> None:
        with contextlib.suppress(ValueError, KeyError):
            self.queue(id, {"model": self.store.settings().get("model")})

    def native_finished(self, id: str) -> Record:
        if not re.fullmatch(r"[a-f0-9]{32}", id):
            raise ValueError("Invalid recording ID.")
        try:
            return self.store.job(id)
        except ValueError:
            pass
        directory = self.paths.recordings_dir / id
        source = directory / "source.webm"
        metadata = json.loads((directory / "capture.json").read_text(encoding="utf-8"))
        started = datetime.fromisoformat(metadata["started"])
        ended = datetime.fromtimestamp(source.stat().st_mtime, UTC)
        fields = self._metadata_fields(metadata.get("metadata") or {})
        title = fields.pop("title", None) or (
            "Screen recording" if metadata["mode"] == "screen" else "Microphone recording"
        )
        added = self.store.add_job(
            id=id, source=str(source), started=utc(started), ended=utc(max(started, ended)),
            title=title, origin="native", capture_id=id, capture_state="complete", **fields,
        )
        if added:
            with contextlib.suppress(OSError):
                self.name_native_source(self.store.job(id))
            self._auto_queue(id)
            self.emit("recorded", {"id": id})
        return self.store.job(id)

    def name_native_source(self, job: Record) -> str:
        source = Path(job["source"])
        if job["origin"] != "native" or job["capture_state"] != "complete":
            return str(source)
        if not re.fullmatch(r"[a-f0-9]{32}", job["id"]):
            return str(source)
        folder = self.paths.recordings_dir.resolve() / job["id"]
        target = rename_material(source, material_name(job, source.suffix, "video"), folder)
        if target.name != source.name:
            try:
                self.store.patch(job["id"], source=str(target))
            except Exception:
                target.rename(source)
                raise
        return str(target)

    def native_interrupted(self, id: str) -> Record:
        if not re.fullmatch(r"[a-f0-9]{32}", id):
            raise ValueError("Invalid recording ID.")
        try:
            return self.store.job(id)
        except ValueError:
            pass
        directory = self.paths.recordings_dir / id
        source = directory / "source.webm.part"
        metadata = json.loads((directory / "capture.json").read_text(encoding="utf-8"))
        started = datetime.fromisoformat(metadata["started"])
        ended = datetime.fromtimestamp(source.stat().st_mtime, UTC)
        fields = self._metadata_fields(metadata.get("metadata") or {})
        title = fields.pop("title", None) or "Interrupted recording"
        added = self.store.add_job(
            id=id, source=str(source), started=utc(started), ended=utc(max(started, ended)),
            title=title, origin="native", capture_id=id, capture_state="incomplete",
            state="failed",
            error="The recording file was not closed before studio-mtng stopped. "
                  "The partial file was kept; retry transcription or delete the recording.",
            **fields,
        )
        if added:
            self.emit("recorded", {"id": id})
        return self.store.job(id)

    def _remember_duration(self, job: Record, duration: float) -> None:
        updates = {"audio_duration": duration}
        if job["origin"] == "file" and job["started"] == job["ended"]:
            end = datetime.fromisoformat(job["ended"])
            updates["started"] = utc(end - timedelta(seconds=duration))
        self.store.patch(job["id"], **updates)
        job.update(updates)

    @staticmethod
    def _media_path(job: Record) -> Path | None:
        for value in (job.get("source"), job.get("renamed_to")):
            if value:
                path = Path(value)
                if path.is_file():
                    return path
        return None

    def _fingerprint_job(self, job: Record) -> str | None:
        path = self._media_path(job)
        if not path:
            return None
        try:
            fingerprint = media_fingerprint(path)
        except OSError:
            return None
        self.store.backfill_fingerprint(job["id"], fingerprint)
        job["fingerprint"] = fingerprint
        return fingerprint

    def _find_fingerprint(self, fingerprint: str) -> Record | None:
        existing = self.store.find_fingerprint(fingerprint)
        if existing:
            return existing
        try:
            size = int(fingerprint.split(":", 1)[0])
        except (ValueError, IndexError):
            return None
        for job in self.store.jobs():
            if job.get("fingerprint"):
                continue
            path = self._media_path(job)
            try:
                if not path or path.stat().st_size != size:
                    continue
            except OSError:
                continue
            if self._fingerprint_job(job) == fingerprint:
                return self.store.job(job["id"])
        return None

    def _backfill_fingerprints(self) -> None:
        for job in self.store.jobs():
            if not job.get("fingerprint"):
                self._fingerprint_job(job)

    @staticmethod
    def inspect_media(media: str) -> Record:
        source = Path(media).expanduser().resolve(strict=True)
        if not source.is_file() or source.suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise ValueError("Choose a supported audio or video file")
        duration = media_duration(source)
        started, ended, dated = infer_media_interval(source, duration)
        return {
            "path": str(source), "name": source.name, "started": started, "ended": ended,
            "duration": duration, "dated": dated, "fingerprint": media_fingerprint(source),
        }

    def import_media_once(
        self, media: str, meeting: Record | None = None, batch_id: str | None = None
    ) -> tuple[Record, bool]:
        info = self.inspect_media(media)
        source = Path(info["path"])
        existing = self._find_fingerprint(info["fingerprint"]) or self.store.find_source(
            info["path"]
        )
        if existing:
            if not existing.get("fingerprint"):
                self.store.patch(existing["id"], fingerprint=info["fingerprint"])
                existing["fingerprint"] = info["fingerprint"]
            return existing, False
        job_id = uuid4().hex
        fields = {} if meeting is None else {
            "event_key": meeting["id"], "description": meeting["description"],
            "attendees": meeting["attendees"], "meeting_url": meeting.get("meeting_url", ""),
            "attendee_contacts": meeting.get("attendee_contacts", []),
        }
        self.store.add_job(
            id=job_id,
            source=info["path"],
            title=(meeting or {}).get("title") or source.stem,
            started=info["started"],
            ended=info["ended"],
            origin="file",
            audio_duration=info["duration"],
            fingerprint=info["fingerprint"],
            batch_id=batch_id,
            capture_state="complete",
            **fields,
        )
        return self.store.job(job_id), True

    def import_media(self, media: str, meeting: Record | None = None) -> Record:
        return self.import_media_once(media, meeting)[0]

    def locate_source(self, id: str, media: str) -> Record:
        job = self.store.job(id)
        info = self.inspect_media(media)
        if job.get("fingerprint") and job["fingerprint"] != info["fingerprint"]:
            raise ValueError("Choose the same recording file. Its contents do not match.")
        self.store.patch(
            id,
            source=info["path"],
            renamed_to=None,
            fingerprint=info["fingerprint"],
            error=None,
            audio_duration=job["audio_duration"] or info["duration"],
        )
        return self.store.job(id)

    def obs_finished(
        self, media: str, started: str, origin: str, url: str = "",
        capture_id: str | None = None, metadata: Record | None = None,
    ) -> None:
        source = Path(media).resolve(strict=True)
        stat = source.stat()
        duration = media_duration(source)
        file_start, file_end, dated = infer_media_interval(source, duration)
        if dated:
            started, ended = file_start, file_end
        else:
            ended = utc(datetime.now(UTC))
        if self.store.find_source(str(source)):
            return
        job_id = capture_id if capture_id and re.fullmatch(r"[a-f0-9]{32}", capture_id) else None
        job_id = job_id or uuid5(NAMESPACE_URL, f"{source}/{stat.st_size}/{stat.st_mtime_ns}").hex
        fields = self._metadata_fields(metadata or {})
        if url and not fields.get("meeting_url"):
            fields["meeting_url"] = url
        title = fields.pop("title", None) or source.stem
        added = self.store.add_job(
            id=job_id,
            source=str(source),
            title=title,
            started=started,
            ended=ended,
            origin=origin,
            audio_duration=duration,
            capture_id=capture_id,
            capture_state="complete",
            **fields,
        )
        if added:
            self._auto_queue(job_id)
            self.emit("recorded", {"id": job_id})

    def import_history(self, directory: str) -> int:
        imported = 0
        for file in Path(directory).resolve(strict=True).glob("*/transcript.json"):
            try:
                raw = json.loads(file.read_text(encoding="utf-8"))
                transcript = transcript_from_dict(raw)
                source = Path(transcript.source_path)
                date = utc(datetime.fromtimestamp(file.stat().st_mtime, UTC))
                job_id = uuid5(NAMESPACE_URL, str(file)).hex
                if self.store.add_job(
                    id=job_id,
                    source=str(source),
                    title=source.stem or file.parent.name,
                    started=date,
                    ended=date,
                    origin="history",
                    state="ready",
                    progress=1,
                    result=str(file.with_suffix(".md"))
                    if file.with_suffix(".md").is_file()
                    else "",
                    model=transcript.model_name,
                ):
                    job = self.store.job(job_id)
                    base = self.paths.outputs_dir / job_id
                    base.mkdir(parents=True, exist_ok=True)
                    (base / "speech.json").write_text(
                        json.dumps(raw, ensure_ascii=False), encoding="utf-8"
                    )
                    result = self._publish(job, raw)
                    self.store.patch(job_id, result=result, stem=media_stem(job))
                    imported += 1
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return imported

    @staticmethod
    def queue_fields(job: Record, edited: Record) -> Record:
        model = edited.get("model") or job.get("model") or DEFAULT_MODEL
        if not isinstance(model, str) or model not in SPEECH_MODELS:
            raise ValueError("Choose a model from the catalog")
        count = edited.get("speaker_count", job.get("speaker_count"))
        track = edited.get("track", job.get("track"))
        if count is not None and (type(count) is not int or not 1 <= count <= 30):
            raise ValueError("Speaker count must be between 1 and 30")
        if track is not None and (type(track) is not int or not 0 <= track <= 15):
            raise ValueError("Choose an audio track between 1 and 16")
        fields = {
            key: edited[key]
            for key in (
                "title",
                "description",
                "attendees",
                "event_key",
                "meeting_url",
                "diarize",
            )
            if key in edited
        }
        if "summarize" in edited:
            if type(edited["summarize"]) is not bool:
                raise ValueError("Summary preparation must be true or false")
            fields["summary_requested"] = int(edited["summarize"])
        return dict(model=model, speaker_count=count, track=track, **fields)

    def queue(self, id: str, metadata: Record | None = None) -> None:
        job = self.store.job(id)
        if job["state"] not in {"inbox", "failed", "cancelled"} and (
            job["state"] != "ready"
            or job["origin"] == "history"
            or self.transcript(id)["segments"]
        ):
            raise ValueError("Recording is already queued or processed")
        if not self.store.patch(
            id,
            expected=job["state"],
            state="queued",
            audio_processed=0,
            error=None,
            **self.queue_fields(job, metadata or {}),
        ):
            raise ValueError("The recording changed. Refresh and try again.")
        self.wake.set()

    def remove_transcript(self, id: str) -> str | None:
        if self.recognition_pending(id):
            raise ValueError("Wait for speaker recognition to finish.")
        job = self.store.job(id)
        if job["state"] not in {"ready", "review"} or not job["result"]:
            raise ValueError("Choose a completed transcript from the library.")
        if not re.fullmatch(r"[a-f0-9]{32}", id):
            raise ValueError("Invalid recording ID.")
        root = self.paths.outputs_dir.resolve()
        output = root / id
        staged = None
        if output.is_symlink() or output.is_junction() or output.exists() and not output.is_dir():
            raise ValueError("The transcript folder is outside the managed archive.")
        stem = Path(job["stem"] or Path(job["result"]).stem).name
        names = {"speech.json", "chunks.csv", "segments.csv"}
        names.update(f"{stem}{suffix}" for suffix in (".md", ".txt", ".json"))
        files = [output / name for name in names if (output / name).is_file()]
        try:
            if files:
                trash = root / ".trash"
                trash.mkdir(exist_ok=True)
                if trash.resolve() != trash or trash.is_junction():
                    raise ValueError("The archive trash folder is outside the managed archive.")
                staged = trash / f"{id}-{uuid4().hex}"
                staged.mkdir()
                for file in files:
                    file.rename(staged / file.name)
            self.store.remove_transcript(job, Path(job["source"]).is_file())
        except Exception:
            if staged is not None and staged.is_dir():
                self._restore_transcript_files(staged, output)
            raise
        return str(staged) if staged is not None else None

    def clear_task(self, id: str) -> Record:
        with self.material_lock:
            if id in self.processing:
                raise ValueError("Wait for the task to stop before removing it.")
            return self._clear_task(id)

    def _clear_task(self, id: str) -> Record:
        job = self.store.job(id)
        if job["state"] in {"ready", "review"} and job.get("diarization_state") in {
            "failed", "cancelled",
        }:
            self.store.patch_diarization(
                id,
                expected=job["diarization_state"],
                diarization_state="off",
                diarization_error=None,
                diarization_progress=0,
            )
            return {"staged": "", "cleared": "diarization"}
        if job["state"] not in {"failed", "cancelled"}:
            raise ValueError("Only a failed or cancelled transcription task can be deleted.")
        self.store.patch(id, expected=job["state"], state="inbox", summary_requested=0,
                         batch_id=None, stage=None, progress=0, audio_processed=0, error=None)
        return {"cleared": "transcription"}

    def _delete_recording_when_idle(self, id: str, include_source: bool) -> list[str]:
        if not re.fullmatch(r"[a-f0-9]{32}", id):
            raise ValueError("Invalid recording ID.")
        if id in self.processing or self.recognition_pending(id):
            raise ValueError("Wait for the recording’s tasks to stop.")
        job = self.store.job(id)
        if (job["state"] not in {"inbox", "ready", "review", "failed", "cancelled"}
                or job.get("diarization_state") in {"queued", "running"}):
            raise ValueError("Cancel the recording’s queued tasks before deleting it.")
        folders = []
        for root in (self.paths.outputs_dir, self.paths.recordings_dir):
            folder = root.resolve() / id
            outside = folder.is_symlink() or folder.is_junction() or (
                folder.exists() and not folder.is_dir()
            )
            if outside:
                raise ValueError("The recording folder is outside the managed archive.")
            if folder.is_dir() and folder not in folders:
                folders.append(folder)
        source = self._media_path(job)
        other_sources = [path.resolve() for other in self.store.jobs()
                         if other["id"] != id and (path := self._media_path(other))]
        if (include_source and source
                and not any(source.resolve().is_relative_to(path) for path in folders)):
            if source.is_symlink() or source.parent.resolve() != source.absolute().parent:
                raise ValueError("The original media file is linked to another location.")
            folders.append(source.absolute())
        if any(source.is_relative_to(path) for source in other_sources for path in folders):
            raise ValueError("This media file is also used by another recording.")
        moved = []
        try:
            for original in folders:
                target = original.parent / f".studio-trash-{id}-{uuid4().hex}{original.suffix}"
                original.rename(target)
                moved.append((target, original))
            self.store.delete_job(job)
        except Exception:
            for current, original in reversed(moved):
                if current.exists():
                    original.parent.mkdir(parents=True, exist_ok=True)
                    current.rename(original)
            raise
        return [str(target) for target, _ in moved]

    def merge(self, ids: list[str], title: str) -> str:
        if (not isinstance(ids, list) or not 2 <= len(ids) <= 12
                or any(not isinstance(id, str) or not re.fullmatch(r"[a-f0-9]{32}", id)
                       for id in ids)
                or len(set(ids)) != len(ids)):
            raise ValueError("Choose 2–12 different recordings.")
        if not isinstance(title, str) or not 0 < len(title.strip()) <= 300:
            raise ValueError("Enter a title of up to 300 characters.")
        with self.material_lock:
            parts = []
            for id in ids:
                job = self.store.job(id)
                if (id in self.processing or self.recognition_pending(id)
                        or job["state"] not in {"ready", "review"} or not job["result"]
                        or job["diarization_state"] in {"queued", "running"}):
                    raise ValueError("Finish transcribing each recording before merging.")
                parts.append(self.transcript(id))
            return self._merge(parts, " ".join(title.split()))

    def _merge(self, parts: list[Record], title: str) -> str:
        id = uuid4().hex
        recording = self.paths.recordings_dir / id
        output = self.paths.outputs_dir / id
        recording.mkdir(parents=True)
        audio = recording / "audio_16k_mono.wav"
        frames = 0
        segments, timeline = [], []
        edits, names, groups = {}, {}, {}
        try:
            with wave.open(str(audio), "wb") as merged:
                merged.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
                for part in parts:
                    job = part["job"]
                    offset = frames / 16000
                    converted = recording / "part.wav"
                    local = self.paths.recordings_dir / job["id"] / audio.name
                    if not local.is_file():
                        source = self._media_path(job)
                        if source is None:
                            raise ValueError(f"Audio is missing for {job['title']}.")
                        local = extract_audio_16k_mono(source, converted, track=job["track"])
                    with wave.open(str(local), "rb") as reader:
                        if (reader.getnchannels(), reader.getsampwidth(), reader.getframerate()
                                ) != (1, 2, 16000):
                            raise ValueError(f"Unsupported audio for {job['title']}.")
                        while block := reader.readframes(65536):
                            merged.writeframesraw(block)
                            frames += len(block) // 2
                    converted.unlink(missing_ok=True)
                    if frames / 16000 <= offset:
                        raise ValueError(f"Audio is empty for {job['title']}.")
                    timeline.append({"id": job["id"], "title": job["title"], "start": offset})
                    for line in part["segments"]:
                        start = min(frames / 16000, offset + line["start"])
                        end = min(frames / 16000, offset + line["end"])
                        person = line.get("person_id")
                        group = person or (job["id"], line["speaker_id"], line["speaker"])
                        label = groups.setdefault(group, f"SPEAKER_{len(groups):02d}")
                        names[label] = line["speaker"]
                        if person:
                            edits[str(len(segments))] = {"person_id": person}
                        segments.append({
                            "start": start, "end": end, "text": line["text"], "speaker": label,
                            "timecode": format_range(start, end),
                        })
            first = parts[0]["job"]
            events = {p["job"]["event_key"] for p in parts if p["job"]["event_key"]}
            event = next(iter(events)) if len(events) == 1 else None
            linked = next((p["job"] for p in parts if event and p["job"]["event_key"] == event),
                          first)
            starts = [p["job"]["started"] for p in parts]
            ends = [p["job"]["ended"] or p["job"]["started"] for p in parts]
            combined = {
                "id": id, "source": str(audio), "title": title, "origin": "file",
                "started": min(starts, key=moment), "ended": max(ends, key=moment),
                "event_key": event, "meeting_url": linked["meeting_url"] if event else None,
                "description": linked["description"], "attendees": linked["attendees"],
                "state": "ready", "progress": 1, "audio_duration": frames / 16000,
                "audio_processed": frames / 16000, "model": first["model"],
                "names": names, "overrides": {},
            }
            raw = {
                "duration": frames / 16000, "source_path": audio.name,
                "model_name": first["model"] or "", "segments": segments,
                "metadata": {"merged_parts": timeline, "line_edits": edits},
            }
            combined["result"] = self._publish(combined, raw)
            self._write_speech(id, raw)
            self.store.add_job(**combined)
        except Exception:
            shutil.rmtree(recording, ignore_errors=True)
            shutil.rmtree(output, ignore_errors=True)
            raise
        return id

    @staticmethod
    def _restore_transcript_files(staged: Path, output: Path) -> None:
        if not output.is_dir() or output.is_symlink() or output.is_junction():
            return
        for file in staged.iterdir():
            if not (output / file.name).exists():
                file.rename(output / file.name)
        if not any(staged.iterdir()):
            staged.rmdir()

    def _restore_pending_transcripts(self) -> None:
        root = self.paths.outputs_dir.resolve()
        trash = root / ".trash"
        if trash.resolve() != trash or trash.is_junction():
            return
        for staged in trash.glob("*"):
            if not re.fullmatch(r"[a-f0-9]{32}-[a-f0-9]{32}", staged.name):
                continue
            if not staged.is_dir() or staged.is_symlink() or staged.is_junction():
                continue
            id = staged.name.split("-", 1)[0]
            try:
                job = self.store.job(id)
                if job["state"] in {"ready", "review"} and job["result"]:
                    self._restore_transcript_files(staged, root / id)
            except (ValueError, OSError):
                continue

    def _recover_interrupted_transcripts(self) -> None:
        for job in self.store.jobs():
            if job["state"] != "queued":
                continue
            speech = self.paths.outputs_dir / job["id"] / "speech.json"
            if not speech.is_file():
                continue
            try:
                raw = json.loads(speech.read_text(encoding="utf-8"))
                transcript_from_dict(raw)
                job["stem"] = job["stem"] or media_stem(job)
                result = self._publish(job, raw)
                self.store.patch(
                    job["id"], state="ready", result=result, stem=job["stem"], progress=1,
                    stage=None, error=None, diarization_state="queued" if job["diarize"] else "off",
                    diarization_error="studio-mtng restarted before speaker separation finished."
                    if job["diarize"] else None,
                )
            except (OSError, ValueError, KeyError, TypeError):
                continue

    def preview(self, id: str, track: int | None = None) -> Record:
        job = self.store.job(id)
        if track is not None and (not isinstance(track, int) or not 0 <= track <= 15):
            raise ValueError("Choose an audio track between 1 and 16")
        key = f"{id}:{track if track is not None else 'auto'}"
        current = self.preview_tasks.get(key)
        target = self.paths.recordings_dir / id / preview_filename(track)
        source = Path(job["source"])
        try:
            stat = source.stat()
            signature = f"{stat.st_size}:{stat.st_mtime_ns}"
        except OSError:
            signature = ""
        if current and current.get("running"):
            return {"audible": False, "running": True}
        if current and current.get("error"):
            self.preview_tasks.pop(key, None)
            raise ValueError(current["error"])
        if current and current.get("signature") != signature:
            self.preview_tasks.pop(key, None)
            target.unlink(missing_ok=True)
            current = None
        if current and target.is_file():
            return {"audible": bool(current.get("audible")), "running": False}
        self.preview_tasks[key] = {"running": True}

        def run() -> None:
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(dir=target.parent) as folder:
                    draft = Path(folder) / "preview.wav"
                    extract_audio_16k_mono(Path(job["source"]), draft, track=track, seconds=30)
                    audible = has_audible_audio(draft)
                    draft.replace(target)
                self.preview_tasks[key] = {
                    "audible": audible, "running": False, "signature": signature,
                }
            except Exception as exc:
                self.preview_tasks[key] = {"running": False, "error": str(exc)}

        Thread(target=run, daemon=True).start()
        return {"audible": False, "running": True}

    def cancel(self, id: str) -> None:
        with self.material_lock:
            job = self.store.job(id)
            if job["state"] in {"queued", "running"}:
                self.store.patch(id, expected=job["state"], state="cancelled", summary_requested=0)
            elif job["diarization_state"] in {"queued", "running"}:
                self.store.patch_diarization(id, expected=job["diarization_state"],
                                             diarization_state="cancelled")

    def running_material(self) -> set[str]:
        with self.material_lock:
            return set(self.processing)

    def _work(self) -> None:
        reported = ""
        while True:
            try:
                # Only this thread claims jobs, so a job it still owns here was interrupted.
                self.store.recover(stopped=os.getpid())
                self._run_queue()
            except Exception as exc:
                # One failed database call must not leave every recording queued until restart.
                message = f"{type(exc).__name__}: {exc}"
                if message != reported:
                    reported = message
                    self.emit("queueInterrupted", {
                        "message": message, "errorType": type(exc).__name__,
                    })
                time.sleep(1)

    def _run_queue(self) -> None:
        catch_up = True
        while True:
            foreign = self.store.has_foreign_work()
            if catch_up and not foreign:
                # An engine that outlived its app cannot ask the app for these summaries.
                for id in self.store.summaries_due():
                    self.emit("summaryDue", {"id": id, "summarize": True})
            catch_up = foreign
            with self.material_lock:
                job = None if foreign else self.store.claim()
                if job is not None:
                    self.processing.add(job["id"])
            if job is not None:
                try:
                    self._process(job)
                except Cancelled:
                    continue
                except Exception as exc:
                    message = str(exc)
                    if self.store.patch(
                        job["id"], expected="running", state="failed", error=message
                    ):
                        failed = self.store.job(job["id"])
                        self.emit("jobFailed", {
                            "id": job["id"], "message": message, "stage": failed["stage"],
                            "errorType": type(exc).__name__, "model": job["model"],
                        })
                finally:
                    with self.material_lock:
                        self.processing.discard(job["id"])
                continue
            with self.material_lock:
                diarization = None if foreign else self.store.claim_diarization()
                if diarization is not None:
                    self.processing.add(diarization["id"])
            if diarization is not None:
                try:
                    self._diarize(diarization)
                finally:
                    with self.material_lock:
                        self.processing.discard(diarization["id"])
                continue
            with self.process_lock:
                recognition = None if foreign else next(iter(self.recognition_jobs), None)
            if recognition:
                self._recognize_saved(recognition)
                continue
            if not foreign and not self.wake.is_set() and self.voice_profiles_dirty.is_set():
                self.voice_profiles_dirty.clear()
                with contextlib.suppress(ImportError, OSError, RuntimeError, ValueError):
                    if not prepare_voice_profiles(self.store, self.paths, self.wake.is_set):
                        self.voice_profiles_dirty.set()
            self.store.recover()
            self.wake.wait(1)
            self.wake.clear()

    def _write_speech(self, job_id: str, raw: Record) -> None:
        base = self.paths.outputs_dir / job_id
        base.mkdir(parents=True, exist_ok=True)
        temp = base / "speech.part"
        temp.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        temp.replace(base / "speech.json")

    def _process(self, job: Record) -> None:
        job_id = job["id"]
        stage_now = None
        audio_processed = 0.0

        def audio_progress(seconds: float) -> None:
            nonlocal audio_processed
            audio_processed = max(audio_processed, min(seconds, job["audio_duration"] or seconds))

        def progress(value: float, stage: str) -> None:
            nonlocal stage_now
            if not self.store.patch(
                job_id, expected="running", progress=value, stage=stage,
                audio_processed=audio_processed,
            ):
                raise Cancelled
            if stage_now != stage:
                stage_now = stage
                self.emit("jobStage", {"id": job_id, "stage": stage, "model": job["model"]})

        progress(0.01, "extract")
        source = Path(job["source"])
        if not source.is_file() and job["renamed_to"]:
            source = Path(job["renamed_to"])
            self.store.patch(job_id, source=str(source))
        if not source.is_file():
            raise FileNotFoundError(
                "The recording file is missing. Use Locate file and choose the same file."
            )
        audio = self.paths.recordings_dir / job_id / "audio_16k_mono.wav"
        extract_audio_16k_mono(source, audio, track=job["track"])
        duration = wav_duration(audio)
        if duration:
            self._remember_duration(job, duration)
        if not has_audible_audio(audio):
            raise ValueError(SILENT_AUDIO)
        with self.model_lock:
            transcript = transcribe_audio(
                audio,
                model_name=job["model"],
                quantization=DEFAULT_QUANTIZATION,
                progress=lambda p, _: progress(0.08 + p * 0.83, "transcribe"),
                audio_progress=audio_progress,
            )
        if not any(segment.text.strip() for segment in transcript.segments):
            raise ValueError(
                "No speech detected. Listen to the recording, check the model "
                "and audio track, and retry."
            )
        progress(0.94, "export")
        job = self.store.job(job_id)
        job["stem"] = job["stem"] or media_stem(job)
        self.store.patch(job_id, stem=job["stem"])
        raw = transcript_to_dict(transcript)
        self._write_speech(job_id, raw)
        result = self._publish(job, raw)
        progress(0.99, "export")
        diarization = "queued" if job["diarize"] else "off"
        if self.store.patch(
            job_id,
            expected="running",
            source=str(source),
            result=result,
            stem=job["stem"],
            progress=1,
            state="ready",
            diarization_state=diarization,
            diarization_error=None,
            diarization_progress=0,
        ):
            self.wake.set()
            self.emit("transcribed", {
                "id": job_id, "review": False,
                "summarize": bool(job.get("summary_requested")) and diarization == "off",
            })

    def _diarize(self, job: Record) -> None:
        job_id = job["id"]

        def progress(value: float) -> None:
            if not self.store.patch_diarization(
                job_id, expected="running", diarization_progress=value
            ):
                raise Cancelled

        try:
            audio = self.paths.recordings_dir / job_id / "audio_16k_mono.wav"
            speech = self.paths.outputs_dir / job_id / "speech.json"
            if not audio.is_file() and (source := self._speaker_source(job)):
                extract_audio_16k_mono(source, audio, track=job["track"])
            if not audio.is_file() or not speech.is_file():
                raise FileNotFoundError("The transcript audio or text is missing.")
            prior = json.loads(speech.read_text(encoding="utf-8"))
            diarized = self.paths.outputs_dir / job_id / "diarized.json"
            process = None

            def started(child) -> None:
                nonlocal process
                process = child
                with self.process_lock:
                    self.diarization_processes.add(child)

            self.emit("jobStage", {"id": job_id, "stage": "diarize", "model": job["model"]})
            try:
                run_diarization_process(
                    self.paths.data_dir,
                    audio,
                    speech,
                    diarized,
                    job["speaker_count"] or -1,
                    progress,
                    on_start=started,
                )
            finally:
                if process is not None:
                    with self.process_lock:
                        self.diarization_processes.discard(process)
            raw = json.loads(diarized.read_text(encoding="utf-8"))
            transcript = transcript_from_dict(raw)
            if len(transcript.segments) != len(prior["segments"]):
                raise ValueError("The diarization output no longer matches the saved transcript.")
            fresh = self.store.job(job_id)
            if fresh["diarization_state"] != "running":
                raise Cancelled
            metadata = raw.setdefault("metadata", {})
            prior_edits = prior.get("metadata", {}).get("line_edits", {})
            timeline = SpeakerTimeline(metadata.get("speaker_turns", []))
            split = []
            origins = []
            for index, segment in enumerate(transcript.segments):
                old = prior["segments"][index]
                edited = (str(index) in prior_edits or str(index) in fresh["overrides"]
                          or old["speaker"] in fresh["names"])
                # shortcut: refine unedited rows in place; regroup from ASR to merge boundaries.
                parts = [segment] if edited else split_speaker_segment(segment, timeline)
                split.extend(parts)
                origins.extend([index] * len(parts))
            if len(origins) != len(prior["segments"]):
                transcript.segments = split
                raw["segments"] = transcript_to_dict(transcript)["segments"]
            previous = [prior["segments"][index] for index in origins]
            overrides = {
                str(new): fresh["overrides"][str(old)]
                for new, old in enumerate(origins) if str(old) in fresh["overrides"]
            }
            fresh["names"], fresh["overrides"] = carry_names(
                previous, raw["segments"], fresh["names"], overrides
            )
            metadata["line_edits"] = carry_line_edits(
                prior_edits, origins, previous, raw["segments"], job["names"],
            )
            for key in ("automatic_people", "speaker_suggestions", "speaker_candidates",
                        "speaker_examples", "recognized_people", "overlapping_lines"):
                metadata.pop(key, None)
            try:
                self.store.patch_diarization(job_id, expected="running", stage="identify")
                self.emit("jobStage", {"id": job_id, "stage": "identify", "model": job["model"]})
                self._identify_voices(fresh, raw)
            except Exception as exc:
                self.emit("speakerSuggestionFailed", {
                    "id": job_id, "errorType": type(exc).__name__,
                })
            with self.material_lock:
                current = self.store.job(job_id)
                if current["diarization_state"] != "running":
                    raise Cancelled
                fresh["title"] = current["title"]
                result = self._publish(fresh, raw)
                self._write_speech(job_id, raw)
                self.store.patch_diarization(
                    job_id,
                    expected="running",
                    diarization_state="ready",
                    diarization_progress=1,
                    diarization_error=None,
                    stage=fresh["stage"],
                    state="review",
                    result=result,
                    names=fresh["names"],
                    overrides=fresh["overrides"],
                )
                self._index_transcript_people(fresh, raw)
            self.emit("transcribed", {
                "id": job_id, "review": True, "summarize": bool(current.get("summary_requested")),
            })
        except Cancelled:
            pass
        except Exception as exc:
            message = str(exc)
            if self.store.patch_diarization(
                job_id,
                expected="running",
                diarization_state="failed",
                diarization_error=message,
            ):
                self.emit("jobFailed", {
                    "id": job_id, "message": message, "stage": "diarize",
                    "summarize": bool(job.get("summary_requested")),
                    "errorType": type(exc).__name__, "model": job["model"],
                })
        finally:
            path = self.paths.outputs_dir / job_id / "diarized.json"
            for suffix in ("", ".part", ".stderr"):
                with contextlib.suppress(OSError):
                    path.with_name(path.name + suffix).unlink(missing_ok=True)

    @staticmethod
    def _speaker_source(job: Record) -> Path | None:
        for field in ("source", "renamed_to"):
            if job.get(field) and (path := Path(job[field])).is_file():
                return path
        return None

    def rediarize(self, id: str, speaker_count: int | None = -1) -> None:
        job = self.store.job(id)
        state = job["diarization_state"]
        if (job["state"] not in {"review", "ready"} or state in {"queued", "running"}
                or self.recognition_pending(id)):
            raise ValueError("Wait for the current speaker separation to finish.")
        if speaker_count == -1:
            speaker_count = job["speaker_count"]
        if speaker_count is not None and (
            type(speaker_count) is not int or not 1 <= speaker_count <= 30
        ):
            raise ValueError("Speaker count must be between 1 and 30")
        if not (self.paths.outputs_dir / id / "speech.json").is_file():
            raise ValueError("The saved transcript is missing.")
        audio = self.paths.recordings_dir / id / "audio_16k_mono.wav"
        if not audio.is_file() and not self._speaker_source(job):
            raise ValueError("Locate the original recording file and try again.")
        if not self.store.patch_diarization(
            id, expected=state, diarization_state="queued", diarization_error=None,
            diarization_progress=0, speaker_count=speaker_count, diarize=1,
        ):
            raise ValueError("The recording changed. Refresh and try again.")
        self.wake.set()

    def recognition_pending(self, id: str) -> bool:
        with self.process_lock:
            return id in self.recognition_jobs

    def recognize_speakers(self, id: str) -> None:
        job = self.store.job(id)
        if job["state"] not in {"review", "ready"} or job["diarization_state"] != "ready":
            raise ValueError("Separate the speakers before recognizing their voices.")
        model = self.paths.models_dir / "wespeaker_en_voxceleb_resnet34_LM.onnx"
        if not model.is_file():
            raise ValueError("Download the speaker embedding model from Models and try again.")
        if not (self.paths.outputs_dir / id / "speech.json").is_file():
            raise ValueError("The saved transcript is missing.")
        with self.process_lock:
            self.recognition_jobs.add(id)
        self.wake.set()

    def _recognize_saved(self, id: str) -> None:
        error = None
        try:
            job = self.store.job(id)
            audio = self.paths.recordings_dir / id / "audio_16k_mono.wav"
            if not audio.is_file() and (source := self._speaker_source(job)):
                extract_audio_16k_mono(source, audio, track=job["track"])
            if not audio.is_file():
                raise ValueError("Locate the original recording file and try again.")
            raw = json.loads(
                (self.paths.outputs_dir / id / "speech.json").read_text(encoding="utf-8")
            )
            self._identify_voices(job, raw)
            self._publish(self.store.job(id), raw)
            self._write_speech(id, raw)
        except Exception as exc:
            error = str(exc)
        finally:
            with self.process_lock:
                self.recognition_jobs.discard(id)
            self.emit("speakerRecognition", {"id": id, "message": error})

    def _identify_voices(self, job: Record, raw: Record) -> None:
        metadata = raw.setdefault("metadata", {})
        analysis = voice_suggestions(
            self.store, self.paths, job["id"], raw["segments"],
            metadata.get("speaker_turns", []), self._participant_profiles(job),
        )
        metadata["speaker_examples"] = {}
        for label, start, end, _ in analysis.clips:
            metadata["speaker_examples"].setdefault(label, {"start": start, "end": end})
        metadata.pop("speaker_suggestions", None)
        metadata.pop("automatic_people", None)
        metadata["speaker_candidates"] = {
            label: match.person_id for label, match in analysis.matches.items()
        }
        metadata["recognized_people"] = {str(index): person
                                         for index, person in analysis.recognized.items()}
        metadata["overlapping_lines"] = dict.fromkeys(map(str, analysis.overlapping), True)

    def _publish(self, job: Record, raw: Record) -> str:
        rendered = transcript_from_dict(raw)
        metadata = rendered.metadata
        edits = metadata.get("line_edits", {})
        people, aliases = self._speaker_directory()
        rendered.metadata = {
            k: v for k, v in rendered.metadata.items()
            if k not in {"speaker_suggestions", "line_edits", "automatic_people",
                         "recognized_people", "speaker_turns", "speaker_examples",
                         "speaker_candidates", "overlapping_lines"}
        }
        rendered.source_path = Path(job["source"]).name
        for index, segment in enumerate(rendered.segments):
            edit = edits.get(str(index), {})
            segment.speaker, _, _ = self._resolved_voice(
                job, segment.speaker, index, edit, metadata, people, aliases,
            )
            if "text" in edit:
                segment.text = edit["text"]
                segment.words = []
        base = self.paths.outputs_dir / job["id"]
        base.mkdir(parents=True, exist_ok=True)
        stem = job.get("stem") or media_stem(job)
        managed = base / (stem + ".md")
        registered = Path(job["result"]) if job.get("result") else managed
        if registered.suffix.lower() != ".md":
            raise ValueError("The registered transcript is not a Markdown file.")
        external = registered.resolve() != managed.resolve()
        if external and not registered.parent.is_dir():
            raise ValueError("The transcript folder is missing.")
        with tempfile.TemporaryDirectory(dir=base) as draft:
            files = write_outputs(rendered, Path(draft))
            md = (
                files["md"]
                .read_text(encoding="utf-8")
                .replace(
                    "# Transcript\n",
                    f"# {' '.join(job['title'].splitlines())}\n\n{job['started']}\n",
                    1,
                )
            )
            files["md"].write_text(md, encoding="utf-8")
            if external:
                replace_text(registered, md)
            for key, file in files.items():
                name = stem + file.suffix if key in {"md", "txt", "json"} else file.name
                file.replace(base / name)
        return str(registered if external else managed)

    @staticmethod
    def _line_speaker(job: Record, label: str, index: int, edit: Record) -> str:
        if edit.get("unnamed") is True:
            return label
        if "person" in edit:
            return edit["person"]
        if "speaker_id" in edit:
            label = edit["speaker_id"]
            return job["names"].get(label, label)
        return job["overrides"].get(str(index), job["names"].get(label, label))

    def _speaker_directory(self) -> tuple[dict, dict]:
        people = {row["id"]: row for row in self.store.people()}
        return people, self.store.person_aliases()

    @staticmethod
    def _speaker_person(
        label: str, raw_label: str, edit: Record, automatic: str | None,
        people: dict, aliases: dict,
    ) -> Record | None:
        if edit.get("unnamed") is True:
            return None
        key = person_key(label)
        explicit = edit.get("person_id") or (aliases.get(key, key) if label != raw_label else None)
        person = people.get(explicit)
        if person or explicit or edit.get("speaker_id"):
            return person
        return people.get(automatic)

    def _resolved_voice(self, job, raw_label, index, edit, metadata, people, aliases):
        label = self._line_speaker(job, raw_label, index, edit)
        key = str(index)
        automatic = (metadata["recognized_people"].get(key) if "recognized_people" in metadata
                     else metadata.get("automatic_people", {}).get(raw_label))
        person = self._speaker_person(label, raw_label, edit, automatic, people, aliases)
        override = {"speaker_id", "person_id", "person", "unnamed"}.intersection(edit)
        overlap = (key in metadata.get("overlapping_lines", {}) and label == raw_label
                   and not override and key not in job["overrides"]
                   and raw_label not in job["names"])
        return person["name"] if person else "UNKNOWN" if overlap else label, person, overlap

    def contacts(self, job: Record) -> list[Record]:
        contacts = job.get("attendee_contacts", [])
        if job.get("event_key"):
            with contextlib.suppress(ValueError):
                event = self.store.record("events", job["event_key"])
                contacts = event.get("attendee_contacts") or contacts
        found = {}
        for row in contacts:
            with contextlib.suppress(ValueError):
                email = clean_email(row["email"])
                found.setdefault(email, {**row, "email": email})
        for name in job["attendees"]:
            with contextlib.suppress(ValueError):
                email = clean_email(name)
                found.setdefault(email, {"email": email, "name": name})
        return list(found.values())

    def _participant_profiles(self, job: Record) -> set[str]:
        emails = {contact["email"] for contact in self.contacts(job)}
        return {person["id"] for person in self.store.people()
                if person["is_self"] or emails.intersection(person["emails"])}

    def link_participant(
        self, id: str, email: str, person_id: str | None = None, create_name: str | None = None,
        previous: str | None = None,
    ) -> Record:
        email = clean_email(email)
        if not any(contact["email"] == email for contact in self.contacts(self.store.job(id))):
            raise ValueError("Choose an email from this meeting.")
        if create_name is not None and person_id is None and previous is None:
            return self.store.remember_person(clean_name(create_name), email)
        if not person_id or create_name is not None:
            raise ValueError("Choose a person from People.")
        self.store.link_person_email(person_id, email, previous)
        return next(person for person in self.store.people() if person["id"] == person_id)

    def _index_transcript_people(self, job: Record, raw: Record) -> None:
        people, aliases = self._speaker_directory()
        edits = raw.get("metadata", {}).get("line_edits", {})
        confirmed = {}
        for index, segment in enumerate(raw["segments"]):
            label = segment["speaker"]
            edit = edits.get(str(index), {})
            effective = self._line_speaker(job, label, index, edit)
            person = self._speaker_person(effective, label, edit, None, people, aliases)
            if person:
                confirmed[str(index)] = person["id"]
        audio = self.paths.recordings_dir / job["id"] / "audio_16k_mono.wav"
        metadata = raw.get("metadata", {})
        clips = voice_clips(
            raw["segments"], {}, confirmed, audio=audio, turns=metadata.get("speaker_turns", []),
            excluded=self.store.excluded_voice_examples(job["id"]),
        ) if audio.is_file() else []
        self.store.save_transcript_people(job["id"], set(confirmed.values()), clips)
        if clips:
            self.voice_profiles_dirty.set()
            self.wake.set()

    def transcript(self, id: str) -> Record:
        job = self.store.job(id)
        raw = json.loads((self.paths.outputs_dir / id / "speech.json").read_text(encoding="utf-8"))
        segments = []
        metadata = raw.get("metadata", {})
        edits = metadata.get("line_edits", {})
        people, aliases = self._speaker_directory()
        for index, segment in enumerate(raw["segments"]):
            row = {key: segment[key] for key in ("start", "end", "text", "speaker", "timecode")}
            label = row["speaker"]
            edit = edits.get(str(index), {})
            row["speaker_id"] = label
            row["speaker"], person, overlap = self._resolved_voice(
                job, label, index, edit, metadata, people, aliases,
            )
            if person:
                row["person_id"] = person["id"]
            row["text"] = edit.get("text", row["text"])
            if "speaker_id" in edit:
                row["assigned_speaker_id"] = edit["speaker_id"]
            elif overlap:
                row["assigned_speaker_id"] = "UNKNOWN"
            if edit.get("unnamed") is True:
                row["speaker_unnamed"] = True
            segments.append(row)
        candidates = raw.get("metadata", {}).get("speaker_candidates")
        suggestions = (
            {label: people[id]["name"] for label, id in candidates.items() if id in people}
            if candidates is not None else raw.get("metadata", {}).get("speaker_suggestions", {})
        )
        references = {}
        if candidates:
            for clip in self.store.voice_examples(exclude=id, limit=1, embedded_only=True):
                if clip["person_id"] in candidates.values():
                    references[clip["person_id"]] = {k: clip[k] for k in ("job_id", "start", "end")}
        return {
            "job": job, "segments": segments, "duration": raw["duration"],
            "attendee_contacts": self.contacts(job),
            "speaker_suggestions": suggestions,
            "speaker_profiles": {
                label: {"id": person, "name": people[person]["name"],
                        "reference": references.get(person)}
                for label, person in (candidates or {}).items() if person in people
            },
            "speaker_examples": raw.get("metadata", {}).get("speaker_examples", {}),
            "merged_parts": metadata.get("merged_parts", []),
            "recognizing": self.recognition_pending(id),
        }

    def edit_transcript_line(
        self, id: str, index: int, start: float, end: float, *,
        text: str | None = None, speaker_id: str | None = None, person: str | None = None,
        person_id: str | None = None, create_name: str | None = None,
        attendee_email: str | None = None, unnamed: bool | None = None,
    ) -> None:
        self.edit_transcript_lines(
            id, [{"index": index, "start": start, "end": end}], text=text,
            speaker_id=speaker_id, person=person, person_id=person_id,
            create_name=create_name, attendee_email=attendee_email, unnamed=unnamed,
        )

    def edit_transcript_lines(
        self, id: str, selection: list, *, text: str | None = None, speaker_id: str | None = None,
        person: str | None = None, person_id: str | None = None,
        create_name: str | None = None, attendee_email: str | None = None,
        unnamed: bool | None = None,
    ) -> None:
        job = self.store.job(id)
        if job["state"] not in {"review", "ready"} or (
            job["diarization_state"] in {"queued", "running"} or self.recognition_pending(id)
        ):
            raise ValueError("Transcript is still processing")
        raw = json.loads((self.paths.outputs_dir / id / "speech.json").read_text(encoding="utf-8"))
        segments = raw["segments"]
        if not isinstance(selection, list) or not selection or len(selection) > len(segments):
            raise ValueError("This transcript changed. Reopen it before editing the line.")
        if any(
            not isinstance(row, dict) or type(index := row.get("index")) is not int
            or not 0 <= index < len(segments)
            or (segments[index]["start"], segments[index]["end"])
            != (row.get("start"), row.get("end"))
            for row in selection
        ):
            raise ValueError("This transcript changed. Reopen it before editing the line.")
        if text is not None and (
            len(selection) != 1 or not isinstance(text, str)
            or not text.strip() or len(text) > 16000 or "\0" in text
        ):
            raise ValueError("Enter between 1 and 16,000 characters of transcript text.")
        if unnamed is not None and unnamed is not True:
            raise ValueError("Choose whether to leave the speaker unnamed.")
        choices = (speaker_id, person, person_id, create_name, attendee_email, unnamed)
        if sum(value is not None for value in choices) > 1:
            raise ValueError("Choose one speaker.")
        if speaker_id is not None and not any(line["speaker"] == speaker_id for line in segments):
            raise ValueError("Choose a speaker from this recording.")
        if person is not None:
            name = clean_name(person)
            people = self.store.people()
            person_id = next((row["id"] for row in people if row["name"] == name), None)
            if not person_id:
                raise ValueError("Choose a person from People.")
        if person_id is not None and not any(row["id"] == person_id for row in self.store.people()):
            raise ValueError("Choose a person from People.")
        if create_name is not None:
            person_id = self.add_person(create_name)["id"]
        if attendee_email is not None:
            email = clean_email(attendee_email)
            contact = next((row for row in self.contacts(job) if row["email"] == email), None)
            if not contact:
                raise ValueError("Choose an email from this meeting.")
            linked = next((row for row in self.store.people() if email in row["emails"]), None)
            profile = linked or self.link_participant(id, email, create_name=contact["name"])
            person_id = profile["id"]
        edits = raw.setdefault("metadata", {}).setdefault("line_edits", {})
        for row in selection:
            edit = edits.setdefault(str(row["index"]), {})
            if text is not None:
                edit["text"] = text.strip()
            if person_id or speaker_id or unnamed:
                for key in ("speaker_id", "person", "person_id", "unnamed"):
                    edit.pop(key, None)
                if unnamed:
                    edit["unnamed"] = True
                elif person_id:
                    edit["person_id"] = person_id
                else:
                    edit["speaker_id"] = speaker_id
        self._publish(job, raw)
        self._write_speech(id, raw)
        if speaker_id or person_id or unnamed:
            self._index_transcript_people(job, raw)

    def name_speakers(self, id: str, names: Record, overrides: Record) -> None:
        content = self.transcript(id)
        job = content["job"]
        state = job["diarization_state"]
        if (job["state"] not in {"review", "ready"} or state in {"queued", "running"}
                or self.recognition_pending(id)):
            raise ValueError("Transcript is still processing")
        labels = {segment.get("speaker_id", segment["speaker"]) for segment in content["segments"]}
        people = {person["id"]: person["name"] for person in self.store.people()}

        def canonical(value: str) -> str:
            return people.setdefault(person_key(value), value)

        job["names"] = {
            k: canonical(name) for k, v in names.items() if k in labels and (name := clean_name(v))
        }
        job["overrides"] = {
            k: canonical(name)
            for k, v in overrides.items()
            if k.isdecimal() and int(k) < len(content["segments"]) and (name := clean_name(v))
        }
        raw = json.loads((self.paths.outputs_dir / id / "speech.json").read_text(encoding="utf-8"))
        self._publish(job, raw)
        self.store.save_speaker_names(id, job["names"], job["overrides"])
        self._index_transcript_people(job, raw)

    def add_person(self, name: str) -> Record:
        return self.store.remember_person(clean_name(name))

    def people_options(self, jobs: list[Record]) -> list[Record]:
        people, aliases = self._speaker_directory()
        for job in jobs:
            for name in (*job["names"].values(), *job["overrides"].values()):
                key = person_key(name)
                id = aliases.get(key, key)
                people.setdefault(id, {"id": id, "name": name, "emails": []})
        return sorted(people.values(), key=lambda row: person_key(row["name"]))

    def people(self) -> list[Record]:
        jobs = self.store.jobs()
        people = {row["id"]: {**row, "recordings": []} for row in self.people_options(jobs)}
        aliases = self.store.person_aliases()
        assigned: dict[str, set[str]] = {}
        for job_id, person_id in self.store.recording_people():
            assigned.setdefault(job_id, set()).add(person_id)
        emails = {email: person["id"] for person in people.values() for email in person["emails"]}
        events = {event["id"]: event["title"] for event in self.store.records("events")}
        examples = {}
        for row in self.store.voice_example_times():
            examples.setdefault((row["person_id"], row["job_id"]), []).append({
                "start": row["start"], "end": row["end"], "excluded": bool(row["excluded"]),
                "prepared": bool(row["prepared"]), "quality": row["quality"],
            })
        for job in jobs:
            if not job["result"]:
                continue
            labels = (*job["names"].values(), *job["overrides"].values())
            ids = {aliases.get(key, key) for key in map(person_key, labels)}
            ids.update(assigned.get(job["id"], set()))
            ids.update(emails[row["email"]] for row in self.contacts(job) if row["email"] in emails)
            for key in ids & people.keys():
                person = people[key]
                person["recordings"].append({
                    "id": job["id"], "title": job["title"], "started": job["started"],
                    "meeting": events.get(job["event_key"]),
                    "examples": examples.get((key, job["id"]), []),
                })
        return list(people.values())

    def update_person(
        self, id: str, name: str, emails: list[str], is_self: bool | None = None,
        transfers: dict[str, str] | None = None,
    ) -> Record:
        name = clean_name(name)
        if not name or not isinstance(emails, list) or len(emails) > 20:
            raise ValueError("Enter a name and up to 20 email addresses.")
        before = next((person for person in self.store.people() if person["id"] == id), None)
        if not before:
            raise ValueError("Choose a person from People.")
        addresses = sorted({clean_email(email) for email in emails})
        if is_self is not None and type(is_self) is not bool:
            raise ValueError("Choose whether this is your profile.")
        if transfers is not None and (
            not isinstance(transfers, dict) or not transfers.keys() <= set(addresses)
            or any(not isinstance(owner, str) or not owner for owner in transfers.values())
        ):
            raise ValueError("Confirm each email transfer before saving.")
        self.store.update_person(id, name, addresses, is_self, transfers)
        if name != before["name"]:
            aliases = self.store.person_aliases()
            for job in self.store.jobs():
                speech = self.paths.outputs_dir / job["id"] / "speech.json"
                if job["state"] not in {"ready", "review"} or not job["result"]:
                    continue
                if not speech.is_file():
                    continue
                raw = json.loads(speech.read_text(encoding="utf-8"))
                metadata = raw.get("metadata", {})
                names = [*job["names"].values(), *job["overrides"].values()]
                edits = metadata.get("line_edits", {}).values()
                names.extend(edit["person"] for edit in edits if "person" in edit)
                explicit = {edit.get("person_id") for edit in edits}
                explicit.update(metadata.get("automatic_people", {}).values())
                explicit.update(metadata.get("recognized_people", {}).values())
                legacy = {aliases.get(key, key) for key in map(person_key, names)}
                if id in explicit or id in legacy:
                    self._publish(job, raw)
        return next(person for person in self.store.people() if person["id"] == id)

    def catalog(self) -> list[Record]:
        choices = {**SPEECH_MODELS, **{k: {"role": v} for k, v in AUX_MODELS.items()}}
        rows = []
        for key, spec in choices.items():
            path = self.paths.models_dir / key
            files = [path] if path.is_file() else list(path.rglob("*.onnx"))
            files = [file for file in files if file.is_file()]
            quantization = spec.get("quantization")
            complete = bool(files)
            if key.startswith("gigaam-"):
                names = {p.name for p in files}
                complete = all(
                    any(part in n and "int8" in n for n in names)
                    for part in (("encoder", "decoder", "joint") if "rnnt" in key else (".onnx",))
                )
            if key.startswith("nemo-"):
                complete = len(files) >= 2
            rows.append(
                {
                    "id": key,
                    "path": str(path),
                    "role": spec["role"],
                    "quantization": quantization,
                    "languages": spec.get("languages", []),
                    "adapter": "onnx-asr" if key in SPEECH_MODELS else None,
                    "ready": complete,
                    "downloading": key in self.downloading,
                    "bytes": sum(p.stat().st_size for p in files if p.exists()),
                }
            )
        for key, spec in dictation_catalog(self.paths.models_dir).items():
            path = model_path(self.paths.models_dir, key)
            rows.append({
                "id": key, "label": spec.label, "path": str(path), "role": spec.role,
                "quantization": spec.quantization, "ready": spec.ready(path),
                "downloading": key in self.downloading,
                "bytes": sum(file.bytes for file in spec.artifacts.values()),
                "languages": spec.languages, "adapter": spec.adapter, "version": spec.version,
                "quality": [item.model_dump() for item in spec.quality],
            })
        return rows

    def import_model(self, folder: str = "", url: str = "") -> None:
        if self.model_importing:
            raise ValueError("A model package is already being checked.")
        self.model_importing = True

        def run() -> None:
            try:
                key = import_package(self.paths.models_dir, folder=folder, url=url)
                self.emit("modelImported", {"model": key})
            except Exception as exc:
                self.emit("failure", {"message": str(exc)})
            finally:
                self.model_importing = False

        Thread(target=run, daemon=True).start()

    def refresh_model_catalog(self) -> None:
        if self.model_catalog_refreshing:
            return
        self.model_catalog_refreshing = True

        def run() -> None:
            try:
                refresh_packages(self.paths.models_dir)
            except (OSError, ValueError) as exc:
                self.emit("failure", {"message": str(exc)})
            finally:
                self.model_catalog_refreshing = False

        Thread(target=run, daemon=True).start()

    def preload(self, id: str) -> None:
        streaming = dictation_catalog(self.paths.models_dir)
        if id not in SPEECH_MODELS and id not in AUX_MODELS and id not in streaming:
            raise ValueError("Unknown model")
        if id in self.downloading:
            return
        self.downloading.add(id)

        def run() -> None:
            try:
                if id in streaming:
                    streaming[id].install(model_path(self.paths.models_dir, id))
                    return
                with self.model_lock:
                    if id in SPEECH_MODELS or id == "silero-vad":
                        model = id if id in SPEECH_MODELS else DEFAULT_MODEL
                        load_asr_model(model, DEFAULT_QUANTIZATION)
                    else:
                        from ..diarization import preload_diarization_models

                        preload_diarization_models()
                        self.voice_profiles_dirty.set()
                        self.wake.set()
            except Exception as exc:
                self.emit("failure", {"message": str(exc)})
            finally:
                self.downloading.discard(id)

        Thread(target=run, daemon=True).start()
