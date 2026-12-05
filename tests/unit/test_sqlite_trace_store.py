"""Unit tests for the SQLite Trace Store: schema, settings, migrations, failure handling.

Port behaviour shared with other implementations is in
``tests/contract/test_trace_store.py``. All databases live under ``tmp_path``.
Connections are closed before a test ends so Windows can remove the directory.
"""
from __future__ import annotations

import shutil
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from mellow.adapters.sqlite_trace_store import MIGRATIONS, Migration, SqliteTraceStore
from mellow.domain.trace.events import EventKind, TraceEvent, make_event
from mellow.domain.trace.store import (
    BACKUP_FAILED,
    CORRUPT_ROW,
    DUPLICATE_SEQUENCE,
    MIGRATION_FAILED,
    SCHEMA_TOO_NEW,
    STORE_CLOSED,
    STORE_UNAVAILABLE,
    WRITE_FAILED,
)
from mellow.shared.clock import Clock
from mellow.shared.errors import MellowError
from mellow.shared.ids import TraceId
from mellow.shared.types import Err, Ok, Result

T0 = datetime(2025, 3, 4, 5, 6, 7, 123456, tzinfo=UTC)
STAMP = "2025-01-01T12:00:00.000000Z"  # the ``fixed_clock`` fixture


def ev(trace: str, seq: int, kind: EventKind = EventKind.REPLY_DELTA, at: datetime = T0) -> TraceEvent:
    data = {"chars": 42, "channel": "chat"} if kind is EventKind.INPUT_RECEIVED else {"chars": 4}
    result = make_event(trace, seq, at, kind, data)
    assert isinstance(result, Ok)
    return result.value


def ok[T](result: Result[T, MellowError]) -> T:
    assert isinstance(result, Ok), result
    return result.value


def err(result: Result[object, MellowError]) -> MellowError:
    assert isinstance(result, Err), result
    return result.error


def query(path: Path, sql: str, params: tuple[object, ...] = ()) -> list[tuple[object, ...]]:
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute(sql, params).fetchall()


def execute(path: Path, sql: str) -> None:
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(sql)
        conn.commit()


def snapshot(path: Path) -> dict[str, list[tuple[object, ...]]]:
    return {
        "traces": query(path, "SELECT id, started_at, request_summary FROM traces ORDER BY id"),
        "events": query(
            path, "SELECT trace_id, seq, at, kind, data_json FROM trace_events ORDER BY trace_id, seq"
        ),
    }


def assert_safe(error: MellowError, path: Path, *forbidden: str) -> None:
    text = f"{error} {error!r} {error.safe_message} {error.args}"
    for needle in (str(path), path.name, str(path.parent), *forbidden):
        assert needle not in text


V2 = Migration(2, "add a note column", sql=("ALTER TABLE traces ADD COLUMN note TEXT",))


@pytest.fixture
def opened(store_path: Path, fixed_clock: Clock) -> Iterator[SqliteTraceStore]:
    with ok(SqliteTraceStore.open(store_path, fixed_clock)) as store:
        yield store


def make_v1_database(path: Path, clock: Clock) -> None:
    with ok(SqliteTraceStore.open(path, clock)) as store:
        ok(store.append(ev("t1", 1, EventKind.INPUT_RECEIVED)))
        ok(store.append(ev("t1", 2, at=T0 + timedelta(seconds=1))))
        ok(store.append(ev("t2", 1, at=T0 + timedelta(minutes=1))))


# --- schema and settings ----------------------------------------------------


def test_fresh_database_has_schema_v1(opened: SqliteTraceStore, store_path: Path) -> None:
    tables = {r[0] for r in query(store_path, "SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {
        "schema_migrations",
        "traces",
        "trace_events",
        "builds",
        "eval_runs",
        "eval_group_results",
    } <= tables
    columns = {
        "traces": ["id", "started_at", "request_summary"],
        "trace_events": ["trace_id", "seq", "at", "kind", "data_json"],
        "builds": ["id", "version", "commit_sha", "built_at"],
        "eval_runs": ["id", "build_id", "started_at", "summary_json", "verdict"],
        "eval_group_results": [
            "run_id", "group_name", "score", "passed", "total", "baseline", "delta"
        ],
        "schema_migrations": ["version", "applied_at"],
    }
    for table, expected in columns.items():
        assert [r[1] for r in query(store_path, f"PRAGMA table_info({table})")] == expected
    pk = sorted((r[5], r[1]) for r in query(store_path, "PRAGMA table_info(trace_events)") if r[5])
    assert pk == [(1, "trace_id"), (2, "seq")]
    pk = sorted((r[5], r[1]) for r in query(store_path, "PRAGMA table_info(eval_group_results)") if r[5])
    assert pk == [(1, "run_id"), (2, "group_name")]
    assert query(store_path, "SELECT version, applied_at FROM schema_migrations") == [(1, STAMP)]


def test_connection_uses_foreign_keys_wal_and_normal_sync(
    opened: SqliteTraceStore, store_path: Path
) -> None:
    conn = opened._conn
    assert conn is not None
    assert conn.execute("PRAGMA foreign_keys").fetchone() == (1,)
    assert conn.execute("PRAGMA journal_mode").fetchone() == ("wal",)
    assert conn.execute("PRAGMA synchronous").fetchone() == (1,)  # NORMAL
    assert query(store_path, "PRAGMA journal_mode") == [("wal",)]
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO trace_events (trace_id, seq, at, kind, data_json) "
            "VALUES ('ghost', 1, 'x', 'reply.delta', '{}')"
        )


def test_sequence_must_be_positive_at_the_database_level(opened: SqliteTraceStore) -> None:
    ok(opened.append(ev("t1", 1)))
    conn = opened._conn
    assert conn is not None
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO trace_events (trace_id, seq, at, kind, data_json) "
            "VALUES ('t1', 0, 'x', 'reply.delta', '{}')"
        )


def test_reopening_keeps_rows_and_applies_nothing(store_path: Path, fixed_clock: Clock) -> None:
    make_v1_database(store_path, fixed_clock)
    before = snapshot(store_path)
    with ok(SqliteTraceStore.open(store_path, fixed_clock)) as store:
        assert store.backups == ()
        assert len(ok(store.read_trace(TraceId("t1")))) == 2
    assert snapshot(store_path) == before
    assert query(store_path, "SELECT version FROM schema_migrations") == [(1,)]
    assert list(store_path.parent.glob("*.bak")) == []


def test_stored_json_is_compact_and_sorted(opened: SqliteTraceStore, store_path: Path) -> None:
    ok(opened.append(ev("t1", 1)))
    [(raw,)] = query(store_path, "SELECT data_json FROM trace_events")
    assert raw == (
        '{"at":"2025-03-04T05:06:07.123456Z","data":{"chars":4},"kind":"reply.delta",'
        '"schema_version":1,"seq":1,"trace_id":"t1"}'
    )


# --- privacy ----------------------------------------------------------------


def test_request_summary_is_shape_only_and_rejected_text_never_reaches_the_file(
    opened: SqliteTraceStore, store_path: Path
) -> None:
    words = "".join(["my ", "secret ", "plan ", "is ", "pineapple"])  # built at runtime
    rejected = make_event("t1", 1, T0, EventKind.INPUT_RECEIVED, {"chars": 9, "channel": words})
    assert isinstance(rejected, Err)
    assert isinstance(opened.read_trace(TraceId("t1")), Err)  # nothing was stored
    ok(opened.append(ev("t1", 1, EventKind.INPUT_RECEIVED)))
    [summary] = ok(opened.list_traces())
    assert summary.request_summary == "chat, 42 chars"
    conn = opened._conn
    assert conn is not None
    for needle in ("pineapple", "secret"):
        assert not any(needle in line for line in conn.iterdump())


# --- corruption and failure -------------------------------------------------


def test_damaged_row_is_a_typed_error_and_other_traces_still_read(
    opened: SqliteTraceStore, store_path: Path
) -> None:
    ok(opened.append(ev("bad", 1)))
    ok(opened.append(ev("bad", 2)))
    ok(opened.append(ev("good", 1)))
    execute(store_path, "UPDATE trace_events SET data_json = '{not json' WHERE trace_id = 'bad' AND seq = 2")
    assert err(opened.read_trace(TraceId("bad"))).code == CORRUPT_ROW
    assert len(ok(opened.read_trace(TraceId("good")))) == 1
    assert {s.trace_id for s in ok(opened.list_traces())} == {"bad", "good"}


def test_row_whose_columns_disagree_with_its_json_is_corrupt(
    opened: SqliteTraceStore, store_path: Path
) -> None:
    ok(opened.append(ev("t1", 1)))
    execute(store_path, "UPDATE trace_events SET kind = 'tool.result'")
    assert err(opened.read_trace(TraceId("t1"))).code == CORRUPT_ROW


def test_json_that_fails_event_validation_is_corrupt(
    opened: SqliteTraceStore, store_path: Path
) -> None:
    ok(opened.append(ev("t1", 1)))
    execute(store_path, "UPDATE trace_events SET data_json = REPLACE(data_json, '\"chars\":4', '\"chars\":\"x\"')")
    error = err(opened.read_trace(TraceId("t1")))
    assert error.code == CORRUPT_ROW
    assert "chars" not in error.safe_message


def test_failed_append_rolls_back_completely(
    opened: SqliteTraceStore, store_path: Path
) -> None:
    execute(
        store_path,
        "CREATE TRIGGER boom BEFORE INSERT ON trace_events "
        "BEGIN SELECT RAISE(ABORT, 'boom-secret'); END",
    )
    error = err(opened.append(ev("t1", 1, EventKind.INPUT_RECEIVED)))
    assert error.code == WRITE_FAILED
    assert_safe(error, store_path, "boom", "INSERT", "trace_events")
    assert query(store_path, "SELECT COUNT(*) FROM traces") == [(0,)]
    assert query(store_path, "SELECT COUNT(*) FROM trace_events") == [(0,)]
    execute(store_path, "DROP TRIGGER boom")
    ok(opened.append(ev("t1", 1, EventKind.INPUT_RECEIVED)))  # the store is still usable
    assert query(store_path, "SELECT COUNT(*) FROM traces") == [(1,)]


def test_duplicate_error_text_is_safe(opened: SqliteTraceStore, store_path: Path) -> None:
    ok(opened.append(ev("t1", 1)))
    error = err(opened.append(ev("t1", 1)))
    assert error.code == DUPLICATE_SEQUENCE
    assert_safe(error, store_path, "INSERT", "trace_events", "t1")


def test_event_built_without_validation_is_rejected_not_stored(opened: SqliteTraceStore) -> None:
    naive = TraceEvent(
        trace_id=TraceId("t1"),
        seq=1,
        at=datetime(2025, 1, 1, 0, 0, 0),
        kind=EventKind.REPLY_DELTA,
        data={"chars": 4},
    )
    assert err(opened.append(naive)).code == "trace_event_invalid"
    assert isinstance(opened.read_trace(TraceId("t1")), Err)


def test_open_failures_are_typed_and_leak_no_path(tmp_path: Path, fixed_clock: Clock) -> None:
    missing = tmp_path / "no-such-dir" / "x.sqlite3"
    error = err(SqliteTraceStore.open(missing, fixed_clock))
    assert error.code == STORE_UNAVAILABLE
    assert_safe(error, missing)
    garbage = tmp_path / "garbage.sqlite3"
    garbage.write_bytes(b"this is not a database" * 100)
    error = err(SqliteTraceStore.open(garbage, fixed_clock))
    assert error.code == STORE_UNAVAILABLE
    assert_safe(error, garbage)


# --- lifecycle --------------------------------------------------------------


def test_closed_store_returns_typed_errors_and_close_is_idempotent(
    store_path: Path, fixed_clock: Clock
) -> None:
    store = ok(SqliteTraceStore.open(store_path, fixed_clock))
    store.close()
    store.close()
    assert err(store.append(ev("t1", 1))).code == STORE_CLOSED
    assert err(store.read_trace(TraceId("t1"))).code == STORE_CLOSED
    assert err(store.list_traces()).code == STORE_CLOSED


def test_directory_can_be_removed_after_close(tmp_path: Path, fixed_clock: Clock) -> None:
    folder = tmp_path / "db"
    folder.mkdir()
    with ok(SqliteTraceStore.open(folder / "t.sqlite3", fixed_clock)) as store:
        ok(store.append(ev("t1", 1)))
    shutil.rmtree(folder)
    assert not folder.exists()


def test_store_can_be_used_from_another_thread(opened: SqliteTraceStore) -> None:
    results: list[Result[None, MellowError]] = []
    worker = threading.Thread(target=lambda: results.append(opened.append(ev("t1", 1))))
    worker.start()
    worker.join()
    assert isinstance(results[0], Ok)
    assert len(ok(opened.read_trace(TraceId("t1")))) == 1


# --- migrations -------------------------------------------------------------


def test_migration_applies_with_no_row_loss_and_makes_a_backup(
    store_path: Path, fixed_clock: Clock
) -> None:
    make_v1_database(store_path, fixed_clock)
    before = snapshot(store_path)
    assert (len(before["traces"]), len(before["events"])) == (2, 3)

    with ok(SqliteTraceStore.open(store_path, fixed_clock, migrations=(*MIGRATIONS, V2))) as store:
        [backup] = store.backups
        assert len(ok(store.read_trace(TraceId("t1")))) == 2

    assert snapshot(store_path) == before
    assert query(store_path, "SELECT version FROM schema_migrations ORDER BY version") == [(1,), (2,)]
    assert "note" in [r[1] for r in query(store_path, "PRAGMA table_info(traces)")]
    assert backup == store_path.with_name(store_path.name + ".pre-v2.bak")
    assert backup.exists()
    assert query(backup, "SELECT COUNT(*) FROM traces") == [(2,)]
    assert query(backup, "SELECT COUNT(*) FROM trace_events") == [(3,)]
    assert snapshot(backup) == before
    assert query(backup, "SELECT version FROM schema_migrations") == [(1,)]


def test_second_backup_never_overwrites_the_first(store_path: Path, fixed_clock: Clock) -> None:
    make_v1_database(store_path, fixed_clock)
    first = store_path.with_name(store_path.name + ".pre-v2.bak")
    first.write_bytes(b"older backup")
    with ok(SqliteTraceStore.open(store_path, fixed_clock, migrations=(*MIGRATIONS, V2))) as store:
        [backup] = store.backups
    assert backup != first
    assert first.read_bytes() == b"older backup"
    assert backup.exists()


def test_failing_migration_rolls_back_and_leaves_v1_intact(
    store_path: Path, fixed_clock: Clock
) -> None:
    make_v1_database(store_path, fixed_clock)
    before = snapshot(store_path)
    broken = Migration(
        2,
        "fails halfway",
        sql=(
            "ALTER TABLE traces ADD COLUMN half_done TEXT",
            "INSERT INTO no_such_table_xyz VALUES (1)",
        ),
    )
    error = err(SqliteTraceStore.open(store_path, fixed_clock, migrations=(*MIGRATIONS, broken)))
    assert error.code == MIGRATION_FAILED
    assert "2" in error.safe_message
    assert_safe(error, store_path, "ALTER", "no_such_table_xyz", "half_done", "INSERT")
    assert snapshot(store_path) == before
    assert query(store_path, "SELECT version FROM schema_migrations") == [(1,)]
    assert "half_done" not in [r[1] for r in query(store_path, "PRAGMA table_info(traces)")]
    # The database still opens at v1 afterwards.
    with ok(SqliteTraceStore.open(store_path, fixed_clock)) as store:
        assert len(ok(store.read_trace(TraceId("t1")))) == 2


def test_callable_migration_that_raises_is_rolled_back_without_leaking_its_message(
    store_path: Path, fixed_clock: Clock
) -> None:
    make_v1_database(store_path, fixed_clock)

    def run(conn: sqlite3.Connection) -> None:
        conn.execute("ALTER TABLE traces ADD COLUMN partial TEXT")
        raise RuntimeError("password=hunter2 /private/path")

    error = err(
        SqliteTraceStore.open(
            store_path, fixed_clock, migrations=(*MIGRATIONS, Migration(2, "raises", run=run))
        )
    )
    assert error.code == MIGRATION_FAILED
    assert_safe(error, store_path, "hunter2", "/private/path", "partial")
    assert "partial" not in [r[1] for r in query(store_path, "PRAGMA table_info(traces)")]
    assert query(store_path, "SELECT version FROM schema_migrations") == [(1,)]


def test_database_from_a_newer_version_is_refused_and_untouched(
    store_path: Path, fixed_clock: Clock
) -> None:
    make_v1_database(store_path, fixed_clock)
    execute(store_path, "INSERT INTO schema_migrations (version, applied_at) VALUES (99, 'x')")
    before = snapshot(store_path)
    error = err(SqliteTraceStore.open(store_path, fixed_clock))
    assert error.code == SCHEMA_TOO_NEW
    assert_safe(error, store_path)
    assert snapshot(store_path) == before
    assert list(store_path.parent.glob("*.bak")) == []


def test_rerunning_migrations_is_a_no_op(store_path: Path, fixed_clock: Clock) -> None:
    make_v1_database(store_path, fixed_clock)
    migrations = (*MIGRATIONS, V2)
    ok(SqliteTraceStore.open(store_path, fixed_clock, migrations=migrations)).close()
    log = query(store_path, "SELECT version, applied_at FROM schema_migrations ORDER BY version")
    with ok(SqliteTraceStore.open(store_path, fixed_clock, migrations=migrations)) as store:
        assert store.backups == ()
    assert query(store_path, "SELECT version, applied_at FROM schema_migrations ORDER BY version") == log
    assert len(list(store_path.parent.glob("*.bak"))) == 1


def test_fresh_database_is_not_backed_up(store_path: Path, fixed_clock: Clock) -> None:
    with ok(SqliteTraceStore.open(store_path, fixed_clock, migrations=(*MIGRATIONS, V2))) as store:
        assert store.backups == ()
    assert list(store_path.parent.glob("*.bak")) == []
    assert query(store_path, "SELECT version FROM schema_migrations ORDER BY version") == [(1,), (2,)]


def test_applied_at_comes_from_the_injected_clock(store_path: Path, fixed_clock: Clock) -> None:
    ok(SqliteTraceStore.open(store_path, fixed_clock)).close()
    assert query(store_path, "SELECT applied_at FROM schema_migrations") == [(STAMP,)]


@pytest.mark.parametrize("versions", [(2,), (1, 3), (1, 1)])
def test_malformed_migration_list_is_a_programming_error(
    store_path: Path, fixed_clock: Clock, versions: tuple[int, ...]
) -> None:
    migrations = tuple(Migration(v, "x") for v in versions)
    with pytest.raises(ValueError):
        SqliteTraceStore.open(store_path, fixed_clock, migrations=migrations)


def test_backup_failure_blocks_the_migration(
    store_path: Path, fixed_clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_v1_database(store_path, fixed_clock)
    before = snapshot(store_path)

    real_connect = sqlite3.connect

    def refuse(database: object, *args: object, **kwargs: object) -> sqlite3.Connection:
        if str(database).endswith(".bak"):
            raise sqlite3.OperationalError("cannot open backup")
        return real_connect(database, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("mellow.adapters.sqlite_trace_store.sqlite3.connect", refuse)
    error = err(SqliteTraceStore.open(store_path, fixed_clock, migrations=(*MIGRATIONS, V2)))
    assert error.code == BACKUP_FAILED
    monkeypatch.undo()
    assert snapshot(store_path) == before
    assert query(store_path, "SELECT version FROM schema_migrations") == [(1,)]
