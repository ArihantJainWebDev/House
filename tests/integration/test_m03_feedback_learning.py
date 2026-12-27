"""Integration tests for M03 feedback capture, learned changes, gate, activate, revert."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest

from mellow.adapters.sqlite_behavior_settings import SqliteBehaviorSettings
from mellow.adapters.sqlite_feedback_store import SqliteFeedbackStore
from mellow.adapters.sqlite_learned_change_store import SqliteLearnedChangeStore
from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.adapters.system_clock import SystemClock
from mellow.learning.service import LearningEngine
from mellow.learning.types import FeedbackKind, SettingKey, SettingValue, new_change_id, new_feedback_id
from mellow.shared.types import Err, Ok


def _open_trace_store(tmp_path, clock):
    result = SqliteTraceStore.open(tmp_path / "trace.sqlite3", clock)
    assert isinstance(result, Ok)
    return result.value


class TestFeedbackLearningIntegration:
    def test_full_feedback_learning_flow(self, tmp_path) -> None:
        """End-to-end: record feedback, derive change, gate, activate, revert."""
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        conn = store.connection

        feedback_store = SqliteFeedbackStore(conn)
        change_store = SqliteLearnedChangeStore(conn)
        settings = SqliteBehaviorSettings(conn)
        engine = LearningEngine(feedback_store, change_store, settings)

        # 1. Record feedback
        fb_result = engine.record_feedback(
            "session=1;turn=3", FeedbackKind.DISMISSAL, "fictional dismissal feedback"
        )
        assert isinstance(fb_result, Ok)

        # 2. Derive change
        derive_result = engine.derive_changes(fb_result.value)
        assert isinstance(derive_result, Ok)
        changes = derive_result.value
        assert len(changes) == 1
        change = changes[0]
        assert change.target.value == "tool_detail"
        assert change.state.value == "active"

        # 3. Gate - approve (no failing groups)
        gate_result = engine.gate_changes([change], evaluation_verdict_passed=True, failing_groups=[])
        assert isinstance(gate_result, Ok)

        # 4. Activate
        activate_result = engine.activate([change])
        assert isinstance(activate_result, Ok)
        current = settings.current(change.target)
        assert isinstance(current, Ok)
        assert current.value.text != change.before.text

        # 5. Revert
        revert_result = engine.revert(change.change_id, datetime(2026, 12, 27, 11, 0, 0, tzinfo=UTC))
        assert isinstance(revert_result, Ok)
        assert revert_result.value.state.value == "reverted"
        current2 = settings.current(change.target)
        assert isinstance(current2, Ok)
        assert current2.value.text == change.before.text

    def test_gate_rejects_score_lowering_change(self, tmp_path) -> None:
        """A learned change that lowers an eval score is rejected."""
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        conn = store.connection

        feedback_store = SqliteFeedbackStore(conn)
        change_store = SqliteLearnedChangeStore(conn)
        settings = SqliteBehaviorSettings(conn)
        engine = LearningEngine(feedback_store, change_store, settings)

        fb_result = engine.record_feedback(
            "session=1;turn=1", FeedbackKind.RATING, "fictional rating feedback"
        )
        assert isinstance(fb_result, Ok)

        derive_result = engine.derive_changes(fb_result.value)
        assert isinstance(derive_result, Ok)
        change = derive_result.value[0]

        # Gate rejects when a group is below baseline
        gate_result = engine.gate_changes(
            [change], evaluation_verdict_passed=True, failing_groups=["memory_recall"]
        )
        assert isinstance(gate_result, Err)

        # Nothing was applied
        current = settings.current(change.target)
        assert isinstance(current, Ok)
        assert current.value.text == change.before.text

    def test_settings_apply_validates_range(self, tmp_path) -> None:
        """Out-of-range setting values are rejected."""
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        conn = store.connection

        settings = SqliteBehaviorSettings(conn)
        current = settings.current(SettingKey("reply_detail"))
        assert isinstance(current, Ok)

        # Apply a valid value
        result = settings.apply(SettingKey("reply_detail"), current.value)
        assert isinstance(result, Ok)

        # Apply an out-of-range value
        bad_value = SettingValue(SettingKey("reply_detail"), "1.500")
        result = settings.apply(SettingKey("reply_detail"), bad_value)
        assert isinstance(result, Err)
