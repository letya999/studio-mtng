from __future__ import annotations

import contextlib
import hashlib
import json
import re
import shutil
import tempfile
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
from ..settings import DEFAULT_MODEL, DEFAULT_QUANTIZATION, SUPPORTED_EXTENSIONS, AppPaths
from ..storage import transcript_from_dict, transcript_to_dict, write_outputs
from ..transcriber import load_asr_model, transcribe_audio
from .calendar import infer_media_interval, utc
from .diarization_runner import run_diarization_process
from .dictation_models import DICTATION_MODELS
from .speakers import carry_names, clean_name, person_key, voice_clips, voice_suggestions
from .store import Record, Store

SPEECH_MODELS = {
    "gigaam-v3-e2e-rnnt": {"role": "russian", "quantization": "int8"},
    "gigaam-v3-e2e-ctc": {"role": "fast_russian", "quantization": "int8"},
    "nemo-parakeet-tdt-0.6b-v3": {"role": "multilingual", "quantization": "int8"},
}
AUX_MODELS = {
    "silero-vad": "vad",
    "sherpa-onnx-pyannote-segmentation-3-0": "segmentation",
    "wespeaker_en_voxceleb_resnet34_LM.onnx": "embedding",
}
SILENT_AUDIO = "This audio track is silent. Check the microphone or choose another audio track."


class Cancelled(Exception):
    pass


def media_stem(job: Record) -> str:
    date = datetime.fromisoformat(job["started"]).astimezone().strftime("%Y-%m-%d %H-%M")
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", job["title"])
    return f"{date} — {' '.join(title.split())[:96].rstrip(' .') or 'Recording'}"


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
        self.model_lock = Lock()
        self.process_lock = Lock()
        self.diarization_processes = set()
        self.preview_tasks = {}
        self.downloading: set[str] = set()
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
            for key in ("description", "attendees", "meeting_url"):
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
            self._auto_queue(id)
            self.emit("recorded", {"id": id})
        return self.store.job(id)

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

    def delete_failed_task(self, id: str) -> Record:
        job = self.store.job(id)
        if job["state"] in {"ready", "review"} and job.get("diarization_state") == "failed":
            self.store.patch_diarization(
                id,
                expected="failed",
                diarization_state="off",
                diarization_error=None,
                diarization_progress=0,
            )
            return {"staged": "", "cleared": "diarization"}
        if job["state"] not in {"failed", "cancelled"}:
            raise ValueError("Only a failed or cancelled transcription task can be deleted.")
        if not re.fullmatch(r"[a-f0-9]{32}", id):
            raise ValueError("Invalid recording ID.")
        folders = []
        for label, root in (
            ("outputs", self.paths.outputs_dir), ("recordings", self.paths.recordings_dir)
        ):
            folder = root / id
            outside = folder.is_symlink() or folder.is_junction() or (
                folder.exists() and not folder.is_dir()
            )
            if outside:
                raise ValueError("The recording folder is outside the managed archive.")
            if folder.is_dir():
                folders.append((label, folder))
        staged = None
        moved = []
        try:
            if folders:
                trash = self.paths.data_dir / ".trash"
                trash.mkdir(exist_ok=True)
                if trash.resolve() != trash or trash.is_junction():
                    raise ValueError("The archive trash folder is outside the managed archive.")
                staged = trash / f"task-{id}-{uuid4().hex}"
                staged.mkdir()
                for label, folder in folders:
                    target = staged / label
                    folder.rename(target)
                    moved.append((target, folder))
            self.store.delete_job(job)
        except Exception:
            for current, original in reversed(moved):
                if current.exists():
                    original.parent.mkdir(parents=True, exist_ok=True)
                    current.rename(original)
            raise
        if staged is not None and not any(staged.iterdir()):
            staged.rmdir()
            staged = None
        return {"staged": str(staged) if staged else "", "cleared": "transcription"}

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
        job = self.store.job(id)
        if job["state"] in {"queued", "running"}:
            self.store.patch(id, expected=job["state"], state="cancelled")

    def _work(self) -> None:
        while True:
            foreign = self.store.has_foreign_work()
            job = None if foreign else self.store.claim()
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
                continue
            diarization = None if foreign else self.store.claim_diarization()
            if diarization is not None:
                self._diarize(diarization)
                continue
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
                "summarize": bool(job.get("summary_requested")),
            })

    def _diarize(self, job: Record) -> None:
        job_id = job["id"]

        def progress(value: float) -> None:
            self.store.patch_diarization(
                job_id, expected="running", diarization_progress=value
            )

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
            transcript_from_dict(raw)
            fresh = self.store.job(job_id)
            fresh["names"], fresh["overrides"] = carry_names(
                prior["segments"], raw["segments"], fresh["names"], fresh["overrides"]
            )
            try:
                raw.setdefault("metadata", {})["speaker_suggestions"] = voice_suggestions(
                    self.store, self.paths, job_id, raw["segments"]
                )
            except Exception as exc:
                self.emit("speakerSuggestionFailed", {
                    "id": job_id, "errorType": type(exc).__name__,
                })
            result = self._publish(fresh, raw)
            self._write_speech(job_id, raw)
            diarized.unlink(missing_ok=True)
            self.store.patch_diarization(
                job_id,
                expected="running",
                diarization_state="ready",
                diarization_progress=1,
                diarization_error=None,
                state="review",
                result=result,
                names=fresh["names"],
                overrides=fresh["overrides"],
            )
            self.emit("transcribed", {"id": job_id, "review": True})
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
                    "errorType": type(exc).__name__, "model": job["model"],
                })

    @staticmethod
    def _speaker_source(job: Record) -> Path | None:
        for field in ("source", "renamed_to"):
            if job.get(field) and (path := Path(job[field])).is_file():
                return path
        return None

    def rediarize(self, id: str, speaker_count: int | None = -1) -> None:
        job = self.store.job(id)
        state = job["diarization_state"]
        if job["state"] not in {"review", "ready"} or state in {"queued", "running"}:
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

    def _publish(self, job: Record, raw: Record) -> str:
        rendered = transcript_from_dict(raw)
        rendered.metadata = {
            k: v for k, v in rendered.metadata.items() if k != "speaker_suggestions"
        }
        rendered.source_path = Path(job["source"]).name
        for index, segment in enumerate(rendered.segments):
            label = segment.speaker
            segment.speaker = job["overrides"].get(str(index), job["names"].get(label, label))
        base = self.paths.outputs_dir / job["id"]
        base.mkdir(parents=True, exist_ok=True)
        stem = job.get("stem") or media_stem(job)
        managed = base / (stem + ".md")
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
            for key, file in files.items():
                name = stem + file.suffix if key in {"md", "txt", "json"} else file.name
                file.replace(base / name)
        registered = Path(job["result"]) if job.get("result") else managed
        if registered.suffix.lower() != ".md":
            raise ValueError("The registered transcript is not a Markdown file.")
        if registered.resolve() != managed.resolve():
            if not registered.parent.is_dir():
                raise ValueError("The transcript folder is missing.")
            replace_text(registered, md)
            return str(registered)
        return str(managed)

    def transcript(self, id: str) -> Record:
        job = self.store.job(id)
        raw = json.loads((self.paths.outputs_dir / id / "speech.json").read_text(encoding="utf-8"))
        segments = []
        for index, segment in enumerate(raw["segments"]):
            row = {key: segment[key] for key in ("start", "end", "text", "speaker", "timecode")}
            label = row["speaker"]
            row["speaker_id"] = label
            row["speaker"] = job["overrides"].get(str(index), job["names"].get(label, label))
            segments.append(row)
        return {
            "job": job, "segments": segments, "duration": raw["duration"],
            "speaker_suggestions": raw.get("metadata", {}).get("speaker_suggestions", {}),
        }

    def name_speakers(self, id: str, names: Record, overrides: Record) -> None:
        content = self.transcript(id)
        job = content["job"]
        state = job["diarization_state"]
        if job["state"] not in {"review", "ready"} or state in {"queued", "running"}:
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
        audio = self.paths.recordings_dir / id / "audio_16k_mono.wav"
        clips = (
            voice_clips(raw["segments"], job["names"], job["overrides"]) if audio.is_file() else []
        )
        self.store.save_speaker_names(id, job["names"], job["overrides"], clips)

    def add_person(self, name: str) -> Record:
        return self.store.remember_person(clean_name(name))

    def people_options(self, jobs: list[Record]) -> list[Record]:
        people = {person["id"]: person for person in self.store.people()}
        for job in jobs:
            for name in (*job["names"].values(), *job["overrides"].values()):
                key = person_key(name)
                people.setdefault(key, {"id": key, "name": name})
        return sorted(people.values(), key=lambda row: person_key(row["name"]))

    def people(self) -> list[Record]:
        jobs = self.store.jobs()
        people = {row["id"]: {**row, "recordings": []} for row in self.people_options(jobs)}
        events = {event["id"]: event["title"] for event in self.store.records("events")}
        examples = {}
        for row in self.store.voice_example_times():
            examples.setdefault((row["person_id"], row["job_id"]), []).append({
                "start": row["start"], "end": row["end"],
            })
        for job in jobs:
            if not job["result"]:
                continue
            labels = (*job["names"].values(), *job["overrides"].values())
            for key in dict.fromkeys(map(person_key, labels)):
                person = people[key]
                person["recordings"].append({
                    "id": job["id"], "title": job["title"], "started": job["started"],
                    "meeting": events.get(job["event_key"]),
                    "examples": examples.get((key, job["id"]), []),
                })
        return list(people.values())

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
                    "ready": complete,
                    "downloading": key in self.downloading,
                    "bytes": sum(p.stat().st_size for p in files if p.exists()),
                }
            )
        for key, spec in DICTATION_MODELS.items():
            path = self.paths.models_dir / key
            rows.append({
                "id": key, "label": spec.label, "path": str(path), "role": "dictation",
                "quantization": spec.quantization, "ready": spec.ready(path),
                "downloading": key in self.downloading,
                "bytes": sum(file.bytes for file in spec.artifacts.values()),
            })
        return rows

    def preload(self, id: str) -> None:
        if id not in SPEECH_MODELS and id not in AUX_MODELS and id not in DICTATION_MODELS:
            raise ValueError("Unknown model")
        if id in self.downloading:
            return
        self.downloading.add(id)

        def run() -> None:
            try:
                if id in DICTATION_MODELS:
                    DICTATION_MODELS[id].install(self.paths.models_dir / id)
                    return
                with self.model_lock:
                    if id in SPEECH_MODELS or id == "silero-vad":
                        model = id if id in SPEECH_MODELS else DEFAULT_MODEL
                        load_asr_model(model, DEFAULT_QUANTIZATION)
                    else:
                        from ..diarization import preload_diarization_models

                        preload_diarization_models()
            except Exception as exc:
                self.emit("failure", {"message": str(exc)})
            finally:
                self.downloading.discard(id)

        Thread(target=run, daemon=True).start()
