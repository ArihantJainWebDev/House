"""Focused contracts for the task 7.4 evaluation gate."""

from __future__ import annotations

from datetime import UTC, datetime

from mellow.evals.harness.gate import evaluate_gate, propose_baseline_update
from mellow.evals.harness.models import Baseline, EvaluationRun, EvaluationVerdict, GroupResult, ScenarioResult
from mellow.shared.types import Err, Ok

AT = datetime(2026, 1, 1, 12, tzinfo=UTC)


def baseline(group: str = "routing", threshold: float = 0.8, version: str = "v1") -> Baseline:
    made = Baseline.make(group, threshold, version=version)
    assert isinstance(made, Ok)
    return made.value


def scenario(identifier: str, passed: bool = True, score: float = 1.0) -> ScenarioResult:
    made = ScenarioResult.make(identifier, score, passed, failure_code=None if passed else "wrong_shape")
    assert isinstance(made, Ok)
    return made.value


def group(name: str = "routing", score: float = 1.0, *results: ScenarioResult) -> GroupResult:
    items = results or (scenario("case"),)
    made = GroupResult.make(name, items, score, all(item.passed for item in items), score)
    assert isinstance(made, Ok)
    return made.value


def run(*groups: GroupResult, verdict: EvaluationVerdict = EvaluationVerdict.PASS) -> EvaluationRun:
    made = EvaluationRun.make("run-1", "build-1", AT, groups, 1.0, verdict)
    assert isinstance(made, Ok)
    return made.value


def test_passes_when_all_groups_meet_baseline_and_scenarios_pass() -> None:
    result = evaluate_gate(run(group()), {"routing": baseline()})
    assert result.verdict is EvaluationVerdict.PASS
    assert result.failure_codes == ()


def test_names_score_regression_failed_scenario_and_missing_baseline() -> None:
    current = run(
        group("alpha", 0.7, scenario("z-case")),
        group("beta", 1.0, scenario("bad-case", False, 1.0)),
        group("gamma"),
    )
    result = evaluate_gate(current, {"alpha": baseline("alpha", 0.8), "beta": baseline("beta")})
    assert result.verdict is EvaluationVerdict.FAIL
    assert result.failure_codes == (
        "baseline_missing:gamma",
        "evaluation_regression:alpha",
        "scenario_failed:beta",
    )
    assert result.failing_groups == ("alpha", "beta", "gamma")
    assert result.failing_tests == ("beta:bad-case",)


def test_failed_offline_tests_fail_the_gate() -> None:
    result = evaluate_gate(run(group()), {"routing": baseline()}, tests_passed=False)
    assert result.verdict is EvaluationVerdict.FAIL
    assert result.failure_codes == ("offline_tests_failed",)


def test_unavailable_requires_explicit_non_strict_mode() -> None:
    unavailable = run(verdict=EvaluationVerdict.NOT_AVAILABLE)
    strict = evaluate_gate(unavailable, {}, allow_unavailable=False)
    non_strict = evaluate_gate(unavailable, {}, allow_unavailable=True)
    assert strict == type(strict)(EvaluationVerdict.FAIL, ("evaluation_unavailable",))
    assert non_strict.verdict is EvaluationVerdict.NOT_AVAILABLE
    assert non_strict.failure_codes == ()


def test_gate_does_not_mutate_run_or_baselines() -> None:
    current = run(group())
    approved = {"routing": baseline()}
    before_groups = current.group_results
    before_baseline = approved["routing"]
    evaluate_gate(current, approved)
    assert current.group_results == before_groups
    assert approved["routing"] is before_baseline


def test_baseline_update_requires_owner_and_safe_reason_and_preserves_current() -> None:
    current = baseline("routing", 0.9, "old")
    measured = baseline("routing", 0.5, "new")
    timestamp = datetime(2026, 1, 2, tzinfo=UTC)

    rejected_reason = propose_baseline_update(current, measured, "")
    rejected_actor = propose_baseline_update(current, measured, "deliberate review", actor="reviewer")
    rejected_unsafe = propose_baseline_update(current, measured, "raw\nprovider body")
    accepted = propose_baseline_update(current, measured, "owner approved calibration", timestamp=timestamp)

    assert isinstance(rejected_reason, Err)
    assert isinstance(rejected_actor, Err)
    assert isinstance(rejected_unsafe, Err)
    assert isinstance(accepted, Ok)
    assert accepted.value.old_threshold == 0.9
    assert accepted.value.new_threshold == 0.5
    assert accepted.value.reason == "owner approved calibration"
    assert accepted.value.actor == "owner"
    assert accepted.value.timestamp == timestamp
    assert current.score_threshold == 0.9


def test_baseline_update_rejects_group_mismatch_and_naive_timestamp() -> None:
    current = baseline("routing")
    assert isinstance(propose_baseline_update(current, baseline("health"), "review"), Err)
    assert isinstance(
        propose_baseline_update(current, baseline(), "review", timestamp=datetime(2026, 1, 1)),
        Err,
    )
