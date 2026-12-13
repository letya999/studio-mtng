from __future__ import annotations

import re
from contextlib import suppress
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import NAMESPACE_URL, uuid4, uuid5

from .store import Record, Store

DEFAULT_PROMPT = {
    "id": "meeting",
    "name": "Meeting summary",
    "filename": "meeting.md",
    "body": (
        "Summarize the meeting in the language of the transcript. Include a brief overview, "
        "decisions, open questions, and action items with owners and deadlines where stated. "
        "Omit empty sections. Do not invent details."
    ),
}
MAX_CHARS = 24_000


class Prompts:
    def __init__(self, store: Store, folder: Path) -> None:
        self.store = store
        self.folder = folder.absolute()

    def directory(self) -> str:
        if self.folder.is_symlink() or self.folder.is_junction():
            raise ValueError("The prompts folder must be a local directory.")
        self.folder.mkdir(parents=True, exist_ok=True)
        return str(self.folder)

    def _path(self, filename: str) -> Path:
        if not re.fullmatch(r'[^<>:"/\\|?*\x00-\x1f]+\.md', filename, re.IGNORECASE):
            raise ValueError("Invalid Markdown filename.")
        path = Path(self.directory()) / filename
        if path.is_reserved() or path.is_symlink() or path.is_junction():
            raise ValueError("Choose a regular Markdown file inside the prompts folder.")
        return path

    @staticmethod
    def _text(body: str) -> str:
        if not isinstance(body, str):
            raise ValueError("Provide Markdown text.")
        body = body.replace("\r\n", "\n").replace("\r", "\n").removeprefix("\ufeff")
        if len(body) > MAX_CHARS or "\x00" in body or not body.strip():
            raise ValueError("Provide Markdown of up to 24,000 characters.")
        return body

    def _read(self, path: Path) -> str:
        if not path.is_file():
            raise ValueError("Choose a regular Markdown file.")
        with path.open("rb") as stream:
            data = stream.read(MAX_CHARS * 4 + 4)
        return self._text(data.decode("utf-8-sig"))

    def _write(self, path: Path, body: str, *, replace: bool) -> None:
        temporary = None
        try:
            with NamedTemporaryFile("wb", dir=path.parent, prefix=".prompt-", delete=False) as out:
                temporary = Path(out.name)
                out.write(body.encode("utf-8"))
            if replace:
                temporary.replace(path)
            else:
                path.hardlink_to(temporary)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def _record(self, item: Record, body: str) -> Record:
        id = item["id"]
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", id):
            raise ValueError("Invalid prompt identity.")
        history = Path(self.directory()) / ".versions"
        folder = history / id
        if any(path.is_symlink() or path.is_junction() for path in (history, folder)):
            raise ValueError("Prompt history must be inside the prompts folder.")
        folder.mkdir(parents=True, exist_ok=True)
        saved = self.store.save_prompt_revision(item, body)
        version = folder / f"{saved['version']:06d}.md"
        if not version.exists():
            with suppress(FileExistsError):
                self._write(version, body, replace=False)
        return saved

    def _sync(self, item: Record) -> Record:
        legacy = "filename" not in item and "body" in item
        filename = item.get("filename") or item["id"] + ".md"
        item = {**item, "filename": filename}
        try:
            if legacy:
                self._record(item, item["body"])
            path = self._path(filename)
            if not path.exists():
                versions = self.store.prompt_versions(item["id"], latest=True)
                body = versions[0]["body"] if versions else item["body"]
                with suppress(FileExistsError):
                    self._write(path, body, replace=False)
            return self._record(item, self._read(path))
        except (OSError, ValueError, KeyError) as error:
            versions = self.store.prompt_versions(item["id"], latest=True)
            latest = versions[0] if versions else {}
            return {
                **item, "body": latest.get("body", item.get("body", "")),
                "version": latest.get("version", 0), "problem": str(error),
            }

    def list(self) -> list[Record]:
        folder = Path(self.directory())
        items = {item["id"]: item for item in self.store.records("summary_prompts")}
        items.setdefault("meeting", DEFAULT_PROMPT)
        known = {(item.get("filename") or item["id"] + ".md").casefold() for item in items.values()}
        for path in sorted(folder.iterdir()):
            if path.suffix.lower() != ".md" or path.name.casefold() in known:
                continue
            if path.name.startswith(".") or not path.is_file():
                continue
            id = uuid5(NAMESPACE_URL, "studio-mtng/prompt/" + path.name.casefold()).hex
            items[id] = {"id": id, "name": path.stem, "filename": path.name}
            known.add(path.name.casefold())
        return [self._sync(item) for item in items.values()]

    def get(self, id: str) -> Record:
        item = DEFAULT_PROMPT if id == "meeting" else None
        try:
            item = self.store.record("summary_prompts", id)
        except ValueError:
            if item is None:
                raise
        return self._sync(item)

    def usable(self, id: str) -> Record:
        item = self.get(id)
        if item.get("problem"):
            raise ValueError(item["problem"])
        return item

    def save(self, name: str, body: str, id: str = "", version: int | None = None) -> Record:
        if id and not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", id):
            raise ValueError("Invalid prompt identity.")
        if not isinstance(name, str) or not name.strip() or len(name) > 120 or "\x00" in name:
            raise ValueError("Provide a prompt name of up to 120 characters.")
        name, body = name.strip(), self._text(body)
        if id and version is not None:
            current = self.get(id)
            if current["version"] != version:
                raise ValueError("This prompt changed on disk. Reload it before saving.")
        else:
            try:
                current = self.get(id) if id else None
            except ValueError:
                current = None
        if current:
            filename = current["filename"]
        else:
            id = id or uuid4().hex
            slug = re.sub(r"[^\w-]+", "-", name, flags=re.UNICODE).strip("-_").lower()[:54]
            filename = f"{slug or 'prompt'}-{id[:8]}.md"
        path = self._path(filename)
        self._write(path, body, replace=bool(current))
        return self._record({"id": id, "name": name, "filename": filename}, body)

    def history(self, id: str) -> list[Record]:
        self.get(id)
        return self.store.prompt_versions(id)

    def import_folder(self, path: str) -> Record:
        folder = Path(path)
        if not folder.is_absolute() or not folder.is_dir():
            raise ValueError("Choose a folder containing Markdown or text prompts.")
        imported = []
        skipped = 0
        failed = 0
        known = {item["id"] for item in self.list()}
        root = folder.resolve()
        managed = root == self.folder.resolve()
        for file in sorted(folder.iterdir(), key=lambda item: item.name.casefold()):
            if file.name.startswith(".") or file.suffix.lower() not in {".md", ".markdown", ".txt"}:
                continue
            if file.is_dir():
                continue
            try:
                if file.is_symlink() or file.is_junction() or file.resolve().parent != root:
                    raise ValueError("Choose a regular prompt file.")
                body = self._read(file)
                digest = sha256(body.encode()).hexdigest()
                id = uuid5(NAMESPACE_URL, f"studio-mtng/import/{file.name.casefold()}/{digest}").hex
                if id in known or (managed and file.suffix.lower() == ".md"):
                    skipped += 1
                    continue
                self.save(file.stem.strip()[:120] or "Prompt", body, id=id)
            except (OSError, ValueError):
                failed += 1
            else:
                known.add(id)
                imported.append(id)
        return {"imported": imported, "skipped": skipped, "failed": failed}

    def remove(self, id: str) -> None:
        if id == "meeting":
            raise ValueError("The default meeting template can be edited.")
        item = self.get(id)
        path = self._path(item["filename"])
        archive = Path(self.directory()) / ".archive"
        if archive.is_symlink() or archive.is_junction():
            raise ValueError("The prompt archive must be a local directory.")
        archive.mkdir(exist_ok=True)
        if path.is_file():
            path.rename(archive / f"{uuid4().hex}-{path.name}")
        self.store.remove_summary_item("summary_prompts", id)
