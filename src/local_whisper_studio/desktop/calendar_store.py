from __future__ import annotations

import json
from datetime import UTC, datetime

from .database import Database, Record


class CalendarStore(Database):
    def sync_calendars(
        self, account: str, calendars: list[Record], *, require_account: bool = False
    ) -> bool:
        with self.connection() as conn:
            updated = conn.execute(
                "UPDATE accounts SET data = json_remove(data, '$.sync_error') WHERE id = ? "
                "AND (? = 0 OR NOT EXISTS (SELECT 1 FROM disconnected_calendars "
                "WHERE account = accounts.id AND calendar = ''))",
                (account, require_account),
            )
            if require_account and not updated.rowcount:
                return False
            previous = {
                row["id"]: json.loads(row["data"])
                for row in conn.execute(
                    "DELETE FROM calendars WHERE account = ? RETURNING id, data", (account,)
                )
            }
            removed = {row["calendar"] for row in conn.execute(
                "SELECT calendar FROM disconnected_calendars WHERE account = ? AND removed",
                (account,),
            )}
            conn.executemany(
                "INSERT INTO calendars VALUES (?, ?, ?)",
                [
                    (account, row["id"], json.dumps({**previous.get(row["id"], {}), **row}))
                    for row in calendars if "" not in removed and row["id"] not in removed
                ],
            )
        return True

    def require_google_sign_in(self, account: str) -> None:
        with self.connection() as conn:
            conn.execute(
                "UPDATE accounts SET data = json_set(data, '$.needs_sign_in', json('true')) "
                "WHERE id = ?",
                (account,),
            )

    def calendar_sync_error(self, account: str, reason: str, calendar: str | None = None) -> None:
        with self.connection() as conn:
            if calendar is None:
                conn.execute(
                    "UPDATE accounts SET data = json_set(data, '$.sync_error', ?) WHERE id = ?",
                    (reason, account),
                )
            conn.execute(
                "UPDATE calendars SET data = json_set(data, '$.sync_error', ?) "
                "WHERE account = ? AND (? IS NULL OR id = ?)",
                (reason, account, calendar, calendar),
            )

    def disconnected_calendars(self) -> set[tuple[str, str]]:
        with self.connection() as conn:
            return {tuple(row) for row in conn.execute(
                "SELECT account, calendar FROM disconnected_calendars"
            )}

    def removed_calendars(self) -> set[tuple[str, str]]:
        with self.connection() as conn:
            return {tuple(row) for row in conn.execute(
                "SELECT account, calendar FROM disconnected_calendars WHERE removed"
            )}

    def set_calendar_connected(self, account: str, calendar: str, connected: bool) -> None:
        with self.connection() as conn:
            if connected:
                conn.execute(
                    "DELETE FROM disconnected_calendars WHERE account = ? AND calendar = ? "
                    "AND NOT removed",
                    (account, calendar),
                )
            else:
                conn.execute(
                    "INSERT OR IGNORE INTO disconnected_calendars (account, calendar) "
                    "VALUES (?, ?)",
                    (account, calendar),
                )

    def remove_calendar_connection(self, account: str, calendar: str) -> None:
        with self.connection() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO disconnected_calendars (account, calendar, removed) "
                "VALUES (?, ?, 1)",
                (account, calendar),
            )
            conn.execute(
                "DELETE FROM calendars WHERE account = ? AND (? = '' OR id = ?)",
                (account, calendar, calendar),
            )

    def reconnect_calendar_account(self, account: str, *, add: bool) -> None:
        with self.connection() as conn:
            conn.execute(
                "DELETE FROM disconnected_calendars WHERE account = ? "
                "AND ((calendar = '' AND NOT removed) OR (? AND removed))",
                (account, add),
            )

    def sync_events(
        self, account: str, calendar: str, start: str, end: str, events: list[Record],
        *, require_calendar: bool = False,
    ) -> None:
        with self.connection() as conn:
            updated = conn.execute(
                "UPDATE calendars SET data = json_set(json_remove(data, '$.sync_error'), "
                "'$.last_synced_at', ?, '$.sync_event_count', ?) WHERE account = ? AND id = ? "
                "AND (? = 0 OR NOT EXISTS (SELECT 1 FROM disconnected_calendars "
                "WHERE account = calendars.account AND calendar IN ('', calendars.id)))",
                (datetime.now(UTC).isoformat(), len(events), account, calendar, require_calendar),
            )
            if require_calendar and not updated.rowcount:
                return
            conn.execute(
                """
                DELETE FROM events WHERE account = ? AND calendar = ? AND start < ? AND end > ?
            """,
                (account, calendar, end, start),
            )
            conn.executemany(
                "INSERT OR REPLACE INTO events VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (
                        account,
                        calendar,
                        row["id"],
                        row["start"],
                        row["end"],
                        json.dumps(row, ensure_ascii=False),
                    )
                    for row in events
                ],
            )

    def remove_account(self, account: str) -> None:
        with self.connection() as conn:
            conn.execute("DELETE FROM accounts WHERE id = ?", (account,))
            conn.execute("DELETE FROM calendars WHERE account = ?", (account,))
            conn.execute("DELETE FROM events WHERE account = ?", (account,))
            conn.execute("DELETE FROM disconnected_calendars WHERE account = ?", (account,))
            for row in conn.execute("SELECT id, data FROM destinations").fetchall():
                if json.loads(row["data"]).get("account") == account:
                    conn.execute("DELETE FROM destinations WHERE id = ?", (row["id"],))

    def calendar_links(self) -> dict[str, str]:
        with self.connection() as conn:
            return dict(conn.execute("SELECT copy, original FROM calendar_links").fetchall())

    def link_calendar_copy(self, copy: str, original: str) -> None:
        with self.connection() as conn:
            conn.execute("INSERT OR IGNORE INTO calendar_links VALUES (?, ?)", (copy, original))

    def save_calendar_event(self, event: Record, original: str = "") -> None:
        with self.connection() as conn:
            conn.execute("INSERT OR REPLACE INTO events VALUES (?, ?, ?, ?, ?, ?)", (
                event["account"], event["calendar"], event["id"],
                event["start"], event["end"], json.dumps(event, ensure_ascii=False),
            ))
            if original:
                conn.execute("INSERT OR IGNORE INTO calendar_links VALUES (?, ?)", (
                    event["id"], original,
                ))

    def remove_calendar_event(self, id: str, replacement: str = "") -> None:
        with self.connection() as conn:
            if replacement:
                conn.execute("UPDATE jobs SET event_key = ? WHERE event_key = ?", (replacement, id))
            conn.execute("DELETE FROM events WHERE id = ?", (id,))
