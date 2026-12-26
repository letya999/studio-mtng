from __future__ import annotations

import json
from datetime import UTC, datetime

from .calendar_store import CalendarStore
from .database import Record as Record
from .job_store import JobStore
from .job_store import pid_alive as pid_alive
from .people_store import PeopleStore

_SUMMARY_TABLES = {"summary_prompts", "summary_agents", "meeting_summaries"}


class Store(JobStore, CalendarStore, PeopleStore):
    def settings(self) -> Record:
        with self.connection() as conn:
            rows = conn.execute("SELECT key, value FROM settings").fetchall()
        return {row["key"]: json.loads(row["value"]) for row in rows}

    def event_tags(self) -> dict[str, list[str]]:
        with self.connection() as conn:
            return {
                row["id"]: json.loads(row["data"])
                for row in conn.execute("SELECT id, data FROM event_tags")
            }

    def tag_catalog(self) -> list[str]:
        with self.connection() as conn:
            rows = conn.execute("SELECT name FROM tag_catalog ORDER BY key")
            return [row["name"] for row in rows]

    def set_event_tags(self, id: str, tags: list[str]) -> list[str]:
        with self.connection() as conn:
            catalog = self._remember_tags(conn, tags)
            tags = [catalog[tag.casefold()] for tag in tags]
            if tags:
                conn.execute(
                    "INSERT OR REPLACE INTO event_tags VALUES (?, ?)", (id, json.dumps(tags))
                )
            else:
                conn.execute("DELETE FROM event_tags WHERE id = ?", (id,))
            return tags

    def recording_tags(self) -> dict[str, list[str]]:
        with self.connection() as conn:
            return {
                row["id"]: json.loads(row["data"])
                for row in conn.execute("SELECT id, data FROM recording_tags")
            }

    def set_recording_tags(self, id: str, tags: list[str]) -> list[str]:
        with self.connection() as conn:
            catalog = self._remember_tags(conn, tags)
            tags = [catalog[tag.casefold()] for tag in tags]
            # An empty selection overrides inherited calendar tags across restarts.
            conn.execute(
                "INSERT OR REPLACE INTO recording_tags VALUES (?, ?)", (id, json.dumps(tags))
            )
            return tags

    def tag_colors(self) -> Record:
        with self.connection() as conn:
            rows = conn.execute("SELECT tag, color FROM tag_colors")
            return {row["tag"]: row["color"] for row in rows}

    def set_tag_color(self, tag: str, color: str) -> None:
        with self.connection() as conn:
            conn.execute("INSERT OR REPLACE INTO tag_colors VALUES (?, ?)", (tag.casefold(), color))

    def copy_event_tags_to_recording(self, id: str, event_key: str) -> None:
        with self.connection() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO recording_tags (id, data) "
                "SELECT ?, data FROM event_tags WHERE id = ?",
                (id, event_key),
            )

    def rename_recording_tag(self, old: str, new: str) -> int | None:
        changed = 0
        old_key, new_key = old.casefold(), new.casefold()
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute("SELECT 1 FROM tag_catalog WHERE key = ?", (old_key,)).fetchone():
                return None
            if old_key != new_key and conn.execute(
                "SELECT 1 FROM tag_catalog WHERE key = ?", (new_key,)
            ).fetchone():
                raise ValueError("A tag with this name already exists.")
            for table in ("recording_tags", "event_tags"):
                rows = conn.execute(f"SELECT id, data FROM {table}").fetchall()
                for row in rows:
                    tags = json.loads(row["data"])
                    if not any(tag.casefold() == old.casefold() for tag in tags):
                        continue
                    merged = []
                    seen = set()
                    for tag in tags:
                        value = new if tag.casefold() == old.casefold() else tag
                        key = value.casefold()
                        if key not in seen:
                            seen.add(key)
                            merged.append(value)
                    conn.execute(
                        f"INSERT OR REPLACE INTO {table} VALUES (?, ?)",
                        (row["id"], json.dumps(merged, ensure_ascii=False)),
                    )
                    if table == "recording_tags":
                        changed += 1
            conn.execute(
                "UPDATE tag_catalog SET key = ?, name = ? WHERE key = ?", (new_key, new, old_key)
            )
            if old_key != new_key:
                conn.execute(
                    "INSERT OR IGNORE INTO tag_colors "
                    "SELECT ?, color FROM tag_colors WHERE tag = ?",
                    (new_key, old_key),
                )
                conn.execute("DELETE FROM tag_colors WHERE tag = ?", (old_key,))
        return changed

    def remove_transcript(self, job: Record, keep_recording: bool) -> None:
        with self.connection() as conn:
            has_summary = conn.execute(
                "SELECT 1 FROM meeting_summaries WHERE id = ?", (job["id"],)
            ).fetchone()
            if keep_recording or has_summary:
                changed = self._patch(
                    conn, job["id"], dict(state="inbox", result=None, names={}, overrides={},
                    stage=None, progress=0, audio_processed=0, error=None), expected=job["state"],
                )
            else:
                changed = conn.execute(
                    "DELETE FROM jobs WHERE id = ? AND state = ?", (job["id"], job["state"])
                ).rowcount
                if changed:
                    conn.execute("DELETE FROM recording_tags WHERE id = ?", (job["id"],))
            if not changed:
                raise ValueError("The transcript changed. Refresh the library and try again.")
            conn.execute("DELETE FROM voice_examples WHERE job_id = ?", (job["id"],))
            conn.execute("DELETE FROM excluded_voice_examples WHERE job_id = ?", (job["id"],))
            conn.execute("DELETE FROM recording_people WHERE job_id = ?", (job["id"],))
            conn.execute(
                "DELETE FROM uploads WHERE json_extract(data, '$.job') = ? "
                "AND json_extract(data, '$.kind') = 'transcript'", (job["id"],),
            )

    def save_settings(self, values: Record) -> None:
        with self.connection() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO settings VALUES (?, ?)",
                [(key, json.dumps(value, ensure_ascii=False)) for key, value in values.items()],
            )

    def records(self, table: str) -> list[Record]:
        collections = {"accounts", "calendars", "events", "destinations", "uploads"}
        if table not in collections | _SUMMARY_TABLES:
            raise ValueError("Unknown collection")
        with self.connection() as conn:
            rows = conn.execute(f"SELECT data FROM {table}").fetchall()
        return [json.loads(row["data"]) for row in rows]

    def record(self, table: str, key: str) -> Record:
        if table not in {
            "accounts", "events", "destinations", "uploads", "meeting_files", "meeting_panels"
        } | _SUMMARY_TABLES:
            raise ValueError("Unknown collection")
        with self.connection() as conn:
            row = conn.execute(f"SELECT data FROM {table} WHERE id = ?", (key,)).fetchone()
        if row is None:
            raise ValueError("Item not found")
        return json.loads(row["data"])

    def put(self, table: str, data: Record) -> None:
        if table not in {
            "accounts", "destinations", "uploads", "meeting_files", "meeting_panels",
            *_SUMMARY_TABLES,
        }:
            raise ValueError("Unknown collection")
        with self.connection() as conn:
            conn.execute(
                f"INSERT OR REPLACE INTO {table} VALUES (?, ?)",
                (
                    data["id"],
                    json.dumps(data, ensure_ascii=False),
                ),
            )

    def remove_meeting_file(self, id: str) -> None:
        with self.connection() as conn:
            conn.execute("DELETE FROM meeting_files WHERE id = ?", (id,))

    def prompt_versions(self, id: str, *, latest: bool = False) -> list[Record]:
        with self.connection() as conn:
            return [dict(row) for row in conn.execute(
                "SELECT version, name, body, created_at FROM prompt_versions "
                "WHERE prompt_id = ? ORDER BY version DESC LIMIT ?", (id, 1 if latest else -1),
            )]

    def save_prompt_revision(self, item: Record, body: str) -> Record:
        metadata = {key: item[key] for key in ("id", "name", "filename")}
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            prior = conn.execute(
                "SELECT version, name, body FROM prompt_versions WHERE prompt_id = ? "
                "ORDER BY version DESC LIMIT 1", (item["id"],),
            ).fetchone()
            version = prior["version"] if prior else 0
            if not prior or (prior["name"], prior["body"]) != (item["name"], body):
                version += 1
                conn.execute(
                    "INSERT INTO prompt_versions VALUES (?, ?, ?, ?, ?)",
                    (item["id"], version, item["name"], body, datetime.now(UTC).isoformat()),
                )
            conn.execute(
                "INSERT INTO summary_prompts VALUES (?, ?) ON CONFLICT(id) DO UPDATE "
                "SET data = excluded.data WHERE summary_prompts.data != excluded.data",
                (item["id"], json.dumps(metadata, ensure_ascii=False)),
            )
        return {**metadata, "version": version, "body": body, "builtin": item["id"] == "meeting"}

    def delete_job(self, job: Record) -> None:
        with self.connection() as conn:
            changed = conn.execute(
                "DELETE FROM jobs WHERE id = ? AND state = ?", (job["id"], job["state"])
            ).rowcount
            if not changed:
                raise ValueError("The task changed. Refresh and try again.")
            conn.execute(
                "DELETE FROM uploads WHERE json_extract(data, '$.job') = ?", (job["id"],)
            )
            conn.execute("DELETE FROM meeting_summaries WHERE id = ?", (job["id"],))
            conn.execute("DELETE FROM recording_tags WHERE id = ?", (job["id"],))
            conn.execute("DELETE FROM voice_examples WHERE job_id = ?", (job["id"],))
            conn.execute("DELETE FROM excluded_voice_examples WHERE job_id = ?", (job["id"],))
            conn.execute("DELETE FROM recording_people WHERE job_id = ?", (job["id"],))

    def remove_summary_item(self, table: str, key: str) -> None:
        queries = {
            "summary_agents": "DELETE FROM summary_agents WHERE id = ?",
            "summary_prompts": "DELETE FROM summary_prompts WHERE id = ?",
            "meeting_summaries": "DELETE FROM meeting_summaries WHERE id = ?",
        }
        if table not in queries:
            raise ValueError("Unknown collection")
        with self.connection() as conn:
            conn.execute(queries[table], (key,))

    def update_material_paths(self, id: str, paths: Record, summary: Record | None) -> None:
        with self.connection() as conn:
            if paths:
                self._patch(conn, id, paths)
            if summary:
                conn.execute("UPDATE meeting_summaries SET data = ? WHERE id = ?",
                             (json.dumps(summary, ensure_ascii=False), id))
