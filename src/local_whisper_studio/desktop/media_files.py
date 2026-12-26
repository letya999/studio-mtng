from __future__ import annotations

import hashlib
import re
import shutil
from pathlib import Path
from uuid import uuid4

from .store import Record


def media_stem(job: Record) -> str:
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", job["title"])
    stem = " ".join(title.split())[:96].rstrip(" .") or "Recording"
    reserved = Path(stem).is_reserved() or stem.casefold() in {"speech", "diarized"}
    return "_" + stem if reserved else stem


def material_name(job: Record, suffix: str, kind: str) -> str:
    label = " — Summary" if kind == "summary" else ""
    return media_stem(job) + label + suffix


def rename_material(source: Path, name: str, root: Path) -> Path:
    target = source.with_name(name)
    if source.name == name or source.parent.resolve() != root.resolve() or not source.is_file():
        return source
    if source.is_symlink() or source.is_junction() or root.is_symlink() or root.is_junction():
        return source
    if target.exists() and not target.samefile(source):
        raise FileExistsError(f"A meeting file named {name} already exists.")
    if not target.exists() and target.is_symlink():
        raise FileExistsError(f"A meeting file named {name} already exists.")
    source.rename(target)
    return target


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
