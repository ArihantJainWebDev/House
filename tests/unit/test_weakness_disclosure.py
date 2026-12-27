"""Unit tests for M03 weakness awareness in the Self Model service."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from mellow.adapters.sqlite_build_store import SqliteBuildStore
from mellow.adapters.sqlite_evaluation_history import SqliteEvaluationHistoryStore
from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.adapters.system_clock import SystemClock
from mellow.domain.self_model.service import SelfModelService
from mellow.shared.types import Ok


def _open_trace_store(tmp_path, clock):
    result = SqliteTraceStore.open(tmp_path / "trace.sqlite3", clock)
    assert isinstance(result, Ok)
    return result.value


def _insert_eval_run(conn, run_id: int, build_id: int, started_at: str, verdict: str, summary_json: str = "{}") -> None:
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


class TestWeakGroups:
    def test_returns_groups_below_baseline(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)
        history = SqliteEvaluationHistoryStore(store.connection)
        service = SelfModelService(build_store, evaluation_history_store=history)

        stamp = "2026-12-27T10:00:00Z"
        _insert_eval_run(store.connection, 1, 1, stamp, "pass")
        _insert_group_result(store.connection, 1, "capability_manifest", 1.0, 1, 1, 1.0, 0.0)
        _insert_group_result(store.connection, 1, "memory_recall", 0.83, 5, 6, 1.0, -0.17)
        _insert_group_result(store.connection, 1, "trace_integrity", 0.5, 1, 2, 1.0, -0.5)

        result = service.weak_groups()
        assert isinstance(result, Ok)
        weak = result.value
        assert len(weak) == 2
        names = sorted(w.group for w in weak)
        assert names == ["memory_recall", "trace_integrity"]
        recall = next(w for w in weak if w.group == "memory_recall")
        assert recall.score == 0.83
        assert recall.target == 1.0

    def test_returns_empty_when_all_above_baseline(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)
        history = SqliteEvaluationHistoryStore(store.connection)
        service = SelfModelService(build_store, evaluation_history_store=history)

        stamp = "2026-12-27T10:00:00Z"
        _insert_eval_run(store.connection, 1, 1, stamp, "pass")
        _insert_group_result(store.connection, 1, "capability_manifest", 1.0, 1, 1, 1.0, 0.0)
        _insert_group_result(store.connection, 1, "memory_recall", 1.0, 6, 6, 1.0, 0.0)

        result = service.weak_groups()
        assert isinstance(result, Ok)
        assert result.value == ()

    def test_returns_empty_when_no_eval_history(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)
        service = SelfModelService(build_store)

        result = service.weak_groups()
        assert isinstance(result, Ok)
        assert result.value == ()

    def test_returns_empty_when_no_runs(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)
        history = SqliteEvaluationHistoryStore(store.connection)
        service = SelfModelService(build_store, evaluation_history_store=history)

        result = service.weak_groups()
        assert isinstance(result, Ok)
        assert result.value == ()

    def test_life_story_includes_weak_groups(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)
        history = SqliteEvaluationHistoryStore(store.connection)
        service = SelfModelService(build_store, evaluation_history_store=history)

        stamp = "2026-12-27T10:00:00Z"
        _insert_eval_run(store.connection, 1, 1, stamp, "pass")
        _insert_group_result(store.connection, 1, "memory_recall", 0.83, 5, 6, 1.0, -0.17)

        result = service.life_story()
        assert isinstance(result, Ok)
        view = result.value
        assert len(view.weak_groups) == 1
        assert view.weak_groups[0].group == "memory_recall"
        assert view.weak_groups[0].score == 0.83
        assert view.weak_groups[0].target == 1.0


class TestWeaknessDisclosure:
    def test_weakness_disclosure_matches_weak_groups(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)
        history = SqliteEvaluationHistoryStore(store.connection)
        service = SelfModelService(build_store, evaluation_history_store=history)

        stamp = "2026-12-27T10:00:00Z"
        _insert_eval_run(store.connection, 1, 1, stamp, "pass")
        _insert_group_result(store.connection, 1, "memory_recall", 0.83, 5, 6, 1.0, -0.17)

        result = service.weakness_disclosure()
        assert isinstance(result, Ok)
        weak = result.value
        assert len(weak) == 1
        assert weak[0].group == "memory_recall"
        assert weak[0].score == 0.83
