from __future__ import annotations

import contextlib
import json
from pathlib import Path
from typing import TYPE_CHECKING

from ..audio import (
    extract_audio_16k_mono,
    has_audible_audio,
    wav_duration,
)
from ..diarization import SpeakerTimeline, split_speaker_segment
from ..settings import DEFAULT_QUANTIZATION
from ..storage import transcript_from_dict, transcript_to_dict
from ..transcriber import transcribe_audio
from .diarization_runner import run_diarization_process
from .media_files import (
    media_stem,
)
from .queue_worker import Cancelled
from .remote import Offline, Remote
from .speakers import (
    carry_line_edits,
    carry_names,
    voice_suggestions,
)
from .store import Record

if TYPE_CHECKING:
    from .jobs import Jobs

SILENT_AUDIO = "This audio track is silent. Check the microphone or choose another audio track."


def use_remote(job: Record) -> bool:
    target = job.get("remote")
    return bool(target and not target.get("text_only"))


class JobInference:
    def __init__(self, jobs: Jobs) -> None:
        self.jobs = jobs
        self.store = jobs.store
        self.emit = jobs.emit

    def process(self, job: Record) -> None:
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

        if use_remote(job) and job["stage"] == "offline":
            Remote.for_target(job["remote"]).request("/health")
        progress(0.01, "extract")
        source = Path(job["source"])
        if not source.is_file() and job["renamed_to"]:
            source = Path(job["renamed_to"])
            self.store.patch(job_id, source=str(source))
        if not source.is_file():
            raise FileNotFoundError(
                "The recording file is missing. Use Locate file and choose the same file."
            )
        audio = self.jobs.paths.recordings_dir / job_id / "audio_16k_mono.wav"
        extract_audio_16k_mono(source, audio, track=job["track"])
        duration = wav_duration(audio)
        if duration:
            self.jobs.recordings.remember_duration(job, duration)
        if not has_audible_audio(audio):
            raise ValueError(SILENT_AUDIO)
        if use_remote(job):
            remote = Remote.for_target(job["remote"])
            transcript = remote.transcribe(audio, source, job, progress, self.store)
        else:
            with self.jobs.model_lock:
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
        self.jobs.transcripts.write_speech(job_id, raw)
        result = self.jobs.transcripts.publish(job, raw)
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
            self.jobs.wake.set()
            self.emit("transcribed", {
                "id": job_id, "review": False,
                "summarize": bool(job.get("summary_requested")) and diarization == "off",
            })

    def _local_diarization(self, job, audio, speech, progress):
        job_id = job["id"]
        diarized = self.jobs.paths.outputs_dir / job_id / "diarized.json"
        process = None

        def started(child) -> None:
            nonlocal process
            process = child
            with self.jobs.process_lock:
                self.jobs.diarization_processes.add(child)

        try:
            run_diarization_process(
                self.jobs.paths.data_dir,
                audio,
                speech,
                diarized,
                job["speaker_count"] or -1,
                progress,
                on_start=started,
            )
        finally:
            if process is not None:
                with self.jobs.process_lock:
                    self.jobs.diarization_processes.discard(process)
        return json.loads(diarized.read_text(encoding="utf-8"))

    def diarize(self, job: Record) -> None:
        job_id = job["id"]

        def progress(value: float) -> None:
            if not self.store.patch_diarization(
                job_id, expected="running", diarization_progress=value
            ):
                raise Cancelled

        try:
            audio = self.jobs.paths.recordings_dir / job_id / "audio_16k_mono.wav"
            speech = self.jobs.paths.outputs_dir / job_id / "speech.json"
            if not audio.is_file() and (source := self._speaker_source(job)):
                extract_audio_16k_mono(source, audio, track=job["track"])
            if not audio.is_file() or not speech.is_file():
                raise FileNotFoundError("The transcript audio or text is missing.")
            prior = json.loads(speech.read_text(encoding="utf-8"))
            self.emit("jobStage", {"id": job_id, "stage": "diarize", "model": job["model"]})
            if use_remote(job):
                raw = Remote.for_target(job["remote"]).diarize(job, prior, progress)
            else:
                raw = self._local_diarization(job, audio, speech, progress)
            transcript = transcript_from_dict(raw)
            if len(transcript.segments) != len(prior["segments"]):
                raise ValueError("The diarization output no longer matches the saved transcript.")
            fresh = self.store.job(job_id)
            if (fresh["diarization_state"] != "running"
                    or fresh.get("lease_owner") not in (None, self.store.owner)):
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
            with self.jobs.material_lock:
                current = self.store.job(job_id)
                if (current["diarization_state"] != "running"
                        or current.get("lease_owner") not in (None, self.store.owner)):
                    raise Cancelled
                fresh["title"] = current["title"]
                result = self.jobs.transcripts.publish(fresh, raw)
                self.jobs.transcripts.write_speech(job_id, raw)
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
                self.jobs.transcripts.index_transcript_people(fresh, raw)
            self.emit("transcribed", {
                "id": job_id, "review": True, "summarize": bool(current.get("summary_requested")),
            })
        except Offline:
            self.store.wait_for_server(job_id, diarizing=True)
            self.emit("sync", {})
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
            path = self.jobs.paths.outputs_dir / job_id / "diarized.json"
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
        if not (self.jobs.paths.outputs_dir / id / "speech.json").is_file():
            raise ValueError("The saved transcript is missing.")
        audio = self.jobs.paths.recordings_dir / id / "audio_16k_mono.wav"
        if not audio.is_file() and not self._speaker_source(job):
            raise ValueError("Locate the original recording file and try again.")
        if not self.store.patch_diarization(
            id, expected=state, diarization_state="queued", diarization_error=None,
            diarization_progress=0, speaker_count=speaker_count, diarize=1,
        ):
            raise ValueError("The recording changed. Refresh and try again.")
        self.jobs.wake.set()

    def recognition_pending(self, id: str) -> bool:
        with self.jobs.process_lock:
            return id in self.jobs.recognition_jobs

    def recognize_speakers(self, id: str) -> None:
        job = self.store.job(id)
        if job["state"] not in {"review", "ready"} or job["diarization_state"] != "ready":
            raise ValueError("Separate the speakers before recognizing their voices.")
        model = self.jobs.paths.models_dir / "wespeaker_en_voxceleb_resnet34_LM.onnx"
        if not model.is_file():
            raise ValueError("Download the speaker embedding model from Models and try again.")
        if not (self.jobs.paths.outputs_dir / id / "speech.json").is_file():
            raise ValueError("The saved transcript is missing.")
        with self.jobs.process_lock:
            self.jobs.recognition_jobs.add(id)
        self.jobs.wake.set()

    def recognize_saved(self, id: str) -> None:
        error = None
        try:
            job = self.store.job(id)
            audio = self.jobs.paths.recordings_dir / id / "audio_16k_mono.wav"
            if not audio.is_file() and (source := self._speaker_source(job)):
                extract_audio_16k_mono(source, audio, track=job["track"])
            if not audio.is_file():
                raise ValueError("Locate the original recording file and try again.")
            raw = json.loads(
                (self.jobs.paths.outputs_dir / id / "speech.json").read_text(encoding="utf-8")
            )
            self._identify_voices(job, raw)
            self.jobs.transcripts.publish(self.store.job(id), raw)
            self.jobs.transcripts.write_speech(id, raw)
        except Exception as exc:
            error = str(exc)
        finally:
            with self.jobs.process_lock:
                self.jobs.recognition_jobs.discard(id)
            self.emit("speakerRecognition", {"id": id, "message": error})

    def _identify_voices(self, job: Record, raw: Record) -> None:
        metadata = raw.setdefault("metadata", {})
        analysis = voice_suggestions(
            self.store, self.jobs.paths, job["id"], raw["segments"],
            metadata.get("speaker_turns", []), self.jobs.transcripts.participant_profiles(job),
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
