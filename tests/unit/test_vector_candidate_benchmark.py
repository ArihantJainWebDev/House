"""Report-schema and safety contracts for the M02 O2/O3 benchmark."""
from __future__ import annotations

import json
import socket
from pathlib import Path

import pytest

from tools.benchmark_vector_candidates import (
    EMBEDDER_CANDIDATES,
    INDEX_CANDIDATES,
    REQUIRED_SIZES,
    BenchmarkConfig,
    run_benchmark,
    validate_production_decisions,
    validate_report,
    write_report,
)


def test_vector_benchmark_reports_every_candidate_and_required_scale() -> None:
    report = run_benchmark(BenchmarkConfig(probe_only=True, sizes=(1_000,), warmups=0, samples=1, query_count=1))

    validate_report(report)
    assert report["kind"] == "m02-o2-o3-vector-embedding-benchmark"
    assert report["fictional_generated_data"] is True
    assert report["personal_data_used"] is False
    assert report["network_used"] is False
    assert report["dotenv_read"] is False
    assert {item["name"] for item in report["index_candidates"]} == set(INDEX_CANDIDATES)
    assert {item["name"] for item in report["embedder_candidates"]} == set(EMBEDDER_CANDIDATES)
    for candidate in [*report["index_candidates"], *report["embedder_candidates"]]:
        assert [scale["sample_size"] for scale in candidate["scales"]] == list(REQUIRED_SIZES)
        assert all(scale["status"] == "not_run" for scale in candidate["scales"] if scale["sample_size"] == 1_000)


def test_vector_benchmark_does_not_use_network_or_write_generated_content(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def refuse_network(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("network access is forbidden")

    monkeypatch.setattr(socket, "socket", refuse_network)
    report = run_benchmark(BenchmarkConfig(probe_only=True))
    destination = tmp_path / "vector-report.json"
    write_report(destination, report)
    serialized = destination.read_text(encoding="utf-8")

    assert json.loads(serialized) == report
    assert "fictional memory item" not in serialized
    assert "benchmark-record-" not in serialized
    assert "C:\\Users\\" not in serialized
    with pytest.raises(FileExistsError):
        write_report(destination, report)


def test_vector_benchmark_validator_rejects_missing_scale_or_online_declaration() -> None:
    report = run_benchmark(BenchmarkConfig(probe_only=True))
    report["network_used"] = True
    with pytest.raises(ValueError):
        validate_report(report)

    report = run_benchmark(BenchmarkConfig(probe_only=True))
    report["index_candidates"][0]["scales"] = report["index_candidates"][0]["scales"][:-1]
    with pytest.raises(ValueError):
        validate_report(report)


def test_benchmark_configuration_keeps_scale_and_runtime_bounds_explicit() -> None:
    assert REQUIRED_SIZES == (1_000, 100_000, 1_000_000)
    with pytest.raises(ValueError):
        BenchmarkConfig(sizes=(10,))
    with pytest.raises(ValueError):
        BenchmarkConfig(max_seconds_per_scale=0.5)


def test_production_decisions_rejects_missing_repeatability_config() -> None:
    """Missing repeatability config is rejected with 'benchmark repeatability evidence is missing'."""
    report = run_benchmark(BenchmarkConfig(probe_only=True))
    report["decisions"] = {"O2": {"status": "blocked_unqualified", "reason": "incomplete"}, "O3": {"status": "blocked_unqualified", "reason": "incomplete"}}
    report["repeatability"] = {}
    with pytest.raises(ValueError, match="benchmark repeatability evidence is missing"):
        validate_production_decisions(report)


def test_production_decisions_rejects_incomplete_scales() -> None:
    """Incomplete scales are rejected with 'incomplete or incomparable' error."""
    report = run_benchmark(BenchmarkConfig(probe_only=True))
    report["decisions"] = {
        "O2": {"status": "qualified", "selected": "hnswlib"},
        "O3": {"status": "blocked_unqualified", "reason": "deferred"},
    }
    report["repeatability"] = {"config": {"sizes": list(REQUIRED_SIZES)}}
    # Find hnswlib candidate and add incomplete scales
    for candidate in report["index_candidates"]:
        if candidate["name"] == "hnswlib":
            candidate["availability"] = "available"
            candidate["scales"] = [
                {"status": "completed", "sample_size": 1_000, "measured_records": 1_000, "latency_ms": {"p50": 1, "p95": 2}, "recall_at_k": 0.9, "build_time_ms": 10, "update_time_ms": 5, "persistence": {"status": "completed"}, "crash_recovery": {"persistence_verified": True}},
            ]
    with pytest.raises(ValueError, match="O2 selected candidate scales are incomplete"):
        validate_production_decisions(report)


def test_production_decisions_rejects_blocked_status_with_selected_candidate() -> None:
    """Blocked status cannot have a selected candidate."""
    report = run_benchmark(BenchmarkConfig(probe_only=True))
    report["decisions"] = {
        "O2": {"status": "blocked_unqualified", "reason": "incomplete", "selected": "hnswlib"},
        "O3": {"status": "blocked_unqualified", "reason": "deferred"},
    }
    report["repeatability"] = {"config": {"sizes": list(REQUIRED_SIZES)}}
    with pytest.raises(ValueError, match="O2 cannot select a blocked candidate"):
        validate_production_decisions(report)


def test_production_decisions_requires_dimensions_and_footprint_for_O3() -> None:
    """O3 requires dimensions and model_footprint_bytes."""
    report = run_benchmark(BenchmarkConfig(probe_only=True))
    report["decisions"] = {
        "O2": {"status": "blocked_unqualified", "reason": "deferred"},
        "O3": {"status": "qualified", "selected": "nomic-embed-text"},
    }
    report["repeatability"] = {"config": {"sizes": list(REQUIRED_SIZES)}}
    # Find the O3 candidate and add complete scales but missing dimensions/footprint
    for candidate in report["embedder_candidates"]:
        if candidate["name"] == "nomic-embed-text":
            candidate["availability"] = "available"
            candidate["scales"] = [
                {"status": "completed", "sample_size": size, "measured_records": size, "latency_ms": {"p50": 1, "p95": 2}, "build_time_ms": 10}
                for size in REQUIRED_SIZES
            ]
            # Explicitly set to None to trigger the error
            candidate["dimensions"] = None
            candidate["model_footprint_bytes"] = None
    with pytest.raises(ValueError, match="O3 selected candidate lacks model comparison evidence"):
        validate_production_decisions(report)


def test_production_decisions_qualified_requires_selected_candidate() -> None:
    """Qualified status requires a selected candidate."""
    report = run_benchmark(BenchmarkConfig(probe_only=True))
    report["decisions"] = {
        "O2": {"status": "qualified", "selected": None},
        "O3": {"status": "blocked_unqualified", "reason": "deferred"},
    }
    report["repeatability"] = {"config": {"sizes": list(REQUIRED_SIZES)}}
    with pytest.raises(ValueError, match="O2 production selection is not qualified"):
        validate_production_decisions(report)
