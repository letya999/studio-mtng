from __future__ import annotations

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

from ..audio import extract_audio_16k_mono, has_audible_audio, wav_duration
from ..settings import DEFAULT_MODEL, DEFAULT_QUANTIZATION, SUPPORTED_EXTENSIONS, AppPaths
from ..storage import transcript_from_dict, transcript_to_dict, write_outputs
from ..transcriber import load_asr_model, transcribe_audio
from .calendar import utc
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


class Jobs:
    def __init__(self, store: Store, paths: AppPaths, emit: Callable) -> None:
        self.store, self.paths, self.emit = store, paths, emit
        self.wake = Event()
        self.model_lock = Lock()
        self.downloading: set[str] = set()
        self.store.recover()
        self._restore_pending_transcripts()
        for job in self.store.jobs():
            if job["audio_duration"] is None:
                audio = self.paths.recordings_dir / job["id"] / "audio_16k_mono.wav"
                duration = wav_duration(audio)
                if duration:
                    self._remember_duration(job, duration)
        self.thread = Thread(target=self._work, daemon=True)

    def start(self) -> None:
        for marker in self.paths.recordings_dir.glob("*/capture.json"):
            if marker.with_name("source.webm").is_file():
                try:
                    self.native_finished(marker.parent.name)
                except (OSError, ValueError, KeyError):
                    continue
        self.thread.start()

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
        added = self.store.add_job(
            id=id, source=str(source), started=utc(started), ended=utc(max(started, ended)),
            title="Screen recording" if metadata["mode"] == "screen" else "Microphone recording",
            origin="native",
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

    def import_media(self, media: str, meeting: Record | None = None) -> Record:
        source = Path(media).resolve(strict=True)
        if not source.is_file() or source.suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise ValueError("Choose a supported audio or video file")
        job_id = uuid4().hex
        target = self.paths.recordings_dir / job_id / f"source{source.suffix.lower()}"
        copy_safe(source, target)
        when = utc(datetime.fromtimestamp(source.stat().st_mtime, UTC))
        fields = {} if meeting is None else {
            "event_key": meeting["id"], "description": meeting["description"],
            "attendees": meeting["attendees"], "meeting_url": meeting.get("meeting_url", ""),
        }
        self.store.add_job(
            id=job_id,
            source=str(target),
            title=(meeting or {}).get("title") or source.stem,
            started=when,
            ended=when,
            origin="file",
            **fields,
        )
        return self.store.job(job_id)

    def obs_finished(self, media: str, started: str, origin: str, url: str = "") -> None:
        source = Path(media).resolve(strict=True)
        stat = source.stat()
        job_id = uuid5(NAMESPACE_URL, f"{source}/{stat.st_size}/{stat.st_mtime_ns}").hex
        added = self.store.add_job(
            id=job_id,
            source=str(source),
            title=source.stem,
            started=started,
            ended=utc(datetime.now(UTC)),
            origin=origin,
            meeting_url=url,
        )
        if added:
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

    def preview(self, id: str, track: int | None = None) -> Record:
        job = self.store.job(id)
        if track is not None and (not isinstance(track, int) or not 0 <= track <= 15):
            raise ValueError("Choose an audio track between 1 and 16")
        target = self.paths.recordings_dir / id / "preview.wav"
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as folder:
            draft = Path(folder) / "preview.wav"
            extract_audio_16k_mono(Path(job["source"]), draft, track=track, seconds=30)
            audible = has_audible_audio(draft)
            draft.replace(target)
        return {"audible": audible}

    def cancel(self, id: str) -> None:
        job = self.store.job(id)
        if job["state"] in {"queued", "running"}:
            self.store.patch(id, expected=job["state"], state="cancelled")

    def _work(self) -> None:
        while True:
            job = self.store.claim()
            if job is None:
                self.wake.wait(1)
                self.wake.clear()
                continue
            try:
                self._process(job)
            except Cancelled:
                continue
            except Exception as exc:
                message = str(exc)
                if self.store.patch(job["id"], expected="running", state="failed", error=message):
                    failed = self.store.job(job["id"])
                    self.emit("jobFailed", {
                        "id": job["id"], "message": message, "stage": failed["stage"],
                        "errorType": type(exc).__name__, "model": job["model"],
                    })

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
                progress=lambda p, _: progress(0.08 + p * 0.65, "transcribe"),
                audio_progress=audio_progress,
            )
            if not any(segment.text.strip() for segment in transcript.segments):
                raise ValueError(
                    "No speech detected. Listen to the recording, check the model "
                    "and audio track, and retry."
                )
            if job["diarize"]:
                from ..diarization import apply_diarization

                progress(0.74, "diarize")
                for segment in transcript.segments:
                    segment.speaker = "UNKNOWN"
                apply_diarization(
                    transcript.segments,
                    audio,
                    num_speakers=job["speaker_count"] or -1,
                    progress=lambda p, _: progress(0.74 + p * 0.2, "diarize"),
                )
        progress(0.96, "export")
        job["stem"] = job["stem"] or media_stem(job)
        name = source.with_name(job["stem"] + source.suffix)
        if name != source and name.exists():
            job["stem"] += f" — {job_id[:8]}"
            name = source.with_name(job["stem"] + source.suffix)
        self.store.patch(job_id, stem=job["stem"])
        raw = transcript_to_dict(transcript)
        base = self.paths.outputs_dir / job_id
        base.mkdir(parents=True, exist_ok=True)
        temp = base / "speech.part"
        temp.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        temp.replace(base / "speech.json")
        result = self._publish(job, raw)
        progress(0.99, "export")
        if name != source and not name.exists():
            self.store.patch(job_id, renamed_to=str(name))
            try:
                name.hardlink_to(source)
                source.unlink()
            except OSError:
                pass
            else:
                source = name
        state = "review" if job["diarize"] else "ready"
        if self.store.patch(
            job_id,
            expected="running",
            source=str(source),
            result=result,
            stem=job["stem"],
            progress=1,
            state=state,
        ):
            self.emit("transcribed", {"id": job_id, "review": state == "review"})

    def _publish(self, job: Record, raw: Record) -> str:
        rendered = transcript_from_dict(raw)
        rendered.source_path = Path(job["source"]).name
        for index, segment in enumerate(rendered.segments):
            label = segment.speaker
            segment.speaker = job["overrides"].get(str(index), job["names"].get(label, label))
        base = self.paths.outputs_dir / job["id"]
        stem = job.get("stem") or media_stem(job)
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
        return str(base / (stem + ".md"))

    def transcript(self, id: str) -> Record:
        job = self.store.job(id)
        raw = json.loads((self.paths.outputs_dir / id / "speech.json").read_text(encoding="utf-8"))
        segments = [
            {key: segment[key] for key in ("start", "end", "text", "speaker", "timecode")}
            for segment in raw["segments"]
        ]
        return {"job": job, "segments": segments, "duration": raw["duration"]}

    def name_speakers(self, id: str, names: Record, overrides: Record) -> None:
        content = self.transcript(id)
        job = content["job"]
        if job["state"] not in {"review", "ready"}:
            raise ValueError("Transcript is still processing")
        labels = {segment["speaker"] for segment in content["segments"]}
        job["names"] = {k: v.strip()[:160] for k, v in names.items() if k in labels and v.strip()}
        job["overrides"] = {
            k: v.strip()[:160]
            for k, v in overrides.items()
            if k.isdecimal() and int(k) < len(content["segments"]) and v.strip()
        }
        raw = json.loads((self.paths.outputs_dir / id / "speech.json").read_text(encoding="utf-8"))
        self._publish(job, raw)
        self.store.patch(id, names=job["names"], overrides=job["overrides"], state="ready")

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
        return rows

    def preload(self, id: str) -> None:
        if id not in SPEECH_MODELS and id not in AUX_MODELS:
            raise ValueError("Unknown model")
        if id in self.downloading:
            return
        self.downloading.add(id)

        def run() -> None:
            try:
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
