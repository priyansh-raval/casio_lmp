"""SQLite manifest: the durable record of every unit of work and its status.

Units are idempotent: (kind, key) is unique, seeding uses INSERT OR IGNORE, and a unit is only marked
complete after its output file has been atomically written. WAL mode is avoided because SQLite's WAL does
not work on network filesystems (cluster home/group storage is usually NFS).
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

PENDING, RUNNING, COMPLETE, NO_DATA, FAILED, FAILED_PERMANENT = (
    "pending", "running", "complete", "no_data", "failed", "failed_permanent")
DONE_STATES = (COMPLETE, NO_DATA, FAILED_PERMANENT)

SCHEMA = """
CREATE TABLE IF NOT EXISTS units (
    kind TEXT NOT NULL,          -- lmp | load | atlas | pricemap
    key TEXT NOT NULL,           -- e.g. 2016-01-01, ACTUAL:2016-01, ATL_LDF:2016-01
    period_start TEXT NOT NULL,  -- ISO date
    period_end TEXT NOT NULL,    -- ISO date (inclusive)
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    source TEXT,
    last_error TEXT,
    rows INTEGER,
    out_path TEXT,
    raw_path TEXT,
    remote_key TEXT,
    remote_size INTEGER,
    remote_last_modified TEXT,
    stats TEXT,
    updated_at TEXT,
    PRIMARY KEY (kind, key)
);
CREATE INDEX IF NOT EXISTS units_status ON units(kind, status);
"""

# Order in which unit kinds are processed: small, at-risk OASIS data first, then prices.
KIND_ORDER = ("pricemap", "atlas", "load", "lmp")


@dataclass
class Unit:
    kind: str
    key: str
    period_start: str
    period_end: str
    status: str
    attempts: int
    remote_last_modified: str | None = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Manifest:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.conn = sqlite3.connect(path, timeout=60, isolation_level=None)
        self.conn.execute("PRAGMA journal_mode=DELETE")
        self.conn.execute("PRAGMA synchronous=FULL")
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    @contextmanager
    def tx(self):
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield self.conn
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise

    # ---- seeding & recovery ----------------------------------------------------------
    def seed(self, units: list[tuple[str, str, str, str]]) -> int:
        """Insert (kind, key, period_start, period_end) rows that do not exist yet. Returns rows added."""
        with self.tx() as c:
            before = c.total_changes
            c.executemany(
                "INSERT OR IGNORE INTO units(kind, key, period_start, period_end, updated_at) "
                "VALUES (?, ?, ?, ?, ?)", [(*u, _now()) for u in units])
            return c.total_changes - before

    def recover(self) -> int:
        """Units left 'running' by a killed process go back to pending."""
        with self.tx() as c:
            cur = c.execute("UPDATE units SET status=?, updated_at=? WHERE status=?", (PENDING, _now(), RUNNING))
            return cur.rowcount

    # ---- queries ----------------------------------------------------------------------
    def todo(self, kind: str, max_unit_attempts: int, start: str, end: str) -> list[Unit]:
        rows = self.conn.execute(
            "SELECT kind, key, period_start, period_end, status, attempts, remote_last_modified FROM units "
            "WHERE kind=? AND period_start>=? AND period_end<=? AND "
            "(status=? OR (status=? AND attempts<?)) ORDER BY period_start, key",
            (kind, start, end, PENDING, FAILED, max_unit_attempts)).fetchall()
        return [Unit(*r) for r in rows]

    def get(self, kind: str, key: str) -> dict | None:
        cur = self.conn.execute("SELECT * FROM units WHERE kind=? AND key=?", (kind, key))
        row = cur.fetchone()
        if row is None:
            return None
        return dict(zip([d[0] for d in cur.description], row))

    def counts(self) -> dict[str, dict[str, int]]:
        out: dict[str, dict[str, int]] = {}
        for kind, status, n in self.conn.execute(
                "SELECT kind, status, COUNT(*) FROM units GROUP BY kind, status ORDER BY kind, status"):
            out.setdefault(kind, {})[status] = n
        return out

    def remaining(self, start: str, end: str) -> int:
        """Units in the date range not yet in a final state."""
        q = ("SELECT COUNT(*) FROM units WHERE period_start>=? AND period_end<=? AND status NOT IN (?,?,?)")
        return self.conn.execute(q, (start, end, *DONE_STATES)).fetchone()[0]

    def completed_lmp_remote(self) -> dict[str, str | None]:
        return dict(self.conn.execute(
            "SELECT key, remote_last_modified FROM units WHERE kind='lmp' AND status=? AND source='s3'",
            (COMPLETE,)).fetchall())

    # ---- transitions --------------------------------------------------------------------
    def mark_running(self, kind: str, key: str) -> None:
        with self.tx() as c:
            c.execute("UPDATE units SET status=?, attempts=attempts+1, updated_at=? WHERE kind=? AND key=?",
                      (RUNNING, _now(), kind, key))

    def mark_done(self, kind: str, key: str, status: str, *, source: str | None = None, rows: int | None = None,
                  out_path: str | None = None, raw_path: str | None = None, remote_key: str | None = None,
                  remote_size: int | None = None, remote_last_modified: str | None = None,
                  stats: dict | None = None) -> None:
        with self.tx() as c:
            c.execute(
                "UPDATE units SET status=?, source=?, rows=?, out_path=?, raw_path=?, remote_key=?, remote_size=?, "
                "remote_last_modified=?, stats=?, last_error=NULL, updated_at=? WHERE kind=? AND key=?",
                (status, source, rows, out_path, raw_path, remote_key, remote_size, remote_last_modified,
                 json.dumps(stats, default=str) if stats else None, _now(), kind, key))

    def mark_failed(self, kind: str, key: str, error: str, max_unit_attempts: int, permanent: bool = False) -> str:
        with self.tx() as c:
            attempts = c.execute("SELECT attempts FROM units WHERE kind=? AND key=?", (kind, key)).fetchone()[0]
            status = FAILED_PERMANENT if (permanent or attempts >= max_unit_attempts) else FAILED
            c.execute("UPDATE units SET status=?, last_error=?, updated_at=? WHERE kind=? AND key=?",
                      (status, error[:2000], _now(), kind, key))
        return status

    def defer(self, kind: str, key: str, reason: str) -> None:
        """Put a unit back to pending without counting the attempt (its prerequisite is temporarily missing)."""
        with self.tx() as c:
            c.execute("UPDATE units SET status=?, attempts=MAX(attempts-1, 0), last_error=?, updated_at=? "
                      "WHERE kind=? AND key=?", (PENDING, reason[:2000], _now(), kind, key))

    def reset_pending(self, kind: str, key: str, reason: str) -> None:
        with self.tx() as c:
            c.execute("UPDATE units SET status=?, attempts=0, last_error=?, updated_at=? WHERE kind=? AND key=?",
                      (PENDING, reason, _now(), kind, key))

    def failures(self, limit: int = 50) -> list[tuple]:
        return self.conn.execute(
            "SELECT kind, key, status, attempts, last_error FROM units WHERE status IN (?, ?) "
            "ORDER BY kind, key LIMIT ?", (FAILED, FAILED_PERMANENT, limit)).fetchall()
