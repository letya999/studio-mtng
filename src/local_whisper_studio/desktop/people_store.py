from __future__ import annotations

import json
import sqlite3

from .database import Database, Record
from .speakers import person_key


class PeopleStore(Database):
    def people(self) -> list[Record]:
        with self.connection() as conn:
            emails: dict[str, list[str]] = {}
            for row in conn.execute("SELECT email, person_id FROM person_emails ORDER BY email"):
                emails.setdefault(row["person_id"], []).append(row["email"])
            return [{**row, "is_self": bool(row["is_self"]), "emails": emails.get(row["id"], [])}
                    for row in conn.execute("SELECT id, name, is_self FROM people ORDER BY name")]

    def person_aliases(self) -> dict[str, str]:
        with self.connection() as conn:
            rows = conn.execute("SELECT alias, person_id FROM person_names")
            return {row["alias"]: row["person_id"] for row in rows}

    @staticmethod
    def _person_id(conn: sqlite3.Connection, key: str) -> str:
        found = conn.execute(
            "SELECT person_id FROM person_names WHERE alias = ?", (key,)
        ).fetchone()
        return found["person_id"] if found else key

    def remember_person(self, name: str, email: str | None = None) -> Record:
        key = person_key(name)
        if not key:
            raise ValueError("Enter a speaker name.")
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            id = self._person_id(conn, key)
            if email and conn.execute("SELECT 1 FROM people WHERE id = ?", (id,)).fetchone():
                raise ValueError("Choose the existing person explicitly to link this email.")
            conn.execute("INSERT OR IGNORE INTO people (id, name) VALUES (?, ?)", (id, name))
            if email:
                self._link_person_email(conn, id, email)
            return dict(conn.execute("SELECT id, name FROM people WHERE id = ?", (id,)).fetchone())

    @staticmethod
    def _link_person_email(
        conn: sqlite3.Connection, id: str, email: str, previous: str | None = None,
    ) -> None:
        owner = conn.execute(
            "SELECT p.id, p.name FROM person_emails e JOIN people p ON e.person_id = p.id "
            "WHERE email = ?",
            (email,),
        ).fetchone()
        if previous is not None and (not owner or owner["id"] != previous):
            raise ValueError("The email owner changed. Refresh People before transferring it.")
        if owner and owner["id"] != id and previous is None:
            raise ValueError(
                f"This email is already linked to {owner['name']}. "
                "Remove it from that profile first."
            )
        conn.execute(
            "INSERT INTO person_emails VALUES (?, ?) ON CONFLICT(email) "
            "DO UPDATE SET person_id = excluded.person_id", (email, id),
        )

    def link_person_email(self, id: str, email: str, previous: str | None = None) -> None:
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute("SELECT 1 FROM people WHERE id = ?", (id,)).fetchone():
                raise ValueError("Choose a person from People.")
            self._link_person_email(conn, id, email, previous)

    def update_person(
        self, id: str, name: str, emails: list[str], is_self: bool | None = None,
        transfers: dict[str, str] | None = None,
    ) -> None:
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            old = conn.execute("SELECT name FROM people WHERE id = ?", (id,)).fetchone()
            if not old:
                raise ValueError("Choose a person from People.")
            key = person_key(name)
            other = self._person_id(conn, key)
            if other != id and conn.execute(
                "SELECT 1 FROM people WHERE id = ?", (other,)
            ).fetchone():
                raise ValueError("A person with this name already exists.")
            conn.executemany("INSERT OR IGNORE INTO person_names VALUES (?, ?)",
                             [(person_key(old["name"]), id), (key, id)])
            conn.execute("UPDATE people SET name = ? WHERE id = ?", (name, id))
            if is_self is True:
                conn.execute("UPDATE people SET is_self = 0 WHERE is_self = 1")
            if is_self is not None:
                conn.execute("UPDATE people SET is_self = ? WHERE id = ?", (is_self, id))
            conn.execute("DELETE FROM person_emails WHERE person_id = ?", (id,))
            for email in emails:
                self._link_person_email(conn, id, email, (transfers or {}).get(email))

    def save_transcript_people(self, id: str, people: set[str], clips: list) -> None:
        with self.connection() as conn:
            conn.execute("DELETE FROM recording_people WHERE job_id = ?", (id,))
            conn.executemany("INSERT INTO recording_people VALUES (?, ?)",
                             [(id, person) for person in people])
            self._save_voice_examples(conn, id, clips)

    def recording_people(self) -> list[tuple[str, str]]:
        with self.connection() as conn:
            rows = conn.execute("SELECT job_id, person_id FROM recording_people")
            return [tuple(row) for row in rows]

    def save_speaker_names(self, id: str, names: Record, overrides: Record) -> None:
        with self.connection() as conn:
            conn.executemany("INSERT OR IGNORE INTO people (id, name) VALUES (?, ?)", [
                (self._person_id(conn, person_key(name)), name)
                for name in {*names.values(), *overrides.values()}
            ])
            self._patch(conn, id, dict(names=names, overrides=overrides, state="ready"))

    @staticmethod
    def _save_voice_examples(conn: sqlite3.Connection, id: str, clips: list) -> None:
        current = {(person, start, end): quality for person, start, end, quality in clips}
        previous = {tuple(row) for row in conn.execute(
            "SELECT person_id, start, end FROM voice_examples WHERE job_id = ?", (id,)
        )}
        conn.executemany(
            "DELETE FROM voice_examples WHERE job_id = ? AND person_id = ? "
            "AND start = ? AND end = ?",
            [(id, *clip) for clip in previous - current.keys()],
        )
        conn.executemany(
            "INSERT INTO voice_examples (job_id, person_id, start, end, quality) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(job_id, person_id, start, end) DO UPDATE SET quality = excluded.quality",
            [(id, *clip, quality) for clip, quality in current.items()],
        )

    def exclude_voice_example(self, id: str, person_id: str, start: float, end: float) -> None:
        with self.connection() as conn:
            clip = conn.execute(
                "SELECT 1 FROM voice_examples WHERE job_id = ? AND person_id = ? "
                "AND start = ? AND end = ?",
                (id, person_id, start, end),
            ).fetchone()
            if not clip:
                raise ValueError("This voice sample has changed. Open the profile again.")
            conn.execute("INSERT OR IGNORE INTO excluded_voice_examples VALUES (?, ?, ?, ?)",
                         (id, person_id, start, end))

    def excluded_voice_examples(self, id: str) -> list[Record]:
        with self.connection() as conn:
            return [dict(row) for row in conn.execute(
                "SELECT person_id, start, end FROM excluded_voice_examples WHERE job_id = ?", (id,)
            )]

    def voice_examples(
        self, *, exclude: str, limit: int, embedded_only: bool = False
    ) -> list[Record]:
        with self.connection() as conn:
            rows = conn.execute("""
                WITH samples AS (
                  SELECT v.*, p.name, row_number() OVER (
                    PARTITION BY v.person_id, v.job_id ORDER BY v.quality DESC, v.start
                  ) AS sample_rank, j.started AS meeting_date
                  FROM voice_examples v
                  JOIN people p ON p.id = v.person_id JOIN jobs j ON j.id = v.job_id
                  WHERE v.job_id != ? AND j.result IS NOT NULL
                    AND (NOT ? OR v.embedding IS NOT NULL) AND NOT EXISTS (
                    SELECT 1 FROM excluded_voice_examples e
                    WHERE e.job_id = v.job_id AND e.person_id = v.person_id
                      AND min(e.end, v.end) - max(e.start, v.start) >= (v.end - v.start) * 0.5
                  )
                ), balanced AS (
                  SELECT *, row_number() OVER (
                    PARTITION BY person_id ORDER BY sample_rank, quality DESC, meeting_date DESC
                  ) AS person_rank FROM samples
                )
                SELECT * FROM balanced WHERE person_rank <= ?
                ORDER BY person_id, person_rank
            """, (exclude, embedded_only, limit)).fetchall()
        return [
            {**row, "embedding": json.loads(row["embedding"]) if row["embedding"] else None}
            for row in rows
        ]

    def voice_example_times(self) -> list[Record]:
        with self.connection() as conn:
            return [dict(row) for row in conn.execute("""
                SELECT v.job_id, v.person_id, v.start, v.end, v.quality,
                    v.embedding IS NOT NULL AS prepared, EXISTS (
                  SELECT 1 FROM excluded_voice_examples e
                  WHERE e.job_id = v.job_id AND e.person_id = v.person_id
                    AND min(e.end, v.end) - max(e.start, v.start) >= (v.end - v.start) * 0.5
                ) AS excluded FROM voice_examples v
                JOIN jobs j ON j.id = v.job_id WHERE j.result IS NOT NULL
                ORDER BY excluded, v.quality DESC, v.start
            """)]

    def cache_voice_example(self, reference: Record, embedding: list[float]) -> None:
        with self.connection() as conn:
            conn.execute(
                "UPDATE voice_examples SET embedding = ? WHERE job_id = ? AND person_id = ? "
                "AND start = ? AND end = ?",
                (
                    json.dumps(embedding, allow_nan=False), reference["job_id"],
                    reference["person_id"], reference["start"], reference["end"],
                ),
            )
