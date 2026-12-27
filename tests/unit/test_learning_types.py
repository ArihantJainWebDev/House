"""Unit tests for M03 learning domain types, manifest diff, and record drafts."""

from __future__ import annotations

import random
from datetime import UTC, datetime

import pytest

from mellow.learning.errors import Failure, FailureCode, LearningFailure, safe_message_for
from mellow.learning.types import (
    Build,
    BuildId,
    CapabilityDelta,
    CapabilityEntry,
    ChangeState,
    DeltaDirection,
    Feedback,
    FeedbackId,
    FeedbackKind,
    LearnedChange,
    ChangeId,
    LifeStoryView,
    ManifestDiff,
    SettingKey,
    SettingValue,
    MellowRecordKind,
    MellowRecordDraft,
    WeakGroup,
)
from mellow.learning.types import (
    diff_manifests,
    entries_from_manifest_json,
    manifest_json_for,
    mellow_records_for_diff,
    new_build_id,
    new_change_id,
    new_feedback_id,
)


def _entry(name: str, *, available: bool = True, description: str = "fictional tool") -> CapabilityEntry:
    return CapabilityEntry(name=name, available=available, description=description)


def _build(index: int = 1) -> Build:
    return Build(
        build_id=new_build_id(random.Random(index)),
        version_label=f"m03-fictional-{index}",
        commit=f"{index:012x}",
        built_at=None,
    )


class TestBuild:
    def test_build_rejects_unsafe_version_label(self) -> None:
        with pytest.raises(ValueError):
            _build(1).__class__(
                build_id=new_build_id(),
                version_label="bad label; with pipes |",
                commit="0123456789ab",
                built_at=None,
            )

    def test_build_rejects_short_commit(self) -> None:
        with pytest.raises(ValueError):
            Build(build_id=new_build_id(), version_label="m03-fictional-1", commit="abc", built_at=None)

    def test_build_rejects_naive_timestamp(self) -> None:
        with pytest.raises(ValueError):
            Build(
                build_id=new_build_id(),
                version_label="m03-fictional-1",
                commit="0123456789ab",
                built_at=datetime(2026, 12, 27),
            )

    def test_build_accepts_utc_timestamp(self) -> None:
        build = Build(
            build_id=new_build_id(),
            version_label="m03-fictional-1",
            commit="0123456789ab",
            built_at=datetime(2026, 12, 27, tzinfo=UTC),
        )
        assert build.built_at is not None


class TestManifestJson:
    def test_json_round_trip_is_deterministic(self) -> None:
        entries = {"memory_inspect": _entry("memory_inspect"), "capability_status": _entry("capability_status")}
        document = manifest_json_for(entries)
        assert document == manifest_json_for(entries)
        assert entries_from_manifest_json(document) == entries

    def test_json_rejects_non_object_payload(self) -> None:
        with pytest.raises(ValueError):
            entries_from_manifest_json("[1, 2]")


class TestManifestDiff:
    def test_identical_manifests_produce_empty_diff(self) -> None:
        previous = {"capability_status": _entry("capability_status")}
        current = {"capability_status": _entry("capability_status")}
        assert diff_manifests(previous, current).empty

    def test_added_removed_and_changed_are_detected(self) -> None:
        previous = {
            "capability_status": _entry("capability_status"),
            "memory_inspect": _entry("memory_inspect"),
            "memory_profile": _entry("memory_profile", description="old description"),
        }
        current = {
            "capability_status": _entry("capability_status"),
            "memory_profile": _entry("memory_profile", description="new description"),
            "memory_forget": _entry("memory_forget"),
        }
        diff = diff_manifests(previous, current)
        assert not diff.empty
        assert [d.name for d in diff.by_direction(DeltaDirection.ADDED)] == ["memory_forget"]
        assert [d.name for d in diff.by_direction(DeltaDirection.REMOVED)] == ["memory_inspect"]
        assert [d.name for d in diff.by_direction(DeltaDirection.CHANGED)] == ["memory_profile"]

    def test_availability_flip_counts_as_change(self) -> None:
        previous = {"screen_observation": _entry("screen_observation", available=False)}
        current = {"screen_observation": _entry("screen_observation", available=True)}
        diff = diff_manifests(previous, current)
        assert [d.name for d in diff.by_direction(DeltaDirection.CHANGED)] == ["screen_observation"]

    def test_delta_construction_rules(self) -> None:
        with pytest.raises(ValueError):
            CapabilityDelta(DeltaDirection.ADDED, "tool", _entry("tool"), None)
        with pytest.raises(ValueError):
            CapabilityDelta(DeltaDirection.REMOVED, "tool", None, _entry("tool"))
        with pytest.raises(ValueError):
            CapabilityDelta(DeltaDirection.CHANGED, "tool", None, None)


class TestMellowRecordDrafts:
    def test_one_draft_per_delta(self) -> None:
        previous = {"memory_inspect": _entry("memory_inspect")}
        current = {"memory_forget": _entry("memory_forget")}
        build_id = new_build_id()
        diff = diff_manifests(previous, current)
        drafts = mellow_records_for_diff(diff, build_id)
        assert len(drafts) == 2
        assert all(d.kind is MellowRecordKind.SELF_FACT for d in drafts)
        assert all(d.source_build_id == build_id for d in drafts)
        texts = sorted(d.content for d in drafts)
        assert any("gained" in t for t in texts)
        assert any("lost" in t for t in texts)

    def test_empty_diff_produces_no_drafts(self) -> None:
        diff = diff_manifests({}, {})
        assert mellow_records_for_diff(diff, new_build_id()) == ()


class TestWeakGroupAndLifeStory:
    def test_weak_group_rejects_out_of_range_score(self) -> None:
        with pytest.raises(ValueError):
            WeakGroup(group="fictional_group", score=1.5, target=1.0, run_id="run-1", built_at=None)

    def test_weak_group_rejects_unsafe_group_name(self) -> None:
        with pytest.raises(ValueError):
            WeakGroup(group="bad group name!", score=0.5, target=1.0, run_id="run-1", built_at=None)

    def test_life_story_view_rejects_wrong_types(self) -> None:
        with pytest.raises(TypeError):
            LifeStoryView(builds=(_entry("tool"),), deltas=(), weak_groups=())

    def test_life_story_view_accepts_valid_data(self) -> None:
        view = LifeStoryView(builds=(_build(),), deltas=(), weak_groups=())
        assert view.builds[0].version_label.startswith("m03-fictional-")


class TestFeedbackAndChanges:
    def test_feedback_requires_safe_payload(self) -> None:
        with pytest.raises(ValueError):
            Feedback(
                feedback_id=new_feedback_id(),
                turn_ref="session=fictional;turn=1",
                kind=FeedbackKind.RATING,
                payload="bad payload with | pipes and <tags>",
                created_at=None,
            )

    def test_feedback_accepts_fictional_payload(self) -> None:
        feedback = Feedback(
            feedback_id=new_feedback_id(),
            turn_ref="session=fictional;turn=1",
            kind=FeedbackKind.CORRECTION,
            payload="fictional feedback payload",
            created_at=None,
        )
        assert feedback.kind is FeedbackKind.CORRECTION

    def test_learned_change_keys_must_match_target(self) -> None:
        key = SettingKey("reply_detail")
        with pytest.raises(ValueError):
            LearnedChange(
                change_id=new_change_id(),
                target=key,
                before=SettingValue(SettingKey("tool_detail"), "0.5"),
                after=SettingValue(key, "0.6"),
                reason="fictional derivation",
                feedback_ids=(new_feedback_id(),),
                state=ChangeState.ACTIVE,
                created_at=None,
                reverted_at=None,
            )

    def test_learned_change_state_rules(self) -> None:
        key = SettingKey("reply_detail")
        with pytest.raises(ValueError):
            LearnedChange(
                change_id=new_change_id(),
                target=key,
                before=SettingValue(key, "0.5"),
                after=SettingValue(key, "0.6"),
                reason="fictional derivation",
                feedback_ids=(),
                state=ChangeState.REVERTED,
                created_at=None,
                reverted_at=None,
            )

    def test_learned_change_accepts_active_state(self) -> None:
        key = SettingKey("reply_detail")
        change = LearnedChange(
            change_id=new_change_id(),
            target=key,
            before=SettingValue(key, "0.5"),
            after=SettingValue(key, "0.6"),
            reason="fictional derivation",
            feedback_ids=(new_feedback_id(),),
            state=ChangeState.ACTIVE,
            created_at=None,
            reverted_at=None,
        )
        assert change.after.text == "0.6"


class TestErrors:
    def test_failure_messages_come_from_the_fixed_table(self) -> None:
        failure = Failure.from_code(FailureCode.TRACE_UNAVAILABLE)
        assert failure.safe_message == safe_message_for(FailureCode.TRACE_UNAVAILABLE)
        assert "trace" in failure.safe_message.casefold()

    def test_learning_failure_code_round_trips(self) -> None:
        error = LearningFailure(FailureCode.GATE_REJECTED)
        assert error.failure_code is FailureCode.GATE_REJECTED
        assert error.code == "self_awareness_gate_rejected"

    def test_failure_rejects_mismatched_message(self) -> None:
        with pytest.raises(ValueError):
            Failure(code=FailureCode.NOT_FOUND, safe_message="made up message")

    def test_all_codes_have_messages(self) -> None:
        for code in FailureCode:
            assert safe_message_for(code)
