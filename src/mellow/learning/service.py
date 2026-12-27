"""M03 Learning Engine: feedback capture, bounded learned changes, evaluation gating, activation, and revert.

All methods degrade gracefully on store or evaluation errors so that feedback
capture never blocks a reply and a score-lowering change never activates.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Sequence

from mellow.learning.errors import FailureCode, LearningFailure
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
from mellow.shared.types import Err, Ok, Result

_DERIVABLE_KINDS: Final = (FeedbackKind.CORRECTION, FeedbackKind.RATING, FeedbackKind.DISMISSAL)
"""Feedback kinds that can derive a learned change."""


class LearningEngine:
    """Coordinates feedback capture, derivation, gating, activation, and revert."""

    def __init__(
        self,
        feedback_store: FeedbackStore,
        change_store: LearnedChangeStore,
        settings: BehaviorSettings,
    ) -> None:
        self._feedback_store = feedback_store
        self._change_store = change_store
        self._settings = settings

    def record_feedback(
        self,
        turn_ref: str,
        kind: FeedbackKind,
        payload: str,
        created_at: datetime | None = None,
    ) -> Result[FeedbackId, Exception]:
        """Record one explicit Owner action on a past response or suggestion."""
        try:
            feedback = Feedback(
                feedback_id=new_feedback_id(),
                turn_ref=turn_ref,
                kind=kind,
                payload=payload,
                created_at=created_at,
            )
        except Exception:  # noqa: BLE001 - invalid feedback is an expected failure
            return Err(LearningFailure(FailureCode.VALIDATION))
        try:
            return self._feedback_store.append(feedback)
        except Exception:  # noqa: BLE001 - degrade, never block a reply
            return Err(LearningFailure(FailureCode.STORAGE))

    def derive_changes(
        self, feedback_id: FeedbackId
    ) -> Result[Sequence[LearnedChange], Exception]:
        """Derive bounded setting adjustments from recorded feedback.

        Deterministic domain logic: no model call derives changes.  Every
        derived change lists the feedback it derives from.
        """
        try:
            feedback_result = self._feedback_store.get(feedback_id)
            if isinstance(feedback_result, Err) or feedback_result.value is None:
                return Err(LearningFailure(FailureCode.NOT_FOUND))
            feedback = feedback_result.value
        except Exception:  # noqa: BLE001 - degrade
            return Err(LearningFailure(FailureCode.STORAGE))

        if feedback.kind not in _DERIVABLE_KINDS:
            return Ok(())

        changes: list[LearnedChange] = []
        derived_at = feedback.created_at
        try:
            if feedback.kind is FeedbackKind.DISMISSAL:
                # Dismissal of a verbose tool reply lowers tool detail within range.
                current = self._settings.current(SettingKey("tool_detail"))
                if isinstance(current, Err):
                    return Err(current.error)
                new_value = self._clamp_setting(SettingKey("tool_detail"), current.value.text, -0.1)
                changes.append(
                    LearnedChange(
                        change_id=new_change_id(),
                        target=SettingKey("tool_detail"),
                        before=current.value,
                        after=new_value,
                        reason="Owner dismissed a verbose tool reply; lowering tool detail within validated range.",
                        feedback_ids=(feedback_id,),
                        state=ChangeState.ACTIVE,
                        created_at=derived_at,
                        reverted_at=None,
                    )
                )
            elif feedback.kind is FeedbackKind.CORRECTION:
                # Correction of a factual reply lowers reply detail within range.
                current = self._settings.current(SettingKey("reply_detail"))
                if isinstance(current, Err):
                    return Err(current.error)
                new_value = self._clamp_setting(SettingKey("reply_detail"), current.value.text, -0.1)
                changes.append(
                    LearnedChange(
                        change_id=new_change_id(),
                        target=SettingKey("reply_detail"),
                        before=current.value,
                        after=new_value,
                        reason="Owner corrected a factual reply; lowering reply detail within validated range.",
                        feedback_ids=(feedback_id,),
                        state=ChangeState.ACTIVE,
                        created_at=derived_at,
                        reverted_at=None,
                    )
                )
            elif feedback.kind is FeedbackKind.RATING:
                # Low rating adjusts memory recency weight within range.
                current = self._settings.current(SettingKey("memory_recency_weight"))
                if isinstance(current, Err):
                    return Err(current.error)
                new_value = self._clamp_setting(SettingKey("memory_recency_weight"), current.value.text, -0.05)
                changes.append(
                    LearnedChange(
                        change_id=new_change_id(),
                        target=SettingKey("memory_recency_weight"),
                        before=current.value,
                        after=new_value,
                        reason="Owner gave a low rating; lowering memory recency weight within validated range.",
                        feedback_ids=(feedback_id,),
                        state=ChangeState.ACTIVE,
                        created_at=derived_at,
                        reverted_at=None,
                    )
                )
        except Exception:  # noqa: BLE001 - degrade
            return Err(LearningFailure(FailureCode.SETTING_RANGE))
        return Ok(tuple(changes))

    def gate_changes(
        self,
        changes: Sequence[LearnedChange],
        evaluation_verdict_passed: bool,
        failing_groups: Sequence[str] = (),
    ) -> Result[Sequence[LearnedChange], Exception]:
        """Apply the evaluation gate: reject any change set that lowers a score.

        A change set is rejected when the evaluation run fails or any group is
        below baseline.  Nothing is applied here; activation happens separately.
        """
        try:
            if not evaluation_verdict_passed or failing_groups:
                return Err(
                    LearningFailure(
                        FailureCode.GATE_REJECTED,
                        detail={
                            "failing_groups": tuple(failing_groups),
                            "change_count": len(changes),
                        },
                    )
                )
        except Exception:  # noqa: BLE001 - degrade
            return Err(LearningFailure(FailureCode.EVALUATION_HISTORY))
        return Ok(tuple(changes))

    def activate(
        self,
        changes: Sequence[LearnedChange],
    ) -> Result[Sequence[LearnedChange], Exception]:
        """Apply setting values and append learned_change rows.

        Activation is atomic: if any setting is out of range, nothing is
        applied and an error is returned.
        """
        try:
            activated: list[LearnedChange] = []
            for change in changes:
                if change.state is not ChangeState.ACTIVE:
                    continue
                previous = self._settings.apply(change.target, change.after)
                if isinstance(previous, Err):
                    return Err(previous.error)
                activated.append(change)
                try:
                    self._change_store.append(change)
                except Exception:  # noqa: BLE001 - rollback not possible; mark reverted
                    self._change_store.mark_reverted(change.change_id, change.created_at or datetime.now(UTC))
                    return Err(LearningFailure(FailureCode.STORAGE))
            return Ok(tuple(activated))
        except Exception:  # noqa: BLE001 - degrade
            return Err(LearningFailure(FailureCode.STORAGE))

    def revert(
        self,
        change_id: ChangeId,
        reverted_at: datetime | None = None,
    ) -> Result[LearnedChange, Exception]:
        """Restore the previous behavior value and mark the change reverted."""
        try:
            active_result = self._change_store.active()
            if isinstance(active_result, Err):
                return Err(active_result.error)
            active_changes = active_result.value
            target = next((c for c in active_changes if c.change_id == change_id), None)
            if target is None:
                return Err(LearningFailure(FailureCode.NOT_FOUND))
        except Exception:  # noqa: BLE001 - degrade
            return Err(LearningFailure(FailureCode.STORAGE))
        try:
            previous = self._settings.apply(target.target, target.before)
            if isinstance(previous, Err):
                return Err(previous.error)
        except Exception:  # noqa: BLE001 - degrade
            return Err(LearningFailure(FailureCode.STORAGE))
        stamp = reverted_at or datetime.now(UTC)
        try:
            return self._change_store.mark_reverted(change_id, stamp)
        except Exception:  # noqa: BLE001 - degrade
            return Err(LearningFailure(FailureCode.STORAGE))

    def _clamp_setting(self, key: SettingKey, current: str, delta: float) -> SettingValue:
        """Clamp a numeric setting value to its validated range [0, 1]."""
        try:
            value = float(current)
        except (TypeError, ValueError):
            value = 0.5
        new_value = max(0.0, min(1.0, value + delta))
        return SettingValue(key, f"{new_value:.3f}")
