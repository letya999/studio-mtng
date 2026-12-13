"""The public Studio plugin archive and readers for earlier releases."""

import hashlib
import json
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile
from zlib import error as DeflateError

EXTENSION = ".stplug"
MAX_PACKAGE = 12 * 1024 * 1024
MAX_MANIFEST = 64 * 1024


@dataclass(frozen=True)
class PluginPackage:
    type: str
    manifest: dict
    digest: str
    module: bytes | None = None
    legacy: bool = False
    source: str = ""


def load_manifest(content: bytes) -> dict:
    if len(content) > MAX_MANIFEST:
        raise ValueError("The plugin manifest is too large.")
    def unique_fields(fields: list[tuple]) -> dict:
        result = dict(fields)
        if len(result) != len(fields):
            raise ValueError("The plugin manifest contains duplicate fields.")
        return result

    def invalid_value(_: str) -> None:
        raise ValueError("The plugin manifest contains an invalid JSON value.")

    value = json.loads(content.decode("utf-8-sig"), object_pairs_hook=unique_fields,
                       parse_constant=invalid_value)
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON plugin manifest.")
    return value


def read_archive(content: bytes, *, allow_legacy: bool = False) -> PluginPackage:
    if len(content) > MAX_PACKAGE:
        raise ValueError("The plugin package is too large.")
    try:
        with ZipFile(BytesIO(content)) as archive:
            entries = sorted(item.orig_filename for item in archive.infolist())
            if entries not in (["manifest.json"], ["connector.wasm", "manifest.json"]):
                raise ValueError("Unexpected files in the Studio plugin archive.")
            if archive.getinfo("manifest.json").file_size > MAX_MANIFEST:
                raise ValueError("The plugin manifest is too large.")
            raw = archive.read("manifest.json")
            document = load_manifest(raw)
            legacy = allow_legacy and "format" not in document and "type" not in document
            if legacy:
                plugin_type = "calendar"
            else:
                format_version = document.pop("format", None)
                plugin_type = document.pop("type", None)
                if type(format_version) is not int or format_version != 1:
                    raise ValueError("This Studio plugin needs a different package format version.")
                if plugin_type not in ("calendar", "harness"):
                    raise ValueError("This Studio plugin type is unsupported.")
            has_module = "connector.wasm" in entries
            if has_module != (plugin_type == "calendar"):
                raise ValueError("The files in this archive do not match its plugin type.")
            if has_module and archive.getinfo("connector.wasm").file_size > MAX_PACKAGE:
                raise ValueError("The plugin module is too large.")
            module = archive.read("connector.wasm") if has_module else None
    except (BadZipFile, DeflateError, EOFError, KeyError, RuntimeError, NotImplementedError) as exc:
        raise ValueError("Choose a valid .stplug archive.") from exc
    return PluginPackage(plugin_type, document, hashlib.sha256(content).hexdigest(), module, legacy,
                         raw.decode("utf-8-sig"))


def read_plugin(path: str) -> PluginPackage:
    file = Path(path)
    suffix = file.suffix.lower()
    if not file.is_absolute() or suffix not in {EXTENSION, ".studioplugin", ".studioharness"}:
        raise ValueError("Choose a .stplug plugin file.")
    if file.is_symlink() or not file.is_file():
        raise ValueError("Choose a regular plugin file.")
    limit = MAX_MANIFEST if suffix == ".studioharness" else MAX_PACKAGE
    with file.open("rb") as stream:
        content = stream.read(limit + 1)
    if suffix == ".studioharness":
        return PluginPackage("harness", load_manifest(content), hashlib.sha256(content).hexdigest(),
                             legacy=True, source=content.decode("utf-8-sig"))
    package = read_archive(content, allow_legacy=suffix == ".studioplugin")
    if suffix == ".studioplugin" and package.type != "calendar":
        raise ValueError("This legacy package must contain a calendar plugin.")
    return package


def pack_plugin(plugin_type: str, manifest: dict, module: bytes | None = None) -> bytes:
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(
            {**manifest, "format": 1, "type": plugin_type}, ensure_ascii=False, indent=2,
        ))
        if module is not None:
            archive.writestr("connector.wasm", module)
    return output.getvalue()
