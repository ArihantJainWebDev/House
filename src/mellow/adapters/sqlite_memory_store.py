"""SQLite migration runner and schema for the M02 memory store.

The runner follows the M01 trace-store conventions: one connection owns the
migration lifecycle, SQLite is configured for WAL and foreign keys, and every
migration is applied in its own ``BEGIN IMMEDIATE`` transaction.  The fresh
M02 database starts with the M01 tables and then applies the M02 schema
migration.  No earlier Mellow database is read or imported by this module.

This module owns the fresh schema and canonical append-only store. Encryption
adapters remain separate and are added behind the injected storage boundary.
"""

from __future__ import annotations

import re
import sqlite3
import threading
from collections.abc import Callable, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Final, Self

from mellow.adapters.sqlite_trace_store import MIGRATIONS as M01_MIGRATIONS
from mellow.adapters.sqlite_trace_store import Migration
from mellow.domain.trace.events import format_timestamp, parse_timestamp
from mellow.memory.types import (
    Exchange,
    ExchangeId,
    ExchangeState,
    LifecycleState,
    MemoryHit,
    MemoryQuery,
    MemoryRecord,
    MemorySource,
    MemoryVersion,
    MemoryVersionId,
    RecordId,
    SensitivityClass,
    SourceId,
    SourceKind,
    TopicState,
    VersionAuthor,
)
from mellow.memory.errors import FailureCode, MemoryFailure
from mellow.shared.clock import Clock
from mellow.shared.types import Err, Ok, Result

DEFAULT_BUSY_TIMEOUT_MS: Final = 5_000
M02_SCHEMA_VERSION: Final = 2
SCHEMA_VERSION: Final = M02_SCHEMA_VERSION

# Keep the migration log compatible with the M01 trace store.  Version 1 is
# the existing M01 schema; version 2 adds only the M02 tables and indexes.
_M02_SCHEMA_SQL: Final[tuple[str, ...]] = (
    """
    CREATE TABLE exchanges (
        exchange_id TEXT PRIMARY KEY,
        session_id TEXT NOT NULL,
        user_turn_encrypted BLOB NOT NULL DEFAULT X'',
        assistant_turn_encrypted BLOB NOT NULL DEFAULT X'',
        private_mode INTEGER NOT NULL DEFAULT 0 CHECK (private_mode IN (0, 1)),
        completed INTEGER NOT NULL DEFAULT 0 CHECK (completed IN (0, 1)),
        state TEXT NOT NULL CHECK (state IN ('in_progress', 'completed', 'forgotten')),
        retention_state TEXT NOT NULL DEFAULT 'active',
        created_at TEXT NOT NULL,
        completed_at TEXT
    )
    """,
    """
    CREATE TABLE sources (
        source_id TEXT PRIMARY KEY,
        source_kind TEXT NOT NULL CHECK (source_kind IN ('exchange', 'owner_command', 'system')),
        exchange_id TEXT REFERENCES exchanges (exchange_id),
        command_id TEXT,
        provenance_label TEXT NOT NULL DEFAULT 'unspecified',
        created_at TEXT NOT NULL,
        CHECK (
            (source_kind = 'exchange' AND exchange_id IS NOT NULL AND command_id IS NULL)
            OR (source_kind = 'owner_command' AND exchange_id IS NULL AND command_id IS NOT NULL)
            OR (source_kind = 'system' AND exchange_id IS NULL AND command_id IS NULL)
        )
    )
    """,
    """
    CREATE TABLE topic_state (
        topic_key TEXT PRIMARY KEY,
        paused INTEGER NOT NULL DEFAULT 0 CHECK (paused IN (0, 1)),
        source_id TEXT NOT NULL REFERENCES sources (source_id),
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE memory_records (
        record_id TEXT PRIMARY KEY,
        subject_key TEXT NOT NULL,
        record_kind TEXT NOT NULL,
        current_version_id TEXT,
        source_id TEXT NOT NULL REFERENCES sources (source_id),
        sensitivity TEXT NOT NULL CHECK (sensitivity IN ('normal', 'private', 'sensitive', 'secret')),
        topic_key TEXT REFERENCES topic_state (topic_key),
        lifecycle TEXT NOT NULL DEFAULT 'active',
        forgotten INTEGER NOT NULL DEFAULT 0 CHECK (forgotten IN (0, 1)),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (current_version_id) REFERENCES memory_versions (version_id)
    )
    """,
    """
    CREATE TABLE memory_versions (
        version_id TEXT PRIMARY KEY,
        record_id TEXT NOT NULL REFERENCES memory_records (record_id),
        encrypted_content BLOB NOT NULL,
        content_digest TEXT NOT NULL,
        supersedes_id TEXT REFERENCES memory_versions (version_id),
        source_id TEXT NOT NULL REFERENCES sources (source_id),
        author TEXT NOT NULL CHECK (author IN ('owner', 'extractor', 'system')),
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE profile_projections (
        projection_id TEXT PRIMARY KEY,
        field_name TEXT NOT NULL,
        encrypted_value BLOB NOT NULL,
        supporting_record_ids_json TEXT NOT NULL,
        projection_version INTEGER NOT NULL CHECK (projection_version >= 1),
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE extraction_jobs (
        job_id TEXT PRIMARY KEY,
        exchange_id TEXT NOT NULL UNIQUE REFERENCES exchanges (exchange_id),
        status TEXT NOT NULL CHECK (
            status IN ('queued', 'leased', 'in_progress', 'retry_waiting', 'completed', 'dead_letter', 'failed')
        ),
        lease_owner TEXT,
        lease_until TEXT,
        attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
        next_attempt_at TEXT,
        failure_code TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE quota_ledger (
        provider TEXT NOT NULL,
        period_start TEXT NOT NULL,
        period_end TEXT NOT NULL,
        request_count INTEGER NOT NULL DEFAULT 0 CHECK (request_count >= 0),
        input_tokens INTEGER NOT NULL DEFAULT 0 CHECK (input_tokens >= 0),
        output_tokens INTEGER NOT NULL DEFAULT 0 CHECK (output_tokens >= 0),
        request_limit INTEGER CHECK (request_limit IS NULL OR request_limit >= 0),
        input_token_limit INTEGER CHECK (input_token_limit IS NULL OR input_token_limit >= 0),
        output_token_limit INTEGER CHECK (output_token_limit IS NULL OR output_token_limit >= 0),
        updated_at TEXT NOT NULL,
        PRIMARY KEY (provider, period_start)
    )
    """,
    """
    CREATE TABLE backup_metadata (
        backup_id TEXT PRIMARY KEY,
        schema_version INTEGER NOT NULL CHECK (schema_version >= 1),
        encrypted_payload_digest TEXT NOT NULL,
        record_count INTEGER NOT NULL CHECK (record_count >= 0),
        created_at TEXT NOT NULL,
        verification TEXT NOT NULL CHECK (verification IN ('pending', 'verified', 'failed')),
        key_reference TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_exchanges_state_created_at ON exchanges (state, created_at DESC)",
    "CREATE INDEX idx_exchanges_retention_state ON exchanges (retention_state)",
    "CREATE INDEX idx_memory_records_lifecycle ON memory_records (lifecycle, forgotten)",
    "CREATE INDEX idx_memory_records_subject_key ON memory_records (subject_key)",
    "CREATE INDEX idx_memory_records_source_id ON memory_records (source_id)",
    "CREATE INDEX idx_memory_records_topic_key ON memory_records (topic_key)",
    "CREATE INDEX idx_memory_records_recency ON memory_records (updated_at DESC, created_at DESC)",
    "CREATE INDEX idx_memory_records_retrieval_metadata ON memory_records (sensitivity, lifecycle, forgotten, topic_key, updated_at DESC)",
    "CREATE INDEX idx_memory_versions_source_id ON memory_versions (source_id)",
    "CREATE INDEX idx_memory_versions_recency ON memory_versions (created_at DESC)",
    "CREATE INDEX idx_memory_versions_record_created_at ON memory_versions (record_id, created_at DESC)",
    "CREATE INDEX idx_topic_state_paused ON topic_state (paused, updated_at DESC)",
    "CREATE INDEX idx_extraction_jobs_status_next_attempt ON extraction_jobs (status, next_attempt_at)",
    "CREATE INDEX idx_extraction_jobs_exchange_id ON extraction_jobs (exchange_id)",
    "CREATE INDEX idx_profile_projections_field ON profile_projections (field_name, updated_at DESC)",
    "CREATE INDEX idx_quota_ledger_provider_period ON quota_ledger (provider, period_start, period_end)",
    "CREATE INDEX idx_backup_metadata_created_at ON backup_metadata (created_at DESC)",
    # Immutable version rows are protected at the database boundary as well as
    # by the future canonical store adapter.
    """
    CREATE TRIGGER memory_versions_no_update
    BEFORE UPDATE ON memory_versions
    BEGIN
        SELECT RAISE(ABORT, 'memory versions are immutable');
    END
    """,
    """
    CREATE TRIGGER memory_versions_no_delete
    BEFORE DELETE ON memory_versions
    BEGIN
        SELECT RAISE(ABORT, 'memory versions are immutable');
    END
    """,
)

M02_MIGRATION: Final[Migration] = Migration(
    version=M02_SCHEMA_VERSION,
    name="fresh M02 memory schema",
    sql=_M02_SCHEMA_SQL,
)
MIGRATIONS: Final[tuple[Migration, ...]] = (*M01_MIGRATIONS, M02_MIGRATION)
M02_MIGRATIONS: Final[tuple[Migration, ...]] = MIGRATIONS


@dataclass(frozen=True, slots=True)
class MigrationRunner:
    """Validated migration sequence used by :class:`SqliteMemoryStore`."""

    migrations: tuple[Migration, ...] = MIGRATIONS

    def __post_init__(self) -> None:
        expected = 1
        for migration in self.migrations:
            if migration.version != expected:
                raise ValueError("migrations must be numbered 1, 2, 3, ... in order")
            expected += 1

    @property
    def latest_version(self) -> int:
        return self.migrations[-1].version if self.migrations else 0


_PLAINTEXT_SENSITIVE = re.compile(
    r"(?ix)(?:"
    r"(?:password|passwd|secret|api[ _-]?key|access[ _-]?token|bearer|private[ _-]?key|"
    r"authentication[ _-]?material|private[ _-]?identifier|credit[ _-]?card|ssn)"
    r"\s*[:=]\s*\S+|"
    r"fictional-(?:credential|auth-material|owner-id)-[a-z0-9_-]+|"
    r"(?:sk|ghp|xox[baprs])_[a-z0-9_-]{8,}"
    r")"
)


def _has_plaintext_sensitive_data(value: str | bytes) -> bool:
    """Detect common secret-shaped plaintext before it reaches SQLite."""
    if isinstance(value, bytes):
        try:
            value = value.decode("utf-8")
        except UnicodeDecodeError:
            return False
    return bool(_PLAINTEXT_SENSITIVE.search(value))


def _record_time(value: object):
    """Decode a stored timestamp without exposing malformed row contents."""
    return parse_timestamp(value) if isinstance(value, str) else None


def _enum_value(enum_type, value: object):
    try:
        return enum_type(value)
    except (TypeError, ValueError):
        return None


def _safe_record_error(detail: object | None = None) -> Err[MemoryFailure]:
    return _memory_error(FailureCode.STORAGE, detail)


def _source_insert(connection: sqlite3.Connection, source: MemorySource) -> None:
    connection.execute(
        "INSERT INTO sources "
        "(source_id, source_kind, exchange_id, command_id, provenance_label, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (
            str(source.source_id),
            source.source_kind.value,
            str(source.exchange_id) if source.exchange_id is not None else None,
            str(source.command_id) if source.command_id is not None else None,
            source.provenance_label,
            format_timestamp(source.created_at),
        ),
    )


def _ensure_source(connection: sqlite3.Connection, source: MemorySource) -> None:
    """Use an existing identical source, otherwise append it without overwrite."""
    row = connection.execute(
        "SELECT source_kind, exchange_id, command_id, provenance_label, created_at "
        "FROM sources WHERE source_id = ?",
        (str(source.source_id),),
    ).fetchone()
    expected = (
        source.source_kind.value,
        str(source.exchange_id) if source.exchange_id is not None else None,
        str(source.command_id) if source.command_id is not None else None,
        source.provenance_label,
        format_timestamp(source.created_at),
    )
    if row is None:
        _source_insert(connection, source)
    elif tuple(row) != expected:
        raise sqlite3.IntegrityError("source identity conflict")


def _memory_error(code: FailureCode, detail: object | None = None) -> Err[MemoryFailure]:
    return Err(MemoryFailure(code, detail=detail))


def _rollback(connection: sqlite3.Connection) -> None:
    try:
        connection.execute("ROLLBACK")
    except sqlite3.Error:
        pass


def _configure(connection: sqlite3.Connection, busy_timeout_ms: int) -> bool:
    connection.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
    connection.execute("PRAGMA foreign_keys = ON")
    journal_mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()
    connection.execute("PRAGMA synchronous = NORMAL")
    foreign_keys = connection.execute("PRAGMA foreign_keys").fetchone()
    return (
        journal_mode is not None
        and str(journal_mode[0]).lower() == "wal"
        and foreign_keys is not None
        and foreign_keys[0] == 1
    )


def _backup_before_migration(
    connection: sqlite3.Connection, path: Path, version: int
) -> Result[Path, MemoryFailure]:
    target: Path | None = None
    for number in range(100):
        suffix = f".pre-v{version}" if number == 0 else f".pre-v{version}.{number}"
        candidate = path.with_name(f"{path.name}{suffix}.bak")
        if not candidate.exists():
            target = candidate
            break
    if target is None:
        return _memory_error(FailureCode.MIGRATION)

    destination: sqlite3.Connection | None = None
    try:
        destination = sqlite3.connect(target)
        connection.backup(destination)
    except sqlite3.Error as exc:
        if destination is not None:
            destination.close()
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        return _memory_error(FailureCode.MIGRATION, exc)
    finally:
        if destination is not None:
            destination.close()
    return Ok(target)


def _apply_migration(
    connection: sqlite3.Connection, migration: Migration, clock: Clock
) -> Result[None, MemoryFailure]:
    try:
        connection.execute("BEGIN IMMEDIATE")
        for statement in migration.sql:
            connection.execute(statement)
        if migration.run is not None:
            migration.run(connection)
        connection.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (migration.version, _format_timestamp(clock)),
        )
        connection.execute("COMMIT")
    except Exception as exc:  # noqa: BLE001 - migration failures are typed below
        _rollback(connection)
        return _memory_error(FailureCode.MIGRATION, exc)
    return Ok(None)


def _format_timestamp(clock: Clock) -> str:
    """Use the same UTC representation as the M01 trace store."""
    return format_timestamp(clock.now_utc())


def _prepare(
    connection: sqlite3.Connection,
    path: Path,
    clock: Clock,
    runner: MigrationRunner,
    busy_timeout_ms: int,
) -> Result[tuple[Path, ...], MemoryFailure]:
    try:
        if not _configure(connection, busy_timeout_ms):
            return _memory_error(FailureCode.STORAGE)
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        known_versions = {migration.version for migration in runner.migrations}
        applied = (
            {int(row[0]) for row in connection.execute("SELECT version FROM schema_migrations")}
            if "schema_migrations" in tables
            else set()
        )
        if applied - known_versions:
            return _memory_error(FailureCode.MIGRATION)
        pending = [migration for migration in runner.migrations if migration.version not in applied]
        if not pending:
            return Ok(())

        backups: list[Path] = []
        if tables:
            backup = _backup_before_migration(connection, path, pending[0].version)
            if isinstance(backup, Err):
                return backup
            backups.append(backup.value)

        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        connection.execute("COMMIT")
        for migration in pending:
            result = _apply_migration(connection, migration, clock)
            if isinstance(result, Err):
                return result
        return Ok(tuple(backups))
    except sqlite3.Error as exc:
        _rollback(connection)
        return _memory_error(FailureCode.STORAGE, exc)


class SqliteMemoryStore:
    """Prepared SQLite connection for the canonical M02 memory store.

    ``open`` returns a typed ``Result`` like ``SqliteTraceStore.open``.  The
    public transaction context is intentionally small and is used by future
    storage adapters for all writes, ensuring ``BEGIN IMMEDIATE`` is the only
    write transaction mode.
    """

    def __init__(
        self,
        connection: sqlite3.Connection,
        backups: tuple[Path, ...] = (),
        *,
        clock: Clock,
        secondary_index: object | None = None,
    ) -> None:
        self._conn: sqlite3.Connection | None = connection
        self._backups = backups
        self._clock = clock
        self._secondary_index = secondary_index
        self._lock = threading.RLock()

    @classmethod
    def open(
        cls,
        path: Path | str,
        clock: Clock,
        *,
        migrations: Sequence[Migration] = MIGRATIONS,
        busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
        secondary_index: object | None = None,
    ) -> Result[Self, MemoryFailure]:
        runner = MigrationRunner(tuple(migrations))
        database = Path(path)
        try:
            connection = sqlite3.connect(
                database,
                timeout=busy_timeout_ms / 1000,
                isolation_level=None,
                check_same_thread=False,
            )
        except sqlite3.Error as exc:
            return _memory_error(FailureCode.STORAGE, exc)
        prepared = _prepare(connection, database, clock, runner, busy_timeout_ms)
        if isinstance(prepared, Err):
            connection.close()
            return prepared
        return Ok(
            cls(
                connection,
                prepared.value,
                clock=clock,
                secondary_index=secondary_index,
            )
        )

    @property
    def connection(self) -> sqlite3.Connection | None:
        return self._conn

    @property
    def backups(self) -> tuple[Path, ...]:
        return self._backups

    @property
    def schema_version(self) -> int:
        with self._lock:
            if self._conn is None:
                return 0
            row = self._conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
            return int(row[0] or 0)

    @contextmanager
    def transaction(self):
        """Start an immediate transaction and roll it back on exceptions."""
        with self._lock:
            connection = self._conn
            if connection is None:
                raise MemoryFailure(FailureCode.STORAGE)
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
            except BaseException:
                _rollback(connection)
                raise
            else:
                try:
                    connection.execute("COMMIT")
                except BaseException:
                    _rollback(connection)
                    raise

    # --- canonical append-only memory operations -------------------------

    def _closed(self) -> Err[MemoryFailure]:
        return _memory_error(FailureCode.STORAGE)

    def _notify_secondary_index(
        self, operation: str, record_ids: tuple[RecordId, ...]
    ) -> bool:
        """Update an optional index after canonical SQLite commit.

        Indexes are deliberately secondary.  A failure is reported to the
        caller, but it can never roll back the already committed canonical
        record or version chain.
        """
        index = self._secondary_index
        if index is None:
            return True
        try:
            if callable(index):
                index(operation, record_ids)
            elif operation == "upsert" and hasattr(index, "upsert"):
                index.upsert(list(record_ids))
            elif operation == "delete" and hasattr(index, "delete"):
                index.delete(list(record_ids))
            else:
                raise TypeError("secondary index has no supported operation")
        except Exception:
            return False
        return True

    def append_source(self, source: MemorySource) -> Result[SourceId, MemoryFailure]:
        """Append one provenance row without replacing an existing source."""
        if not isinstance(source, MemorySource):
            return _memory_error(FailureCode.VALIDATION)
        if _has_plaintext_sensitive_data(source.provenance_label):
            return _memory_error(FailureCode.SENSITIVITY)
        with self._lock:
            if self._conn is None:
                return self._closed()
            try:
                with self.transaction() as connection:
                    _source_insert(connection, source)
            except sqlite3.IntegrityError as exc:
                return _memory_error(FailureCode.CONFLICT, exc)
            except sqlite3.Error as exc:
                return _memory_error(FailureCode.STORAGE, exc)
        return Ok(source.source_id)

    def append_exchange(self, exchange: Exchange) -> Result[ExchangeId, MemoryFailure]:
        """Append a completed, non-private exchange exactly once."""
        if not isinstance(exchange, Exchange):
            return _memory_error(FailureCode.VALIDATION)
        if not exchange.completed or exchange.state is not ExchangeState.COMPLETED:
            return _memory_error(FailureCode.VALIDATION)
        if exchange.private_mode:
            return _memory_error(FailureCode.PRIVATE_MODE)
        if _has_plaintext_sensitive_data(exchange.user_turn) or _has_plaintext_sensitive_data(
            exchange.assistant_turn
        ):
            return _memory_error(FailureCode.SENSITIVITY)
        with self._lock:
            if self._conn is None:
                return self._closed()
            try:
                with self.transaction() as connection:
                    connection.execute(
                        "INSERT INTO exchanges "
                        "(exchange_id, session_id, user_turn_encrypted, assistant_turn_encrypted, "
                        "private_mode, completed, state, retention_state, created_at, completed_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            str(exchange.exchange_id),
                            str(exchange.session_id),
                            exchange.user_turn.encode("utf-8"),
                            exchange.assistant_turn.encode("utf-8"),
                            int(exchange.private_mode),
                            int(exchange.completed),
                            exchange.state.value,
                            exchange.retention_state.value,
                            format_timestamp(exchange.created_at),
                            format_timestamp(exchange.completed_at),
                        ),
                    )
            except sqlite3.IntegrityError as exc:
                return _memory_error(FailureCode.CONFLICT, exc)
            except sqlite3.Error as exc:
                return _memory_error(FailureCode.STORAGE, exc)
        return Ok(exchange.exchange_id)

    def append_record(
        self,
        record: MemoryRecord,
        *,
        source: MemorySource | None = None,
        version: MemoryVersion | None = None,
    ) -> Result[RecordId, MemoryFailure]:
        """Append a record and its first immutable version atomically.

        ``source`` and ``version`` are optional for the port-shaped call.  In
        that form the source must already exist and a metadata-only first
        version is created.  Supplying both values is preferred and is what
        extraction and Owner correction use.
        """
        if not isinstance(record, MemoryRecord):
            return _memory_error(FailureCode.VALIDATION)
        if record.forgotten or record.lifecycle is LifecycleState.FORGOTTEN:
            return _memory_error(FailureCode.VALIDATION)
        if version is not None and not isinstance(version, MemoryVersion):
            return _memory_error(FailureCode.VALIDATION)
        if source is not None and not isinstance(source, MemorySource):
            return _memory_error(FailureCode.VALIDATION)
        if source is not None and source.source_id != record.source_id:
            return _memory_error(FailureCode.VALIDATION)
        if source is not None and _has_plaintext_sensitive_data(source.provenance_label):
            return _memory_error(FailureCode.SENSITIVITY)
        if _has_plaintext_sensitive_data(record.subject_key) or _has_plaintext_sensitive_data(
            record.record_kind
        ) or _has_plaintext_sensitive_data(record.topic_state.topic_key):
            return _memory_error(FailureCode.SENSITIVITY)
        if version is not None:
            if (
                version.version_id != record.current_version_id
                or version.record_id != record.record_id
                or version.source_id != record.source_id
                or version.supersedes_id is not None
            ):
                return _memory_error(FailureCode.VALIDATION)
            if _has_plaintext_sensitive_data(version.encrypted_content) or _has_plaintext_sensitive_data(
                version.content_digest
            ):
                return _memory_error(FailureCode.SENSITIVITY)
        else:
            version = MemoryVersion(
                version_id=record.current_version_id,
                record_id=record.record_id,
                source_id=record.source_id,
                content_digest=f"metadata:{record.current_version_id}",
                created_at=record.created_at,
                encrypted_content=b"",
                author=VersionAuthor.SYSTEM,
            )
        with self._lock:
            if self._conn is None:
                return self._closed()
            try:
                with self.transaction() as connection:
                    if source is not None:
                        _ensure_source(connection, source)
                    known_source = connection.execute(
                        "SELECT 1 FROM sources WHERE source_id = ?", (str(record.source_id),)
                    ).fetchone()
                    if known_source is None:
                        raise ValueError("record source is not stored")
                    connection.execute(
                        "INSERT INTO topic_state (topic_key, paused, source_id, updated_at) "
                        "VALUES (?, ?, ?, ?) ON CONFLICT (topic_key) DO NOTHING",
                        (
                            record.topic_state.topic_key,
                            int(record.topic_state.paused),
                            str(record.topic_state.source_id),
                            format_timestamp(record.topic_state.updated_at),
                        ),
                    )
                    connection.execute(
                        "INSERT INTO memory_records "
                        "(record_id, subject_key, record_kind, current_version_id, source_id, "
                        "sensitivity, topic_key, lifecycle, forgotten, created_at, updated_at) "
                        "VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            str(record.record_id),
                            record.subject_key,
                            record.record_kind,
                            str(record.source_id),
                            record.sensitivity.value,
                            record.topic_state.topic_key,
                            record.lifecycle.value,
                            int(record.forgotten),
                            format_timestamp(record.created_at),
                            format_timestamp(record.updated_at),
                        ),
                    )
                    connection.execute(
                        "INSERT INTO memory_versions "
                        "(version_id, record_id, encrypted_content, content_digest, supersedes_id, "
                        "source_id, author, created_at) VALUES (?, ?, ?, ?, NULL, ?, ?, ?)",
                        (
                            str(version.version_id),
                            str(version.record_id),
                            version.encrypted_content,
                            version.content_digest,
                            str(version.source_id),
                            version.author.value,
                            format_timestamp(version.created_at),
                        ),
                    )
                    connection.execute(
                        "UPDATE memory_records SET current_version_id = ? WHERE record_id = ?",
                        (str(version.version_id), str(record.record_id)),
                    )
            except ValueError as exc:
                return _memory_error(FailureCode.VALIDATION, exc)
            except sqlite3.IntegrityError as exc:
                return _memory_error(FailureCode.CONFLICT, exc)
            except sqlite3.Error as exc:
                return _memory_error(FailureCode.STORAGE, exc)
        if not self._notify_secondary_index("upsert", (record.record_id,)):
            return _memory_error(FailureCode.INDEX)
        return Ok(record.record_id)

    def append_version(self, version: MemoryVersion) -> Result[MemoryVersionId, MemoryFailure]:
        """Append an immutable version for an already stored record."""
        if not isinstance(version, MemoryVersion):
            return _memory_error(FailureCode.VALIDATION)
        if _has_plaintext_sensitive_data(version.encrypted_content) or _has_plaintext_sensitive_data(
            version.content_digest
        ):
            return _memory_error(FailureCode.SENSITIVITY)
        with self._lock:
            if self._conn is None:
                return self._closed()
            try:
                with self.transaction() as connection:
                    record = connection.execute(
                        "SELECT current_version_id, source_id, forgotten FROM memory_records "
                        "WHERE record_id = ?", (str(version.record_id),)
                    ).fetchone()
                    if record is None or record[2]:
                        raise ValueError("record is unavailable")
                    if version.supersedes_id != MemoryVersionId(record[0]):
                        raise ValueError("version does not extend the current chain")
                    connection.execute(
                        "INSERT INTO memory_versions "
                        "(version_id, record_id, encrypted_content, content_digest, supersedes_id, "
                        "source_id, author, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            str(version.version_id), str(version.record_id), version.encrypted_content,
                            version.content_digest, str(version.supersedes_id), str(version.source_id),
                            version.author.value, format_timestamp(version.created_at),
                        ),
                    )
                    connection.execute(
                        "UPDATE memory_records SET current_version_id = ?, updated_at = ? "
                        "WHERE record_id = ?",
                        (str(version.version_id), format_timestamp(version.created_at), str(version.record_id)),
                    )
            except ValueError as exc:
                return _memory_error(FailureCode.VALIDATION, exc)
            except sqlite3.IntegrityError as exc:
                return _memory_error(FailureCode.CONFLICT, exc)
            except sqlite3.Error as exc:
                return _memory_error(FailureCode.STORAGE, exc)
        if not self._notify_secondary_index("upsert", (version.record_id,)):
            return _memory_error(FailureCode.INDEX)
        return Ok(version.version_id)

    def supersede(self, record_id: RecordId, version: MemoryVersion) -> Result[None, MemoryFailure]:
        """Append a new version and advance the current pointer atomically."""
        if not isinstance(record_id, RecordId) or not isinstance(version, MemoryVersion):
            return _memory_error(FailureCode.VALIDATION)
        if version.record_id != record_id:
            return _memory_error(FailureCode.VALIDATION)
        result = self.append_version(version)
        if isinstance(result, Err):
            return result
        return Ok(None)

    def query(self, query: MemoryQuery) -> Result[list[MemoryHit], MemoryFailure]:
        """Return safe current-version metadata, never plaintext content."""
        if not isinstance(query, MemoryQuery):
            return _memory_error(FailureCode.VALIDATION)
        with self._lock:
            if self._conn is None:
                return self._closed()
            try:
                clauses: list[str] = []
                params: list[object] = []
                if not query.include_forgotten:
                    clauses.append("r.forgotten = 0")
                if query.subject_key is not None:
                    clauses.append("r.subject_key = ?")
                    params.append(query.subject_key)
                if query.topic_key is not None:
                    clauses.append("r.topic_key = ?")
                    params.append(query.topic_key)
                if query.sensitivity is not None:
                    clauses.append("r.sensitivity = ?")
                    params.append(query.sensitivity.value)
                if not query.direct_question:
                    clauses.append("(t.paused = 0 OR t.paused IS NULL)")
                if query.query_text:
                    clauses.append("(instr(r.subject_key, ?) > 0 OR instr(r.record_kind, ?) > 0)")
                    term = query.query_text.casefold()
                    params.extend((term, term))
                rows = self._conn.execute(
                    "SELECT r.record_id, r.current_version_id, r.source_id, r.sensitivity, "
                    "r.lifecycle, r.updated_at, r.subject_key, r.record_kind "
                    "FROM memory_records r LEFT JOIN topic_state t ON t.topic_key = r.topic_key "
                    f"WHERE {' AND '.join(clauses)} "
                    "ORDER BY r.updated_at DESC, r.record_id ASC LIMIT ?",
                    (*params, query.limit),
                ).fetchall()
            except sqlite3.Error as exc:
                return _memory_error(FailureCode.STORAGE, exc)
        hits: list[MemoryHit] = []
        for row in rows:
            timestamp = _record_time(row[5])
            sensitivity = _enum_value(SensitivityClass, row[3])
            lifecycle = _enum_value(LifecycleState, row[4])
            if (
                timestamp is None or sensitivity is None or lifecycle is None
                or row[1] is None
            ):
                return _memory_error(FailureCode.STORAGE)
            score = 1.0 if query.query_text and (
                query.query_text.casefold() in row[6] or query.query_text.casefold() in row[7]
            ) else 0.0
            hits.append(
                MemoryHit(
                    RecordId(row[0]), MemoryVersionId(row[1]), SourceId(row[2]), score,
                    timestamp, sensitivity, lifecycle, 0, "",
                )
            )
        return Ok(hits)

    def list_versions(self, record_id: RecordId) -> Result[list[MemoryVersion], MemoryFailure]:
        """Read the complete immutable version chain in creation order."""
        if not isinstance(record_id, RecordId):
            return _memory_error(FailureCode.VALIDATION)
        with self._lock:
            if self._conn is None:
                return self._closed()
            try:
                rows = self._conn.execute(
                    "SELECT version_id, record_id, source_id, content_digest, created_at, "
                    "encrypted_content, supersedes_id, author FROM memory_versions "
                    "WHERE record_id = ? ORDER BY created_at ASC, version_id ASC",
                    (str(record_id),),
                ).fetchall()
            except sqlite3.Error as exc:
                return _memory_error(FailureCode.STORAGE, exc)
        versions: list[MemoryVersion] = []
        for row in rows:
            timestamp = _record_time(row[4])
            author = _enum_value(VersionAuthor, row[7])
            if timestamp is None or author is None:
                return _memory_error(FailureCode.STORAGE)
            versions.append(
                MemoryVersion(
                    MemoryVersionId(row[0]), RecordId(row[1]), SourceId(row[2]), row[3],
                    timestamp, bytes(row[5]),
                    MemoryVersionId(row[6]) if row[6] is not None else None, author,
                )
            )
        return Ok(versions)

    def forget(self, selector) -> Result[None, MemoryFailure]:
        """Mark matching records forgotten without deleting their history."""
        if selector is None or not any(
            getattr(selector, name, None) for name in ("subject_key", "source_id", "record_id", "version_id")
        ):
            return _memory_error(FailureCode.VALIDATION)
        with self._lock:
            if self._conn is None:
                return self._closed()
            try:
                with self.transaction() as connection:
                    clauses: list[str] = []
                    params: list[object] = []
                    if getattr(selector, "subject_key", None):
                        clauses.append("subject_key = ?")
                        params.append(str(selector.subject_key).strip().casefold())
                    if getattr(selector, "source_id", None):
                        clauses.append("source_id = ?")
                        params.append(str(selector.source_id))
                    if getattr(selector, "record_id", None):
                        clauses.append("record_id = ?")
                        params.append(str(selector.record_id))
                    if getattr(selector, "version_id", None):
                        clauses.append(
                            "record_id IN (SELECT record_id FROM memory_versions WHERE version_id = ?)"
                        )
                        params.append(str(selector.version_id))
                    rows = connection.execute(
                        f"SELECT record_id FROM memory_records WHERE {' OR '.join(clauses)}",
                        params,
                    ).fetchall()
                    connection.execute(
                        f"UPDATE memory_records SET forgotten = 1, lifecycle = 'forgotten', "
                        f"updated_at = ? WHERE {' OR '.join(clauses)}",
                        (format_timestamp(self._clock.now_utc()), *params),
                    )
                    record_ids = tuple(RecordId(row[0]) for row in rows)
            except sqlite3.Error as exc:
                return _memory_error(FailureCode.STORAGE, exc)
        if record_ids and not self._notify_secondary_index("delete", record_ids):
            return _memory_error(FailureCode.INDEX)
        return Ok(None)

    def update_lifecycle(
        self, record_id: RecordId, lifecycle: LifecycleState
    ) -> Result[None, MemoryFailure]:
        """Transactionally update retrieval lifecycle metadata."""
        if not isinstance(record_id, RecordId) or not isinstance(lifecycle, LifecycleState):
            return _memory_error(FailureCode.VALIDATION)
        if lifecycle is LifecycleState.FORGOTTEN:
            return self.forget(type("Selector", (), {"record_id": str(record_id)})())
        with self._lock:
            if self._conn is None:
                return self._closed()
            try:
                with self.transaction() as connection:
                    changed = connection.execute(
                        "UPDATE memory_records SET lifecycle = ?, updated_at = ? "
                        "WHERE record_id = ? AND forgotten = 0",
                        (lifecycle.value, format_timestamp(self._clock.now_utc()), str(record_id)),
                    ).rowcount
                    if changed != 1:
                        raise ValueError("record is unavailable")
            except ValueError as exc:
                return _memory_error(FailureCode.NOT_FOUND, exc)
            except sqlite3.Error as exc:
                return _memory_error(FailureCode.STORAGE, exc)
        return Ok(None)

    def close(self) -> None:
        with self._lock:
            connection, self._conn = self._conn, None
            if connection is not None:
                try:
                    connection.close()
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


SqliteMemoryMigrationRunner = MigrationRunner
open_memory_store = SqliteMemoryStore.open

__all__ = [
    "DEFAULT_BUSY_TIMEOUT_MS",
    "M02_MIGRATION",
    "M02_MIGRATIONS",
    "M02_SCHEMA_VERSION",
    "MIGRATIONS",
    "Migration",
    "MigrationRunner",
    "SCHEMA_VERSION",
    "SqliteMemoryMigrationRunner",
    "SqliteMemoryStore",
    "open_memory_store",
]
