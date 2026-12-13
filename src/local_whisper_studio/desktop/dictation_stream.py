from __future__ import annotations

import base64
import json
import sys
from collections import deque
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import suppress
from math import prod
from pathlib import Path
from queue import Queue
from threading import Event, Thread
from typing import TYPE_CHECKING

from .dictation_input import (
    DictationGlossary,
    DictationInput,
    StreamingDelivery,
    dictation_terms,
    partition_text,
    windows_input,
)
from .dictation_models import DictationModel, catalog, model_path

if TYPE_CHECKING:
    import numpy as np
    import onnxruntime as ort


class CpuModel:
    def __init__(
        self, path: Path, model: DictationModel, *, from_bytes: bool = False, threads: int = 4
    ):
        import onnxruntime as ort
        from onnx_asr.preprocessors.numpy_preprocessor import GigaamPreprocessorNumpy

        if not model.ready(path):
            raise ValueError("Download the dictation model from Models first.")
        model.verify(path)
        files = {key: path / file.name for key, file in model.artifacts.items()}
        self.manifest = json.loads(files["config"].read_text(encoding="utf-8"))
        validate_stream_manifest(self.manifest)
        self.label = model.label
        pieces = (
            line.rsplit(" ", 1) for line in files["tokens"].read_text(encoding="utf-8").splitlines()
        )
        self.vocab = {int(index): token for token, index in pieces}
        self.blank = next(index for index, token in self.vocab.items() if token == "<blk>")
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        self.sessions = {
            key: ort.InferenceSession(
                files[key].read_bytes() if from_bytes else str(files[key]),
                sess_options=options, providers=["CPUExecutionProvider"],
            )
            for key in ("frontend", "encoder", "decoder", "joint")
        }
        self.extract_features = GigaamPreprocessorNumpy("gigaam_v3")


def validate_stream_manifest(manifest: dict) -> None:
    fields = ("subsampling_factor", "future_context_ms", "frame_shift_ms")
    if any(type(manifest[field]) not in {int, float} or manifest[field] <= 0 for field in fields):
        raise ValueError("The model declares an invalid audio frame size.")
    factor, window, shift = (manifest[field] for field in fields)
    if type(factor) is not int or not 1 <= factor * (window // shift) <= 1024:
        raise ValueError("The model declares an unsupported streaming block size.")
    cells = 0
    for layer in (manifest["states"], manifest["frontend"]["states"]):
        if len(layer) > 128:
            raise ValueError("The model declares too many streaming states.")
        for item in layer:
            shape = item["shape"]
            valid_shape = 1 <= len(shape) <= 6 and all(
                type(dim) is int and 0 <= dim <= 32768 for dim in shape
            )
            if item["dtype"] not in {"float32", "int64", "int32"} or not valid_shape:
                raise ValueError("The model declares an unsupported streaming state.")
            cells += prod(shape)
    if cells > 32 * 1024 * 1024:
        raise ValueError("The model requires too much streaming state memory.")


class LanguageDetector:
    def __init__(self, path: Path, model: DictationModel):
        import sherpa_onnx

        model.verify(path)
        files = {key: str(path / file.name) for key, file in model.artifacts.items()}
        config = sherpa_onnx.SpokenLanguageIdentificationConfig(
            whisper=sherpa_onnx.SpokenLanguageIdentificationWhisperConfig(**files),
            num_threads=2, provider="cpu",
        )
        self.backend = sherpa_onnx.SpokenLanguageIdentification(config)

    def detect(self, audio: np.ndarray) -> str:
        stream = self.backend.create_stream()
        stream.accept_waveform(sample_rate=16_000, waveform=audio)
        return self.backend.compute(stream).lower().removeprefix("<|").removesuffix("|>")


def infer(session: ort.InferenceSession, *inputs: np.ndarray) -> list[np.ndarray]:
    return session.run(
        None, dict(zip((item.name for item in session.get_inputs()), inputs, strict=True))
    )


def transcript(ids: list[int], vocab: dict[int, str]) -> str:
    parts: list[str] = []
    pending = bytearray()
    for index in ids:
        token = vocab[index]
        if token.startswith("<0x") and len(token) == 6:
            pending.append(int(token[3:5], 16))
        else:
            if pending:
                parts.append(pending.decode(errors="replace"))
                pending.clear()
            parts.append(token)
    if pending:
        parts.append(pending.decode(errors="replace"))
    return "".join(parts).replace("▁", " ").rstrip("\ufffd").strip()


class Stream:
    def __init__(self, model: CpuModel):
        import numpy as np

        self.model = model
        self.frontend, self.encoder, self.decoder, self.joint = (
            model.sessions[name] for name in ("frontend", "encoder", "decoder", "joint")
        )
        self.frontend_state = [
            np.zeros(item["shape"], item["dtype"]) for item in model.manifest["frontend"]["states"]
        ]
        self.encoder_state = [
            np.zeros(item["shape"], item["dtype"]) for item in model.manifest["states"]
        ]
        self.position = np.array([0], dtype=np.int64)
        self.cache_valid = np.array([0], dtype=np.int64)
        self.mel_block = model.manifest["subsampling_factor"] * int(
            model.manifest["future_context_ms"] / model.manifest["frame_shift_ms"]
        )
        self.waveform = np.empty(0, dtype=np.float32)
        self.features = np.empty((1, 64, 0), dtype=np.float32)
        state_shape = tuple(
            1 if isinstance(dim, str) else dim for dim in self.decoder.get_inputs()[1].shape
        )
        self.prediction, self.hidden, self.cell = infer(
            self.decoder,
            np.array([[model.blank]], dtype=np.int64),
            np.zeros(state_shape, dtype=np.float32),
            np.zeros(state_shape, dtype=np.float32),
        )
        self.tokens: list[int] = []

    def feed(self, pcm: np.ndarray) -> str:
        import numpy as np

        self.waveform = np.concatenate((self.waveform, pcm))
        if len(self.waveform) >= 320:
            features, _ = self.model.extract_features(
                self.waveform[None, :], np.array([len(self.waveform)])
            )
            self.waveform = self.waveform[features.shape[2] * 160 :].copy()
            self.features = np.concatenate((self.features, features), axis=2)
        while self.features.shape[2] >= self.mel_block:
            self.decode_block(self.mel_block)
        return transcript(self.tokens, self.model.vocab)

    def finish(self) -> str:
        if self.features.shape[2]:
            self.decode_block(self.features.shape[2])
        return transcript(self.tokens, self.model.vocab)

    def decode_block(self, frames: int) -> None:
        import numpy as np

        block, self.features = self.features[:, :, :frames], self.features[:, :, frames:]
        if frames < self.mel_block:
            block = np.pad(block, ((0, 0), (0, 0), (0, self.mel_block - frames)))
        features, lengths, *self.frontend_state = infer(
            self.frontend,
            block,
            np.array([frames], dtype=np.int64),
            *self.frontend_state,
        )
        encoded, lengths, self.position, self.cache_valid, *self.encoder_state = infer(
            self.encoder,
            features,
            lengths,
            self.position,
            self.cache_valid,
            *self.encoder_state,
        )
        for frame in range(int(lengths[0])):
            for _ in range(10):
                token = int(
                    infer(
                        self.joint, encoded[:, :, frame : frame + 1], self.prediction.swapaxes(1, 2)
                    )[0].argmax()
                )
                if token == self.model.blank:
                    break
                self.tokens.append(token)
                self.prediction, self.hidden, self.cell = infer(
                    self.decoder,
                    np.array([[token]], dtype=np.int64),
                    self.hidden,
                    self.cell,
                )


class Utterances:
    def __init__(self, model: CpuModel):
        self.model = model
        self.stream: Stream | None = None
        self.quiet_samples = 0
        self.confirmed = ""
        self.preceding: deque[np.ndarray] = deque(maxlen=20)
        self.noise: deque[float] = deque(maxlen=50)

    def feed(self, pcm: np.ndarray) -> tuple[str, int]:
        import numpy as np

        frames = []
        for start in range(0, len(pcm), 320):
            frame = pcm[start:start + 320]
            rms = float(np.sqrt(np.dot(frame, frame) / len(frame)))
            floor = min(self.noise, default=0.0)
            # shortcut: energy adapts to steady noise, use a speech VAD for competing voices.
            audible = rms >= max(0.006, min(floor * 2.2, 0.025))
            self.noise.append(min(rms, 0.025))
            if self.stream is None:
                if not audible:
                    self.preceding.append(frame.copy())
                    continue
                self.stream = Stream(self.model)
                frames.extend(self.preceding)
                self.preceding.clear()
            frames.append(frame)
            self.quiet_samples = 0 if audible else self.quiet_samples + len(frame)
            if self.quiet_samples >= 8000:
                self.stream.feed(np.concatenate(frames))
                frames.clear()
                self.finish()
        fragment = self.stream.feed(np.concatenate(frames)) if frames and self.stream else ""
        return self.join(fragment), len(self.confirmed)

    def join(self, fragment: str) -> str:
        return " ".join(filter(None, (self.confirmed, fragment)))

    def finish(self) -> str:
        if self.stream is not None:
            self.confirmed = self.join(self.stream.finish())
            self.stream = None
        self.quiet_samples = 0
        return self.confirmed


class Recognition:
    def __init__(
        self, model: CpuModel, language: str, choices: list[str],
        identify: Callable[[np.ndarray], str] | None,
        select: Callable[[str], CpuModel],
    ):
        self.decoder = Utterances(model)
        self.language = language
        self.detected = False
        self.choices = choices
        self.identify = identify
        self.select = select
        self.initial: list[np.ndarray] = []
        self.captured = self.speech = self.quiet = 0

    def feed(self, pcm: np.ndarray) -> tuple[str, int]:
        import numpy as np

        if self.identify is None:
            return self.decoder.feed(pcm)
        self.initial.append(pcm.copy())
        self.captured += len(pcm)
        if np.dot(pcm, pcm) >= len(pcm) * 0.008**2:
            self.speech += len(pcm)
            self.quiet = 0
        else:
            self.quiet += len(pcm)
        if self.captured < 56_000 and not (self.speech and self.quiet >= 9600):
            return "", 0
        return self.resolve_language()

    def resolve_language(self) -> tuple[str, int]:
        import numpy as np

        audio = np.concatenate(self.initial)
        self.initial.clear()
        identify, self.identify = self.identify, None
        if identify and self.speech >= 32_000:
            try:
                first = identify(audio[:audio.size * 3 // 4])
                if first in self.choices and first == identify(audio):
                    self.decoder = Utterances(self.select(first))
                    self.language = first
                    self.detected = True
            except (RuntimeError, ValueError, OSError):
                pass  # The default decoder still receives every buffered sample.
        return self.decoder.feed(audio)

    def finish(self) -> str:
        if self.initial:
            self.resolve_language()
        return self.decoder.finish()


def dictation_requests() -> Iterator[tuple[dict, Event, Event]]:
    queued: Queue[tuple[dict, Event, Event] | None] = Queue()

    def read() -> None:
        cancelled = Event()
        paused = Event()
        for line in sys.stdin:
            try:
                request = json.loads(line)
            except ValueError:
                request = {}
            if not isinstance(request, dict):
                request = {}
            method = request.get("method")
            # Signal cancellation while the main thread is still decoding or checking focus.
            if method == "pin":
                cancelled.set()
                cancelled = Event()
                paused = Event()
            elif method == "stopDelivery":
                paused.set()
            elif method == "cancel":
                cancelled.set()
            queued.put((request, cancelled, paused))
        cancelled.set()
        queued.put(None)

    Thread(target=read, daemon=True).start()
    while (item := queued.get()) is not None:
        yield item


def serve(models_dir: Path) -> None:
    import numpy as np

    backend = windows_input()
    initialize_input = None
    if backend is not None:
        from uiautomation import InitializeUIAutomationInCurrentThread

        initialize_input = InitializeUIAutomationInCurrentThread
    input_executor = ThreadPoolExecutor(
        max_workers=1, thread_name_prefix="dictation-input", initializer=initialize_input
    )
    model_id = ""
    loader = ThreadPoolExecutor(max_workers=1, thread_name_prefix="dictation-model")
    loading: Future[CpuModel] | None = None
    stream: Recognition | None = None
    delivery: StreamingDelivery | None = None
    previous_target = None
    detector: LanguageDetector | None = None
    meeting_model: CpuModel | None = None
    meeting_streams: dict[str, Utterances] = {}

    def load(key: str, available: dict[str, DictationModel]) -> Future[CpuModel]:
        nonlocal model_id, loading
        if loading is None or key != model_id or (loading.done() and loading.exception()):
            if loading is not None:
                loading.cancel()
            model_id = key
            loading = loader.submit(
                CpuModel, model_path(models_dir, key), available[key], from_bytes="--" in key,
            )
        return loading

    def pin(
        cancelled: Event, draft_only: bool = False, timeout: float = 1.25, method: str = "direct",
        paused: Event | None = None,
    ) -> StreamingDelivery:
        if method not in {"direct", "ctrl-v", "ctrl-shift-v", "shift-insert", "draft"}:
            raise ValueError("Unknown dictation delivery method.")
        draft_only = draft_only or method == "draft"
        native = backend.native_focus() if backend is not None and not draft_only else None

        def stop_stream() -> bool:
            return cancelled.is_set() or (paused is not None and paused.is_set())

        fallback = DictationInput(backend, pin=False, cancelled=stop_stream)
        if native is None or backend is None:
            return StreamingDelivery(fallback, input_executor)

        def capture() -> DictationInput:
            if cancelled.is_set() or backend.native_focus() != native:
                return fallback
            insertion = DictationInput(
                backend, previous_target=previous_target, cancelled=stop_stream, method=method,
            )
            return insertion if backend.native_focus() == native else fallback

        future = input_executor.submit(capture)
        try:
            insertion = future.result(timeout=timeout)
        except TimeoutError:
            future.cancel()
            insertion = fallback
        return StreamingDelivery(insertion, input_executor)

    for request, cancelled, paused in dictation_requests():
        try:
            method, args = request["method"], request.get("args", {})
            result = None
            if method in {"start", "warm", "meetingStart"}:
                name = args["model"]
                available = catalog(models_dir)
                if name not in available or available[name].role != "dictation":
                    raise ValueError("Choose a dictation model from the catalog.")
                if method == "warm":
                    load(name, available)
                elif method == "meetingStart":
                    meeting_model = load(name, available).result()
                    meeting_streams.clear()
                else:
                    delivery = delivery or pin(cancelled, paused=paused)
                    terms = dictation_terms(args.get("dictionary", ""))
                    delivery.glossary = DictationGlossary(terms)
                    supported = {
                        lang: key for key in [name, *available]
                        if available[key].role == "dictation"
                        and available[key].ready(model_path(models_dir, key))
                        for lang in available[key].languages
                    }
                    supported.update({lang: name for lang in available[name].languages})
                    preferences = args.get("languages") or ["ru", "en"]
                    choices = [lang for lang in preferences if lang in supported]
                    requested = args.get("language")
                    default = choices[0] if choices else available[name].languages[0]
                    language = default if requested == "auto" else (
                        requested if requested in supported else available[name].languages[0]
                    )

                    def select(lang: str, pool=available, keys=supported) -> CpuModel:
                        return load(keys[lang], pool).result()

                    model = select(language)
                    if requested == "auto" and detector is None:
                        for key, spec in available.items():
                            path = model_path(models_dir, key)
                            if spec.role == "language-id" and spec.ready(path):
                                with suppress(ImportError, OSError, RuntimeError, ValueError):
                                    detector = LanguageDetector(path, spec)
                                break
                    identify = (
                        detector.detect if detector is not None and requested == "auto" else None
                    )
                    stream = Recognition(model, language, choices, identify, select)
                    result = {"confirmed": "", "draft": "", "target": delivery.status,
                              "model": model.label, "language": stream.language}
            elif method == "meetingAudio" and meeting_model is not None:
                channel = args["track"]
                pcm = np.frombuffer(base64.b64decode(args["pcm"], validate=True), dtype="<f4")
                if channel not in {"microphone", "call"} or not 0 < len(pcm) <= 8192:
                    raise ValueError("Invalid meeting audio packet.")
                if not np.isfinite(pcm).all():
                    raise ValueError("Invalid meeting audio packet.")
                if args.get("reset") is True or channel not in meeting_streams:
                    meeting_streams[channel] = Utterances(meeting_model)
                speaker = meeting_streams[channel]
                text, stable = speaker.feed(pcm)
                confirmed, draft = partition_text(text, final=False, stable=stable)
                result = {
                    "confirmed": confirmed, "draft": draft, "boundary": speaker.stream is None,
                }
            elif method == "meetingStop":
                meeting_streams.clear()
                meeting_model = None
            elif method == "pin":
                delivery = pin(
                    cancelled, args.get("draftOnly") is True, method=args.get("method", "direct"),
                    paused=paused,
                )
            elif method == "target":
                result = {"confirmed": "", "draft": "", "target": pin(Event(), timeout=0.25).status}
            elif method == "audio" and stream is not None and delivery is not None:
                pcm = np.frombuffer(base64.b64decode(args["pcm"], validate=True), dtype="<f4")
                if not 0 < len(pcm) <= 8192 or not np.isfinite(pcm).all():
                    raise ValueError("Invalid dictation audio packet.")
                text, stable = stream.feed(pcm)
                result = delivery.update(text, stable=stable)
                result["language"] = stream.language
                result["languageDetected"] = stream.detected
            elif method == "finish" and stream is not None and delivery is not None:
                result = delivery.finish(stream.finish(), cancelled.is_set)
                result["language"] = stream.language
                result["languageDetected"] = stream.detected
                stream = None
            elif method == "stopDelivery":
                pass  # Already signalled by the reader, independently of the decoder.
            elif method == "cancel":
                if delivery is not None and delivery.insertion.written:
                    previous_target = delivery.insertion.target
                stream = None
                delivery = None
            elif method == "unload" and stream is None:
                if loading is not None:
                    loading.cancel()
                    loading = None
            else:
                raise ValueError("No active dictation session.")
            if (
                method in {"start", "audio", "finish"}
                and args.get("trace") is True
                and result is not None
                and delivery is not None
            ):
                insertion = delivery.insertion
                foreground = backend.user32.GetForegroundWindow() if backend else None
                original = insertion.target.window if insertion.target else None
                foreground_app = backend.window_app(foreground) if backend else None
                result["trace"] = {
                    "written": insertion.sent,
                    "foregroundApp": foreground_app,
                    "targetApp": (
                        foreground_app if original == foreground
                        else backend.window_app(original) if backend else None
                    ),
                }
            if method == "finish":
                if delivery is not None and delivery.insertion.written:
                    previous_target = delivery.insertion.target
                delivery = None
            reply = {"id": request["id"], "result": result}
        except Exception as exc:
            reply = {"id": request.get("id"), "error": str(exc)}
        print(json.dumps(reply, ensure_ascii=False), flush=True)
    loader.shutdown(wait=False, cancel_futures=True)
    input_executor.shutdown(wait=False, cancel_futures=True)
