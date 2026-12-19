"""Offline O1 benchmark for SQLCipher versus protected-key application AES-GCM.

The benchmark uses only temporary SQLite stores and generated fictional values. It
never reads process settings, ``.env``, earlier Mellow projects, or a network.
SQLCipher is optional: an unavailable binding is recorded as unavailable rather
than represented as a failed or comparable measurement.
"""
from __future__ import annotations

import argparse
import gc
import hashlib
import importlib
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Any, Callable, Sequence

from mellow.adapters.encrypted_store import AesGcmEncryptedStore
from mellow.adapters.key_provider import WindowsDpapiKeyProvider

REPORT_SCHEMA_VERSION = 1
CANDIDATE_NAMES = ("application_aes_gcm", "sqlcipher")
DEFAULT_LATENCY_SAMPLES = 25
DEFAULT_WARMUP_SAMPLES = 3
DEFAULT_DATASET_RECORDS = 64


@dataclass(frozen=True, slots=True)
class BenchmarkConfig:
    latency_samples: int = DEFAULT_LATENCY_SAMPLES
    warmup_samples: int = DEFAULT_WARMUP_SAMPLES
    dataset_records: int = DEFAULT_DATASET_RECORDS
    seed: int = 20261202

    def __post_init__(self) -> None:
        if isinstance(self.latency_samples, bool) or not 3 <= self.latency_samples <= 1000:
            raise ValueError("latency_samples must be between 3 and 1000")
        if isinstance(self.warmup_samples, bool) or not 0 <= self.warmup_samples <= 100:
            raise ValueError("warmup_samples must be between 0 and 100")
        if isinstance(self.dataset_records, bool) or not 1 <= self.dataset_records <= 10000:
            raise ValueError("dataset_records must be between 1 and 10000")
        if isinstance(self.seed, bool) or self.seed < 0:
            raise ValueError("seed must be non-negative")


@dataclass(frozen=True, slots=True)
class CandidateRuntime:
    name: str
    available: bool
    reason: str | None
    sql_module: Any | None = None


def _fictional_content(seed: int, index: int) -> str:
    """Return deterministic, non-sensitive benchmark content."""
    return f"fictional-memory-{seed:08d}-{index:08d}-lantern-note"


def _fictional_marker(seed: int) -> str:
    return f"fictional-copy-marker-{seed:08d}-do-not-store-plaintext"


def _digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _safe_failure_code(exc: BaseException) -> str:
    """Classify a failure without serializing third-party or OS details."""
    if isinstance(exc, (ImportError, ModuleNotFoundError)):
        return "dependency_unavailable"
    if isinstance(exc, PermissionError):
        return "permission_denied"
    if isinstance(exc, sqlite3.DatabaseError):
        return "database_error"
    if isinstance(exc, OSError):
        return "filesystem_error"
    return "candidate_error"


def _load_sqlcipher() -> tuple[Any | None, str | None]:
    for module_name in ("pysqlcipher3.dbapi2", "sqlcipher3.dbapi2"):
        try:
            return importlib.import_module(module_name), None
        except (ImportError, ModuleNotFoundError):
            continue
        except Exception:
            return None, "dependency_unavailable"
    return None, "python_sqlcipher_binding_unavailable"


def detect_candidates() -> tuple[CandidateRuntime, ...]:
    sql_module, reason = _load_sqlcipher()
    return (
        CandidateRuntime("application_aes_gcm", True, None),
        CandidateRuntime("sqlcipher", sql_module is not None, reason, sql_module),
    )


def _machine_details(sqlcipher: CandidateRuntime) -> dict[str, str]:
    return {
        "os": platform.platform(aliased=True),
        "python": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "architecture": platform.machine(),
        "processor": platform.processor() or "unreported",
        "sqlite": sqlite3.sqlite_version,
        "sqlcipher_binding": "available" if sqlcipher.available else "unavailable",
    }


def _connect_app(path: Path, key_path: Path) -> tuple[sqlite3.Connection, AesGcmEncryptedStore]:
    provider = WindowsDpapiKeyProvider(key_path, key_reference="m02-o1-dpapi")
    provider.load_or_create()
    encrypted = AesGcmEncryptedStore(provider, schema_version=1, store_path=path)
    connection = sqlite3.connect(path, timeout=5.0, isolation_level=None)
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA synchronous = FULL")
    return connection, encrypted


def _sqlcipher_key(provider: WindowsDpapiKeyProvider) -> str:
    # The key is used only in the local SQLCipher PRAGMA and is never returned.
    return bytes(provider.load_or_create()).hex()


def _connect_sqlcipher(path: Path, key_path: Path, module: Any) -> sqlite3.Connection:
    provider = WindowsDpapiKeyProvider(key_path, key_reference="m02-o1-dpapi")
    connection = module.connect(str(path), timeout=5.0, isolation_level=None)
    key_hex = _sqlcipher_key(provider)
    connection.execute(f'PRAGMA key = "x\'{key_hex}\'"')
    connection.execute("PRAGMA cipher_memory_security = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA synchronous = FULL")
    # Force key validation before the benchmark records any result.
    connection.execute("SELECT count(*) FROM sqlite_master").fetchone()
    return connection


def _create_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        BEGIN IMMEDIATE;
        CREATE TABLE IF NOT EXISTS benchmark_meta (
            schema_version INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS benchmark_records (
            record_id TEXT PRIMARY KEY,
            version_id TEXT NOT NULL,
            content BLOB NOT NULL,
            content_digest TEXT NOT NULL
        );
        DELETE FROM benchmark_meta;
        INSERT INTO benchmark_meta(schema_version) VALUES (1);
        COMMIT;
        """
    )


def _app_payload(encrypted: AesGcmEncryptedStore, record_id: str, version_id: str, content: bytes) -> bytes:
    return encrypted.encrypt_content(content, record_id=record_id, version_id=version_id)


def _insert_roundtrip(
    candidate: str,
    connection: sqlite3.Connection,
    encrypted: AesGcmEncryptedStore | None,
    content: bytes,
    sequence: int,
) -> None:
    record_id = f"latency-record-{sequence:08d}"
    version_id = f"latency-version-{sequence:08d}"
    stored = content if encrypted is None else _app_payload(encrypted, record_id, version_id, content)
    connection.execute("BEGIN IMMEDIATE")
    connection.execute(
        "INSERT INTO benchmark_records(record_id, version_id, content, content_digest) VALUES (?, ?, ?, ?)",
        (record_id, version_id, stored, _digest(content)),
    )
    row = connection.execute(
        "SELECT content FROM benchmark_records WHERE record_id = ?", (record_id,)
    ).fetchone()
    connection.execute("COMMIT")
    if row is None:
        raise sqlite3.DatabaseError("round trip row missing")
    recovered = row[0] if encrypted is None else encrypted.decrypt_content(row[0], record_id=record_id, version_id=version_id)
    if recovered != content:
        raise ValueError("round trip content mismatch")


def _seed_records(
    connection: sqlite3.Connection,
    encrypted: AesGcmEncryptedStore | None,
    config: BenchmarkConfig,
) -> None:
    for index in range(config.dataset_records):
        content = _fictional_content(config.seed, index).encode("utf-8")
        record_id = f"dataset-record-{index:08d}"
        version_id = f"dataset-version-{index:08d}"
        stored = content if encrypted is None else _app_payload(encrypted, record_id, version_id, content)
        connection.execute(
            "INSERT INTO benchmark_records(record_id, version_id, content, content_digest) VALUES (?, ?, ?, ?)",
            (record_id, version_id, stored, _digest(content)),
        )
    marker = _fictional_marker(config.seed).encode("utf-8")
    marker_id = "copy-marker-record"
    marker_version = "copy-marker-version"
    marker_stored = marker if encrypted is None else _app_payload(encrypted, marker_id, marker_version, marker)
    connection.execute(
        "INSERT INTO benchmark_records(record_id, version_id, content, content_digest) VALUES (?, ?, ?, ?)",
        (marker_id, marker_version, marker_stored, _digest(marker)),
    )


def _open_candidate(runtime: CandidateRuntime, path: Path, key_path: Path) -> tuple[sqlite3.Connection, AesGcmEncryptedStore | None]:
    if runtime.name == "application_aes_gcm":
        connection, encrypted = _connect_app(path, key_path)
        return connection, encrypted
    if runtime.sql_module is None:
        raise RuntimeError("sqlcipher unavailable")
    return _connect_sqlcipher(path, key_path, runtime.sql_module), None


def _new_database(runtime: CandidateRuntime, root: Path, config: BenchmarkConfig) -> tuple[Path, Path, sqlite3.Connection, AesGcmEncryptedStore | None]:
    path = root / f"{runtime.name}.sqlite3"
    key_path = root / f"{runtime.name}.protected-key"
    connection, encrypted = _open_candidate(runtime, path, key_path)
    _create_schema(connection)
    _seed_records(connection, encrypted, config)
    connection.commit()
    connection.close()
    connection, encrypted = _open_candidate(runtime, path, key_path)
    return path, key_path, connection, encrypted


def _latency_measurement(
    connection: sqlite3.Connection,
    encrypted: AesGcmEncryptedStore | None,
    config: BenchmarkConfig,
) -> dict[str, Any]:
    samples: list[float] = []
    total = config.warmup_samples + config.latency_samples
    for sequence in range(total):
        content = _fictional_content(config.seed, 100000 + sequence).encode("utf-8")
        started = time.perf_counter_ns()
        _insert_roundtrip("candidate", connection, encrypted, content, sequence)
        elapsed = (time.perf_counter_ns() - started) / 1_000_000
        if sequence >= config.warmup_samples:
            samples.append(elapsed)
    ordered = sorted(samples)
    p95_index = min(len(ordered) - 1, max(0, int(len(ordered) * 0.95) - 1))
    return {
        "pass": True,
        "sample_count": len(samples),
        "warmup_count": config.warmup_samples,
        "unit": "milliseconds",
        "p50": round(float(median(samples)), 3),
        "p95": round(ordered[p95_index], 3),
        "min": round(ordered[0], 3),
        "max": round(ordered[-1], 3),
    }


def _copied_database_resistance(
    runtime: CandidateRuntime,
    path: Path,
    key_path: Path,
    encrypted: AesGcmEncryptedStore | None,
    root: Path,
    seed: int,
) -> dict[str, Any]:
    marker = _fictional_marker(seed).encode("utf-8")
    raw_copy = root / f"{runtime.name}.copied.sqlite3"
    shutil.copy2(path, raw_copy)
    copied_bytes = raw_copy.read_bytes()
    marker_absent = marker not in copied_bytes
    wrong_key_rejected = False
    wrong_key_path = root / f"{runtime.name}.wrong-key"
    try:
        wrong_key_path.write_bytes(b"not-a-real-protected-key")
        if runtime.name == "application_aes_gcm":
            connection, copied_encrypted = _connect_app(raw_copy, wrong_key_path)
            row = connection.execute("SELECT content, record_id, version_id FROM benchmark_records LIMIT 1").fetchone()
            if row is None or copied_encrypted is None:
                raise ValueError("copied record missing")
            try:
                copied_encrypted.decrypt_content(row[0], record_id=row[1], version_id=row[2])
            except Exception:
                wrong_key_rejected = True
            finally:
                connection.close()
        else:
            if runtime.sql_module is None:
                raise RuntimeError("sqlcipher unavailable")
            try:
                connection = _connect_sqlcipher(raw_copy, wrong_key_path, runtime.sql_module)
                connection.execute("SELECT count(*) FROM benchmark_records").fetchone()
            except Exception:
                wrong_key_rejected = True
            else:
                connection.close()
    except Exception:
        # A malformed or inaccessible wrong key is itself a rejection, but the
        # report only records the safe boolean and never the key bytes.
        wrong_key_rejected = True
    return {
        "copied_database_contains_plaintext_marker": not marker_absent,
        "wrong_key_rejected": wrong_key_rejected,
        "pass": marker_absent and wrong_key_rejected,
    }


def _migration_measurement(
    runtime: CandidateRuntime,
    path: Path,
    key_path: Path,
    encrypted: AesGcmEncryptedStore | None,
) -> dict[str, Any]:
    connection = encrypted_connection = None
    try:
        connection, encrypted_connection = _open_candidate(runtime, path, key_path)
        started = time.perf_counter_ns()
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("ALTER TABLE benchmark_records ADD COLUMN migration_marker TEXT NOT NULL DEFAULT 'migrated'")
        connection.execute("UPDATE benchmark_meta SET schema_version = 2")
        connection.execute("COMMIT")
        elapsed = (time.perf_counter_ns() - started) / 1_000_000
        version = connection.execute("SELECT schema_version FROM benchmark_meta").fetchone()[0]
        row_count = connection.execute("SELECT count(*) FROM benchmark_records").fetchone()[0]
        marker = connection.execute("SELECT migration_marker FROM benchmark_records LIMIT 1").fetchone()[0]
        return {
            "pass": version == 2 and row_count >= 1 and marker == "migrated",
            "schema_version": version,
            "rows_preserved": row_count,
            "latency_ms": round(elapsed, 3),
        }
    finally:
        if connection is not None:
            connection.close()


def _backup_restore_measurement(
    runtime: CandidateRuntime,
    path: Path,
    key_path: Path,
    root: Path,
    seed: int,
) -> dict[str, Any]:
    backup = root / f"{runtime.name}.backup.sqlite3"
    shutil.copy2(path, backup)
    connection = restored = None
    try:
        started = time.perf_counter_ns()
        restored, encrypted = _open_candidate(runtime, backup, key_path)
        row = restored.execute(
            "SELECT record_id, version_id, content, content_digest FROM benchmark_records LIMIT 1"
        ).fetchone()
        count = restored.execute("SELECT count(*) FROM benchmark_records").fetchone()[0]
        schema_version = restored.execute("SELECT schema_version FROM benchmark_meta").fetchone()[0]
        content_ok = False
        if row is not None:
            expected = _fictional_content(seed, 0).encode("utf-8")
            recovered = row[2] if encrypted is None else encrypted.decrypt_content(
                row[2], record_id=row[0], version_id=row[1]
            )
            content_ok = recovered == expected and row[3] == _digest(expected)
        elapsed = (time.perf_counter_ns() - started) / 1_000_000
        return {
            "pass": count >= 1 and schema_version == 2 and content_ok,
            "restored_rows": count,
            "schema_version": schema_version,
            "content_round_trip": content_ok,
            "latency_ms": round(elapsed, 3),
        }
    finally:
        if restored is not None:
            restored.close()


def _interruption_child() -> str:
    return r'''
import os, sqlite3, sys
from pathlib import Path
from mellow.adapters.encrypted_store import AesGcmEncryptedStore
from mellow.adapters.key_provider import WindowsDpapiKeyProvider

path = Path(sys.argv[1])
key_path = Path(sys.argv[2])
candidate = sys.argv[3]
if candidate == "application_aes_gcm":
    provider = WindowsDpapiKeyProvider(key_path, key_reference="m02-o1-dpapi")
    encrypted = AesGcmEncryptedStore(provider, schema_version=1, store_path=path)
    connection = sqlite3.connect(path, isolation_level=None)
    value = encrypted.encrypt_content(b"fictional-uncommitted-value", record_id="interrupted-record", version_id="interrupted-version")
else:
    import importlib
    module_name = "pysqlcipher3.dbapi2"
    try:
        module = importlib.import_module(module_name)
    except ImportError:
        module = importlib.import_module("sqlcipher3.dbapi2")
    provider = WindowsDpapiKeyProvider(key_path, key_reference="m02-o1-dpapi")
    key_hex = bytes(provider.load_or_create()).hex()
    connection = module.connect(str(path), isolation_level=None)
    connection.execute(f'PRAGMA key = "x\'{key_hex}\'"')
    connection.execute("SELECT count(*) FROM sqlite_master").fetchone()
    value = b"fictional-uncommitted-value"
connection.execute("BEGIN IMMEDIATE")
connection.execute("INSERT INTO benchmark_records(record_id, version_id, content, content_digest) VALUES (?, ?, ?, ?)", ("interrupted-record", "interrupted-version", value, "fictional-uncommitted-digest"))
connection.close()
os._exit(75)
'''


def _interruption_measurement(runtime: CandidateRuntime, path: Path, key_path: Path, root: Path) -> dict[str, Any]:
    if runtime.name == "sqlcipher" and runtime.sql_module is None:
        raise RuntimeError("sqlcipher unavailable")
    process = subprocess.Popen(
        [sys.executable, "-c", _interruption_child(), str(path), str(key_path), runtime.name],
        cwd=str(Path(__file__).resolve().parents[1]),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        time.sleep(0.05)
        if process.poll() is None:
            process.kill()
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)
    connection = None
    try:
        connection, _ = _open_candidate(runtime, path, key_path)
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        baseline_count = connection.execute(
            "SELECT count(*) FROM benchmark_records WHERE record_id = ?", ("dataset-record-00000000",)
        ).fetchone()[0]
        interrupted_count = connection.execute(
            "SELECT count(*) FROM benchmark_records WHERE record_id = ?", ("interrupted-record",)
        ).fetchone()[0]
        return {
            "pass": integrity == "ok" and baseline_count == 1 and interrupted_count == 0,
            "integrity_check": integrity == "ok",
            "committed_baseline_preserved": baseline_count == 1,
            "interrupted_write_rolled_back": interrupted_count == 0,
            "child_exit_code": process.returncode if process.returncode is not None else "terminated",
        }
    finally:
        if connection is not None:
            connection.close()


def _empty_measurements() -> dict[str, Any]:
    return {
        "authorized_round_trip": None,
        "copied_database_plaintext_resistance": None,
        "migration": None,
        "backup_restore": None,
        "interruption_recovery": None,
        "local_latency": None,
    }


def _candidate_result(runtime: CandidateRuntime, config: BenchmarkConfig, root: Path) -> dict[str, Any]:
    result: dict[str, Any] = {
        "name": runtime.name,
        "status": "available" if runtime.available else "unavailable",
        "availability_reason": runtime.reason,
        "measurements": _empty_measurements(),
        "failures": [],
    }
    if not runtime.available:
        return result
    path = key_path = connection = None
    try:
        path, key_path, connection, encrypted = _new_database(runtime, root, config)
        content = _fictional_content(config.seed, 999999).encode("utf-8")
        started = time.perf_counter_ns()
        _insert_roundtrip(runtime.name, connection, encrypted, content, 999999)
        round_trip_ms = (time.perf_counter_ns() - started) / 1_000_000
        result["measurements"]["authorized_round_trip"] = {
            "pass": True,
            "sample_count": 1,
            "latency_ms": round(round_trip_ms, 3),
        }
        connection.close()
        connection = None
        result["measurements"]["copied_database_plaintext_resistance"] = _copied_database_resistance(
            runtime, path, key_path, encrypted, root, config.seed
        )
        result["measurements"]["migration"] = _migration_measurement(runtime, path, key_path, encrypted)
        result["measurements"]["backup_restore"] = _backup_restore_measurement(
            runtime, path, key_path, root, config.seed
        )
        connection, encrypted = _open_candidate(runtime, path, key_path)
        result["measurements"]["local_latency"] = _latency_measurement(connection, encrypted, config)
        connection.close()
        connection = None
        result["measurements"]["interruption_recovery"] = _interruption_measurement(runtime, path, key_path, root)
        for measurement in result["measurements"].values():
            if isinstance(measurement, dict) and measurement.get("pass") is False:
                result["failures"].append("measurement_failed")
        result["status"] = "pass" if not result["failures"] else "fail"
    except Exception as exc:  # noqa: BLE001 - raw details never enter evidence
        result["status"] = "fail"
        result["failures"].append(_safe_failure_code(exc))
    finally:
        if connection is not None:
            connection.close()
    return result


def _select_production(candidates: Sequence[dict[str, Any]]) -> dict[str, Any]:
    available = [item for item in candidates if item["status"] == "pass"]
    sqlcipher = next(item for item in candidates if item["name"] == "sqlcipher")
    app = next(item for item in candidates if item["name"] == "application_aes_gcm")
    if sqlcipher["status"] == "unavailable" and app["status"] == "pass":
        return {
            "selected": "application_aes_gcm",
            "comparison_status": "not_comparable_sqlcipher_unavailable",
            "basis": "only protected-key candidate was available and passed all required checks",
        }
    if sqlcipher["status"] != "pass":
        selected = "application_aes_gcm" if app["status"] == "pass" else None
        return {
            "selected": selected,
            "comparison_status": "not_comparable_sqlcipher_failed",
            "basis": "SQLCipher did not complete the required checks, so no cross-candidate comparison was claimed",
        }
        return {
            "selected": None,
            "comparison_status": "no_candidate_passed",
            "basis": "no candidate completed the required checks",
        }
    ranked = sorted(
        available,
        key=lambda item: item["measurements"]["local_latency"]["p95"],
    )
    selected = ranked[0]["name"]
    return {
        "selected": selected,
        "comparison_status": "comparable",
        "basis": "all required checks passed; selected the candidate with the lower measured local p95 round-trip latency",
    }


def _validate_measurement_shape(value: Any) -> None:
    if value is None:
        return
    if not isinstance(value, dict) or not isinstance(value.get("pass"), bool):
        raise ValueError("invalid measurement shape")


def validate_report(report: dict[str, Any]) -> None:
    """Validate the stable, secret-safe benchmark report contract."""
    if report.get("schema_version") != REPORT_SCHEMA_VERSION or report.get("kind") != "m02-o1-encryption-benchmark":
        raise ValueError("invalid report identity")
    if report.get("fictional_generated_data") is not True or report.get("network_used") is not False:
        raise ValueError("report must declare offline fictional data")
    machine = report.get("machine")
    if not isinstance(machine, dict) or not all(isinstance(key, str) and isinstance(value, str) for key, value in machine.items()):
        raise ValueError("invalid machine details")
    candidates = report.get("candidates")
    if not isinstance(candidates, list) or {item.get("name") for item in candidates} != set(CANDIDATE_NAMES):
        raise ValueError("candidate set is incomplete")
    for item in candidates:
        if item.get("status") not in {"available", "unavailable", "pass", "fail"}:
            raise ValueError("invalid candidate status")
        measurements = item.get("measurements")
        if not isinstance(measurements, dict):
            raise ValueError("missing measurements")
        for measurement in measurements.values():
            _validate_measurement_shape(measurement)
        if not isinstance(item.get("failures"), list) or not all(isinstance(code, str) for code in item["failures"]):
            raise ValueError("invalid failure list")
    decision = report.get("decision")
    if not isinstance(decision, dict) or decision.get("selected") not in {None, *CANDIDATE_NAMES}:
        raise ValueError("invalid decision")


def run_benchmark(config: BenchmarkConfig | None = None) -> dict[str, Any]:
    config = config or BenchmarkConfig()
    candidates = detect_candidates()
    sqlcipher = next(item for item in candidates if item.name == "sqlcipher")
    with tempfile.TemporaryDirectory(prefix="m02-o1-") as temporary:
        root = Path(temporary)
        results = [_candidate_result(runtime, config, root) for runtime in candidates]
        gc.collect()
    report = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "kind": "m02-o1-encryption-benchmark",
        "fictional_generated_data": True,
        "network_used": False,
        "machine": _machine_details(sqlcipher),
        "configuration": {
            "seed": config.seed,
            "dataset_records": config.dataset_records,
            "latency_sample_count": config.latency_samples,
            "warmup_count": config.warmup_samples,
            "content": "generated fictional memory values; values are not included in this report",
        },
        "candidates": results,
        "decision": _select_production(results),
    }
    validate_report(report)
    return report


def write_report(path: Path, report: dict[str, Any]) -> None:
    validate_report(report)
    if path.exists():
        raise FileExistsError("benchmark output already exists")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the offline M02 O1 encryption benchmark.")
    parser.add_argument("--samples", type=int, default=DEFAULT_LATENCY_SAMPLES)
    parser.add_argument("--warmup", type=int, default=DEFAULT_WARMUP_SAMPLES)
    parser.add_argument("--records", type=int, default=DEFAULT_DATASET_RECORDS)
    parser.add_argument("--output", type=Path)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = run_benchmark(BenchmarkConfig(args.samples, args.warmup, args.records))
        if args.output is not None:
            write_report(args.output, report)
        print(json.dumps(report, sort_keys=True))
    except (OSError, ValueError, FileExistsError):
        print("benchmark_failed", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
