"""SQLite implementation of the EvaluationHistoryStore port (M03 task 4.1).

Reads evaluation run data from the Trace Store's existing ``eval_runs`` and
``eval_group_results`` tables, which were created by migration v1 in m01 CP2.
No new migration is added: the tables already exist and are owned by the trace
store's migration sequence.

The adapter only reads evaluation history; it never writes.  Scores and
baselines come from stored run data, so the Self Model can report weakness
awareness without re-running scenarios.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Final

from mellow.adapters.sqlite_trace_store import (
    MIGRATION_FAILED,
    SCHEMA_TOO_NEW,
    STORE_UNAVAILABLE,
    format_timestamp,
    parse_timestamp,
)
from mellow.learning.errors import FailureCode, LearningFailure
from mellow.ports.self_awareness import EvaluationHistoryStore
from mellow.shared.types import Err, Ok, Result

_ERROR_MAP: Final[dict[str, FailureCode]] = {
    STORE_UNAVAILABLE: FailureCode.STORAGE,
    SCHEMA_TOO_NEW: FailureCode.STORAGE,
    MIGRATION_FAILED: FailureCode.STORAGE,
}

_SELECT_LATEST_RUN_ID = (
    "SELECT id FROM eval_runs ORDER BY id DESC LIMIT 1"
)
_SELECT_GROUP_RESULTS = (
    "SELECT group_name, score, baseline FROM eval_group_results "
    "WHERE run_id = ? ORDER BY group_name"
)
_SELECT_RUNS_SINCE = (
    "SELECT id, started_at FROM eval_runs WHERE started_at > ? ORDER BY id ASC"
)


def _map_error(exc: sqlite3.Error) -> LearningFailure:
    if isinstance(exc, sqlite3.OperationalError):
        message = str(exc).casefold()
        if "locked" in message or "busy" in message:
            return LearningFailure(FailureCode.STORAGE)
        if "no such table" in message:
            return LearningFailure(FailureCode.STORAGE)
    mapped = _ERROR_MAP.get(str(exc).casefold(), None)
    if mapped is not None:
        return LearningFailure(mapped)
    return LearningFailure(FailureCode.STORAGE)


class SqliteEvaluationHistoryStore:
    """``EvaluationHistoryStore`` backed by the Trace Store's SQLite connection."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def latest_run_id(self) -> Result[str | None, LearningFailure]:
        """Return the most recent evaluation run id, or ``None`` when empty."""
        if self._conn is None:
            return Err(LearningFailure(FailureCode.STORAGE))
        try:
            row = self._conn.execute(_SELECT_LATEST_RUN_ID).fetchone()
        except sqlite3.Error as exc:  # noqa: BLE001
            return Err(_map_error(exc))
        if row is None:
            return Ok(None)
        run_id = row[0]
        return Ok(str(run_id) if isinstance(run_id, int) else None)

    def group_results(self, run_id: str) -> Result[Sequence[tuple[str, float, float]], LearningFailure]:
        """Return (group name, score, baseline/target) tuples for one run."""
        if self._conn is None:
            return Err(LearningFailure(FailureCode.STORAGE))
        try:
            run_id_int = int(run_id)
        except (TypeError, ValueError):
            return Err(LearningFailure(FailureCode.VALIDATION))
        try:
            rows = self._conn.execute(_SELECT_GROUP_RESULTS, (run_id_int,)).fetchall()
        except sqlite3.Error as exc:  # noqa: BLE001
            return Err(_map_error(exc))
        results: list[tuple[str, float, float]] = []
        for group_name, score, baseline in rows:
            if not isinstance(group_name, str):
                continue
            score_value = float(score) if isinstance(score, (int, float)) and not isinstance(score, bool) else 0.0
            baseline_value = float(baseline) if isinstance(baseline, (int, float)) and not isinstance(baseline, bool) else 1.0
            results.append((group_name, score_value, baseline_value))
        return Ok(tuple(results))

    def runs_since(self, since: datetime) -> Result[Sequence[str], LearningFailure]:
        """Return run ids recorded at or after ``since``, oldest first."""
        if self._conn is None:
            return Err(LearningFailure(FailureCode.STORAGE))
        if not isinstance(since, datetime) or since.tzinfo is None:
            return Err(LearningFailure(FailureCode.VALIDATION))
        stamp = format_timestamp(since)
        try:
            rows = self._conn.execute(_SELECT_RUNS_SINCE, (stamp,)).fetchall()
        except sqlite3.Error as exc:  # noqa: BLE001
            return Err(_map_error(exc))
        run_ids: list[str] = []
        for row in rows:
            run_id = row[0]
            run_ids.append(str(run_id) if isinstance(run_id, int) else "")
        return Ok(tuple(run_id for run_id in run_ids if run_id))
