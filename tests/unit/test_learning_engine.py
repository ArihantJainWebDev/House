"""Unit tests for M03 Learning Engine: feedback capture, learned changes, gate, activate, revert."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest

from mellow.learning.errors import FailureCode, LearningFailure
from mellow.learning.service import LearningEngine
from mellow.learning.types import (
    ChangeId,
    ChangeState,
    Feedback,
    FeedbackId,
    FeedbackKind,
    LearnedChange,
    SettingKey,
    SettingValue,
    new_change_id,
    new_feedback_id,
)
from mellow.ports.self_awareness import BehaviorSettings, FeedbackStore, LearnedChangeStore
from mellow.shared.types import Err, Ok


class FakeFeedbackStore:
    """In-memory feedback store for testing."""

    def __init__(self) -> None:
        self.feedbacks: dict[str, Feedback] = {}
        self.by_turn: dict[str, list[str]] = {}

    def append(self, feedback: Feedback) -> Result[FeedbackId, LearningFailure]:
        if feedback.feedback_id in self.feedbacks:
            return Err(LearningFailure(FailureCode.CONFLICT))
        self.feedbacks[feedback.feedback_id] = feedback
        self.by_turn.setdefault(feedback.turn_ref, []).append(feedback.feedback_id)
        return Ok(feedback.feedback_id)

    def get(self, feedback_id: FeedbackId) -> Result[Feedback | None, LearningFailure]:
        return Ok(self.feedbacks.get(feedback_id))

    def for_turn(self, turn_ref: str) -> Result[list[Feedback], LearningFailure]:
        ids = self.by_turn.get(turn_ref, [])
        return Ok([self.feedbacks[i] for i in ids if i in self.feedbacks])


class FakeLearnedChangeStore:
    """In-memory learned change store for testing."""

    def __init__(self) -> None:
        self.changes: dict[str, LearnedChange] = {}

    def append(self, change: LearnedChange) -> Result[ChangeId, LearningFailure]:
        if change.change_id in self.changes:
            return Err(LearningFailure(FailureCode.CONFLICT))
        self.changes[change.change_id] = change
        return Ok(change.change_id)

    def active(self) -> Result[list[LearnedChange], LearningFailure]:
        return Ok([c for c in self.changes.values() if c.state is ChangeState.ACTIVE])

    def mark_reverted(self, change_id: ChangeId, reverted_at: datetime) -> Result[LearnedChange, LearningFailure]:
        if change_id not in self.changes:
            return Err(LearningFailure(FailureCode.NOT_FOUND))
        change = self.changes[change_id]
        # Mark reverted by creating a new frozen instance
        import dataclasses

        reverted = dataclasses.replace(change, state=ChangeState.REVERTED, reverted_at=reverted_at)
        self.changes[change_id] = reverted
        return Ok(reverted)

    def history(self) -> Result[list[LearnedChange], LearningFailure]:
        return Ok(list(self.changes.values()))


class FakeBehaviorSettings:
    """In-memory behavior settings for testing."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {"reply_detail": "0.500", "tool_detail": "0.500", "memory_recency_weight": "0.500"}

    def current(self, key: SettingKey) -> Result[SettingValue, LearningFailure]:
        if str(key) not in self.values:
            return Err(LearningFailure(FailureCode.NOT_FOUND))
        return Ok(SettingValue(key, self.values[str(key)]))

    def apply(self, key: SettingKey, value: SettingValue) -> Result[SettingValue, LearningFailure]:
        if str(key) != str(value.key):
            return Err(LearningFailure(FailureCode.SETTING_RANGE))
        try:
            float_val = float(value.text)
        except (TypeError, ValueError):
            return Err(LearningFailure(FailureCode.SETTING_RANGE))
        if not 0.0 <= float_val <= 1.0:
            return Err(LearningFailure(FailureCode.SETTING_RANGE))
        previous = self.values.get(str(key), "0.500")
        self.values[str(key)] = value.text
        return Ok(SettingValue(key, previous))


class TestFeedbackCapture:
    def test_record_feedback_stores_feedback(self) -> None:
        store = FakeFeedbackStore()
        change_store = FakeLearnedChangeStore()
        settings = FakeBehaviorSettings()
        engine = LearningEngine(store, change_store, settings)

        result = engine.record_feedback("session=1;turn=1", FeedbackKind.RATING, "fictional rating feedback")
        assert isinstance(result, Ok)
        assert result.value in store.feedbacks
        fb = store.feedbacks[result.value]
        assert fb.kind is FeedbackKind.RATING
        assert fb.payload == "fictional rating feedback"

    def test_record_feedback_rejects_invalid_payload(self) -> None:
        store = FakeFeedbackStore()
        change_store = FakeLearnedChangeStore()
        settings = FakeBehaviorSettings()
        engine = LearningEngine(store, change_store, settings)

        result = engine.record_feedback("session=1;turn=1", FeedbackKind.CORRECTION, "bad|pipes|")
        assert isinstance(result, Err)
        assert result.error.failure_code is FailureCode.VALIDATION


class TestDeriveChanges:
    def test_dismissal_derives_tool_detail_change(self) -> None:
        store = FakeFeedbackStore()
        change_store = FakeLearnedChangeStore()
        settings = FakeBehaviorSettings()
        engine = LearningEngine(store, change_store, settings)

        fb_result = engine.record_feedback("session=1;turn=1", FeedbackKind.DISMISSAL, "fictional dismissal feedback")
        assert isinstance(fb_result, Ok)

        result = engine.derive_changes(fb_result.value)
        assert isinstance(result, Ok)
        changes = result.value
        assert len(changes) == 1
        change = changes[0]
        assert change.target == SettingKey("tool_detail")
        assert change.state is ChangeState.ACTIVE
        assert change.feedback_ids == (fb_result.value,)
        assert "dismissed" in change.reason.casefold()

    def test_correction_derives_reply_detail_change(self) -> None:
        store = FakeFeedbackStore()
        change_store = FakeLearnedChangeStore()
        settings = FakeBehaviorSettings()
        engine = LearningEngine(store, change_store, settings)

        fb_result = engine.record_feedback("session=1;turn=1", FeedbackKind.CORRECTION, "fictional correction feedback")
        assert isinstance(fb_result, Ok)

        result = engine.derive_changes(fb_result.value)
        assert isinstance(result, Ok)
        changes = result.value
        assert len(changes) == 1
        change = changes[0]
        assert change.target == SettingKey("reply_detail")
        assert change.state is ChangeState.ACTIVE

    def test_rating_derives_memory_recency_change(self) -> None:
        store = FakeFeedbackStore()
        change_store = FakeLearnedChangeStore()
        settings = FakeBehaviorSettings()
        engine = LearningEngine(store, change_store, settings)

        fb_result = engine.record_feedback("session=1;turn=1", FeedbackKind.RATING, "fictional rating feedback")
        assert isinstance(fb_result, Ok)

        result = engine.derive_changes(fb_result.value)
        assert isinstance(result, Ok)
        changes = result.value
        assert len(changes) == 1
        change = changes[0]
        assert change.target == SettingKey("memory_recency_weight")


class TestGateChanges:
    def test_gate_approves_when_evaluation_passes(self) -> None:
        store = FakeFeedbackStore()
        change_store = FakeLearnedChangeStore()
        settings = FakeBehaviorSettings()
        engine = LearningEngine(store, change_store, settings)

        change = LearnedChange(
            change_id=new_change_id(),
            target=SettingKey("reply_detail"),
            before=SettingValue(SettingKey("reply_detail"), "0.500"),
            after=SettingValue(SettingKey("reply_detail"), "0.400"),
            reason="fictional reason",
            feedback_ids=(new_feedback_id(),),
            state=ChangeState.ACTIVE,
            created_at=None,
            reverted_at=None,
        )

        result = engine.gate_changes([change], evaluation_verdict_passed=True, failing_groups=[])
        assert isinstance(result, Ok)
        assert len(result.value) == 1

    def test_gate_rejects_when_evaluation_fails(self) -> None:
        store = FakeFeedbackStore()
        change_store = FakeLearnedChangeStore()
        settings = FakeBehaviorSettings()
        engine = LearningEngine(store, change_store, settings)

        change = LearnedChange(
            change_id=new_change_id(),
            target=SettingKey("reply_detail"),
            before=SettingValue(SettingKey("reply_detail"), "0.500"),
            after=SettingValue(SettingKey("reply_detail"), "0.400"),
            reason="fictional reason",
            feedback_ids=(new_feedback_id(),),
            state=ChangeState.ACTIVE,
            created_at=None,
            reverted_at=None,
        )

        result = engine.gate_changes([change], evaluation_verdict_passed=False, failing_groups=["memory_recall"])
        assert isinstance(result, Err)
        assert result.error.failure_code is FailureCode.GATE_REJECTED

    def test_gate_rejects_when_group_below_baseline(self) -> None:
        store = FakeFeedbackStore()
        change_store = FakeLearnedChangeStore()
        settings = FakeBehaviorSettings()
        engine = LearningEngine(store, change_store, settings)

        change = LearnedChange(
            change_id=new_change_id(),
            target=SettingKey("reply_detail"),
            before=SettingValue(SettingKey("reply_detail"), "0.500"),
            after=SettingValue(SettingKey("reply_detail"), "0.400"),
            reason="fictional reason",
            feedback_ids=(new_feedback_id(),),
            state=ChangeState.ACTIVE,
            created_at=None,
            reverted_at=None,
        )

        result = engine.gate_changes([change], evaluation_verdict_passed=True, failing_groups=["memory_recall"])
        assert isinstance(result, Err)
        assert result.error.failure_code is FailureCode.GATE_REJECTED


class TestActivateAndRevert:
    def test_activate_applies_setting_and_stores_change(self) -> None:
        store = FakeFeedbackStore()
        change_store = FakeLearnedChangeStore()
        settings = FakeBehaviorSettings()
        engine = LearningEngine(store, change_store, settings)

        change = LearnedChange(
            change_id=new_change_id(),
            target=SettingKey("reply_detail"),
            before=SettingValue(SettingKey("reply_detail"), "0.500"),
            after=SettingValue(SettingKey("reply_detail"), "0.600"),
            reason="fictional derivation",
            feedback_ids=(new_feedback_id(),),
            state=ChangeState.ACTIVE,
            created_at=None,
            reverted_at=None,
        )

        result = engine.activate([change])
        assert isinstance(result, Ok)
        assert len(result.value) == 1
        # Verify setting was applied
        current = settings.current(SettingKey("reply_detail"))
        assert isinstance(current, Ok)
        assert current.value.text == "0.600"
        # Verify change was stored
        active = change_store.active()
        assert isinstance(active, Ok)
        assert len(active.value) == 1

    def test_activate_rejects_out_of_range_value(self) -> None:
        store = FakeFeedbackStore()
        change_store = FakeLearnedChangeStore()
        settings = FakeBehaviorSettings()
        engine = LearningEngine(store, change_store, settings)

        change = LearnedChange(
            change_id=new_change_id(),
            target=SettingKey("reply_detail"),
            before=SettingValue(SettingKey("reply_detail"), "0.500"),
            after=SettingValue(SettingKey("reply_detail"), "1.500"),
            reason="fictional derivation",
            feedback_ids=(new_feedback_id(),),
            state=ChangeState.ACTIVE,
            created_at=None,
            reverted_at=None,
        )

        result = engine.activate([change])
        assert isinstance(result, Err)
        assert result.error.failure_code is FailureCode.SETTING_RANGE

    def test_revert_restores_previous_value(self) -> None:
        store = FakeFeedbackStore()
        change_store = FakeLearnedChangeStore()
        settings = FakeBehaviorSettings()
        engine = LearningEngine(store, change_store, settings)

        change = LearnedChange(
            change_id=new_change_id(),
            target=SettingKey("reply_detail"),
            before=SettingValue(SettingKey("reply_detail"), "0.500"),
            after=SettingValue(SettingKey("reply_detail"), "0.600"),
            reason="fictional derivation",
            feedback_ids=(new_feedback_id(),),
            state=ChangeState.ACTIVE,
            created_at=None,
            reverted_at=None,
        )

        activate_result = engine.activate([change])
        assert isinstance(activate_result, Ok)

        # Revert
        revert_result = engine.revert(change.change_id)
        assert isinstance(revert_result, Ok)
        reverted = revert_result.value
        assert reverted.state is ChangeState.REVERTED
        assert reverted.reverted_at is not None

        # Verify setting was restored
        current = settings.current(SettingKey("reply_detail"))
        assert isinstance(current, Ok)
        assert current.value.text == "0.500"

    def test_revert_unknown_change_returns_not_found(self) -> None:
        store = FakeFeedbackStore()
        change_store = FakeLearnedChangeStore()
        settings = FakeBehaviorSettings()
        engine = LearningEngine(store, change_store, settings)

        result = engine.revert(ChangeId("nonexistent-change"))
        assert isinstance(result, Err)
        assert result.error.failure_code is FailureCode.NOT_FOUND
