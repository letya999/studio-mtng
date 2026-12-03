from __future__ import annotations

import base64
import json
import sys
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

from .dictation_input import DictationInput, windows_input
from .dictation_models import DICTATION_MODELS, DictationModel

if TYPE_CHECKING:
    import numpy as np
    import onnxruntime as ort


class CpuModel:
    def __init__(self, path: Path, model: DictationModel):
        import onnxruntime as ort
        from onnx_asr.preprocessors.numpy_preprocessor import GigaamPreprocessorNumpy

        if not model.ready(path):
            raise ValueError("Download the dictation model from Models first.")
        if not all(file.verified(path / file.name) for file in model.artifacts.values()):
            raise ValueError(
                "The dictation model files failed verification. Reinstall it from Models."
            )
        files = {key: path / file.name for key, file in model.artifacts.items()}
        self.manifest = json.loads(files["config"].read_text(encoding="utf-8"))
        pieces = (
            line.rsplit(" ", 1) for line in files["tokens"].read_text(encoding="utf-8").splitlines()
        )
        self.vocab = {int(index): token for token, index in pieces}
        self.blank = next(index for index, token in self.vocab.items() if token == "<blk>")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        options.inter_op_num_threads = 1
        self.sessions = {
            key: ort.InferenceSession(
                str(files[key]), sess_options=options, providers=["CPUExecutionProvider"]
            )
            for key in ("frontend", "encoder", "decoder", "joint")
        }
        self.extract_features = GigaamPreprocessorNumpy("gigaam_v3")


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

    def feed(self, pcm: np.ndarray) -> tuple[str, int]:
        import numpy as np

        power = np.dot(pcm, pcm)
        if self.stream is None:
            if power == 0:
                return self.confirmed, len(self.confirmed)
            self.stream = Stream(self.model)
            self.quiet_samples = 0

        # shortcut: energy marks phrase ends in a quiet room, upgrade to a VAD for background noise.
        self.quiet_samples = 0 if power > len(pcm) * 0.003**2 else self.quiet_samples + len(pcm)
        fragment = self.stream.feed(pcm)
        if fragment and self.quiet_samples >= 9600:
            return self.finish(), len(self.confirmed)
        return self.join(fragment), len(self.confirmed)

    def join(self, fragment: str) -> str:
        return " ".join(filter(None, (self.confirmed, fragment)))

    def finish(self) -> str:
        if self.stream is not None:
            self.confirmed = self.join(self.stream.finish())
            self.stream = None
        return self.confirmed


def serve(models_dir: Path) -> None:
    import numpy as np

    backend = windows_input()
    model_id = ""
    loader = ThreadPoolExecutor(max_workers=1, thread_name_prefix="dictation-model")
    loading: Future[CpuModel] | None = None
    stream: Utterances | None = None
    insertion: DictationInput | None = None
    previous_target = None
    for line in sys.stdin:
        request: dict = {}
        try:
            request = json.loads(line)
            method, args = request["method"], request.get("args", {})
            result = None
            if method in {"start", "warm"}:
                name = args["model"]
                if name not in DICTATION_MODELS:
                    raise ValueError("Choose a dictation model from the catalog.")
                if method == "start":
                    insertion = insertion or DictationInput(backend)
                if loading is None or name != model_id or (loading.done() and loading.exception()):
                    if loading is not None:
                        loading.cancel()
                    loading = loader.submit(CpuModel, models_dir / name, DICTATION_MODELS[name])
                    model_id = name
                if method == "start":
                    stream = Utterances(loading.result())
                    result = insertion.update("")
            elif method == "pin":
                insertion = DictationInput(
                    backend, pin=args.get("draftOnly") is not True, previous_target=previous_target
                )
            elif method == "target":
                result = DictationInput(backend).update("")
            elif method == "audio" and stream is not None and insertion is not None:
                pcm = np.frombuffer(base64.b64decode(args["pcm"], validate=True), dtype="<f4")
                if not 0 < len(pcm) <= 8192 or not np.isfinite(pcm).all():
                    raise ValueError("Invalid dictation audio packet.")
                text, stable = stream.feed(pcm)
                result = insertion.update(text, stable=stable)
            elif method == "finish" and stream is not None and insertion is not None:
                result = insertion.update(stream.finish(), final=True)
                stream = None
            elif method == "cancel":
                if insertion is not None and insertion.written:
                    previous_target = insertion.target
                stream = None
                insertion = None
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
                and insertion is not None
            ):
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
                if insertion is not None and insertion.written:
                    previous_target = insertion.target
                insertion = None
            reply = {"id": request["id"], "result": result}
        except Exception as exc:
            reply = {"id": request.get("id"), "error": str(exc)}
        print(json.dumps(reply, ensure_ascii=False), flush=True)
    loader.shutdown(wait=False, cancel_futures=True)
