"""Focused CP6 tests for the real offline verification stage."""
from __future__ import annotations

from pathlib import Path

from mellow.evals.harness.models import Baseline
from mellow.verify import run_offline_evaluation
from mellow.shared.types import Ok


def test_offline_evaluation_passes_without_repository_run_output(tmp_path: Path) -> None:
    result = run_offline_evaluation()
    assert result.error is None
    assert result.gate is not None and result.gate.passed
    assert not (tmp_path / "evals" / "runs").exists()
    assert result.report and "OVERALL" in result.report


def test_lowered_baseline_is_reported_as_a_gate_failure() -> None:
    result = run_offline_evaluation()
    assert result.run is not None
    baseline = Baseline.make("unknown_group", 1.0)
    assert isinstance(baseline, Ok)
    result = run_offline_evaluation(baselines=(baseline.value,))
    assert result.run is None
    assert result.gate is None
    assert result.error and "invalid evaluation assets" in result.error


def test_invalid_assets_fail_safely() -> None:
    result = run_offline_evaluation(scenarios=(), baselines=())
    assert result.run is None
    assert result.gate is None
    assert result.error and "invalid evaluation assets" in result.error
