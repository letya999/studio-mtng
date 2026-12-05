from __future__ import annotations

import ipaddress
import json
import re
import shutil
import socket
from functools import lru_cache
from hashlib import file_digest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, build_opener

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

MANIFEST = "studio-model.json"
ORIGIN = "catalog-source.txt"
CATALOG = Path(__file__).with_name("model-catalog.json")
Token = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,79}$")]
Language = Annotated[str, StringConstraints(pattern=r"^[a-z]{2,3}$")]
SIZE_LIMIT = 16 * 1024 * 1024 * 1024
MANIFEST_LIMIT = 128 * 1024
ARTIFACTS = {
    "gigaam-rnnt-streaming": {"frontend", "encoder", "decoder", "joint", "tokens", "config"},
    "whisper-language-id": {"encoder", "decoder"},
}
WINDOWS_DEVICES = {
    "con", "nul", "prn", "aux", *(f"{p}{i}" for p in ("com", "lpt") for i in range(10)),
}


class ManifestData(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class Artifact(ManifestData):
    name: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")]
    bytes: int = Field(gt=0, le=SIZE_LIMIT)
    sha256: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]

    def verified(self, path: Path) -> bool:
        if not path.is_file() or path.stat().st_size != self.bytes:
            return False
        with path.open("rb") as stream:
            return file_digest(stream, "sha256").hexdigest() == self.sha256


class Quality(ManifestData):
    language: Language
    wer: float = Field(ge=0, le=1000)
    source: str = Field(min_length=1, max_length=160)
    url: str | None = Field(default=None, max_length=500)


class DictationModel(ManifestData):
    id: Token
    version: Token
    adapter: Literal["gigaam-rnnt-streaming", "whisper-language-id"]
    label: str = Field(min_length=1, max_length=120)
    quantization: Literal["int8", "int4", "fp16", "fp32"]
    languages: list[Language] = Field(max_length=50)
    repo: str = ""
    revision: str = ""
    subfolder: str = ""
    artifacts: dict[str, Artifact]
    quality: list[Quality] = Field(default_factory=list, max_length=50)
    schema_version: Literal[1] = 1

    @model_validator(mode="after")
    def check_package(self):
        if self.artifacts.keys() != ARTIFACTS[self.adapter]:
            raise ValueError("The model is missing files required by its adapter.")
        files = list(self.artifacts.values())
        if sum(file.bytes for file in files) > SIZE_LIMIT or len({
            file.name.lower() for file in files
        }) != len(files):
            raise ValueError("The model files are too large or have duplicate names.")
        for key, file in self.artifacts.items():
            extension = {"config": ".json", "tokens": ".txt"}.get(key, ".onnx")
            stem = file.name.lower().split(".")[0]
            if not file.name.endswith(extension) or stem in WINDOWS_DEVICES:
                raise ValueError("The package contains an invalid file name.")
            if key in {"config", "tokens"} and file.bytes > 8 * 1024 * 1024:
                raise ValueError("The model configuration or tokenizer is too large.")
        if self.adapter == "gigaam-rnnt-streaming" and not self.languages:
            raise ValueError("Declare the languages supported by the dictation model.")
        if any(item.language not in self.languages for item in self.quality):
            raise ValueError("A quality result refers to an unsupported language.")
        for item in self.quality:
            if item.url and urlsplit(item.url).scheme != "https":
                raise ValueError("Use an HTTPS source for a quality result.")
        if self.repo or self.revision or self.subfolder:
            if not re.fullmatch(r"[\w.-]+/[\w.-]+", self.repo, re.ASCII) or any(
                part in {".", ".."} for part in self.repo.split("/")
            ) or not re.fullmatch(r"[a-f0-9]{40}", self.revision):
                raise ValueError("Use a public Hugging Face repository and a full commit ID.")
            if self.subfolder and any(
                not re.fullmatch(r"[\w-]+", part, re.ASCII) for part in self.subfolder.split("/")
            ):
                raise ValueError("The model repository folder is invalid.")
        return self

    @property
    def role(self) -> str:
        return "language-id" if self.adapter == "whisper-language-id" else "dictation"

    def ready(self, path: Path) -> bool:
        try:
            return all(
                (path / file.name).stat().st_size == file.bytes for file in self.artifacts.values()
            )
        except OSError:
            return False

    def verify(self, path: Path) -> None:
        if not all(file.verified(path / file.name) for file in self.artifacts.values()):
            raise ValueError("Model files failed verification. Reinstall the package from Models.")

    def download(self, path: Path) -> None:
        from huggingface_hub import hf_hub_download

        if not self.repo:
            raise ValueError("This model package has no download repository.")
        for file in self.artifacts.values():
            downloaded = Path(hf_hub_download(
                self.repo, file.name, subfolder=self.subfolder or None,
                revision=self.revision, local_dir=path, token=False,
            ))
            if not file.verified(downloaded):
                raise ValueError(f"Invalid model artifact: {file.name}")
            if downloaded != path / file.name:
                downloaded.replace(path / file.name)

    def install(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=path.parent) as directory:
            stage = Path(directory)
            for file in self.artifacts.values():
                original = path / file.name
                if file.verified(original):
                    shutil.copyfile(original, stage / file.name)
            if not self.ready(stage):
                self.download(stage)
            self.verify(stage)
            validate_cpu(self, stage)
            path.mkdir(exist_ok=True)
            for file in self.artifacts.values():
                (stage / file.name).replace(path / file.name)


@lru_cache(maxsize=1)
def bundled_catalog() -> tuple[dict[str, DictationModel], dict]:
    content = json.loads(CATALOG.read_text(encoding="utf-8"))
    if content["schema_version"] != 1:
        raise RuntimeError("Unsupported built-in model catalog version.")
    models = [DictationModel.model_validate(item) for item in content["models"]]
    return {model.id: model for model in models}, content["recordings"]


def catalog(models_dir: Path) -> dict[str, DictationModel]:
    models = dict(bundled_catalog()[0])
    for directory in ("catalog", "imported"):
        for manifest in sorted((models_dir / directory).glob(f"*/{MANIFEST}")):
            try:
                spec = read_manifest(manifest)
            except (ValueError, OSError):
                continue
            if manifest.parent.name == package_key(spec):
                models[manifest.parent.name] = spec
    return models


def package_key(model: DictationModel) -> str:
    return f"{model.id}--{model.version}"


def model_path(models_dir: Path, key: str) -> Path:
    return (models_dir / "imported" if "--" in key else models_dir) / key


def read_manifest(path: Path) -> DictationModel:
    if path.stat().st_size > MANIFEST_LIMIT:
        raise ValueError("The model manifest is too large.")
    with path.open("rb") as stream:
        return DictationModel.model_validate_json(stream.read(MANIFEST_LIMIT + 1))


def check_public_url(url: str) -> None:
    address = urlsplit(url)
    if address.scheme != "https" or not address.hostname or address.username or address.password:
        raise ValueError("Enter a public HTTPS model manifest URL.")
    if address.port not in (None, 443):
        raise ValueError("The model manifest must use the standard HTTPS port.")
    for answer in socket.getaddrinfo(address.hostname, 443, type=socket.SOCK_STREAM):
        if not ipaddress.ip_address(answer[4][0]).is_global:
            raise ValueError("The model manifest URL must use a public host.")


class ManifestRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_manifest(url: str) -> DictationModel:
    check_public_url(url)
    with build_opener(HTTPSHandler(), ManifestRedirect()).open(url, timeout=20) as stream:
        content = stream.read(MANIFEST_LIMIT + 1)
    if len(content) > MANIFEST_LIMIT:
        raise ValueError("The model manifest is too large.")
    return DictationModel.model_validate_json(content)


def validate_cpu(model: DictationModel, path: Path) -> None:
    from .dictation_stream import CpuModel, LanguageDetector, Stream

    if model.role == "language-id":
        LanguageDetector(path, model)
    else:
        import numpy as np

        stream = Stream(CpuModel(path, model, from_bytes=True))
        stream.feed(np.zeros(16_000, dtype=np.float32))
        stream.finish()


def import_package(models_dir: Path, *, folder: str = "", url: str = "") -> str:
    if bool(folder) == bool(url):
        raise ValueError("Choose a package folder or enter an HTTPS model manifest URL.")
    source = Path(folder).resolve(strict=True) if folder else None
    model = read_manifest(source / MANIFEST) if source else fetch_manifest(url)
    if model.adapter != "gigaam-rnnt-streaming":
        raise ValueError("Choose an importable streaming dictation package.")
    key = package_key(model)
    destination = model_path(models_dir, key)
    if destination.exists():
        raise ValueError("This model version is installed. Use a new version in the manifest.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as directory:
        stage = Path(directory) / "package"
        stage.mkdir()
        if source:
            for file in model.artifacts.values():
                original = source / file.name
                if original.resolve() != original or not file.verified(original):
                    raise ValueError(f"Missing or invalid package file: {file.name}")
                shutil.copyfile(original, stage / file.name)
        else:
            model.download(stage)
        model.verify(stage)
        validate_cpu(model, stage)
        (stage / MANIFEST).write_text(model.model_dump_json(indent=2), encoding="utf-8")
        if url and not urlsplit(url).query:
            (stage / ORIGIN).write_text(url, encoding="utf-8")
        stage.rename(destination)
    return key


def refresh_packages(models_dir: Path) -> None:
    known = catalog(models_dir)
    sources = {}
    for origin_path in (models_dir / "imported").glob(f"*/{ORIGIN}"):
        if origin_path.parent.name in known and origin_path.stat().st_size <= 2048:
            sources[origin_path.read_text(encoding="utf-8")] = known[origin_path.parent.name].id
    failed = False
    directory = models_dir / "catalog"
    for url, expected in sources.items():
        try:
            model = fetch_manifest(url)
            if model.id != expected or model.role != "dictation":
                raise ValueError("The remote manifest describes a different package.")
            key = package_key(model)
            if key not in known:
                directory.mkdir(exist_ok=True)
                with TemporaryDirectory(dir=directory) as temporary:
                    stage = Path(temporary) / "version"
                    stage.mkdir()
                    (stage / MANIFEST).write_text(model.model_dump_json(indent=2), encoding="utf-8")
                    stage.rename(directory / key)
                known[key] = model
        except (ValueError, OSError):
            failed = True
    if failed:
        raise ValueError("Some model sources could not be refreshed. Try again or import a folder.")
