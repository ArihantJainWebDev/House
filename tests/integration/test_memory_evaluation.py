"""CP9 integration coverage for M02 evaluation scenarios and report cards."""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from evals.scenarios.registry import (
    GROUP_REFERENCES,
    M02_GROUPS,
    ShapeScorer,
    all_baselines,
    all_scenarios,
    scenario_groups,
    validate_assets,
)
from mellow.evals.harness.models import EvaluationVerdict, ScoreResult
from mellow.evals.harness.report import load_run_json, persist_run_to_path, render_report
from mellow.verify import run_offline_evaluation

ROOT = Path(__file__).resolve().parents[2]


class _LoweredScoreScorer:
    def score(self, observation: object, expected: object) -> ScoreResult:
        del observation, expected
        return ScoreResult(0.5, True)


def _replace_scenarios(items: tuple, *replacements: object) -> tuple:
    by_id = {item.scenario_id: item for item in replacements}
    return tuple(by_id.get(item.scenario_id, item) for item in items)


@pytest.fixture(scope="module")
def clean_evaluation():
    return run_offline_evaluation()


def test_m02_groups_are_registered_with_baselines_and_references() -> None:
    groups = {group.name: group for group in scenario_groups()}
    assert M02_GROUPS <= set(groups)
    assert validate_assets() == ()
    for name in sorted(M02_GROUPS):
        assert groups[name].scenarios
        assert groups[name].metadata.get("references")
        for reference in GROUP_REFERENCES[name]:
            assert (ROOT / reference).exists(), reference


def test_full_offline_evaluation_reports_m02_groups_verdicts_and_benchmarks(
    clean_evaluation,
) -> None:
    result = clean_evaluation

    assert result.error is None
    assert result.run is not None and result.gate is not None and result.gate.passed
    assert result.run.verdict is EvaluationVerdict.PASS
    groups = {group.group: group for group in result.run.group_results}
    assert M02_GROUPS <= set(groups)
    for name in M02_GROUPS:
        assert groups[name].passed, name
        assert groups[name].references
        assert groups[name].annotations
    assert groups["memory_privacy"].annotations["privacy_verdict"] == "pass"
    assert groups["memory_backup"].annotations["migration_backup_verdict"] == "pass"
    assert groups["memory_provider"].annotations["provider_offline_verdict"] == "pass"
    scale_annotations = groups["memory_scale"].annotations
    assert scale_annotations["scale_verdict"] == "pass"
    assert float(scale_annotations["relevance_at_k"]) >= 0.5
    for key in ("latency_p95_1k_ms", "latency_p95_100k_ms", "latency_p95_1m_ms"):
        assert float(scale_annotations[key]) > 0
    assert result.report is not None
    assert "privacy_verdict=pass" in result.report
    assert "migration_backup_verdict=pass" in result.report
    assert "provider_offline_verdict=pass" in result.report
    assert "relevance_at_k=" in result.report
    assert "BENCHMARK REFERENCES" in result.report
    assert "0012-o1-encryption-mechanism.md" in result.report


def test_forced_m02_regressions_and_safe_failures_fail_the_gate() -> None:
    broken_locality = replace(
        next(item for item in all_scenarios() if item.scenario_id == "privacy-locality"),
        scorer=ShapeScorer((("memory_local_route", False),)),
    )
    lowered_recall = replace(
        next(item for item in all_scenarios() if item.scenario_id == "recall-restart"),
        scorer=_LoweredScoreScorer(),
    )
    unknown_plan = replace(
        next(item for item in all_scenarios() if item.scenario_id == "recall-inspection"),
        fixture={
            "fictional": True,
            "execution": "memory",
            "memory_plan": "unknown_plan",
            "input_shape": "fictional_memory_store",
        },
    )
    result = run_offline_evaluation(
        scenarios=_replace_scenarios(
            all_scenarios(), broken_locality, lowered_recall, unknown_plan
        ),
        groups=scenario_groups(),
        baselines=all_baselines(),
    )

    assert result.error is None
    assert result.run is not None and result.gate is not None
    assert result.gate.passed is False
    assert "memory_privacy" in result.gate.failing_groups
    assert "memory_recall" in result.gate.failing_groups
    assert "memory_privacy:privacy-locality" in result.gate.failing_tests
    assert "scenario_failed:memory_privacy" in result.gate.failure_codes
    assert "evaluation_regression:memory_recall" in result.gate.failure_codes
    scenario_result = next(
        item
        for group in result.run.group_results
        if group.group == "memory_recall"
        for item in group.scenario_results
        if item.scenario_id == "recall-inspection"
    )
    assert scenario_result.failure_code == "internal_error"
    safe_text = json.dumps(result.report)
    assert "Traceback" not in safe_text
    assert "fictional-eval-plaintext-marker" not in safe_text
    assert "fictional-credential-0001" not in safe_text


def test_persisted_report_card_omits_plaintext_memory(clean_evaluation, tmp_path: Path) -> None:
    result = clean_evaluation
    assert result.error is None and result.run is not None
    target = tmp_path / "runs" / "m02.json"
    persist_run_to_path(result.run, target)
    payload = load_run_json(target)
    serialized = target.read_text(encoding="utf-8")
    assert payload["schema_version"] == 1
    for forbidden in (
        "fictional-eval-plaintext-marker",
        "fictional-credential-0001",
        "fictional-owner-id-0001",
        "fictional private evaluation turn",
        "fictional summary",
    ):
        assert forbidden not in serialized
    rendered = render_report(result.run)
    assert "OVERALL score 1.000 verdict PASS" in rendered
    groups = {item["group"]: item for item in payload["group_results"]}
    assert groups["memory_scale"]["annotations"]["relevance_at_k"] >= 0.5
    assert groups["memory_privacy"]["annotations"]["privacy_verdict"] == "pass"


def test_benchmark_artifacts_declare_fictional_offline_measurements() -> None:
    o1 = json.loads((ROOT / "docs/evidence/m02/o1-encryption-benchmark.json").read_text(encoding="utf-8"))
    o2 = json.loads((ROOT / "docs/evidence/m02/o2-o3-vector-embedding-benchmark.json").read_text(encoding="utf-8"))
    scale = json.loads(
        (ROOT / "docs/evidence/m02/retrieval-scale-benchmark.json").read_text(encoding="utf-8")
    )
    for report in (o1, o2, scale):
        assert report["network_used"] is False
        assert report["fictional_generated_data"] is True
        if "personal_data_used" in report:
            assert report["personal_data_used"] is False
        if "dotenv_read" in report:
            assert report["dotenv_read"] is False
    assert scale["dotenv_read"] is False
    sizes = {item["sample_size"]: item for item in scale["scales"]}
    assert set(sizes) == {1_000, 100_000, 1_000_000}
    for size in (1_000, 100_000, 1_000_000):
        assert sizes[size]["status"] == "completed"
        assert sizes[size]["relevance_at_k"] >= 0.5
        assert sizes[size]["latency_ms"]["p95"] > 0
        assert sizes[size]["token_budget"]["within_budget"] is True
