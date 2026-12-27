"""Unit tests for the M03 SqliteEvaluationHistoryStore adapter."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from mellow.adapters.sqlite_evaluation_history import SqliteEvaluationHistoryStore
from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.adapters.system_clock import SystemClock
from mellow.learning.errors import FailureCode
from mellow.shared.types import Err, Ok


def _open_trace_store(tmp_path, clock):
    result = SqliteTraceStore.open(tmp_path / "trace.sqlite3", clock)
    assert isinstance(result, Ok)
    return result.value


def _insert_eval_run(conn, run_id: int, build_id: int, started_at: str, verdict: str, summary_json: str = "{}") -> None:
    # Ensure the referenced build exists (foreign key constraint)
    conn.execute(
        "INSERT OR IGNORE INTO builds (id, version, commit_sha, built_at) VALUES (?, ?, ?, ?)",
        (build_id, "test-build", "abc123", started_at),
    )
    conn.execute(
        "INSERT INTO eval_runs (id, build_id, started_at, summary_json, verdict) VALUES (?, ?, ?, ?, ?)",
        (run_id, build_id, started_at, summary_json, verdict),
    )


def _insert_group_result(conn, run_id: int, group_name: str, score: float, passed: int, total: int, baseline: float | None = None, delta: float | None = None) -> None:
    conn.execute(
        "INSERT INTO eval_group_results (run_id, group_name, score, passed, total, baseline, delta) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (run_id, group_name, score, passed, total, baseline, delta),
    )


class TestLatestRunId:
    def test_returns_latest_run_id(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        history = SqliteEvaluationHistoryStore(store.connection)

        now = clock.now_utc()
        stamp = now.isoformat(timespec="seconds").replace("+00:00", "Z")
        _insert_eval_run(store.connection, 1, 1, stamp, "pass")
        _insert_eval_run(store.connection, 2, 1, stamp, "pass")

        result = history.latest_run_id()
        assert isinstance(result, Ok)
        assert result.value == "2"

    def test_returns_none_when_empty(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        history = SqliteEvaluationHistoryStore(store.connection)

        result = history.latest_run_id()
        assert isinstance(result, Ok)
        assert result.value is None


class TestGroupResults:
    def test_returns_group_scores_and_baselines(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        history = SqliteEvaluationHistoryStore(store.connection)

        stamp = "2026-12-27T10:00:00Z"
        _insert_eval_run(store.connection, 1, 1, stamp, "pass")
        _insert_group_result(store.connection, 1, "capability_manifest", 1.0, 1, 1, 1.0, 0.0)
        _insert_group_result(store.connection, 1, "memory_recall", 0.83, 5, 6, 1.0, -0.17)

        result = history.group_results("1")
        assert isinstance(result, Ok)
        groups = {name: (score, baseline) for name, score, baseline in result.value}
        assert groups["capability_manifest"] == (1.0, 1.0)
        assert groups["memory_recall"] == (0.83, 1.0)

    def test_returns_empty_for_unknown_run(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        history = SqliteEvaluationHistoryStore(store.connection)

        result = history.group_results("99999")
        assert isinstance(result, Ok)
        assert result.value == ()

    def test_rejects_invalid_run_id(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        history = SqliteEvaluationHistoryStore(store.connection)

        result = history.group_results("not-an-integer")
        assert isinstance(result, Err)
        assert result.error.failure_code is FailureCode.VALIDATION


class TestRunsSince:
    def test_returns_runs_after_timestamp(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        history = SqliteEvaluationHistoryStore(store.connection)

        t1 = datetime(2026, 12, 27, 9, 0, 0, tzinfo=UTC)
        t2 = datetime(2026, 12, 27, 10, 0, 0, tzinfo=UTC)
        stamp1 = t1.isoformat(timespec="seconds").replace("+00:00", "Z")
        stamp2 = t2.isoformat(timespec="seconds").replace("+00:00", "Z")
        _insert_eval_run(store.connection, 1, 1, stamp1, "pass")
        _insert_eval_run(store.connection, 2, 1, stamp2, "pass")

        since = datetime(2026, 12, 27, 9, 30, 0, tzinfo=UTC)
        result = history.runs_since(since)
        assert isinstance(result, Ok)
        assert "2" in result.value

    def test_requires_aware_timestamp(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        history = SqliteEvaluationHistoryStore(store.connection)

        result = history.runs_since(datetime(2026, 12, 27))
        assert isinstance(result, Err)
        assert result.error.failure_code is FailureCode.VALIDATION
