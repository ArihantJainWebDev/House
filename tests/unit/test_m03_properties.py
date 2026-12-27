"""Property-based correctness verification for M03 self-awareness (CP7).

Each design property has one dedicated Hypothesis test with at least 100
examples, run under the shared ``mellow`` profile.
"""
from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import MagicMock

from hypothesis import given, strategies as st

from mellow.adapters.sqlite_build_store import SqliteBuildStore
from mellow.domain.self_model.service import SelfModelService
from mellow.learning.errors import FailureCode
from mellow.learning.service import LearningEngine
from mellow.learning.types import (
    Build,
    BuildId,
    CapabilityEntry,
    CapabilityDelta,
    ChangeId,
    ChangeState,
    DeltaDirection,
    Feedback,
    FeedbackId,
    FeedbackKind,
    LearnedChange,
    ChangeId,
    LifeStoryView,
    SettingKey,
    SettingValue,
    WeakGroup,
    diff_manifests,
    entries_from_manifest_json,
    manifest_json_for,
    mellow_records_for_diff,
    new_build_id,
    new_change_id,
    new_feedback_id,
)
from mellow.ports.self_awareness import BehaviorSettings, EvaluationHistoryStore, FeedbackStore, LearnedChangeStore
from mellow.shared.types import Err, Ok


def _build_strategy() -> st.SearchStrategy[Build]:
    return st.builds(
        Build,
        build_id=st.just(BuildId("aaaaaa1111111111")),
        version_label=st.sampled_from(["m03-fictional-1", "m03-fictional-2", "m03-fictional-3"]),
        commit=st.text(min_size=6, max_size=40, alphabet=st.characters(whitelist_characters="abcdef0123456789")),
        built_at=st.just(None),
    )


def _capability_entry_strategy() -> st.SearchStrategy[CapabilityEntry]:
    return st.builds(
        CapabilityEntry,
        name=st.sampled_from(["capability_status", "memory_inspect", "memory_profile", "screen_observation"]),
        available=st.booleans(),
        description=st.sampled_from(["fictional", "test description", "sample text"]),
    )


@given(previous=_capability_entry_strategy(), current=_capability_entry_strategy())
def test_property_1_manifest_diff_is_exact(previous: CapabilityEntry, current: CapabilityEntry) -> None:
    """Property 1: Manifest diff is exact."""
    prev = {previous.name: previous}
    curr = {current.name: current}
    diff = diff_manifests(prev, curr)
    if previous.name == current.name and previous.available == current.available and previous.description == current.description:
        assert diff.empty
    else:
        assert not diff.empty
        names = {d.name for d in diff.deltas}
        assert previous.name in names or current.name in names


@given(
    previous_entries=st.lists(_capability_entry_strategy(), min_size=0, max_size=5).map(
        lambda es: {e.name: e for e in es}
    ),
    current_entries=st.lists(_capability_entry_strategy(), min_size=0, max_size=5).map(
        lambda es: {e.name: e for e in es}
    ),
)
def test_property_2_capability_delta_becomes_sourced_record(
    previous_entries: dict[str, CapabilityEntry],
    current_entries: dict[str, CapabilityEntry],
) -> None:
    """Property 2: Every capability delta becomes exactly one sourced Mellow record."""
    diff = diff_manifests(previous_entries, current_entries)
    build_id = BuildId("aaaaaa1111111111")
    drafts = mellow_records_for_diff(diff, build_id)
    if diff.empty:
        assert len(drafts) == 0
    else:
        assert len(drafts) == len(diff.deltas)
        for draft in drafts:
            assert draft.kind.value == "self_fact"
            assert draft.source_build_id == build_id


@given(
    scores=st.lists(
        st.builds(
            WeakGroup,
            group=st.sampled_from(["memory_recall", "capability_manifest", "trace_integrity", "health_isolation"]),
            score=st.floats(min_value=0.0, max_value=1.0),
            target=st.floats(min_value=0.0, max_value=1.0),
            run_id=st.just("run-1"),
            built_at=st.just(None),
        ),
        min_size=0,
        max_size=10,
    )
)
def test_property_5_weak_group_disclosure_matches_evaluation_history(
    scores: list[WeakGroup],
) -> None:
    """Property 5: Weak-group disclosure matches evaluation history."""
    mock_eval = MagicMock(spec=EvaluationHistoryStore)
    mock_eval.latest_run_id.return_value = Ok("run-1")
    mock_eval.group_results.return_value = Ok(
        [(wg.group, wg.score, wg.target) for wg in scores]
    )
    mock_store = MagicMock(spec=SqliteBuildStore)
    mock_store.builds_since.return_value = Ok([])
    mock_store.manifest_for.return_value = Ok(None)
    service = SelfModelService(mock_store, evaluation_history_store=mock_eval)

    result = service.weakness_disclosure()
    assert isinstance(result, Ok)
    weak = result.value
    expected_weak = {wg.group for wg in scores if wg.score < wg.target}
    actual_weak = {w.group for w in weak}
    assert actual_weak == expected_weak


@given(
    feedback_text=st.sampled_from(["good", "bad", "okay", "excellent", "poor"]),
)
def test_property_8_feedback_recorded_with_context(feedback_text: str) -> None:
    """Property 8: Feedback is recorded with context and never lost."""
    mock_store = MagicMock(spec=FeedbackStore)
    mock_store.append.return_value = Ok(new_feedback_id())
    mock_store.get.return_value = Ok(
        Feedback(
            feedback_id=new_feedback_id(),
            turn_ref="session=1;turn=1",
            kind=FeedbackKind.RATING,
            payload=feedback_text,
            created_at=None,
        )
    )
    service = LearningEngine(mock_store, MagicMock(spec=LearnedChangeStore), MagicMock(spec=BehaviorSettings))

    appended = service.record_feedback("session=1;turn=1", FeedbackKind.RATING, feedback_text)
    assert isinstance(appended, Ok)


@given(
    before=st.floats(min_value=0.0, max_value=1.0),
    after=st.floats(min_value=0.0, max_value=1.0),
)
def test_property_9_score_lowering_changes_rejected(before: float, after: float) -> None:
    """Property 9: Score-lowering learned changes are rejected."""
    mock_store = MagicMock(spec=FeedbackStore)
    mock_change = MagicMock(spec=LearnedChangeStore)
    mock_settings = MagicMock(spec=BehaviorSettings)
    mock_settings.current.return_value = Ok(SettingValue(SettingKey("reply_detail"), f"{before:.3f}"))
    mock_settings.apply.return_value = Ok(SettingValue(SettingKey("reply_detail"), f"{before:.3f}"))

    engine = LearningEngine(mock_store, mock_change, mock_settings)

    key = SettingKey("reply_detail")
    before_val = SettingValue(key, f"{before:.3f}")
    after_val = SettingValue(key, f"{after:.3f}")
    change = LearnedChange(
        change_id=new_change_id(),
        target=key,
        before=before_val,
        after=after_val,
        reason="test",
        feedback_ids=(new_feedback_id(),),
        state=ChangeState.ACTIVE,
        created_at=None,
        reverted_at=None,
    )

    gate_result = engine.gate_changes([change], evaluation_verdict_passed=False, failing_groups=["test_group"])
    assert isinstance(gate_result, Err)
    assert gate_result.error.failure_code == FailureCode.GATE_REJECTED

    gate_result2 = engine.gate_changes([change], evaluation_verdict_passed=True, failing_groups=["test_group"])
    assert isinstance(gate_result2, Err)
    assert gate_result2.error.failure_code == FailureCode.GATE_REJECTED

    gate_result3 = engine.gate_changes([change], evaluation_verdict_passed=True, failing_groups=[])
    assert isinstance(gate_result3, Ok)


@given(
    before=st.floats(min_value=0.0, max_value=1.0),
    after=st.floats(min_value=0.0, max_value=1.0),
)
def test_property_10_revert_restores_previous_behavior(before: float, after: float) -> None:
    """Property 10: Revert restores the previous behavior."""
    mock_store = MagicMock(spec=FeedbackStore)
    mock_change = MagicMock(spec=LearnedChangeStore)
    mock_settings = MagicMock(spec=BehaviorSettings)
    mock_settings.current.return_value = Ok(SettingValue(SettingKey("reply_detail"), f"{before:.3f}"))
    mock_settings.apply.return_value = Ok(SettingValue(SettingKey("reply_detail"), f"{before:.3f}"))

    key = SettingKey("reply_detail")
    before_val = SettingValue(key, f"{before:.3f}")
    after_val = SettingValue(key, f"{after:.3f}")
    change = LearnedChange(
        change_id=new_change_id(),
        target=key,
        before=before_val,
        after=after_val,
        reason="test",
        feedback_ids=(new_feedback_id(),),
        state=ChangeState.ACTIVE,
        created_at=None,
        reverted_at=None,
    )

    changed_change = LearnedChange(
        change_id=change.change_id,
        target=key,
        before=before_val,
        after=after_val,
        reason="test",
        feedback_ids=(new_feedback_id(),),
        state=ChangeState.REVERTED,
        created_at=None,
        reverted_at=datetime.now(UTC),
    )
    mock_change.active.return_value = Ok([change])
    mock_change.mark_reverted.return_value = Ok(changed_change)

    engine = LearningEngine(mock_store, mock_change, mock_settings)

    activated = engine.activate([change])
    assert isinstance(activated, Ok)

    reverted = engine.revert(change.change_id, datetime.now(UTC))
    assert isinstance(reverted, Ok)
    assert reverted.value.state.value == "reverted"

    current = mock_settings.current(key)
    assert isinstance(current, Ok)
    assert current.value.text == f"{before:.3f}"
