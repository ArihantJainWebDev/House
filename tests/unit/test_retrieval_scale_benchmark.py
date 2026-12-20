"""Unit contracts for the offline M02 retrieval scale harness."""
from __future__ import annotations

import json
from itertools import islice
from pathlib import Path

import pytest

from tools.benchmark_retrieval_scale import (
    BenchmarkConfig,
    REQUIRED_SIZES,
    RESULT_KIND,
    run_benchmark,
    validate_report,
)


def test_scale_report_schema_is_bounded_and_records_completed_scale(tmp_path: Path) -> None:
    report_path = tmp_path / "retrieval-scale.json"
    report = run_benchmark(
        BenchmarkConfig(
            sizes=(1_000,),
            seed=17,
            warmups=0,
            samples=2,
            query_count=2,
            output=report_path,
            batch_size=128,
        )
    )

    validate_report(report)
    assert report["kind"] == RESULT_KIND
    assert report["fictional_generated_data"] is True
    assert report["personal_data_used"] is False
    assert report["network_used"] is False
    assert report["dotenv_read"] is False
    assert report["repeatability"]["config"]["sizes"] == [1_000]
    assert len(report["scales"]) == 1
    scale = report["scales"][0]
    assert scale["sample_size"] == 1_000
    assert scale["status"] == "completed"
    assert scale["indexed_records"] == 1_000
    assert scale["latency_ms"]["p50"] is not None
    assert scale["latency_ms"]["p95"] is not None
    assert scale["crash_recovery"]["persistence_verified"] is True
    assert scale["persistence"]["records_reopened"] == 1_000
    assert "ram_bytes" in scale
    assert scale["token_budget"]["within_budget"] is True
    assert len(scale["failures"]) <= 8

    serialized = report_path.read_text(encoding="utf-8")
    assert "fictional-subject" not in serialized
    assert "benchmark-record" not in serialized
    assert "content_digest" not in serialized
    assert "personal" in serialized


def test_scale_run_resumes_completed_scale_without_duplicate_report_rows(tmp_path: Path) -> None:
    report_path = tmp_path / "resume.json"
    config = BenchmarkConfig(sizes=(1_000,), warmups=0, samples=1, query_count=1, output=report_path)
    first = run_benchmark(config)
    second = run_benchmark(config)

    assert first["scales"] == second["scales"]
    assert len(second["scales"]) == 1
    assert json.loads(report_path.read_text(encoding="utf-8")) == second


def test_scale_harness_uses_no_network_and_emits_no_personal_data(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import socket

    def refuse_network(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("network access is forbidden in the scale harness")

    monkeypatch.setattr(socket, "socket", refuse_network)
    report = run_benchmark(
        BenchmarkConfig(sizes=(1_000,), warmups=0, samples=1, query_count=1, output=tmp_path / "safe.json")
    )
    serialized = json.dumps(report, sort_keys=True)
    assert report["network_used"] is False
    assert report["personal_data_used"] is False
    assert all(marker not in serialized for marker in ("benchmark-record", "fictional-subject", "content_digest"))


def test_report_validator_rejects_network_or_personal_data_declarations() -> None:
    report = {
        "schema_version": 1,
        "kind": RESULT_KIND,
        "fictional_generated_data": True,
        "personal_data_used": False,
        "network_used": False,
        "dotenv_read": False,
        "scales": [],
    }
    report["network_used"] = True
    with pytest.raises(ValueError):
        validate_report(report)

    report["network_used"] = False
    report["personal_data_used"] = True
    with pytest.raises(ValueError):
        validate_report(report)


def test_configuration_keeps_required_scales_explicit() -> None:
    assert REQUIRED_SIZES == (1_000, 100_000, 1_000_000)
    with pytest.raises(ValueError):
        BenchmarkConfig(sizes=(10,))
