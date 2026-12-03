from __future__ import annotations

from dataclasses import dataclass
from hashlib import file_digest
from pathlib import Path


@dataclass(frozen=True)
class Artifact:
    name: str
    bytes: int
    sha256: str

    def verified(self, path: Path) -> bool:
        if not path.is_file() or path.stat().st_size != self.bytes:
            return False
        with path.open("rb") as stream:
            return file_digest(stream, "sha256").hexdigest() == self.sha256


@dataclass(frozen=True)
class DictationModel:
    label: str
    quantization: str
    repo: str
    revision: str
    subfolder: str
    artifacts: dict[str, Artifact]

    def ready(self, path: Path) -> bool:
        try:
            return all(
                (path / file.name).stat().st_size == file.bytes for file in self.artifacts.values()
            )
        except OSError:
            return False

    def install(self, path: Path) -> None:
        from huggingface_hub import hf_hub_download

        for file in self.artifacts.values():
            target = path / file.name
            if file.verified(target):
                continue
            downloaded = Path(
                hf_hub_download(
                    self.repo,
                    file.name,
                    subfolder=self.subfolder,
                    revision=self.revision,
                    local_dir=path,
                    force_download=target.exists(),
                )
            )
            if not file.verified(downloaded):
                raise ValueError(f"Invalid model artifact: {file.name}")
            if downloaded != target:
                downloaded.replace(target)


DICTATION_MODELS = {
    "gigaam-v4-rnnt-streaming-640ms": DictationModel(
        label="GigaAM v4 RNN-T Streaming",
        quantization="int8",
        repo="ai-babai/gigaam-v4-onnx",
        revision="b383b237364db47ff2e0682cde51be5396c97b7b",
        subfolder="rnnt-streaming-640ms",
        artifacts={
            "frontend": Artifact(
                "v4_rnnt_640ms_stream_frontend.onnx",
                3228803,
                "ace0f495c4f57cf8c09e1c961e7b811693b26066627bd7e2dddb46548fe2a570",
            ),
            "encoder": Artifact(
                "v4_rnnt_640ms_stream_step.int8.onnx",
                241144602,
                "c0eb2185b884ceaef5f0ab79d01f6032591577f1aabbf04b85e7e157436ed69c",
            ),
            "decoder": Artifact(
                "v4_rnnt_640ms_e2e_decoder.onnx",
                4599971,
                "9d670e5d65660991c9b4bc634ebbbb1833b7ae2e591bcdf02b64087742fc9012",
            ),
            "joint": Artifact(
                "v4_rnnt_640ms_e2e_joint.onnx",
                2712939,
                "2562c6928dddd340910e8fec75094417d7cbadea7dcea7d4df99892397a19cff",
            ),
            "tokens": Artifact(
                "tokens.e2e.txt",
                9982,
                "4af4f59269ff664ea6a55838b12fa0cb5e07bd5e019202b4d38b3fbc9275e923",
            ),
            "config": Artifact(
                "v4_rnnt_640ms.streaming.json",
                6203,
                "f2f4f3013a96a30064a6d784ef9dff72769c578f6818565c090c3f712ba96204",
            ),
        },
    ),
}
