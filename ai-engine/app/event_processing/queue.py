"""Persistent local event queue (SQLite) — survives network outages and engine restarts.

Each event is stored with its unique event_id (the backend is idempotent on it), so a
retry after an ambiguous failure can never create a duplicate. Events the backend rejects
permanently are moved to a dead-letter state instead of being retried forever.
"""

import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

LOW_PRIORITY = ("PERSON_DETECTED", "MOVEMENT_DETECTED")


@dataclass
class QueuedEvent:
    row_id: int
    event_id: str
    payload: dict
    evidence: bytes | None
    attempts: int


class EventQueue:
    def __init__(self, path: Path | str, max_events: int = 100_000):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.max_events = max_events
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS events (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   event_id TEXT UNIQUE NOT NULL,
                   event_type TEXT NOT NULL,
                   payload TEXT NOT NULL,
                   evidence BLOB,
                   status TEXT NOT NULL DEFAULT 'pending',
                   attempts INTEGER NOT NULL DEFAULT 0,
                   next_attempt_at REAL NOT NULL DEFAULT 0,
                   last_error TEXT,
                   created_at REAL NOT NULL)"""
        )
        self._conn.execute("CREATE INDEX IF NOT EXISTS ix_events_due ON events(status, next_attempt_at, id)")
        self.wakeup = threading.Event()

    def put(self, payload: dict, evidence: bytes | None = None) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO events(event_id, event_type, payload, evidence, created_at) VALUES (?,?,?,?,?)",
                (payload["event_id"], payload["event_type"], json.dumps(payload), evidence, time.time()),
            )
            self._enforce_limit()
        self.wakeup.set()

    def _enforce_limit(self) -> None:
        (count,) = self._conn.execute("SELECT COUNT(*) FROM events WHERE status='pending'").fetchone()
        excess = count - self.max_events
        if excess <= 0:
            return
        # Drop low-value events first, then the oldest.
        placeholders = ",".join("?" * len(LOW_PRIORITY))
        self._conn.execute(
            f"DELETE FROM events WHERE id IN (SELECT id FROM events WHERE status='pending' AND event_type IN "
            f"({placeholders}) ORDER BY id LIMIT ?)", (*LOW_PRIORITY, excess))
        (count,) = self._conn.execute("SELECT COUNT(*) FROM events WHERE status='pending'").fetchone()
        if count > self.max_events:
            self._conn.execute("DELETE FROM events WHERE id IN (SELECT id FROM events WHERE status='pending' "
                               "ORDER BY id LIMIT ?)", (count - self.max_events,))

    def due(self, limit: int, now: float | None = None) -> list[QueuedEvent]:
        now = time.time() if now is None else now
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, event_id, payload, evidence, attempts FROM events "
                "WHERE status='pending' AND next_attempt_at <= ? ORDER BY id LIMIT ?", (now, limit)).fetchall()
        return [QueuedEvent(r[0], r[1], json.loads(r[2]), r[3], r[4]) for r in rows]

    def next_due_in(self) -> float | None:
        with self._lock:
            row = self._conn.execute("SELECT MIN(next_attempt_at) FROM events WHERE status='pending'").fetchone()
        return None if row[0] is None else max(0.0, row[0] - time.time())

    def delete(self, row_ids: list[int]) -> None:
        if row_ids:
            with self._lock:
                self._conn.executemany("DELETE FROM events WHERE id=?", [(i,) for i in row_ids])

    def update_payload(self, row_id: int, payload: dict, drop_evidence: bool = True) -> None:
        with self._lock:
            self._conn.execute("UPDATE events SET payload=?, evidence=CASE WHEN ? THEN NULL ELSE evidence END "
                               "WHERE id=?", (json.dumps(payload), int(drop_evidence), row_id))

    def retry_later(self, row_ids: list[int], delay: float, error: str) -> None:
        with self._lock:
            self._conn.executemany(
                "UPDATE events SET attempts=attempts+1, next_attempt_at=?, last_error=? WHERE id=?",
                [(time.time() + delay, error[:500], i) for i in row_ids])

    def dead_letter(self, row_id: int, error: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE events SET status='dead', evidence=NULL, last_error=? WHERE id=?",
                               (error[:500], row_id))

    def purge_dead(self, older_than_days: int) -> int:
        with self._lock:
            cur = self._conn.execute("DELETE FROM events WHERE status='dead' AND created_at < ?",
                                     (time.time() - older_than_days * 86400,))
            return cur.rowcount

    def stats(self) -> dict:
        with self._lock:
            rows = dict(self._conn.execute("SELECT status, COUNT(*) FROM events GROUP BY status").fetchall())
            oldest = self._conn.execute("SELECT MIN(created_at) FROM events WHERE status='pending'").fetchone()[0]
        return {"pending": rows.get("pending", 0), "dead": rows.get("dead", 0),
                "oldest_pending_age_seconds": round(time.time() - oldest, 1) if oldest else None}

    def dead_letters(self, limit: int = 50) -> list[dict]:
        with self._lock:
            rows = self._conn.execute("SELECT event_id, event_type, last_error, attempts FROM events "
                                      "WHERE status='dead' ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [{"event_id": r[0], "event_type": r[1], "error": r[2], "attempts": r[3]} for r in rows]

    def close(self) -> None:
        with self._lock:
            self._conn.close()
