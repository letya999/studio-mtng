from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from .media_files import material_name, media_stem
from .prompts import DEFAULT_PROMPT, Prompts
from .store import Record, Store

MAX_SUMMARY = 1_000_000


class Summaries:
    def __init__(self, store: Store, outputs: Path) -> None:
        self.store = store
        self.outputs = outputs
        self.prompts = Prompts(store, store.path.parent / "prompts")
        for old in self.store.records("meeting_summaries"):
            if old["status"] == "running":
                self._end(old, error="studio-mtng restarted before the summary finished.")

    def _optional(self, collection: str, id: str) -> Record:
        try:
            return self.store.record(collection, id)
        except ValueError:
            return {}

    @staticmethod
    def _text(value: str, limit: int) -> str:
        if not isinstance(value, str) or len(value) > limit or "\x00" in value:
            raise ValueError(f"Enter text of up to {limit} characters.")
        return value.strip()

    def settings(self) -> Record:
        values = self.store.settings()
        return {
            "prompts": self.prompts.list(),
            "default_prompt": values.get("summary_default_prompt", DEFAULT_PROMPT["id"]),
            **self.agent_settings(),
        }

    def agent_settings(self) -> Record:
        return {
            "agents": [
                {**{k: v for k, v in item.items() if k != "key_cipher"},
                 "has_key": bool(item.get("key_cipher"))}
                for item in self.store.records("summary_agents")
            ],
            "default_agent": self.store.settings().get("summary_default_agent", ""),
        }

    def save_agent(self, agent: Record, key_cipher: str | None = None) -> None:
        # Only trusted hosts supply encrypted keys or vault references.
        id = agent["id"]
        old = self._optional("summary_agents", id)
        if agent["kind"] == "api":
            if (
                key_cipher is None
                and old.get("key_cipher")
                and old["base_url"] != agent["base_url"]
            ):
                raise ValueError("Changing the URL requires replacing or removing the saved key.")
            agent["key_cipher"] = old.get("key_cipher", "") if key_cipher is None else key_cipher
        self.store.put("summary_agents", agent)

    def agent_secret(self, id: str, base_url: str) -> str:
        agent = self.store.record("summary_agents", id)
        if agent.get("base_url") != base_url:
            raise ValueError("The API address changed. Start the summary again.")
        return agent.get("key_cipher", "")

    def defaults(self, kind: str, id: str) -> None:
        if kind == "prompt":
            self.prompts.usable(id)
        elif kind != "agent":
            raise ValueError("Unknown default.")
        self.store.save_settings({f"summary_default_{kind}": id})

    def remove(self, kind: str, id: str) -> None:
        if kind not in {"agent", "prompt"}:
            raise ValueError("Choose a custom prompt or agent.")
        if kind == "prompt":
            self.prompts.remove(id)
        else:
            self.store.remove_summary_item("summary_agents", id)
        if self.store.settings().get(f"summary_default_{kind}") == id:
            self.defaults(kind, DEFAULT_PROMPT["id"] if kind == "prompt" else "")

    def _folder(self, id: str) -> Path:
        if not re.fullmatch(r"[a-f0-9]{32}", id):
            raise ValueError("Invalid recording ID.")
        root = self.outputs.resolve()
        folder = root / id
        if folder.is_symlink() or folder.is_junction() or folder.resolve() != folder:
            raise ValueError("The recording folder is outside the archive.")
        return folder

    def _target(self, job: Record, path: str, previous: Record) -> Path:
        folder = self._folder(job["id"])
        reserved = {(job.get("stem") or media_stem(job)).casefold() + ".md"}
        if job.get("result"):
            reserved.add(Path(job["result"]).name.casefold())
        name = material_name(job, ".md", "summary")
        target = Path(path or previous.get("path") or folder / name)
        trusted_previous = bool(
            previous.get("path") and target.resolve() == Path(previous["path"]).resolve()
        )
        if (
            not target.is_absolute()
            or (target.parent.resolve() != folder and not trusted_previous)
            or not re.fullmatch(r"[^<>:\"/\\|?*\x00-\x1f]+\.md", target.name, re.IGNORECASE)
            or target.is_reserved() or target.name.casefold() in reserved
            or target.is_symlink() or target.is_junction()
            or (target.exists() and not target.is_file())
        ):
            raise ValueError("Choose a separate Markdown file for this recording.")
        return target if trusted_previous else folder / target.name

    @staticmethod
    def _stored_file(path: str) -> Path:
        target = Path(path)
        if (
            not target.is_absolute() or target.suffix.lower() != ".md"
            or target.is_symlink() or target.is_junction() or not target.is_file()
        ):
            raise ValueError("The summary Markdown is missing.")
        return target

    @staticmethod
    def _read(path: Path) -> str:
        if not path.is_file() or path.stat().st_size > MAX_SUMMARY:
            raise ValueError("Choose a Markdown file no larger than 1 MB.")
        result = path.read_text(encoding="utf-8-sig")
        if not result.strip() or "\x00" in result:
            raise ValueError("The summary Markdown is empty or invalid.")
        return result

    def _public(self, job: Record, row: Record) -> Record:
        try:
            available = bool(row.get("path") and self._stored_file(row["path"]).is_file())
        except (OSError, ValueError):
            available = False
        public = {k: v for k, v in row.items() if k not in {"token", "target"}}
        if row.get("target"):
            public["output_path"] = row["target"]
        return {**public, "available": available}

    def snapshot(self, jobs: list[Record]) -> Record:
        rows = {row["id"]: row for row in self.store.records("meeting_summaries")}
        return {job["id"]: self._public(job, rows[job["id"]]) for job in jobs if job["id"] in rows}

    def get(self, id: str) -> Record | None:
        job = self.store.job(id)
        row = self._optional("meeting_summaries", id)
        if not row:
            return None
        return self._public(job, row)

    def markdown(self, id: str) -> str:
        self.store.job(id)
        row = self.store.record("meeting_summaries", id)
        if not row.get("path"):
            raise ValueError("The Markdown summary is missing.")
        return self._read(self._stored_file(row["path"]))

    def prepare(
        self, id: str = "", transcript_path: str = "", summary_path: str = "", *,
        agent_id: str, prompt_id: str = "", prompt: str = "", comment: str = "",
    ) -> Record:
        job = self.store.job(id or Path(transcript_path).parent.name)
        id = job["id"]
        self._folder(id)
        transcript = Path(job["result"] or "")
        if (
            job["state"] not in {"ready", "review"}
            or transcript.is_symlink() or not transcript.is_file()
            or transcript.suffix.lower() != ".md"
            or transcript_path and (
                not Path(transcript_path).is_absolute()
                or Path(transcript_path).resolve() != transcript.resolve()
            )
        ):
            raise ValueError("Choose the completed Markdown transcript for this recording.")
        previous = self._optional("meeting_summaries", id)
        if previous.get("status") == "running":
            raise ValueError("A summary is already running for this recording.")
        target = self._target(job, summary_path, previous)
        if target.exists() and target != Path(previous.get("path") or ""):
            raise ValueError("The summary file already exists. Register it or select another name.")
        prompt = self._text(prompt, 24_000)
        comment = self._text(comment, 8_000)
        if not prompt:
            prompt_id = prompt_id or self.store.settings().get(
                "summary_default_prompt", DEFAULT_PROMPT["id"]
            )
            prompt = self.prompts.usable(prompt_id)["body"]
        else:
            prompt_id = ""
        if comment:
            prompt += f"\n\nAdditional instructions:\n{comment}"
        row = {
            "id": id, "status": "running", "path": previous.get("path"), "target": str(target),
            "agent_id": agent_id, "prompt_id": prompt_id, "token": uuid4().hex,
            "updated_at": datetime.now(UTC).isoformat(),
        }
        self.store.put("meeting_summaries", row)
        self.store.patch(id, summary_requested=0)
        return {
            "transcript": str(transcript), "prompt": prompt, "id": id, "token": row["token"],
            "summary": self._public(job, row),
        }

    def _save(self, target: Path, markdown: str, replace: bool) -> None:
        if not isinstance(markdown, str):
            raise ValueError("The agent did not return Markdown.")
        markdown = markdown.removeprefix("\ufeff")
        if not markdown.strip() or "\x00" in markdown:
            raise ValueError("The agent did not return Markdown.")
        encoded = (markdown.rstrip("\r\n") + "\n").encode("utf-8")
        if len(encoded) > MAX_SUMMARY:
            raise ValueError("The summary exceeds 1 MB.")
        temporary = None
        try:
            with NamedTemporaryFile(
                "wb", dir=target.parent, prefix=".summary-", delete=False
            ) as out:
                temporary = Path(out.name)
                out.write(encoded)
            if replace:
                temporary.replace(target)
            else:
                target.hardlink_to(temporary)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def _end(self, row: Record, markdown: str = "", error: str = "") -> Record:
        job = self.store.job(row["id"])
        try:
            if not error:
                target = self._target(job, row["target"], row)
                self._save(target, markdown, target == Path(row.get("path") or ""))
                row["path"] = str(target)
        except FileExistsError:
            error = "A different file appeared at the summary destination."
        except (OSError, ValueError) as exc:
            error = str(exc)
        row.update(
            status="failed" if error else "ready", error=error,
            updated_at=datetime.now(UTC).isoformat(),
        )
        row.pop("token", None)
        row.pop("target", None)
        self.store.put("meeting_summaries", row)
        return self._public(job, row)

    def finish(self, id: str, token: str, markdown: str = "", error: str = "") -> Record:
        row = self.store.record("meeting_summaries", id)
        if row.get("token") != token:
            if row["status"] == "cancelled":
                return self._public(self.store.job(id), row)
            raise ValueError("This summary request is no longer active.")
        return self._end(row, markdown, error)

    def cancel(self, id: str) -> None:
        job = self.store.job(id)
        previous = self._optional("meeting_summaries", id)
        if previous.get("status") != "running" and not job.get("summary_requested"):
            raise ValueError("This summary task has already stopped.")
        row = {key: value for key, value in previous.items()
               if key not in {"token", "target", "error"}}
        row.update(id=id, status="cancelled", updated_at=datetime.now(UTC).isoformat())
        self.store.put("meeting_summaries", row)
        self.store.patch(id, summary_requested=0)

    def dismiss(self, id: str) -> None:
        row = self._optional("meeting_summaries", id)
        if row.get("status") not in {"failed", "cancelled"}:
            raise ValueError("Only a failed or cancelled summary task can be removed.")
        if row.get("path") and Path(row["path"]).is_file():
            self.store.put("meeting_summaries", {**row, "status": "ready", "error": ""})
        else:
            self.store.remove_summary_item("meeting_summaries", id)
        self.store.patch(id, summary_requested=0)

    def set(self, id: str, path: str = "", markdown: str = "") -> Record:
        job = self.store.job(id)
        previous = self._optional("meeting_summaries", id)
        if previous.get("status") == "running":
            raise ValueError("Wait for the current summary to finish.")
        target = self._target(job, path, previous)
        if not markdown:
            self._read(target)
        else:
            target.parent.mkdir(exist_ok=True)
            self._save(target, markdown, target == Path(previous.get("path") or ""))
        row = {
            "id": id, "path": str(target), "status": "ready",
            "updated_at": datetime.now(UTC).isoformat(),
        }
        self.store.put("meeting_summaries", row)
        return self._public(job, row)
