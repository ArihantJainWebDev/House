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

import hashlib
import json
import os
import re
import sqlite3
import tempfile
import threading
from collections.abc import Callable, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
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
    ExtractionJob,
    ExtractionJobId,
    LifecycleState,
    MemoryHit,
    MemoryQuery,
    MemoryRecord,
    MemorySource,
    MemoryVersion,
    MemoryVersionId,
    QuotaLedger,
    RecordId,
    SensitivityClass,
    SessionId,
    SourceId,
    SourceKind,
    TopicState,
    VersionAuthor,
    normalize_topic_key,
)
from mellow.memory.errors import FailureCode, MemoryFailure
from mellow.ports.memory import ExportManifest, ForgetSelector, ResetConfirmation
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


def _extraction_job_from_row(row: sqlite3.Row | tuple[object, ...]) -> ExtractionJob | None:
    """Decode a job row without allowing malformed values to escape."""
    try:
        status = _enum_value(LifecycleState, row[2])
        created_at = _record_time(row[4])
        updated_at = _record_time(row[5])
        lease_until = _record_time(row[7])
        next_attempt = _record_time(row[8])
        failure_code = _enum_value(FailureCode, row[9]) if row[9] else None
        if status is None or created_at is None or updated_at is None:
            return None
        return ExtractionJob(
            ExtractionJobId(row[0]), ExchangeId(row[1]), status, int(row[3]),
            created_at, updated_at, row[6], lease_until, next_attempt, failure_code,
        )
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
        store_path: Path | None = None,
        secondary_index: object | None = None,
        profile_projector: Callable[[object], None] | None = None,
    ) -> None:
        self._conn: sqlite3.Connection | None = connection
        self._store_path = store_path
        self._backups = backups
        self._clock = clock
        self._secondary_index = secondary_index
        self._profile_projector = profile_projector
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
        profile_projector: Callable[[object], None] | None = None,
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
                store_path=database,
                secondary_index=secondary_index,
                profile_projector=profile_projector,
            )
        )

    @property
    def connection(self) -> sqlite3.Connection | None:
        return self._conn

    @property
    def backups(self) -> tuple[Path, ...]:
        return self._backups

    @property
    def store_reference(self) -> str:
        """Stable identity used to bind destructive Owner confirmation."""
        if self._store_path is None:
            return "sqlite:memory"
        return f"sqlite:{self._store_path.absolute()}"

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

    def set_profile_projector(self, projector: Callable[[object], None] | None) -> None:
        """Register the profile rebuild callback used inside write transactions."""
        if projector is not None and not callable(projector):
            raise TypeError("profile projector must be callable")
        with self._lock:
            self._profile_projector = projector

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

    def append_encrypted_exchange(
        self,
        exchange: Exchange,
        encryptor: Callable[[bytes, str], bytes],
    ) -> Result[ExchangeId, MemoryFailure]:
        """Append an exchange whose two content columns are already encrypted.

        The callback is invoked before the SQLite transaction writes either
        value.  The store still rejects known sensitive-shaped plaintext before
        invoking it, while the encrypted payload itself never passes through
        the plaintext validator.
        """
        if not isinstance(exchange, Exchange) or not exchange.completed:
            return _memory_error(FailureCode.VALIDATION)
        if exchange.private_mode or _has_plaintext_sensitive_data(exchange.user_turn) or _has_plaintext_sensitive_data(exchange.assistant_turn):
            return _memory_error(FailureCode.PRIVATE_MODE if exchange.private_mode else FailureCode.SENSITIVITY)
        try:
            user_payload = bytes(encryptor(exchange.user_turn.encode("utf-8"), "user"))
            assistant_payload = bytes(encryptor(exchange.assistant_turn.encode("utf-8"), "assistant"))
        except MemoryFailure as error:
            return _memory_error(error.failure_code, error)
        except Exception as exc:  # noqa: BLE001 - crypto details stay private
            return _memory_error(FailureCode.ENCRYPTION, exc)
        with self._lock:
            if self._conn is None:
                return self._closed()
            try:
                with self.transaction() as connection:
                    connection.execute(
                        "INSERT INTO exchanges "
                        "(exchange_id, session_id, user_turn_encrypted, assistant_turn_encrypted, "
                        "private_mode, completed, state, retention_state, created_at, completed_at) "
                        "VALUES (?, ?, ?, ?, 0, 1, ?, ?, ?, ?)",
                        (
                            str(exchange.exchange_id), str(exchange.session_id), user_payload,
                            assistant_payload, exchange.state.value, exchange.retention_state.value,
                            format_timestamp(exchange.created_at), format_timestamp(exchange.completed_at),
                        ),
                    )
            except sqlite3.IntegrityError as exc:
                return _memory_error(FailureCode.CONFLICT, exc)
            except sqlite3.Error as exc:
                return _memory_error(FailureCode.STORAGE, exc)
        return Ok(exchange.exchange_id)

    def load_exchange(
        self,
        exchange_id: ExchangeId,
        *,
        decryptor: Callable[[bytes, str], bytes] | None = None,
    ) -> Result[Exchange, MemoryFailure]:
        """Load one exchange, optionally decrypting both content columns."""
        if not isinstance(exchange_id, ExchangeId):
            return _memory_error(FailureCode.VALIDATION)
        with self._lock:
            if self._conn is None:
                return self._closed()
            try:
                row = self._conn.execute(
                    "SELECT session_id, user_turn_encrypted, assistant_turn_encrypted, "
                    "private_mode, completed, state, retention_state, created_at, completed_at "
                    "FROM exchanges WHERE exchange_id = ?", (str(exchange_id),)
                ).fetchone()
            except sqlite3.Error as exc:
                return _memory_error(FailureCode.STORAGE, exc)
        if row is None:
            return _memory_error(FailureCode.NOT_FOUND)
        try:
            user_payload = bytes(row[1])
            assistant_payload = bytes(row[2])
            if decryptor is None:
                user_turn = user_payload.decode("utf-8")
                assistant_turn = assistant_payload.decode("utf-8")
            else:
                user_turn = bytes(decryptor(user_payload, "user")).decode("utf-8")
                assistant_turn = bytes(decryptor(assistant_payload, "assistant")).decode("utf-8")
            created_at = _record_time(row[7])
            completed_at = _record_time(row[8]) if row[8] is not None else None
            state = _enum_value(ExchangeState, row[5])
            retention = _enum_value(LifecycleState, row[6])
            if created_at is None or state is None or retention is None:
                return _memory_error(FailureCode.STORAGE)
            return Ok(Exchange(
                exchange_id, SessionId(row[0]),
                created_at, user_turn, assistant_turn, bool(row[3]), bool(row[4]), completed_at,
                state, retention,
            ))
        except MemoryFailure as error:
            return _memory_error(error.failure_code, error)
        except (UnicodeError, TypeError, ValueError) as exc:
            return _memory_error(FailureCode.AUTHENTICATION if decryptor is not None else FailureCode.STORAGE, exc)

    def enqueue_extraction(
        self,
        exchange_id: ExchangeId,
        job_id: ExtractionJobId,
        queued_at,
    ) -> Result[ExtractionJob, MemoryFailure]:
        """Durably enqueue one completed exchange for local extraction.

        Enqueueing is idempotent for an existing exchange job.  The job stores
        only the exchange identifier; exchange content remains in the store.
        """
        if not isinstance(exchange_id, ExchangeId) or not isinstance(job_id, ExtractionJobId):
            return _memory_error(FailureCode.VALIDATION)
        try:
            queued = ExtractionJob(
                job_id, exchange_id, LifecycleState.QUEUED, 0, queued_at, queued_at
            )
        except Exception as exc:  # noqa: BLE001 - domain validation is typed below
            return _memory_error(FailureCode.VALIDATION, exc)
        with self._lock:
            if self._conn is None:
                return self._closed()
            try:
                with self.transaction() as connection:
                    exchange = connection.execute(
                        "SELECT completed, private_mode FROM exchanges WHERE exchange_id = ?",
                        (str(exchange_id),),
                    ).fetchone()
                    if exchange is None or not exchange[0]:
                        raise ValueError("exchange is unavailable")
                    if exchange[1]:
                        raise PermissionError("private exchange cannot be queued")
                    existing = connection.execute(
                        "SELECT job_id, status, attempt_count, created_at, updated_at, "
                        "lease_owner, lease_until, next_attempt_at, failure_code "
                        "FROM extraction_jobs WHERE exchange_id = ?",
                        (str(exchange_id),),
                    ).fetchone()
                    if existing is None:
                        connection.execute(
                            "INSERT INTO extraction_jobs "
                            "(job_id, exchange_id, status, attempt_count, created_at, updated_at) "
                            "VALUES (?, ?, 'queued', 0, ?, ?)",
                            (str(job_id), str(exchange_id), format_timestamp(queued_at), format_timestamp(queued_at)),
                        )
                        return Ok(queued)
                    if str(existing[0]) != str(job_id):
                        raise ValueError("exchange already has a different extraction job")
                    status = _enum_value(LifecycleState, existing[1])
                    created = _record_time(existing[3])
                    updated = _record_time(existing[4])
                    lease_until = _record_time(existing[6])
                    next_attempt = _record_time(existing[7])
                    failure_code = _enum_value(FailureCode, existing[8]) if existing[8] else None
                    if status is None or created is None or updated is None:
                        raise ValueError("stored extraction job is invalid")
                    return Ok(
                        ExtractionJob(
                            ExtractionJobId(existing[0]), ExchangeId(exchange_id), status,
                            int(existing[2]), created, updated, existing[5], lease_until,
                            next_attempt, failure_code,
                        )
                    )
            except PermissionError as exc:
                return _memory_error(FailureCode.PRIVATE_MODE, exc)
            except ValueError as exc:
                return _memory_error(FailureCode.CONFLICT, exc)
            except sqlite3.IntegrityError as exc:
                return _memory_error(FailureCode.CONFLICT, exc)
            except sqlite3.Error as exc:
                return _memory_error(FailureCode.STORAGE, exc)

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
                    if self._profile_projector is not None:
                        self._profile_projector(connection)
            except MemoryFailure as error:
                return _memory_error(error.failure_code, error)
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
                    if self._profile_projector is not None:
                        self._profile_projector(connection)
            except MemoryFailure as error:
                return _memory_error(error.failure_code, error)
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
                if query.source_id is not None:
                    clauses.append("r.source_id = ?")
                    params.append(query.source_id)
                if query.version_id is not None:
                    clauses.append(
                        "r.record_id IN (SELECT record_id FROM memory_versions WHERE version_id = ?)"
                    )
                    params.append(query.version_id)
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
                where_clause = ' AND '.join(clauses) if clauses else '1=1'
                sql = f"SELECT r.record_id, r.current_version_id, r.source_id, r.sensitivity, r.lifecycle, r.updated_at, r.subject_key, r.record_kind FROM memory_records r LEFT JOIN topic_state t ON t.topic_key = r.topic_key WHERE {where_clause} ORDER BY r.updated_at DESC, r.record_id ASC LIMIT ?"
                rows = self._conn.execute(sql, (*params, query.limit)).fetchall()
            except sqlite3.Error as exc:
                return _memory_error(FailureCode.STORAGE, exc)
            except Exception as exc:
                # Catch any other exception that might occur during query execution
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
                    timestamp, sensitivity, lifecycle, 0, "", row[6], row[7],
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

    def get_source(self, source_id: SourceId) -> Result[MemorySource, MemoryFailure]:
        """Return provenance metadata for Owner inspection."""
        if not isinstance(source_id, SourceId):
            return _memory_error(FailureCode.VALIDATION)
        with self._lock:
            if self._conn is None:
                return self._closed()
            try:
                row = self._conn.execute(
                    "SELECT source_kind, exchange_id, command_id, provenance_label, created_at "
                    "FROM sources WHERE source_id = ?",
                    (str(source_id),),
                ).fetchone()
            except sqlite3.Error as exc:
                return _memory_error(FailureCode.STORAGE, exc)
        if row is None:
            return _memory_error(FailureCode.NOT_FOUND)
        source_kind = _enum_value(SourceKind, row[0])
        created_at = _record_time(row[4])
        if source_kind is None or created_at is None:
            return _memory_error(FailureCode.STORAGE)
        try:
            from mellow.memory.types import CommandId

            return Ok(
                MemorySource(
                    source_id,
                    source_kind,
                    created_at,
                    ExchangeId(row[1]) if row[1] is not None else None,
                    CommandId(row[2]) if row[2] is not None else None,
                    row[3],
                )
            )
        except Exception as exc:  # noqa: BLE001 - malformed rows are safe failures
            return _memory_error(FailureCode.STORAGE, exc)

    def get_topic_state(self, topic_key: str) -> Result[TopicState | None, MemoryFailure]:
        """Read one normalized topic state without exposing stored content."""
        if not isinstance(topic_key, str):
            return _memory_error(FailureCode.VALIDATION)
        try:
            normalized = normalize_topic_key(topic_key)
        except Exception as exc:  # noqa: BLE001 - domain validation is typed
            return _memory_error(FailureCode.VALIDATION, exc)
        with self._lock:
            if self._conn is None:
                return self._closed()
            try:
                row = self._conn.execute(
                    "SELECT paused, source_id, updated_at FROM topic_state WHERE topic_key = ?",
                    (normalized,),
                ).fetchone()
            except sqlite3.Error as exc:
                return _memory_error(FailureCode.STORAGE, exc)
        if row is None:
            return Ok(None)
        timestamp = _record_time(row[2])
        if timestamp is None:
            return _memory_error(FailureCode.STORAGE)
        try:
            return Ok(TopicState(normalized, bool(row[0]), SourceId(row[1]), timestamp))
        except Exception as exc:  # noqa: BLE001 - malformed rows are safe failures
            return _memory_error(FailureCode.STORAGE, exc)

    def set_topic_state(
        self, topic_state: TopicState, source: MemorySource
    ) -> Result[TopicState, MemoryFailure]:
        """Atomically append an Owner command source and transition topic state."""
        if not isinstance(topic_state, TopicState) or not isinstance(source, MemorySource):
            return _memory_error(FailureCode.VALIDATION)
        if source.source_kind is not SourceKind.OWNER_COMMAND or source.command_id is None:
            return _memory_error(FailureCode.VALIDATION)
        if topic_state.source_id != source.source_id:
            return _memory_error(FailureCode.VALIDATION)
        if _has_plaintext_sensitive_data(topic_state.topic_key) or _has_plaintext_sensitive_data(
            source.provenance_label
        ):
            return _memory_error(FailureCode.SENSITIVITY)
        with self._lock:
            if self._conn is None:
                return self._closed()
            try:
                with self.transaction() as connection:
                    _ensure_source(connection, source)
                    connection.execute(
                        "INSERT INTO topic_state (topic_key, paused, source_id, updated_at) "
                        "VALUES (?, ?, ?, ?) "
                        "ON CONFLICT (topic_key) DO UPDATE SET paused = excluded.paused, "
                        "source_id = excluded.source_id, updated_at = excluded.updated_at",
                        (
                            topic_state.topic_key,
                            int(topic_state.paused),
                            str(topic_state.source_id),
                            format_timestamp(topic_state.updated_at),
                        ),
                    )
            except sqlite3.IntegrityError as exc:
                return _memory_error(FailureCode.CONFLICT, exc)
            except sqlite3.Error as exc:
                return _memory_error(FailureCode.STORAGE, exc)
        return Ok(topic_state)

    def export(self, destination: Path) -> Result[ExportManifest, MemoryFailure]:
        """Write a new local SQLite snapshot without replacing an existing path."""
        if not isinstance(destination, Path):
            return _memory_error(FailureCode.VALIDATION)
        try:
            destination = destination.absolute()
            if destination.exists() or self._store_path is not None and destination == self._store_path.absolute():
                return _memory_error(FailureCode.CONFLICT)
            if not destination.parent.exists() or not destination.parent.is_dir():
                return _memory_error(FailureCode.VALIDATION)
            with self._lock:
                if self._conn is None:
                    return self._closed()
                handle, temporary_name = tempfile.mkstemp(
                    prefix=f".{destination.name}.", suffix=".snapshot", dir=destination.parent
                )
                temporary = Path(temporary_name)
                try:
                    import os

                    os.close(handle)
                    snapshot = sqlite3.connect(temporary)
                    try:
                        self._conn.backup(snapshot)
                    finally:
                        snapshot.close()
                    payload = temporary.read_bytes()
                    record_count = int(
                        self._conn.execute(
                            "SELECT COUNT(*) FROM memory_records WHERE forgotten = 0"
                        ).fetchone()[0]
                    )
                finally:
                    temporary.unlink(missing_ok=True)
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
            if hasattr(os, "O_BINARY"):
                flags |= os.O_BINARY
            descriptor = os.open(destination, flags, 0o600)
            try:
                with os.fdopen(descriptor, "wb") as stream:
                    descriptor = -1
                    stream.write(payload)
                    stream.flush()
                    os.fsync(stream.fileno())
            finally:
                if descriptor != -1:
                    os.close(descriptor)
            digest = hashlib.sha256(payload).hexdigest()
            return Ok(ExportManifest(destination, record_count, digest))
        except MemoryFailure as error:
            return Err(error)
        except FileExistsError as exc:
            return _memory_error(FailureCode.CONFLICT, exc)
        except (OSError, sqlite3.Error) as exc:
            return _memory_error(FailureCode.BACKUP, exc)

    def reset(self, confirmation: ResetConfirmation) -> Result[None, MemoryFailure]:
        """Delete the active store contents after explicit bound confirmation."""
        if not isinstance(confirmation, ResetConfirmation):
            return _memory_error(FailureCode.VALIDATION)
        if not confirmation.confirmed or confirmation.store_reference != self.store_reference:
            return _memory_error(FailureCode.CONFLICT)
        with self._lock:
            if self._conn is None:
                return self._closed()
            try:
                with self.transaction() as connection:
                    connection.execute("UPDATE memory_records SET current_version_id = NULL")
                    connection.execute("DROP TRIGGER IF EXISTS memory_versions_no_delete")
                    connection.execute("DELETE FROM memory_versions")
                    connection.execute("DELETE FROM memory_records")
                    connection.execute("DELETE FROM topic_state")
                    connection.execute("DELETE FROM profile_projections")
                    connection.execute("DELETE FROM extraction_jobs")
                    connection.execute("DELETE FROM sources")
                    connection.execute("DELETE FROM exchanges")
                    connection.execute(
                        "CREATE TRIGGER memory_versions_no_delete "
                        "BEFORE DELETE ON memory_versions BEGIN "
                        "SELECT RAISE(ABORT, 'memory versions are immutable'); END"
                    )
            except sqlite3.Error as exc:
                return _memory_error(FailureCode.STORAGE, exc)
        return Ok(None)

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
                    for projection_id, encoded_ids in connection.execute(
                        "SELECT projection_id, supporting_record_ids_json FROM profile_projections"
                    ).fetchall():
                        supporting_ids = json.loads(encoded_ids)
                        if not isinstance(supporting_ids, list):
                            raise ValueError("profile projection metadata is invalid")
                        remaining_ids = [
                            value for value in supporting_ids if str(value) not in {str(item[0]) for item in rows}
                        ]
                        if remaining_ids != supporting_ids:
                            connection.execute(
                                "UPDATE profile_projections SET supporting_record_ids_json = ? "
                                "WHERE projection_id = ?",
                                (json.dumps(remaining_ids, separators=(",", ":")), projection_id),
                            )
                    if self._profile_projector is not None:
                        self._profile_projector(connection)
                    record_ids = tuple(RecordId(row[0]) for row in rows)
            except (ValueError, TypeError, sqlite3.Error) as exc:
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

    def recover_expired_extraction_leases(
        self, now
    ) -> Result[int, MemoryFailure]:
        """Return abandoned leased jobs to the runnable queue atomically."""
        try:
            timestamp = format_timestamp(now)
        except Exception as exc:
            return _memory_error(FailureCode.VALIDATION, exc)
        with self._lock:
            if self._conn is None:
                return self._closed()
            try:
                with self.transaction() as connection:
                    changed = connection.execute(
                        "UPDATE extraction_jobs SET status = 'queued', lease_owner = NULL, "
                        "lease_until = NULL, next_attempt_at = ?, updated_at = ? "
                        "WHERE status IN ('leased', 'in_progress') AND lease_until IS NOT NULL "
                        "AND lease_until <= ?",
                        (timestamp, timestamp, timestamp),
                    ).rowcount
                return Ok(int(changed))
            except sqlite3.Error as exc:
                return _memory_error(FailureCode.STORAGE, exc)

    def claim_extraction(self, worker_id, now, lease_duration) -> Result[ExtractionJob | None, MemoryFailure]:
        """Claim the oldest runnable extraction job using an immediate lease."""
        if not isinstance(worker_id, str) or not worker_id.strip() or "\x00" in worker_id:
            return _memory_error(FailureCode.VALIDATION)
        if not isinstance(lease_duration, timedelta) or lease_duration.total_seconds() <= 0:
            return _memory_error(FailureCode.VALIDATION)
        try:
            timestamp = format_timestamp(now)
            lease_until = format_timestamp(now + lease_duration)
        except Exception as exc:
            return _memory_error(FailureCode.VALIDATION, exc)
        with self._lock:
            if self._conn is None:
                return self._closed()
            try:
                with self.transaction() as connection:
                    connection.execute(
                        "UPDATE extraction_jobs SET status = 'queued', lease_owner = NULL, "
                        "lease_until = NULL, next_attempt_at = ?, updated_at = ? "
                        "WHERE status IN ('leased', 'in_progress') AND lease_until IS NOT NULL "
                        "AND lease_until <= ?",
                        (timestamp, timestamp, timestamp),
                    )
                    row = connection.execute(
                        "SELECT job_id, exchange_id, status, attempt_count, created_at, updated_at, "
                        "lease_owner, lease_until, next_attempt_at, failure_code "
                        "FROM extraction_jobs WHERE (status = 'queued' OR "
                        "(status = 'retry_waiting' AND (next_attempt_at IS NULL OR next_attempt_at <= ?))) "
                        "ORDER BY COALESCE(next_attempt_at, created_at), created_at, job_id LIMIT 1",
                        (timestamp,),
                    ).fetchone()
                    if row is None:
                        return Ok(None)
                    next_count = int(row[3]) + 1
                    connection.execute(
                        "UPDATE extraction_jobs SET status = 'leased', lease_owner = ?, "
                        "lease_until = ?, attempt_count = ?, updated_at = ? WHERE job_id = ?",
                        (worker_id, lease_until, next_count, timestamp, row[0]),
                    )
                    claimed = connection.execute(
                        "SELECT job_id, exchange_id, status, attempt_count, created_at, updated_at, "
                        "lease_owner, lease_until, next_attempt_at, failure_code "
                        "FROM extraction_jobs WHERE job_id = ?", (row[0],)
                    ).fetchone()
                    job = _extraction_job_from_row(claimed) if claimed is not None else None
                    if job is None:
                        raise ValueError("stored extraction job is invalid")
                    return Ok(job)
            except ValueError as exc:
                return _memory_error(FailureCode.STORAGE, exc)
            except sqlite3.Error as exc:
                return _memory_error(FailureCode.STORAGE, exc)

    def _owned_job(self, connection, job_id: ExtractionJobId, worker_id: str):
        row = connection.execute(
            "SELECT job_id, exchange_id, status, attempt_count, created_at, updated_at, "
            "lease_owner, lease_until, next_attempt_at, failure_code "
            "FROM extraction_jobs WHERE job_id = ? AND lease_owner = ?",
            (str(job_id), worker_id),
        ).fetchone()
        return row

    def release_extraction(self, job_id, worker_id, now) -> Result[None, MemoryFailure]:
        """Release a live lease without changing the attempt count."""
        if not isinstance(job_id, ExtractionJobId) or not isinstance(worker_id, str) or not worker_id.strip():
            return _memory_error(FailureCode.VALIDATION)
        try:
            timestamp = format_timestamp(now)
        except Exception as exc:
            return _memory_error(FailureCode.VALIDATION, exc)
        with self._lock:
            if self._conn is None:
                return self._closed()
            try:
                with self.transaction() as connection:
                    row = self._owned_job(connection, job_id, worker_id)
                    if row is None or row[2] not in ("leased", "in_progress"):
                        return _memory_error(FailureCode.CONFLICT)
                    connection.execute(
                        "UPDATE extraction_jobs SET status = 'queued', lease_owner = NULL, "
                        "lease_until = NULL, next_attempt_at = ?, updated_at = ? WHERE job_id = ?",
                        (timestamp, timestamp, str(job_id)),
                    )
                return Ok(None)
            except sqlite3.Error as exc:
                return _memory_error(FailureCode.STORAGE, exc)

    def schedule_extraction_retry(
        self, job_id, worker_id, now, next_attempt_at, failure_code, dead_letter=False
    ) -> Result[ExtractionJob, MemoryFailure]:
        """Record a safe failure and either schedule or terminally dead-letter it."""
        if not isinstance(job_id, ExtractionJobId) or not isinstance(worker_id, str) or not worker_id.strip():
            return _memory_error(FailureCode.VALIDATION)
        if not isinstance(failure_code, FailureCode) or not isinstance(dead_letter, bool):
            return _memory_error(FailureCode.VALIDATION)
        try:
            timestamp = format_timestamp(now)
            next_timestamp = format_timestamp(next_attempt_at)
        except Exception as exc:
            return _memory_error(FailureCode.VALIDATION, exc)
        with self._lock:
            if self._conn is None:
                return self._closed()
            try:
                with self.transaction() as connection:
                    row = self._owned_job(connection, job_id, worker_id)
                    if row is None or row[2] not in ("leased", "in_progress"):
                        return _memory_error(FailureCode.CONFLICT)
                    status = "dead_letter" if dead_letter else "retry_waiting"
                    connection.execute(
                        "UPDATE extraction_jobs SET status = ?, lease_owner = NULL, lease_until = NULL, "
                        "next_attempt_at = ?, failure_code = ?, updated_at = ? WHERE job_id = ?",
                        (status, None if dead_letter else next_timestamp, failure_code.value, timestamp, str(job_id)),
                    )
                    updated = connection.execute(
                        "SELECT job_id, exchange_id, status, attempt_count, created_at, updated_at, "
                        "lease_owner, lease_until, next_attempt_at, failure_code "
                        "FROM extraction_jobs WHERE job_id = ?", (str(job_id),)
                    ).fetchone()
                    job = _extraction_job_from_row(updated) if updated is not None else None
                    if job is None:
                        raise ValueError("stored extraction job is invalid")
                    return Ok(job)
            except ValueError as exc:
                return _memory_error(FailureCode.STORAGE, exc)
            except sqlite3.Error as exc:
                return _memory_error(FailureCode.STORAGE, exc)

    def commit_extraction(
        self, job_id, worker_id, exchange, records, sources, now, *, index_hook=None, profile_hook=None
    ) -> Result[int, MemoryFailure]:
        """Persist derived records, invoke hooks, and complete the job atomically."""
        if not isinstance(job_id, ExtractionJobId) or not isinstance(worker_id, str) or not worker_id.strip():
            return _memory_error(FailureCode.VALIDATION)
        if not isinstance(exchange, Exchange) or not isinstance(records, list) or not isinstance(sources, list):
            return _memory_error(FailureCode.VALIDATION)
        if len(records) != len(sources) or any(not isinstance(item, MemoryRecord) for item in records):
            return _memory_error(FailureCode.VALIDATION)
        if any(not isinstance(item, MemorySource) for item in sources):
            return _memory_error(FailureCode.VALIDATION)
        if len({str(item.record_id) for item in records}) != len(records):
            return _memory_error(FailureCode.VALIDATION)
        if any(item.source_id != source.source_id or source.exchange_id != exchange.exchange_id for item, source in zip(records, sources)):
            return _memory_error(FailureCode.VALIDATION)
        try:
            timestamp = format_timestamp(now)
        except Exception as exc:
            return _memory_error(FailureCode.VALIDATION, exc)
        with self._lock:
            if self._conn is None:
                return self._closed()
            try:
                with self.transaction() as connection:
                    job = self._owned_job(connection, job_id, worker_id)
                    if job is None or job[2] not in ("leased", "in_progress"):
                        return _memory_error(FailureCode.CONFLICT)
                    if job[7] is not None and str(job[7]) <= timestamp:
                        return _memory_error(FailureCode.CONFLICT)
                    for record, source in zip(records, sources):
                        if _has_plaintext_sensitive_data(source.provenance_label) or _has_plaintext_sensitive_data(record.subject_key) or _has_plaintext_sensitive_data(record.record_kind) or _has_plaintext_sensitive_data(record.topic_state.topic_key):
                            return _memory_error(FailureCode.SENSITIVITY)
                        _ensure_source(connection, source)
                        if connection.execute("SELECT 1 FROM sources WHERE source_id = ?", (str(record.topic_state.source_id),)).fetchone() is None:
                            raise ValueError("record topic source is unavailable")
                        connection.execute(
                            "INSERT INTO topic_state (topic_key, paused, source_id, updated_at) VALUES (?, ?, ?, ?) "
                            "ON CONFLICT (topic_key) DO NOTHING",
                            (record.topic_state.topic_key, int(record.topic_state.paused), str(record.topic_state.source_id), format_timestamp(record.topic_state.updated_at)),
                        )
                        connection.execute(
                            "INSERT INTO memory_records (record_id, subject_key, record_kind, current_version_id, source_id, sensitivity, topic_key, lifecycle, forgotten, created_at, updated_at) VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?)",
                            (str(record.record_id), record.subject_key, record.record_kind, str(record.source_id), record.sensitivity.value, record.topic_state.topic_key, record.lifecycle.value, int(record.forgotten), format_timestamp(record.created_at), format_timestamp(record.updated_at)),
                        )
                        version = MemoryVersion(record.current_version_id, record.record_id, record.source_id, f"metadata:{record.current_version_id}", record.created_at, author=VersionAuthor.SYSTEM)
                        connection.execute(
                            "INSERT INTO memory_versions (version_id, record_id, encrypted_content, content_digest, supersedes_id, source_id, author, created_at) VALUES (?, ?, ?, ?, NULL, ?, ?, ?)",
                            (str(version.version_id), str(version.record_id), version.encrypted_content, version.content_digest, str(version.source_id), version.author.value, format_timestamp(version.created_at)),
                        )
                        connection.execute("UPDATE memory_records SET current_version_id = ? WHERE record_id = ?", (str(version.version_id), str(record.record_id)))
                    frozen = tuple(records)
                    if index_hook is not None:
                        index_hook(connection, frozen)
                    if profile_hook is not None:
                        profile_hook(connection, frozen)
                    connection.execute(
                        "UPDATE extraction_jobs SET status = 'completed', lease_owner = NULL, lease_until = NULL, next_attempt_at = NULL, failure_code = NULL, updated_at = ? WHERE job_id = ?",
                        (timestamp, str(job_id)),
                    )
                return Ok(len(records))
            except MemoryFailure as error:
                return _memory_error(error.failure_code, error)
            except ValueError as exc:
                return _memory_error(FailureCode.VALIDATION, exc)
            except sqlite3.IntegrityError as exc:
                return _memory_error(FailureCode.CONFLICT, exc)
            except sqlite3.Error as exc:
                return _memory_error(FailureCode.STORAGE, exc)
            except Exception as exc:  # noqa: BLE001 - hooks are safe worker failures
                return _memory_error(FailureCode.INDEX, exc)

    # Compatibility names for adapters and callers that use explicit job terms.
    claim_extraction_job = claim_extraction
    recover_expired_leases = recover_expired_extraction_leases
    release_extraction_job = release_extraction

    # --- content-free provider quota accounting ---------------------------

    def load_quota(self, provider: str, at):
        """Return the ledger for ``provider`` in the period covering ``at``.

        The lookup matches on the period bounds, not just the primary key, so
        a ledger written for a period that contains ``at`` is found even when
        its ``period_start`` differs from the instant's own day boundary.
        Malformed rows are safe failures: they return ``Err(STORAGE)``
        without echoing row contents.
        """
        if not isinstance(provider, str) or not provider.strip() or "\x00" in provider:
            return _memory_error(FailureCode.VALIDATION)
        try:
            moment = format_timestamp(at)
        except Exception as exc:
            return _memory_error(FailureCode.VALIDATION, exc)
        with self._lock:
            if self._conn is None:
                return self._closed()
            try:
                row = self._conn.execute(
                    "SELECT provider, period_start, period_end, request_count, input_tokens, "
                    "output_tokens, request_limit, input_token_limit, output_token_limit, updated_at "
                    "FROM quota_ledger WHERE provider = ? AND period_start <= ? AND period_end > ? "
                    "ORDER BY period_start DESC LIMIT 1",
                    (provider, moment, moment),
                ).fetchone()
            except sqlite3.Error as exc:
                return _memory_error(FailureCode.STORAGE, exc)
        if row is None:
            return Ok(None)
        try:
            period_start = parse_timestamp(row[1])
            period_end = parse_timestamp(row[2])
            updated_at = parse_timestamp(row[9])
            if period_start is None or period_end is None or updated_at is None:
                return _memory_error(FailureCode.STORAGE)
            return Ok(
                QuotaLedger(
                    provider=str(row[0]),
                    period_start=period_start,
                    period_end=period_end,
                    request_count=int(row[3]),
                    input_tokens=int(row[4]),
                    output_tokens=int(row[5]),
                    request_limit=int(row[6]) if row[6] is not None else None,
                    input_token_limit=int(row[7]) if row[7] is not None else None,
                    output_token_limit=int(row[8]) if row[8] is not None else None,
                    updated_at=updated_at,
                )
            )
        except (TypeError, ValueError):
            return _memory_error(FailureCode.STORAGE)

    def record_quota(self, ledger: QuotaLedger) -> Result[None, MemoryFailure]:
        """Upsert one provider's usage totals for its accounting period.

        The write is content-free by construction: the table and the
        ``QuotaLedger`` value carry only a provider name, counters, limits,
        and timestamps (requirement 8.1, design Property 10).
        """
        if not isinstance(ledger, QuotaLedger):
            return _memory_error(FailureCode.VALIDATION)
        with self._lock:
            if self._conn is None:
                return self._closed()
            try:
                with self.transaction() as connection:
                    connection.execute(
                        "INSERT INTO quota_ledger "
                        "(provider, period_start, period_end, request_count, input_tokens, "
                        "output_tokens, request_limit, input_token_limit, output_token_limit, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                        "ON CONFLICT (provider, period_start) DO UPDATE SET "
                        "period_end = excluded.period_end, "
                        "request_count = excluded.request_count, "
                        "input_tokens = excluded.input_tokens, "
                        "output_tokens = excluded.output_tokens, "
                        "request_limit = excluded.request_limit, "
                        "input_token_limit = excluded.input_token_limit, "
                        "output_token_limit = excluded.output_token_limit, "
                        "updated_at = excluded.updated_at",
                        (
                            ledger.provider,
                            format_timestamp(ledger.period_start),
                            format_timestamp(ledger.period_end),
                            ledger.request_count,
                            ledger.input_tokens,
                            ledger.output_tokens,
                            ledger.request_limit,
                            ledger.input_token_limit,
                            ledger.output_token_limit,
                            format_timestamp(ledger.updated_at),
                        ),
                    )
            except sqlite3.IntegrityError as exc:
                return _memory_error(FailureCode.CONFLICT, exc)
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


class SqliteQuotaLedgerStore:
    """``QuotaLedgerStore`` port adapter over one ``SqliteMemoryStore``.

    The port's methods return the ledger (or ``None``) directly and raise
    nothing, while the underlying store methods return typed ``Result``
    values.  This adapter is the single place that translates between the
    two conventions for callers that inject the port.
    """

    def __init__(self, store: SqliteMemoryStore) -> None:
        if not isinstance(store, SqliteMemoryStore):
            raise TypeError("SqliteQuotaLedgerStore needs a SqliteMemoryStore")
        self._store = store

    def load(self, provider: str, at) -> QuotaLedger | None:
        result = self._store.load_quota(provider, at)
        if isinstance(result, Err):
            return None
        return result.value

    def record(self, ledger: QuotaLedger) -> None:
        result = self._store.record_quota(ledger)
        if isinstance(result, Err):
            raise MemoryFailure(result.error.failure_code)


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
    "SqliteQuotaLedgerStore",
    "open_memory_store",
]
