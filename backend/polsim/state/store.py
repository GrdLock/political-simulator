"""SQLite persistence, one file per run: RUNS/<run_id>/run.sqlite (WAL).

Crash-safety contract: everything a month produces (events, metric history, meta, and a snapshot when one is due) is
written in ONE transaction. A snapshot therefore always agrees with the events up to `last_event_id`. On load the run
resumes from its latest snapshot and anything after it (events, metric rows) is truncated, so no decision is lost,
repeated or duplicated. LLM call records are cost accounting, not state, and are never truncated.
"""

import json
import re
import sqlite3
import threading
import zlib
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic_core import to_json

from ..contracts.api import SeriesPayload
from ..contracts.common import COUNTRIES, CountryId
from ..contracts.events import LLMCallRecord, SimEvent

RUN_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
DB_NAME = "run.sqlite"
KEEP_SNAPSHOTS = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY, month INTEGER NOT NULL, ts_sim TEXT NOT NULL, ts_real TEXT NOT NULL,
  country TEXT, type TEXT NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS metric_history(
  month INTEGER NOT NULL, country TEXT NOT NULL, json TEXT NOT NULL, PRIMARY KEY(month, country));
CREATE TABLE IF NOT EXISTS snapshots(
  month INTEGER PRIMARY KEY, last_event_id INTEGER NOT NULL, world BLOB NOT NULL, signals TEXT NOT NULL,
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS frames(
  month INTEGER NOT NULL, country TEXT NOT NULL, blob BLOB NOT NULL, PRIMARY KEY(month, country));
CREATE TABLE IF NOT EXISTS llm_calls(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts_real TEXT, month INTEGER, country TEXT, purpose TEXT, provider TEXT,
  model TEXT, input_tokens INTEGER, cached_input_tokens INTEGER, output_tokens INTEGER, latency_ms INTEGER,
  usd_equivalent REAL, ok INTEGER, attempts INTEGER, used_fallback INTEGER, error TEXT);
"""


def valid_run_id(run_id: str) -> bool:
    return bool(RUN_ID_RE.fullmatch(run_id))


def run_dir(runs_dir: Path, run_id: str) -> Path:
    """Directory of a run; rejects anything that could escape `runs_dir`."""
    if not valid_run_id(run_id):
        raise ValueError(f"invalid run id: {run_id!r}")
    return runs_dir / run_id


@dataclass
class SnapshotData:
    month: int
    last_event_id: int
    world_json: str
    frames: dict[str, bytes]
    signals_json: str


@dataclass
class Batch:
    """Everything one transaction writes."""

    events: list[SimEvent] = field(default_factory=list)
    metrics: list[tuple[int, str, dict[str, float]]] = field(default_factory=list)
    llm_calls: list[LLMCallRecord] = field(default_factory=list)
    meta: dict[str, str] = field(default_factory=dict)
    snapshot: SnapshotData | None = None


class RunStore:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.executescript(SCHEMA)

    # ------------------------------------------------------------ writes
    def commit(self, batch: Batch) -> None:
        with self._lock:
            db = self._db
            db.execute("BEGIN IMMEDIATE")
            try:
                self._write(batch)
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise

    def _write(self, b: Batch) -> None:
        db = self._db
        db.executemany(
            "INSERT INTO events(id, month, ts_sim, ts_real, country, type, payload) VALUES(?,?,?,?,?,?,?)",
            [
                (e.id, e.month, e.ts_sim, e.ts_real, e.country, e.type, to_json(e.payload).decode())
                for e in b.events
            ],
        )
        db.executemany(
            "INSERT OR REPLACE INTO metric_history(month, country, json) VALUES(?,?,?)",
            [(m, c, json.dumps(v)) for m, c, v in b.metrics],
        )
        db.executemany(
            "INSERT INTO llm_calls(ts_real, month, country, purpose, provider, model, input_tokens,"
            " cached_input_tokens, output_tokens, latency_ms, usd_equivalent, ok, attempts, used_fallback, error)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                (r.ts_real, r.month, r.country, r.purpose, r.provider, r.model, r.input_tokens,
                 r.cached_input_tokens, r.output_tokens, r.latency_ms, r.usd_equivalent, int(r.ok),
                 r.attempts, int(r.used_fallback), r.error)
                for r in b.llm_calls
            ],
        )
        for k, v in b.meta.items():
            db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?,?)", (k, v))
        s = b.snapshot
        if s is not None:
            db.execute("DELETE FROM frames WHERE month=?", (s.month,))
            db.execute(
                "INSERT OR REPLACE INTO snapshots(month, last_event_id, world, signals, created_at)"
                " VALUES(?,?,?,?,datetime('now'))",
                (s.month, s.last_event_id, zlib.compress(s.world_json.encode(), 3), s.signals_json),
            )
            db.executemany(
                "INSERT INTO frames(month, country, blob) VALUES(?,?,?)",
                [(s.month, c, blob) for c, blob in s.frames.items()],
            )
            old = [r[0] for r in db.execute("SELECT month FROM snapshots ORDER BY month DESC")][KEEP_SNAPSHOTS:]
            for m in old:
                db.execute("DELETE FROM snapshots WHERE month=?", (m,))
                db.execute("DELETE FROM frames WHERE month=?", (m,))

    def set_meta(self, **items: str) -> None:
        self.commit(Batch(meta=items))

    def truncate_after(self, month: int, last_event_id: int) -> None:
        """Drop everything newer than a snapshot (used when resuming after a crash or a pause)."""
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                self._db.execute("DELETE FROM events WHERE id>?", (last_event_id,))
                self._db.execute("DELETE FROM metric_history WHERE month>?", (month,))
                self._db.execute("DELETE FROM snapshots WHERE month>?", (month,))
                self._db.execute("DELETE FROM frames WHERE month>?", (month,))
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise

    # ------------------------------------------------------------ reads
    def meta(self) -> dict[str, str]:
        with self._lock:
            return {k: v for k, v in self._db.execute("SELECT key, value FROM meta")}

    def latest_snapshot(self) -> SnapshotData | None:
        with self._lock:
            row = self._db.execute(
                "SELECT month, last_event_id, world, signals FROM snapshots ORDER BY month DESC LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            frames = {
                c: bytes(b) for c, b in self._db.execute("SELECT country, blob FROM frames WHERE month=?", (row[0],))
            }
        return SnapshotData(row[0], row[1], zlib.decompress(row[2]).decode(), frames, row[3])

    def events(self, after: int = 0, limit: int = 5000) -> list[SimEvent]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, month, ts_sim, ts_real, country, type, payload FROM events WHERE id>? ORDER BY id LIMIT ?",
                (after, limit),
            ).fetchall()
        return [
            SimEvent(id=r[0], month=r[1], ts_sim=r[2], ts_real=r[3], country=r[4], type=r[5], payload=json.loads(r[6]))
            for r in rows
        ]

    def last_event_id(self) -> int:
        with self._lock:
            return int(self._db.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0])

    def metric_rows(self) -> list[tuple[int, str, dict[str, float]]]:
        with self._lock:
            rows = self._db.execute("SELECT month, country, json FROM metric_history ORDER BY month").fetchall()
        return [(r[0], r[1], json.loads(r[2])) for r in rows]

    def series(self, metrics: Iterable[str] | None = None) -> SeriesPayload:
        wanted = set(metrics) if metrics is not None else None
        months: list[int] = []
        series: dict[CountryId, dict[str, list[float]]] = {c: {} for c in COUNTRIES}
        for month, country, values in self.metric_rows():
            if country not in series:
                continue
            if country == COUNTRIES[0]:
                months.append(month)
            for k, v in values.items():
                if wanted is None or k in wanted:
                    series[country].setdefault(k, []).append(v)  # type: ignore[index]
        return SeriesPayload(months=months, series=series)

    def llm_calls(self) -> list[dict[str, Any]]:
        with self._lock:
            cur = self._db.execute("SELECT * FROM llm_calls ORDER BY id")
            names = [d[0] for d in cur.description]
            return [dict(zip(names, r, strict=True)) for r in cur.fetchall()]

    def close(self) -> None:
        with self._lock:
            try:
                self._db.close()
            except sqlite3.Error:
                pass


def read_meta(path: Path) -> dict[str, str]:
    """Cheap read of a run's meta table (for listings); {} when the file is unreadable."""
    if not path.exists():
        return {}
    try:
        db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        try:
            return {k: v for k, v in db.execute("SELECT key, value FROM meta")}
        finally:
            db.close()
    except sqlite3.Error:
        return {}
