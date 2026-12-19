"""Integration coverage for the fresh M02 SQLite schema and migrations."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from mellow.adapters.sqlite_memory_store import (
    M02_SCHEMA_VERSION,
    MIGRATIONS,
    Migration,
    SqliteMemoryStore,
)
from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.shared.types import Err, Ok


def open_store(path: Path, fixed_clock):
    result = SqliteMemoryStore.open(path, fixed_clock)
    assert isinstance(result, Ok), result
    return result.value


def query(path: Path, statement: str) -> list[tuple[object, ...]]:
    with sqlite3.connect(path) as connection:
        return connection.execute(statement).fetchall()


def test_fresh_creation_preserves_m01_tables_and_creates_m02_schema(
    store_path: Path, fixed_clock
) -> None:
    store = open_store(store_path, fixed_clock)
    try:
        tables = {row[0] for row in query(store_path, "SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert {
            "schema_migrations",
            "traces",
            "trace_events",
            "builds",
            "eval_runs",
            "eval_group_results",
            "exchanges",
            "memory_records",
            "memory_versions",
            "sources",
            "profile_projections",
            "topic_state",
            "extraction_jobs",
            "quota_ledger",
            "backup_metadata",
        } <= tables
        assert store.schema_version == M02_SCHEMA_VERSION
        assert query(store_path, "SELECT version FROM schema_migrations ORDER BY version") == [(1,), (2,)]
    finally:
        store.close()


def test_existing_m01_rows_survive_the_m02_migration(store_path: Path, fixed_clock) -> None:
    trace_result = SqliteTraceStore.open(store_path, fixed_clock)
    assert isinstance(trace_result, Ok), trace_result
    trace_store = trace_result.value
    trace_store.close()

    memory_store = open_store(store_path, fixed_clock)
    try:
        assert query(store_path, "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'traces'") == [
            ("traces",)
        ]
        assert memory_store.schema_version == 2
        assert memory_store.backups == (store_path.with_name(store_path.name + ".pre-v2.bak"),)
    finally:
        memory_store.close()


def test_connection_uses_wal_foreign_keys_and_immediate_transactions(
    store_path: Path, fixed_clock
) -> None:
    store = open_store(store_path, fixed_clock)
    try:
        connection = store.connection
        assert connection is not None
        assert connection.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        assert connection.execute("PRAGMA foreign_keys").fetchone() == (1,)
        assert connection.execute("PRAGMA synchronous").fetchone() == (1,)

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO topic_state (topic_key, paused, source_id, updated_at) "
                "VALUES ('orphan-topic', 0, 'missing-source', '2025-01-01T00:00:00.000000Z')"
            )

        with store.transaction() as transaction:
            transaction.execute(
                "INSERT INTO sources (source_id, source_kind, provenance_label, created_at) "
                "VALUES ('system-source', 'system', 'test', '2025-01-01T00:00:00.000000Z')"
            )
            raise RuntimeError("test rollback")
    except RuntimeError:
        pass
    assert query(store_path, "SELECT COUNT(*) FROM sources") == [(0,)]
    store.close()


def test_immediate_transaction_holds_the_writer_lock(store_path: Path, fixed_clock) -> None:
    store = open_store(store_path, fixed_clock)
    other = sqlite3.connect(store_path, isolation_level=None, timeout=0)
    try:
        with store.transaction():
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                other.execute("BEGIN IMMEDIATE")
    finally:
        other.close()
        store.close()


def test_m02_tables_have_lifecycle_subject_source_topic_recency_and_retrieval_indexes(
    store_path: Path, fixed_clock
) -> None:
    store = open_store(store_path, fixed_clock)
    try:
        indexes = {
            row[0]
            for row in query(
                store_path,
                "SELECT name FROM sqlite_master WHERE type = 'index' AND name NOT LIKE 'sqlite_%'",
            )
        }
        expected = {
            "idx_memory_records_lifecycle",
            "idx_memory_records_subject_key",
            "idx_memory_records_source_id",
            "idx_memory_records_topic_key",
            "idx_memory_records_recency",
            "idx_memory_records_retrieval_metadata",
            "idx_memory_versions_source_id",
            "idx_memory_versions_recency",
            "idx_extraction_jobs_status_next_attempt",
            "idx_quota_ledger_provider_period",
        }
        assert expected <= indexes
    finally:
        store.close()


def test_failed_migration_rolls_back_schema_and_version(store_path: Path, fixed_clock) -> None:
    store = open_store(store_path, fixed_clock)
    store.close()
    broken = Migration(
        3,
        "broken test migration",
        sql=(
            "CREATE TABLE should_roll_back (id TEXT PRIMARY KEY)",
            "INSERT INTO table_that_does_not_exist VALUES ('x')",
        ),
    )
    result = SqliteMemoryStore.open(store_path, fixed_clock, migrations=(*MIGRATIONS, broken))
    assert isinstance(result, Err)
    assert result.error.code == "memory_migration"
    assert query(store_path, "SELECT version FROM schema_migrations ORDER BY version") == [(1,), (2,)]
    assert query(
        store_path,
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'should_roll_back'",
    ) == []

    reopened = open_store(store_path, fixed_clock)
    reopened.close()
