"""CP6 task 7.7 contracts for the evaluation gate and report history."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from evals.scenarios.registry import ShapeScorer, all_baselines, all_scenarios, scenario_groups
from mellow.evals.harness.models import EvaluationRun, EvaluationVerdict, ScoreResult
from mellow.evals.harness.report import load_run_json, persist_run_to_path, render_report
from mellow.verify import run_offline_evaluation


def _scenario_with_scorer(identifier: str, scorer: object):
    scenario = next(item for item in all_scenarios() if item.scenario_id == identifier)
    return replace(scenario, scorer=scorer)


def _replace_scenario(items: tuple, replacement: object) -> tuple:
    return tuple(replacement if item.scenario_id == replacement.scenario_id else item for item in items)


class _LoweredScoreScorer:
    def score(self, observation: object, expected: object) -> ScoreResult:
        del observation, expected
        return ScoreResult(0.5, True)


def test_real_offline_pass_reports_pass_and_does_not_persist_by_default() -> None:
    result = run_offline_evaluation()

    assert result.error is None
    assert result.run is not None
    assert result.gate is not None and result.gate.passed
    assert result.run.verdict is EvaluationVerdict.PASS
    assert result.report is not None
    assert "OVERALL score 1.000 verdict PASS" in result.report
    assert not (Path("evals") / "runs").exists()


def test_broken_fictional_scenario_fails_actual_evaluation_gate_and_names_group() -> None:
    original = all_scenarios()
    broken = _scenario_with_scorer(
        "stream-normal-completion",
        ShapeScorer((("response_kind", "deliberately-broken"),)),
    )
    scenarios = _replace_scenario(original, broken)

    result = run_offline_evaluation(
        scenarios=scenarios,
        groups=scenario_groups(),
        baselines=all_baselines(),
    )

    assert result.error is None
    assert result.run is not None and result.gate is not None
    assert result.gate.passed is False
    assert "stream_completion" in result.gate.failing_groups
    assert "stream_completion:stream-normal-completion" in result.gate.failing_tests
    assert "scenario_failed:stream_completion" in result.gate.failure_codes


def test_lowered_group_score_fails_with_evaluation_regression_and_group_name() -> None:
    original = all_scenarios()
    lowered = _scenario_with_scorer("manifest-registered-availability", _LoweredScoreScorer())
    scenarios = _replace_scenario(original, lowered)

    result = run_offline_evaluation(
        scenarios=scenarios,
        groups=scenario_groups(),
        baselines=all_baselines(),
    )

    assert result.error is None
    assert result.run is not None and result.gate is not None
    assert result.gate.passed is False
    assert result.gate.failure_codes == ("evaluation_regression:capability_manifest",)
    assert result.gate.failing_groups == ("capability_manifest",)
    assert result.gate.failing_tests == ()


def test_two_runs_persist_without_overwrite_and_render_delta_metrics(tmp_path: Path) -> None:
    first_result = run_offline_evaluation()
    assert first_result.error is None and first_result.run is not None
    first = first_result.run
    first_path = tmp_path / "runs" / "first.json"
    assert persist_run_to_path(first, first_path) == first_path

    changed_group = replace(first.group_results[0], score=0.75, passed=False)
    second = replace(
        first,
        run_id="offline-run-2",
        group_results=(changed_group, *first.group_results[1:]),
        overall_score=(0.75 + sum(group.score for group in first.group_results[1:])) / len(first.group_results),
        verdict=EvaluationVerdict.FAIL,
    )
    second_path = tmp_path / "runs" / "second.json"
    assert persist_run_to_path(second, second_path) == second_path
    with pytest.raises(FileExistsError):
        persist_run_to_path(second, second_path)

    first_payload = load_run_json(first_path)
    second_payload = load_run_json(second_path)
    assert first_payload["run"]["run_id"] == "offline-run"
    assert second_payload["run"]["run_id"] == "offline-run-2"
    assert json.dumps(first_payload) != json.dumps(second_payload)

    report = render_report(second, first)
    assert "capability_manifest" in report
    assert "0.750" in report
    assert "0/1" in report
    assert "-0.250" in report
    assert "LATENCY P50/P95 MS" in report
    assert "TOKENS AVG/TOTAL" in report
    assert "OVERALL score" in report and "verdict FAIL" in report
