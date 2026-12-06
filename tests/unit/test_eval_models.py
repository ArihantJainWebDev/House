"""Focused contracts for the immutable offline evaluation models."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta, timezone

import pytest

from mellow.evals.harness.models import (
    Baseline,
    EvaluationRun,
    EvaluationVerdict,
    GroupResult,
    Scenario,
    ScenarioGroup,
    ScenarioResult,
    ScoreResult,
)
from mellow.shared.types import Err, Ok


class FakeScorer:
    def score(self, observation: object, expected: object) -> ScoreResult:
        return ScoreResult(1.0, observation == expected)


def baseline(name: str = "routing") -> Baseline:
    result = Baseline.make(name, 0.8, max_latency_ms=100, max_tokens=20)
    assert isinstance(result, Ok)
    return result.value


def scenario(identifier: str, group: str = "routing") -> Scenario:
    result = Scenario.make(identifier, group, {"fictional": True}, {"expected": "shape"}, FakeScorer())
    assert isinstance(result, Ok)
    return result.value


def test_fictional_models_sort_deterministically_and_accept_structural_scorer() -> None:
    group = ScenarioGroup.make("routing", [scenario("z-case"), scenario("a-case")], baseline())
    assert isinstance(group, Ok)
    assert tuple(item.scenario_id for item in group.value.scenarios) == ("a-case", "z-case")
    assert group.value.scenarios[0].scorer.score("x", "x").passed is True


def test_duplicate_ids_and_mismatched_group_are_expected_errors() -> None:
    duplicate = ScenarioGroup.make("routing", [scenario("same"), scenario("same")], baseline())
    wrong = ScenarioGroup.make("routing", [scenario("other", "health")], baseline())
    assert isinstance(duplicate, Err)
    assert duplicate.error.code == "duplicate_scenario_id"
    assert isinstance(wrong, Err)
    assert "provider" not in str(wrong.error).lower()


@pytest.mark.parametrize("value", [-0.01, 1.01, float("nan"), float("inf")])
def test_score_and_baseline_bounds_are_rejected(value: float) -> None:
    assert isinstance(ScenarioResult.make("case", value, False), Err)
    assert isinstance(Baseline.make("routing", value), Err)


@pytest.mark.parametrize("kwargs", [{"latency_ms": -1}, {"tokens": -1}])
def test_negative_measurements_are_rejected(kwargs: dict[str, int]) -> None:
    assert isinstance(ScenarioResult.make("case", 0.5, False, **kwargs), Err)


def test_timezone_is_normalized_to_utc_and_naive_is_rejected() -> None:
    eastern = timezone(timedelta(hours=-5))
    valid = EvaluationRun.make(
        "run-1", "build-1", datetime(2026, 1, 1, 7, tzinfo=eastern), (), 0.5, EvaluationVerdict.PASS
    )
    invalid = EvaluationRun.make(
        "run-2", "build-1", datetime(2026, 1, 1, 12), (), 0.5, EvaluationVerdict.PASS
    )
    assert isinstance(valid, Ok)
    assert valid.value.started_at == datetime(2026, 1, 1, 12, tzinfo=UTC)
    assert isinstance(invalid, Err)


def test_verdicts_are_distinct_and_group_results_are_ordered() -> None:
    assert len({EvaluationVerdict.PASS, EvaluationVerdict.FAIL, EvaluationVerdict.NOT_AVAILABLE}) == 3
    first = ScenarioResult.make("z", 0, False)
    second = ScenarioResult.make("a", 1, True)
    assert isinstance(first, Ok) and isinstance(second, Ok)
    result = GroupResult.make("routing", [first.value, second.value], 0.5, False, 0.8)
    assert isinstance(result, Ok)
    assert tuple(item.scenario_id for item in result.value.scenario_results) == ("a", "z")


def test_models_are_frozen_slotted_and_have_no_raw_output_fields() -> None:
    item = scenario("case")
    with pytest.raises(dataclasses.FrozenInstanceError):
        item.scenario_id = "changed"  # type: ignore[misc]
    with pytest.raises((AttributeError, TypeError)):
        item.unknown = 1  # type: ignore[attr-defined]
    assert not hasattr(item, "__dict__")
    assert not any("output" in field.name or "prompt" in field.name or "body" in field.name for field in dataclasses.fields(item))


def test_failure_messages_are_short_and_safe() -> None:
    result = ScenarioResult.make("case", 0.0, False, failure_code="bad_shape", failure_message="fixture mismatch")
    assert isinstance(result, Ok)
    assert isinstance(ScenarioResult.make("case", 0.0, False, failure_code="BAD BODY"), Err)
    assert isinstance(ScenarioResult.make("case", 0.0, False, failure_message="line\nbody"), Err)
