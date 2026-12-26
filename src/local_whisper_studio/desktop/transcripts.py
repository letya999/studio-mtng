from __future__ import annotations

import contextlib
import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from ..storage import transcript_from_dict, write_outputs
from .media_files import (
    media_stem,
    replace_text,
)
from .speakers import (
    clean_email,
    clean_name,
    person_key,
    voice_clips,
)
from .store import Record

if TYPE_CHECKING:
    from .jobs import Jobs


class Transcripts:
    def __init__(self, jobs: Jobs) -> None:
        self.jobs = jobs
        self.store = jobs.store

    def write_speech(self, job_id: str, raw: Record) -> None:
        base = self.jobs.paths.outputs_dir / job_id
        base.mkdir(parents=True, exist_ok=True)
        temp = base / "speech.part"
        temp.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        temp.replace(base / "speech.json")

    def publish(self, job: Record, raw: Record) -> str:
        rendered = transcript_from_dict(raw)
        metadata = rendered.metadata
        edits = metadata.get("line_edits", {})
        people, aliases = self._speaker_directory()
        rendered.metadata = {
            k: v for k, v in rendered.metadata.items()
            if k not in {"speaker_suggestions", "line_edits", "automatic_people",
                         "recognized_people", "speaker_turns", "speaker_examples",
                         "speaker_candidates", "overlapping_lines"}
        }
        rendered.source_path = Path(job["source"]).name
        for index, segment in enumerate(rendered.segments):
            edit = edits.get(str(index), {})
            segment.speaker, _, _ = self._resolved_voice(
                job, segment.speaker, index, edit, metadata, people, aliases,
            )
            if "text" in edit:
                segment.text = edit["text"]
                segment.words = []
        base = self.jobs.paths.outputs_dir / job["id"]
        base.mkdir(parents=True, exist_ok=True)
        stem = job.get("stem") or media_stem(job)
        managed = base / (stem + ".md")
        registered = Path(job["result"]) if job.get("result") else managed
        if registered.suffix.lower() != ".md":
            raise ValueError("The registered transcript is not a Markdown file.")
        external = registered.resolve() != managed.resolve()
        if external and not registered.parent.is_dir():
            raise ValueError("The transcript folder is missing.")
        with tempfile.TemporaryDirectory(dir=base) as draft:
            files = write_outputs(rendered, Path(draft))
            md = (
                files["md"]
                .read_text(encoding="utf-8")
                .replace(
                    "# Transcript\n",
                    f"# {' '.join(job['title'].splitlines())}\n\n{job['started']}\n",
                    1,
                )
            )
            files["md"].write_text(md, encoding="utf-8")
            if external:
                replace_text(registered, md)
            for key, file in files.items():
                name = stem + file.suffix if key in {"md", "txt", "json"} else file.name
                file.replace(base / name)
        return str(registered if external else managed)

    @staticmethod
    def _line_speaker(job: Record, label: str, index: int, edit: Record) -> str:
        if edit.get("unnamed") is True:
            return label
        if "person" in edit:
            return edit["person"]
        if "speaker_id" in edit:
            label = edit["speaker_id"]
            return job["names"].get(label, label)
        return job["overrides"].get(str(index), job["names"].get(label, label))

    def _speaker_directory(self) -> tuple[dict, dict]:
        people = {row["id"]: row for row in self.store.people()}
        return people, self.store.person_aliases()

    @staticmethod
    def _speaker_person(
        label: str, raw_label: str, edit: Record, automatic: str | None,
        people: dict, aliases: dict,
    ) -> Record | None:
        if edit.get("unnamed") is True:
            return None
        key = person_key(label)
        explicit = edit.get("person_id") or (aliases.get(key, key) if label != raw_label else None)
        person = people.get(explicit)
        if person or explicit or edit.get("speaker_id"):
            return person
        return people.get(automatic)

    def _resolved_voice(self, job, raw_label, index, edit, metadata, people, aliases):
        label = self._line_speaker(job, raw_label, index, edit)
        key = str(index)
        automatic = (metadata["recognized_people"].get(key) if "recognized_people" in metadata
                     else metadata.get("automatic_people", {}).get(raw_label))
        person = self._speaker_person(label, raw_label, edit, automatic, people, aliases)
        override = {"speaker_id", "person_id", "person", "unnamed"}.intersection(edit)
        overlap = (key in metadata.get("overlapping_lines", {}) and label == raw_label
                   and not override and key not in job["overrides"]
                   and raw_label not in job["names"])
        return person["name"] if person else "UNKNOWN" if overlap else label, person, overlap

    def contacts(self, job: Record) -> list[Record]:
        contacts = job.get("attendee_contacts", [])
        if job.get("event_key"):
            with contextlib.suppress(ValueError):
                event = self.store.record("events", job["event_key"])
                contacts = event.get("attendee_contacts") or contacts
        found = {}
        for row in contacts:
            with contextlib.suppress(ValueError):
                email = clean_email(row["email"])
                found.setdefault(email, {**row, "email": email})
        for name in job["attendees"]:
            with contextlib.suppress(ValueError):
                email = clean_email(name)
                found.setdefault(email, {"email": email, "name": name})
        return list(found.values())

    def participant_profiles(self, job: Record) -> set[str]:
        emails = {contact["email"] for contact in self.contacts(job)}
        return {person["id"] for person in self.store.people()
                if person["is_self"] or emails.intersection(person["emails"])}

    def link_participant(
        self, id: str, email: str, person_id: str | None = None, create_name: str | None = None,
        previous: str | None = None,
    ) -> Record:
        email = clean_email(email)
        if not any(contact["email"] == email for contact in self.contacts(self.store.job(id))):
            raise ValueError("Choose an email from this meeting.")
        if create_name is not None and person_id is None and previous is None:
            return self.store.remember_person(clean_name(create_name), email)
        if not person_id or create_name is not None:
            raise ValueError("Choose a person from People.")
        self.store.link_person_email(person_id, email, previous)
        return next(person for person in self.store.people() if person["id"] == person_id)

    def index_transcript_people(self, job: Record, raw: Record) -> None:
        people, aliases = self._speaker_directory()
        edits = raw.get("metadata", {}).get("line_edits", {})
        confirmed = {}
        for index, segment in enumerate(raw["segments"]):
            label = segment["speaker"]
            edit = edits.get(str(index), {})
            effective = self._line_speaker(job, label, index, edit)
            person = self._speaker_person(effective, label, edit, None, people, aliases)
            if person:
                confirmed[str(index)] = person["id"]
        audio = self.jobs.paths.recordings_dir / job["id"] / "audio_16k_mono.wav"
        metadata = raw.get("metadata", {})
        clips = voice_clips(
            raw["segments"], {}, confirmed, audio=audio, turns=metadata.get("speaker_turns", []),
            excluded=self.store.excluded_voice_examples(job["id"]),
        ) if audio.is_file() else []
        self.store.save_transcript_people(job["id"], set(confirmed.values()), clips)
        if clips:
            self.jobs.voice_profiles_dirty.set()
            self.jobs.wake.set()

    def transcript(self, id: str) -> Record:
        job = self.store.job(id)
        raw = json.loads(
            (self.jobs.paths.outputs_dir / id / "speech.json").read_text(encoding="utf-8")
        )
        segments = []
        metadata = raw.get("metadata", {})
        edits = metadata.get("line_edits", {})
        people, aliases = self._speaker_directory()
        for index, segment in enumerate(raw["segments"]):
            row = {key: segment[key] for key in ("start", "end", "text", "speaker", "timecode")}
            label = row["speaker"]
            edit = edits.get(str(index), {})
            row["speaker_id"] = label
            row["speaker"], person, overlap = self._resolved_voice(
                job, label, index, edit, metadata, people, aliases,
            )
            if person:
                row["person_id"] = person["id"]
            row["text"] = edit.get("text", row["text"])
            if "speaker_id" in edit:
                row["assigned_speaker_id"] = edit["speaker_id"]
            elif overlap:
                row["assigned_speaker_id"] = "UNKNOWN"
            if edit.get("unnamed") is True:
                row["speaker_unnamed"] = True
            segments.append(row)
        candidates = raw.get("metadata", {}).get("speaker_candidates")
        suggestions = (
            {label: people[id]["name"] for label, id in candidates.items() if id in people}
            if candidates is not None else raw.get("metadata", {}).get("speaker_suggestions", {})
        )
        references = {}
        if candidates:
            for clip in self.store.voice_examples(exclude=id, limit=1, embedded_only=True):
                if clip["person_id"] in candidates.values():
                    references[clip["person_id"]] = {k: clip[k] for k in ("job_id", "start", "end")}
        return {
            "job": job, "segments": segments, "duration": raw["duration"],
            "attendee_contacts": self.contacts(job),
            "speaker_suggestions": suggestions,
            "speaker_profiles": {
                label: {"id": person, "name": people[person]["name"],
                        "reference": references.get(person)}
                for label, person in (candidates or {}).items() if person in people
            },
            "speaker_examples": raw.get("metadata", {}).get("speaker_examples", {}),
            "merged_parts": metadata.get("merged_parts", []),
            "recognizing": self.jobs.inference.recognition_pending(id),
        }

    def edit_transcript_line(
        self, id: str, index: int, start: float, end: float, *,
        text: str | None = None, speaker_id: str | None = None, person: str | None = None,
        person_id: str | None = None, create_name: str | None = None,
        attendee_email: str | None = None, unnamed: bool | None = None,
    ) -> None:
        self.edit_transcript_lines(
            id, [{"index": index, "start": start, "end": end}], text=text,
            speaker_id=speaker_id, person=person, person_id=person_id,
            create_name=create_name, attendee_email=attendee_email, unnamed=unnamed,
        )

    def edit_transcript_lines(
        self, id: str, selection: list, *, text: str | None = None, speaker_id: str | None = None,
        person: str | None = None, person_id: str | None = None,
        create_name: str | None = None, attendee_email: str | None = None,
        unnamed: bool | None = None,
    ) -> None:
        job = self.store.job(id)
        if job["state"] not in {"review", "ready"} or (
            job["diarization_state"] in {"queued", "running"}
            or self.jobs.inference.recognition_pending(id)
        ):
            raise ValueError("Transcript is still processing")
        raw = json.loads(
            (self.jobs.paths.outputs_dir / id / "speech.json").read_text(encoding="utf-8")
        )
        segments = raw["segments"]
        if not isinstance(selection, list) or not selection or len(selection) > len(segments):
            raise ValueError("This transcript changed. Reopen it before editing the line.")
        if any(
            not isinstance(row, dict) or type(index := row.get("index")) is not int
            or not 0 <= index < len(segments)
            or (segments[index]["start"], segments[index]["end"])
            != (row.get("start"), row.get("end"))
            for row in selection
        ):
            raise ValueError("This transcript changed. Reopen it before editing the line.")
        if text is not None and (
            len(selection) != 1 or not isinstance(text, str)
            or not text.strip() or len(text) > 16000 or "\0" in text
        ):
            raise ValueError("Enter between 1 and 16,000 characters of transcript text.")
        if unnamed is not None and unnamed is not True:
            raise ValueError("Choose whether to leave the speaker unnamed.")
        choices = (speaker_id, person, person_id, create_name, attendee_email, unnamed)
        if sum(value is not None for value in choices) > 1:
            raise ValueError("Choose one speaker.")
        if speaker_id is not None and not any(line["speaker"] == speaker_id for line in segments):
            raise ValueError("Choose a speaker from this recording.")
        if person is not None:
            name = clean_name(person)
            people = self.store.people()
            person_id = next((row["id"] for row in people if row["name"] == name), None)
            if not person_id:
                raise ValueError("Choose a person from People.")
        if person_id is not None and not any(row["id"] == person_id for row in self.store.people()):
            raise ValueError("Choose a person from People.")
        if create_name is not None:
            person_id = self.add_person(create_name)["id"]
        if attendee_email is not None:
            email = clean_email(attendee_email)
            contact = next((row for row in self.contacts(job) if row["email"] == email), None)
            if not contact:
                raise ValueError("Choose an email from this meeting.")
            linked = next((row for row in self.store.people() if email in row["emails"]), None)
            profile = linked or self.link_participant(id, email, create_name=contact["name"])
            person_id = profile["id"]
        edits = raw.setdefault("metadata", {}).setdefault("line_edits", {})
        for row in selection:
            edit = edits.setdefault(str(row["index"]), {})
            if text is not None:
                edit["text"] = text.strip()
            if person_id or speaker_id or unnamed:
                for key in ("speaker_id", "person", "person_id", "unnamed"):
                    edit.pop(key, None)
                if unnamed:
                    edit["unnamed"] = True
                elif person_id:
                    edit["person_id"] = person_id
                else:
                    edit["speaker_id"] = speaker_id
        self.publish(job, raw)
        self.write_speech(id, raw)
        if speaker_id or person_id or unnamed:
            self.index_transcript_people(job, raw)

    def name_speakers(self, id: str, names: Record, overrides: Record) -> None:
        content = self.transcript(id)
        job = content["job"]
        state = job["diarization_state"]
        if (job["state"] not in {"review", "ready"} or state in {"queued", "running"}
                or self.jobs.inference.recognition_pending(id)):
            raise ValueError("Transcript is still processing")
        labels = {segment.get("speaker_id", segment["speaker"]) for segment in content["segments"]}
        people = {person["id"]: person["name"] for person in self.store.people()}

        def canonical(value: str) -> str:
            return people.setdefault(person_key(value), value)

        job["names"] = {
            k: canonical(name) for k, v in names.items() if k in labels and (name := clean_name(v))
        }
        job["overrides"] = {
            k: canonical(name)
            for k, v in overrides.items()
            if k.isdecimal() and int(k) < len(content["segments"]) and (name := clean_name(v))
        }
        raw = json.loads(
            (self.jobs.paths.outputs_dir / id / "speech.json").read_text(encoding="utf-8")
        )
        self.publish(job, raw)
        self.store.save_speaker_names(id, job["names"], job["overrides"])
        self.index_transcript_people(job, raw)

    def add_person(self, name: str) -> Record:
        return self.store.remember_person(clean_name(name))

    def people_options(self, jobs: list[Record]) -> list[Record]:
        people, aliases = self._speaker_directory()
        for job in jobs:
            for name in (*job["names"].values(), *job["overrides"].values()):
                key = person_key(name)
                id = aliases.get(key, key)
                people.setdefault(id, {"id": id, "name": name, "emails": []})
        return sorted(people.values(), key=lambda row: person_key(row["name"]))

    def people(self) -> list[Record]:
        jobs = self.store.jobs()
        people = {row["id"]: {**row, "recordings": []} for row in self.people_options(jobs)}
        aliases = self.store.person_aliases()
        assigned: dict[str, set[str]] = {}
        for job_id, person_id in self.store.recording_people():
            assigned.setdefault(job_id, set()).add(person_id)
        emails = {email: person["id"] for person in people.values() for email in person["emails"]}
        events = {event["id"]: event["title"] for event in self.store.records("events")}
        examples = {}
        for row in self.store.voice_example_times():
            examples.setdefault((row["person_id"], row["job_id"]), []).append({
                "start": row["start"], "end": row["end"], "excluded": bool(row["excluded"]),
                "prepared": bool(row["prepared"]), "quality": row["quality"],
            })
        for job in jobs:
            if not job["result"]:
                continue
            labels = (*job["names"].values(), *job["overrides"].values())
            ids = {aliases.get(key, key) for key in map(person_key, labels)}
            ids.update(assigned.get(job["id"], set()))
            ids.update(emails[row["email"]] for row in self.contacts(job) if row["email"] in emails)
            for key in ids & people.keys():
                person = people[key]
                person["recordings"].append({
                    "id": job["id"], "title": job["title"], "started": job["started"],
                    "meeting": events.get(job["event_key"]),
                    "examples": examples.get((key, job["id"]), []),
                })
        return list(people.values())

    def update_person(
        self, id: str, name: str, emails: list[str], is_self: bool | None = None,
        transfers: dict[str, str] | None = None,
    ) -> Record:
        name = clean_name(name)
        if not name or not isinstance(emails, list) or len(emails) > 20:
            raise ValueError("Enter a name and up to 20 email addresses.")
        before = next((person for person in self.store.people() if person["id"] == id), None)
        if not before:
            raise ValueError("Choose a person from People.")
        addresses = sorted({clean_email(email) for email in emails})
        if is_self is not None and type(is_self) is not bool:
            raise ValueError("Choose whether this is your profile.")
        if transfers is not None and (
            not isinstance(transfers, dict) or not transfers.keys() <= set(addresses)
            or any(not isinstance(owner, str) or not owner for owner in transfers.values())
        ):
            raise ValueError("Confirm each email transfer before saving.")
        self.store.update_person(id, name, addresses, is_self, transfers)
        if name != before["name"]:
            aliases = self.store.person_aliases()
            for job in self.store.jobs():
                speech = self.jobs.paths.outputs_dir / job["id"] / "speech.json"
                if job["state"] not in {"ready", "review"} or not job["result"]:
                    continue
                if not speech.is_file():
                    continue
                raw = json.loads(speech.read_text(encoding="utf-8"))
                metadata = raw.get("metadata", {})
                names = [*job["names"].values(), *job["overrides"].values()]
                edits = metadata.get("line_edits", {}).values()
                names.extend(edit["person"] for edit in edits if "person" in edit)
                explicit = {edit.get("person_id") for edit in edits}
                explicit.update(metadata.get("automatic_people", {}).values())
                explicit.update(metadata.get("recognized_people", {}).values())
                legacy = {aliases.get(key, key) for key in map(person_key, names)}
                if id in explicit or id in legacy:
                    self.publish(job, raw)
        return next(person for person in self.store.people() if person["id"] == id)
