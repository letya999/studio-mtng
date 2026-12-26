from __future__ import annotations

from threading import Thread
from typing import TYPE_CHECKING

from ..settings import DEFAULT_MODEL, DEFAULT_QUANTIZATION
from ..transcriber import load_asr_model
from .dictation_models import bundled_catalog, import_package, model_path, refresh_packages
from .dictation_models import catalog as dictation_catalog
from .store import Record

if TYPE_CHECKING:
    from .jobs import Jobs

SPEECH_MODELS = bundled_catalog()[1]
AUX_MODELS = {
    "silero-vad": "vad",
    "sherpa-onnx-pyannote-segmentation-3-0": "segmentation",
    "wespeaker_en_voxceleb_resnet34_LM.onnx": "embedding",
}


class ModelManager:
    def __init__(self, jobs: Jobs) -> None:
        self.jobs = jobs
        self.emit = jobs.emit
        self.downloading: set[str] = set()
        self.model_importing = False
        self.model_catalog_refreshing = False

    def catalog(self) -> list[Record]:
        choices = {**SPEECH_MODELS, **{k: {"role": v} for k, v in AUX_MODELS.items()}}
        rows = []
        for key, spec in choices.items():
            path = self.jobs.paths.models_dir / key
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
        for key, spec in dictation_catalog(self.jobs.paths.models_dir).items():
            path = model_path(self.jobs.paths.models_dir, key)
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
                key = import_package(self.jobs.paths.models_dir, folder=folder, url=url)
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
                refresh_packages(self.jobs.paths.models_dir)
            except (OSError, ValueError) as exc:
                self.emit("failure", {"message": str(exc)})
            finally:
                self.model_catalog_refreshing = False

        Thread(target=run, daemon=True).start()

    def preload(self, id: str) -> None:
        streaming = dictation_catalog(self.jobs.paths.models_dir)
        if id not in SPEECH_MODELS and id not in AUX_MODELS and id not in streaming:
            raise ValueError("Unknown model")
        if id in self.downloading:
            return
        self.downloading.add(id)

        def run() -> None:
            try:
                if id in streaming:
                    streaming[id].install(model_path(self.jobs.paths.models_dir, id))
                    return
                with self.jobs.model_lock:
                    if id in SPEECH_MODELS or id == "silero-vad":
                        model = id if id in SPEECH_MODELS else DEFAULT_MODEL
                        load_asr_model(model, DEFAULT_QUANTIZATION)
                    else:
                        from ..diarization import preload_diarization_models

                        preload_diarization_models()
                        self.jobs.voice_profiles_dirty.set()
                        self.jobs.wake.set()
            except Exception as exc:
                self.emit("failure", {"message": str(exc)})
            finally:
                self.downloading.discard(id)

        Thread(target=run, daemon=True).start()
