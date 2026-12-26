from __future__ import annotations

import contextlib
import json
import re
import shutil
import tempfile
import wave
from collections.abc import Callable
from pathlib import Path
from threading import Event, Lock, Thread
from uuid import uuid4

from ..audio import (
    extract_audio_16k_mono,
    has_audible_audio,
    preview_filename,
    wav_duration,
)
from ..settings import DEFAULT_MODEL, AppPaths
from ..storage import transcript_from_dict
from ..timecode import format_range
from .calendar import moment
from .job_inference import JobInference
from .media_files import (
    media_stem,
)
from .model_manager import SPEECH_MODELS, ModelManager
from .queue_worker import work
from .recordings import Recordings
from .store import Record, Store
from .transcripts import Transcripts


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
        self.models = ModelManager(self)
        self.transcripts = Transcripts(self)
        self.recordings = Recordings(self)
        self.inference = JobInference(self)
        self.store.recover()
        self._restore_pending_transcripts()
        self._recover_interrupted_transcripts()
        for job in self.store.jobs():
            if job["audio_duration"] is None:
                audio = self.paths.recordings_dir / job["id"] / "audio_16k_mono.wav"
                duration = wav_duration(audio)
                if duration:
                    self.recordings.remember_duration(job, duration)
        self.closed = Event()
        self.thread = Thread(target=work, args=(self,), daemon=True)

    def start(self) -> None:
        for marker in self.paths.recordings_dir.glob("*/capture.json"):
            try:
                if marker.with_name("source.webm").is_file():
                    self.recordings.native_finished(marker.parent.name)
                elif marker.with_name("source.webm.part").is_file():
                    self.recordings.native_interrupted(marker.parent.name)
            except (OSError, ValueError, KeyError):
                continue
        Thread(target=self.recordings.backfill_fingerprints, daemon=True).start()
        self.thread.start()

    def close(self) -> None:
        self.closed.set()
        self.wake.set()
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
            or self.transcripts.transcript(id)["segments"]
        ):
            raise ValueError("Recording is already queued or processed")
        if not self.store.patch(
            id,
            expected=job["state"],
            state="queued",
            audio_processed=0,
            error=None,
            remote=self.store.settings().get("processing", {}),
            retry_at=0,
            **self.queue_fields(job, metadata or {}),
        ):
            raise ValueError("The recording changed. Refresh and try again.")
        self.wake.set()

    def remove_transcript(self, id: str) -> str | None:
        if self.inference.recognition_pending(id):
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
        if id in self.processing or self.inference.recognition_pending(id):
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
        source = self.recordings.media_path(job)
        other_sources = [path.resolve() for other in self.store.jobs()
                         if other["id"] != id and (path := self.recordings.media_path(other))]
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
                if (id in self.processing or self.inference.recognition_pending(id)
                        or job["state"] not in {"ready", "review"} or not job["result"]
                        or job["diarization_state"] in {"queued", "running"}):
                    raise ValueError("Finish transcribing each recording before merging.")
                parts.append(self.transcripts.transcript(id))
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
                        source = self.recordings.media_path(job)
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
            combined["result"] = self.transcripts.publish(combined, raw)
            self.transcripts.write_speech(id, raw)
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
                result = self.transcripts.publish(job, raw)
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
