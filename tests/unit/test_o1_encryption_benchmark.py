"""Offline contract and secret-safety tests for the O1 benchmark."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.benchmark_o1_encryption import (
    BenchmarkConfig,
    run_benchmark,
    validate_report,
    write_report,
)

FICTIONAL_MARKERS = (
    "fictional-copy-marker-",
    "fictional-uncommitted-value",
    "not-a-real-protected-key",
)


def test_o1_report_has_stable_schema_and_required_measurements() -> None:
    report = run_benchmark(BenchmarkConfig(latency_samples=3, warmup_samples=0, dataset_records=3))

    validate_report(report)
    assert report["kind"] == "m02-o1-encryption-benchmark"
    assert report["fictional_generated_data"] is True
    assert report["network_used"] is False
    assert {candidate["name"] for candidate in report["candidates"]} == {
        "application_aes_gcm",
        "sqlcipher",
    }
    for candidate in report["candidates"]:
        assert set(candidate["measurements"]) == {
            "authorized_round_trip",
            "copied_database_plaintext_resistance",
            "migration",
            "backup_restore",
            "interruption_recovery",
            "local_latency",
        }
    assert report["decision"]["selected"] in {None, "application_aes_gcm", "sqlcipher"}


def test_o1_report_and_written_evidence_are_secret_safe(tmp_path: Path) -> None:
    report = run_benchmark(BenchmarkConfig(latency_samples=3, warmup_samples=0, dataset_records=2))
    destination = tmp_path / "o1-report.json"
    write_report(destination, report)
    serialized = destination.read_text(encoding="utf-8")

    assert json.loads(serialized) == report
    assert all(marker not in serialized for marker in FICTIONAL_MARKERS)
    assert "m02-o1-dpapi" not in serialized
    assert "C:\\Users\\" not in serialized
    with pytest.raises(FileExistsError):
        write_report(destination, report)


def test_o1_report_validator_rejects_missing_offline_declaration() -> None:
    report = run_benchmark(BenchmarkConfig(latency_samples=3, warmup_samples=0, dataset_records=1))
    report["network_used"] = True

    with pytest.raises(ValueError):
        validate_report(report)
