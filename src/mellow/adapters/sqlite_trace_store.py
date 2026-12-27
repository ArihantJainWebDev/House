"""SQLite implementation of the Trace Store port (task 3.3, CP2).

Storage rules
-------------
- Append-only by API: this class has no update or delete method. Explicit Owner
  deletion arrives with m02 and will need a purge path of its own.
- Every write runs in ``BEGIN IMMEDIATE`` ... ``COMMIT`` and rolls back on any
  error, so a failed append leaves no partial trace row.
- Only the validated event is stored. Redaction is the emitter's job (task
  3.4); the store re-validates through ``event_from_json_dict`` on read, so a
  damaged row is a typed ``trace_corrupt_row`` error, never a crash.
- Privacy (decision 0007): ``traces.request_summary`` is built from the SHAPE of
  the first ``input.received`` event (``"chat, 42 chars"``). It is never built
  from conversation text, which no event carries.
- Errors are return values with a stable code and a fixed message. They never
  contain SQL text, file paths or event data.

Connection settings
-------------------
``isolation_level=None``
    Python's implicit transaction handling is off; this module issues
    ``BEGIN IMMEDIATE`` / ``COMMIT`` / ``ROLLBACK`` itself. This behaves the same
    on Python 3.12 and later (the ``autocommit`` attribute does not).
``PRAGMA foreign_keys = ON``
    SQLite leaves it off per connection by default.
``PRAGMA journal_mode = WAL``
    Readers (a Trace terminal replaying) do not block the writer.
    Side files ``-wal`` and ``-shm`` appear next to the database while open.
``PRAGMA synchronous = NORMAL``
    In WAL mode this is safe against corruption; a power loss (not an
    application crash) can drop the last few committed events. A trace is a
    diagnostic record, so that trade is taken for speed.
``busy_timeout``
    A locked database is retried for 5 seconds by default, then reported as
    ``trace_store_busy``.
``check_same_thread=False`` with a lock
    The Core Service is single-threaded asyncio, but background workers added
    later may touch the store from other threads. Every operation takes one
    re-entrant lock, so the shared connection is never used concurrently.
    Calls are synchronous and short; callers on the event loop accept that.

Migrations
----------
Versioned, ordered, forward-only. Each pending migration runs in its own
``BEGIN IMMEDIATE`` transaction together with its ``schema_migrations`` row; a
failure rolls back completely and opening returns ``trace_migration_failed``
naming the version. A database recorded at a version this code does not know is
refused with ``trace_schema_too_new`` (downgrade protection).

Before the first pending migration is applied to an existing, non-empty
database, a consistent copy is taken with SQLite's online backup API to
``<database file name>.pre-v<N>.bak`` (``N`` is the first version about to be
applied; a numeric part is added if that name is taken). Backups are never
deleted automatically. ``SqliteTraceStore.backups`` lists the ones this opening
made.

Time: stamps are ISO-8601 UTC text from ``format_timestamp``. The only clock
read is ``applied_at``, taken from the injected ``Clock``.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Final, Self

from mellow.domain.trace.events import (
    INVALID_CODE,
    EventKind,
    TraceEvent,
    event_from_json_dict,
    event_to_json_dict,
    format_timestamp,
    parse_timestamp,
)
from mellow.domain.trace.store import (
    BACKUP_FAILED,
    CORRUPT_ROW,
    DUPLICATE_SEQUENCE,
    INVALID_LIMIT,
    MIGRATION_FAILED,
    READ_FAILED,
    SCHEMA_TOO_NEW,
    STORE_BUSY,
    STORE_CLOSED,
    STORE_FULL,
    STORE_UNAVAILABLE,
    WRITE_FAILED,
    TraceNotFound,
    TraceStoreError,
    TraceSummary,
)
from mellow.shared.clock import Clock
from mellow.shared.errors import MellowError, ValidationError
from mellow.shared.ids import TraceId
from mellow.shared.types import Err, Ok, Result

DEFAULT_BUSY_TIMEOUT_MS: Final = 5000
MAX_LIST_LIMIT: Final = 1000

_BUSY_CODES = frozenset({5, 6})  # SQLITE_BUSY, SQLITE_LOCKED
_FULL_CODES = frozenset({13})  # SQLITE_FULL


# --- migrations -------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Migration:
    """One forward-only schema step.

    ``sql`` statements run first, in order, then ``run`` (if given), all inside
    the migration's single transaction. Do not issue ``COMMIT`` or ``BEGIN``.
    """

    version: int
    name: str
    sql: tuple[str, ...] = ()
    run: Callable[[sqlite3.Connection], None] | None = None


_V1_SQL: Final[tuple[str, ...]] = (
    """CREATE TABLE traces (
        id TEXT PRIMARY KEY,
        started_at TEXT NOT NULL,
        request_summary TEXT
    )""",
    "CREATE INDEX idx_traces_started_at ON traces (started_at)",
    """CREATE TABLE trace_events (
        trace_id TEXT NOT NULL REFERENCES traces (id),
        seq INTEGER NOT NULL CHECK (seq >= 1),
        at TEXT NOT NULL,
        kind TEXT NOT NULL,
        data_json TEXT NOT NULL,
        PRIMARY KEY (trace_id, seq)
    )""",
    """CREATE TABLE builds (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        version TEXT NOT NULL,
        commit_sha TEXT,
        built_at TEXT NOT NULL
    )""",
    """CREATE TABLE eval_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        build_id INTEGER NOT NULL REFERENCES builds (id),
        started_at TEXT NOT NULL,
        summary_json TEXT NOT NULL,
        verdict TEXT NOT NULL
    )""",
    """CREATE TABLE eval_group_results (
        run_id INTEGER NOT NULL REFERENCES eval_runs (id),
        group_name TEXT NOT NULL,
        score REAL NOT NULL,
        passed INTEGER NOT NULL CHECK (passed >= 0),
        total INTEGER NOT NULL CHECK (total >= passed),
        baseline REAL,
        delta REAL,
        PRIMARY KEY (run_id, group_name)
    )""",
)

_MIGRATION_NOTE: Final = """Known migrations, in order. ``builds`` and ``eval_*`` tables exist from v1."""


MIGRATIONS: Final[tuple[Migration, ...]] = (
    Migration(version=1, name="initial trace, build and evaluation tables", sql=_V1_SQL),
)

_CREATE_LOG = (
    "CREATE TABLE IF NOT EXISTS schema_migrations ("
    "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
)


def _check_migration_list(migrations: Sequence[Migration]) -> None:
    """Programmer-error check: versions must be 1, 2, 3, ... in order."""
    expected = 1
    for m in migrations:
        if m.version != expected:
            raise ValueError("migrations must be numbered 1, 2, 3, ... in order")
        expected += 1


# --- error helpers ----------------------------------------------------------


def _error(code: str, message: str) -> Err[TraceStoreError]:
    return Err(TraceStoreError(message, code=code))


def _classify(exc: sqlite3.Error, fallback_code: str, fallback_message: str) -> TraceStoreError:
    """Map a sqlite3 error to a safe typed error. The exception text is never copied."""
    raw = getattr(exc, "sqlite_errorcode", None)
    primary = raw & 0xFF if isinstance(raw, int) else None
    text = str(exc).lower()
    if primary in _BUSY_CODES or (primary is None and "locked" in text):
        return TraceStoreError("The trace store is busy; try again.", code=STORE_BUSY)
    if primary in _FULL_CODES or (primary is None and "disk is full" in text):
        return TraceStoreError("The trace store has no space left.", code=STORE_FULL)
    return TraceStoreError(fallback_message, code=fallback_code)


_CLOSED = TraceStoreError("The trace store is closed.", code=STORE_CLOSED)
_CORRUPT = "A stored trace record is damaged and cannot be read."


def _rollback(conn: sqlite3.Connection) -> None:
    """Best-effort rollback. SQLite may already have rolled back after a severe error."""
    try:
        conn.execute("ROLLBACK")
    except sqlite3.Error:
        pass


# --- opening and migrating --------------------------------------------------


def _configure(conn: sqlite3.Connection, busy_timeout_ms: int) -> bool:
    """Apply connection settings. Returns False if WAL or foreign keys could not be enabled."""
    conn.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
    conn.execute("PRAGMA foreign_keys = ON")
    mode = conn.execute("PRAGMA journal_mode = WAL").fetchone()
    conn.execute("PRAGMA synchronous = NORMAL")
    fk = conn.execute("PRAGMA foreign_keys").fetchone()
    return mode is not None and str(mode[0]).lower() == "wal" and fk is not None and fk[0] == 1


def _backup(conn: sqlite3.Connection, path: Path, version: int) -> Result[Path, TraceStoreError]:
    target: Path | None = None
    for n in range(100):
        part = f".pre-v{version}" if n == 0 else f".pre-v{version}.{n}"
        candidate = path.with_name(f"{path.name}{part}.bak")
        if not candidate.exists():
            target = candidate
            break
    if target is None:
        return _error(BACKUP_FAILED, "A backup before migrating the trace store could not be made.")
    dest: sqlite3.Connection | None = None
    try:
        dest = sqlite3.connect(target)
        conn.backup(dest)
    except sqlite3.Error:
        if dest is not None:
            dest.close()
            dest = None
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        return _error(BACKUP_FAILED, "A backup before migrating the trace store could not be made.")
    finally:
        if dest is not None:
            dest.close()
    return Ok(target)


def _apply(conn: sqlite3.Connection, migration: Migration, clock: Clock) -> Result[None, TraceStoreError]:
    """Run one migration and its log row in one transaction."""
    try:
        conn.execute("BEGIN IMMEDIATE")
        for statement in migration.sql:
            conn.execute(statement)
        if migration.run is not None:
            migration.run(conn)
        conn.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (migration.version, format_timestamp(clock.now_utc())),
        )
        conn.execute("COMMIT")
    except Exception:  # noqa: BLE001 - a migration may fail in any way; the failure is returned
        _rollback(conn)
        return _error(
            MIGRATION_FAILED,
            f"Trace store migration {migration.version} failed; "
            "the database was left at the previous version.",
        )
    return Ok(None)


def _prepare(
    conn: sqlite3.Connection,
    path: Path,
    clock: Clock,
    migrations: Sequence[Migration],
    busy_timeout_ms: int,
) -> Result[tuple[Path, ...], TraceStoreError]:
    if not _configure(conn, busy_timeout_ms):
        return _error(STORE_UNAVAILABLE, "The trace store could not be opened.")
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    }
    applied: set[int] = set()
    if "schema_migrations" in tables:
        applied = {int(row[0]) for row in conn.execute("SELECT version FROM schema_migrations")}
    if applied - {m.version for m in migrations}:
        return _error(
            SCHEMA_TOO_NEW,
            "The trace database was written by a newer version of Mellow and was not opened.",
        )
    pending = [m for m in migrations if m.version not in applied]
    if not pending:
        return Ok(())
    backups: list[Path] = []
    if tables:
        made = _backup(conn, path, pending[0].version)
        if isinstance(made, Err):
            return made
        backups.append(made.value)
    conn.execute("BEGIN IMMEDIATE")
    conn.execute(_CREATE_LOG)
    conn.execute("COMMIT")
    for migration in pending:
        done = _apply(conn, migration, clock)
        if isinstance(done, Err):
            return done
    return Ok(tuple(backups))


# --- the store --------------------------------------------------------------


class SqliteTraceStore:
    """``TraceStore`` backed by one SQLite file. Build it with ``SqliteTraceStore.open``.

    ``__init__`` takes an already-prepared connection and is not for direct use.
    Use as a context manager or call ``close()``; closing releases the file so a
    temporary directory can be removed on Windows.
    """

    def __init__(self, conn: sqlite3.Connection, backups: tuple[Path, ...] = ()) -> None:
        self._conn: sqlite3.Connection | None = conn
        self._backups = backups
        self._lock = threading.RLock()

    @classmethod
    def open(
        cls,
        path: Path | str,
        clock: Clock,
        *,
        migrations: Sequence[Migration] = MIGRATIONS,
        busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
    ) -> Result[SqliteTraceStore, MellowError]:
        """Open (creating if needed) and migrate the database at ``path``.

        Expected failures are returned: ``trace_store_unavailable``,
        ``trace_store_busy``, ``trace_schema_too_new``, ``trace_backup_failed``
        and ``trace_migration_failed``. A malformed ``migrations`` list is a
        programming error and raises ``ValueError``.
        """
        _check_migration_list(migrations)
        file = Path(path)
        try:
            conn = sqlite3.connect(
                file,
                timeout=busy_timeout_ms / 1000,
                isolation_level=None,
                check_same_thread=False,
            )
        except sqlite3.Error:
            return _error(STORE_UNAVAILABLE, "The trace store could not be opened.")
        try:
            prepared = _prepare(conn, file, clock, migrations, busy_timeout_ms)
        except sqlite3.Error as exc:
            _rollback(conn)
            prepared = Err(_classify(exc, STORE_UNAVAILABLE, "The trace store could not be opened."))
        if isinstance(prepared, Err):
            conn.close()
            return prepared
        return Ok(cls(conn, prepared.value))

    @property
    def backups(self) -> tuple[Path, ...]:
        """Backups made while opening (empty if none were needed). Never deleted automatically."""
        return self._backups

    @property
    def connection(self) -> sqlite3.Connection | None:
        """The underlying SQLite connection, shared with the Build Store adapter.

        Safe to use while the store is open; returns ``None`` after ``close()``.
        """
        return self._conn

    def close(self) -> None:
        """Close the connection. Safe to call twice; later calls return ``trace_store_closed``."""
        with self._lock:
            conn, self._conn = self._conn, None
            if conn is not None:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    # --- TraceStore port ---

    def append(self, event: TraceEvent) -> Result[None, MellowError]:
        invalid = _check_event(event)
        if invalid is not None:
            return Err(invalid)
        payload = json.dumps(
            event_to_json_dict(event), sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        trace_id = str(event.trace_id)
        stamp = format_timestamp(event.at)
        with self._lock:
            conn = self._conn
            if conn is None:
                return Err(_CLOSED)
            try:
                conn.execute("BEGIN IMMEDIATE")
                taken = conn.execute(
                    "SELECT 1 FROM trace_events WHERE trace_id = ? AND seq = ?",
                    (trace_id, event.seq),
                ).fetchone()
                if taken is not None:
                    conn.execute("ROLLBACK")
                    return _error(
                        DUPLICATE_SEQUENCE,
                        "An event with this trace and sequence number is already stored.",
                    )
                conn.execute(
                    "INSERT INTO traces (id, started_at, request_summary) VALUES (?, ?, ?) "
                    "ON CONFLICT (id) DO NOTHING",
                    (trace_id, stamp, _request_summary(event)),
                )
                conn.execute(
                    "INSERT INTO trace_events (trace_id, seq, at, kind, data_json) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (trace_id, event.seq, stamp, event.kind.value, payload),
                )
                conn.execute("COMMIT")
            except sqlite3.Error as exc:
                _rollback(conn)
                return Err(_classify(exc, WRITE_FAILED, "The trace event could not be stored."))
        return Ok(None)

    def read_trace(self, trace_id: TraceId) -> Result[tuple[TraceEvent, ...], MellowError]:
        with self._lock:
            conn = self._conn
            if conn is None:
                return Err(_CLOSED)
            try:
                conn.execute("BEGIN")
                known = conn.execute(
                    "SELECT 1 FROM traces WHERE id = ?", (str(trace_id),)
                ).fetchone()
                rows = conn.execute(
                    "SELECT seq, at, kind, data_json FROM trace_events "
                    "WHERE trace_id = ? ORDER BY seq",
                    (str(trace_id),),
                ).fetchall()
                conn.execute("COMMIT")
            except sqlite3.Error as exc:
                _rollback(conn)
                return Err(_classify(exc, READ_FAILED, "The trace could not be read."))
        if known is None:
            return Err(TraceNotFound("No trace with that id is stored."))
        events: list[TraceEvent] = []
        for seq, at, kind, data_json in rows:
            event = _decode_row(str(trace_id), seq, at, kind, data_json)
            if event is None:
                return _error(CORRUPT_ROW, _CORRUPT)
            events.append(event)
        return Ok(tuple(events))

    def list_traces(self, limit: int = 50) -> Result[tuple[TraceSummary, ...], MellowError]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIST_LIMIT:
            return _error(INVALID_LIMIT, f"limit must be between 1 and {MAX_LIST_LIMIT}.")
        with self._lock:
            conn = self._conn
            if conn is None:
                return Err(_CLOSED)
            try:
                rows = conn.execute(
                    "SELECT t.id, t.started_at, t.request_summary, "
                    "(SELECT COUNT(*) FROM trace_events e WHERE e.trace_id = t.id) "
                    "FROM traces t ORDER BY t.started_at DESC, t.id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            except sqlite3.Error as exc:
                return Err(_classify(exc, READ_FAILED, "The trace list could not be read."))
        summaries: list[TraceSummary] = []
        for trace_id, started, summary, count in rows:
            started_at = parse_timestamp(started)
            if (
                not isinstance(trace_id, str)
                or started_at is None
                or not isinstance(count, int)
                or not (summary is None or isinstance(summary, str))
            ):
                return _error(CORRUPT_ROW, _CORRUPT)
            summaries.append(TraceSummary(TraceId(trace_id), started_at, count, summary))
        return Ok(tuple(summaries))


# --- row and event helpers --------------------------------------------------


def _check_event(event: TraceEvent) -> ValidationError | None:
    """Re-validate an event that may have been built without ``make_event``."""
    if not isinstance(event, TraceEvent) or event.at.tzinfo is None:
        return ValidationError("trace event is not valid", code=INVALID_CODE)
    checked = event_from_json_dict(event_to_json_dict(event))
    if isinstance(checked, Err):
        return checked.error
    return None


def _request_summary(event: TraceEvent) -> str | None:
    """Shape-only summary from an ``input.received`` event; ``None`` for any other kind."""
    if event.kind is not EventKind.INPUT_RECEIVED:
        return None
    return f"{event.data['channel']}, {event.data['chars']} chars"


def _decode_row(trace_id: str, seq: object, at: object, kind: object, data_json: object) -> TraceEvent | None:
    """Rebuild and cross-check one stored event; ``None`` if anything does not hold."""
    if not isinstance(data_json, str):
        return None
    try:
        raw = json.loads(data_json)
    except (ValueError, RecursionError):
        return None
    if not isinstance(raw, dict):
        return None
    parsed = event_from_json_dict(raw)
    if isinstance(parsed, Err):
        return None
    event = parsed.value
    if (
        str(event.trace_id) != trace_id
        or event.seq != seq
        or event.kind.value != kind
        or format_timestamp(event.at) != at
    ):
        return None
    return event
