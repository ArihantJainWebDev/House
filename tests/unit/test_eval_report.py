"""Focused contracts for the task 7.3 evaluation report boundary."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from mellow.evals.harness.models import EvaluationRun, EvaluationVerdict, GroupResult, ScenarioResult
from mellow.evals.harness.report import (
    SCHEMA_VERSION,
    aggregate_metrics,
    load_run_json,
    persist_run,
    persist_run_to_path,
    render_report,
    run_to_json,
)
from mellow.shared.types import Ok


AT = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)


def result(identifier: str, score: float, passed: bool, *, latency: float | None = None, tokens: int | None = None, code: str | None = None) -> ScenarioResult:
    made = ScenarioResult.make(identifier, score, passed, latency_ms=latency, tokens=tokens, failure_code=code)
    assert isinstance(made, Ok)
    return made.value


def group(name: str = "routing", *, score: float = 0.75, passed: bool = True, measurements: bool = True) -> GroupResult:
    items = [result("a", 1.0, True, latency=10 if measurements else None, tokens=10 if measurements else None),
             result("b", 0.5, False, latency=20 if measurements else None, tokens=20 if measurements else None, code="wrong_shape")]
    made = GroupResult.make(name, items, score, passed, 0.5, latency_ms=(10, 20) if measurements else (), tokens=(10, 20) if measurements else ())
    assert isinstance(made, Ok)
    return made.value


def run(*groups: GroupResult, deltas: dict[str, float] | None = None, verdict: EvaluationVerdict = EvaluationVerdict.PASS) -> EvaluationRun:
    made = EvaluationRun.make("42", "abc123", AT, groups, 0.75, verdict, previous_deltas=deltas)
    assert isinstance(made, Ok)
    return made.value


def test_report_card_is_stable_and_contains_shape_metrics() -> None:
    rendered = render_report(run(group(), deltas={"routing": 0.125}))
    assert rendered == (
        "EVAL RUN #42 build abc123 2026-01-01T12:00:00Z\n"
        "GROUP  PASS/TOTAL  SCORE  DELTA  LATENCY P50/P95 MS  TOKENS AVG/TOTAL  VERDICT\n"
        "routing  1/2       0.750  +0.125  15.00/19.50             15.0/30          PASS\n"
        "OVERALL score 0.750 verdict PASS\n"
    )


def test_first_run_delta_and_missing_metrics_are_distinct() -> None:
    rendered = render_report(run(group("first", measurements=False)))
    assert "NOT_AVAILABLE" in rendered
    assert "—/—" in rendered
    assert "NOT_AVAILABLE" not in rendered.splitlines()[2].split("  ")[-1]
    assert "first  1/2" in rendered


def test_previous_run_delta_is_derived_without_mutating_models() -> None:
    current = run(group(score=0.8))
    previous = run(group(score=0.6))
    before = current.group_results
    assert "+0.200" in render_report(current, previous)
    assert current.group_results == before


def test_aggregation_uses_p50_p95_and_token_average() -> None:
    made = GroupResult.make("metrics", [result("a", 1, True)], 1, True, 0.5, latency_ms=(10, 20, 30, 40), tokens=(5, 15))
    assert isinstance(made, Ok)
    assert aggregate_metrics(made.value) == {
        "latency_p50_ms": 25.0,
        "latency_p95_ms": 38.5,
        "token_average": 10.0,
        "token_total": 20,
    }


def test_json_shape_is_versioned_round_trip_and_safe() -> None:
    payload = run_to_json(run(group("safe", passed=False), verdict=EvaluationVerdict.FAIL))
    assert payload["schema_version"] == SCHEMA_VERSION
    assert set(payload) == {"schema_version", "run", "group_results"}
    encoded = json.loads(json.dumps(payload))
    assert encoded == payload
    assert "raw provider body" not in json.dumps(payload)
    assert "wrong_shape" in json.dumps(payload)


def test_persistence_creates_requested_path_and_refuses_overwrite(tmp_path: Path) -> None:
    target = tmp_path / "evals" / "runs" / "42.json"
    current = run(group())
    assert persist_run_to_path(current, target) == target
    assert load_run_json(target)["schema_version"] == 1
    with pytest.raises(FileExistsError):
        persist_run_to_path(current, target)


def test_atomic_failure_leaves_existing_file_unchanged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "evals" / "runs" / "42.json"
    target.parent.mkdir(parents=True)
    target.write_text("original\n", encoding="utf-8")
    monkeypatch.setattr(Path, "replace", lambda *_args: (_ for _ in ()).throw(OSError("injected")))
    with pytest.raises(OSError):
        # Use a different destination so the explicit overwrite guard does not mask atomicity.
        persist_run_to_path(run(group()), target.with_name("new.json"))
    assert target.read_text(encoding="utf-8") == "original\n"


def test_store_persistence_is_an_explicit_protocol_boundary() -> None:
    class FakeStore:
        def __init__(self) -> None:
            self.runs: list[EvaluationRun] = []

        def persist_evaluation_run(self, value: EvaluationRun) -> str:
            self.runs.append(value)
            return value.run_id

    store = FakeStore()
    current = run(group())
    assert persist_run(store, current) == "42"
    assert store.runs == [current]
