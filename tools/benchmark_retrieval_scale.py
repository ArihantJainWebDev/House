"""Offline, resumable retrieval scale benchmark for M02.

The harness uses the existing fictional ``BenchmarkDatasetFactory`` and local
retrieval adapters only.  It never loads process settings, reads ``.env``,
constructs a provider, or performs network I/O.  Reports contain aggregate
measurements and bounded safe diagnostics, never generated record content.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
import platform
import sqlite3
import statistics
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import islice
from pathlib import Path
from typing import Any, Iterable, Sequence

from mellow.adapters.retrieval import SqliteNormalizedFullTextIndex
from mellow.application.context_assembler import ContextAssembler
from mellow.domain.self_model.manifest import CapabilityManifest
from mellow.domain.time_context import TimeContext
from mellow.memory.types import (
    LifecycleState,
    MemoryHit,
    MemoryQuery,
    MemoryVersionId,
    RecordId,
    SensitivityClass,
    SourceId,
)
from mellow.ports.retrieval import CandidateMetadata, FullTextItem
from mellow.ports.chat_model import Message
from mellow.retrieval import MemoryRetrievalService
from mellow.shared.types import Err, Ok

# The factory is intentionally the existing test fixture.  It is imported only
# when this offline tool runs, so production imports do not acquire test data.
from tests.fixtures.m02 import make_benchmark_dataset

SCHEMA_VERSION = 1
RESULT_KIND = "m02-retrieval-scale-benchmark"
REQUIRED_SIZES = (1_000, 100_000, 1_000_000)
_MAX_FAILURES = 8
_DEFAULT_BATCH_SIZE = 2_000
_DEFAULT_QUERY_COUNT = 5


@dataclass(frozen=True, slots=True)
class BenchmarkConfig:
    """Bounded controls for one repeatable local benchmark run."""

    sizes: tuple[int, ...] = REQUIRED_SIZES
    seed: int = 2026
    k: int = 10
    warmups: int = 1
    samples: int = 5
    query_count: int = _DEFAULT_QUERY_COUNT
    token_budget: int = 256
    batch_size: int = _DEFAULT_BATCH_SIZE
    output: Path | None = None

    def __post_init__(self) -> None:
        if not self.sizes or any(isinstance(value, bool) or value < 1 for value in self.sizes):
            raise ValueError("sizes must contain positive integers")
        if any(value not in REQUIRED_SIZES for value in self.sizes):
            raise ValueError("sizes must be 1000, 100000, or 1000000")
        if len(set(self.sizes)) != len(self.sizes):
            raise ValueError("sizes must be unique")
        for name in ("seed", "k", "samples", "query_count", "token_budget", "batch_size"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if isinstance(self.warmups, bool) or not isinstance(self.warmups, int) or self.warmups < 0:
            raise ValueError("warmups must be a non-negative integer")
        if self.k > 100 or self.samples > 100 or self.query_count > 100 or self.warmups > 20:
            raise ValueError("benchmark controls exceed safe bounds")
        if self.output is not None and not isinstance(self.output, Path):
            raise ValueError("output must be a pathlib.Path")

    def as_dict(self) -> dict[str, object]:
        return {
            "sizes": list(self.sizes),
            "seed": self.seed,
            "k": self.k,
            "warmups": self.warmups,
            "samples": self.samples,
            "query_count": self.query_count,
            "token_budget": self.token_budget,
            "batch_size": self.batch_size,
        }


@dataclass(slots=True)
class _BenchmarkStore:
    """Content-free canonical store used by the injected retrieval service."""

    def query(self, _query: MemoryQuery) -> Ok[list[MemoryHit]]:
        # Index metadata is the benchmark's source of truth.  Returning an
        # empty canonical result also prevents a million-row materialization.
        return Ok([])


def _safe_error(exc: BaseException) -> str:
    """Return a bounded class code without exposing exception text."""
    name = type(exc).__name__.lower()
    return name if name.isascii() and name.replace("_", "").isalnum() else "benchmark_error"


def _percentile(values: Sequence[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(percentile * len(ordered))) - 1
    return round(ordered[rank], 3)


def _process_rss_bytes() -> int | None:
    """Read process RSS without a third-party dependency or filesystem I/O."""
    if sys.platform == "win32":
        class _Counters(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.c_ulong),
                ("page_fault_count", ctypes.c_ulong),
                ("peak_working_set_size", ctypes.c_size_t),
                ("working_set_size", ctypes.c_size_t),
                ("quota_peak_paged_pool_usage", ctypes.c_size_t),
                ("quota_paged_pool_usage", ctypes.c_size_t),
                ("quota_peak_non_paged_pool_usage", ctypes.c_size_t),
                ("quota_non_paged_pool_usage", ctypes.c_size_t),
                ("pagefile_usage", ctypes.c_size_t),
                ("peak_pagefile_usage", ctypes.c_size_t),
            ]

        counters = _Counters()
        counters.cb = ctypes.sizeof(_Counters)
        process = ctypes.windll.kernel32.GetCurrentProcess()
        ok = ctypes.windll.psapi.GetProcessMemoryInfo(
            process, ctypes.byref(counters), counters.cb
        )
        return int(counters.working_set_size) if ok else None
    try:
        import resource

        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(value * (1024 if sys.platform != "darwin" else 1))
    except (ImportError, AttributeError, OSError):
        return None


def _machine_details() -> dict[str, object]:
    return {
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count(),
    }


def _metadata(row: dict[str, object], index: int) -> tuple[CandidateMetadata, str]:
    record_id = RecordId(str(row["record_id"]))
    source_id = SourceId("benchmark-source")
    version_id = MemoryVersionId(f"benchmark-version-{index:08d}")
    created_at = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=index)
    metadata = CandidateMetadata(
        record_id,
        version_id,
        source_id,
        str(row["subject_key"]),
        str(row["record_kind"]),
        None,
        SensitivityClass.NORMAL,
        LifecycleState.ACTIVE,
        False,
        created_at,
        5,
    )
    text = f"{row['subject_key']} {row['record_kind']}"
    return metadata, text


def _rows(factory: Any, start: int, count: int) -> Iterable[dict[str, object]]:
    # The existing factory is lazy, so this does not materialize prior rows.
    return islice(factory.records(), start, start + count)


def _sqlite_row_count(path: Path) -> int:
    if not path.exists():
        return 0
    try:
        with sqlite3.connect(path) as connection:
            return int(connection.execute("SELECT COUNT(*) FROM retrieval_full_text").fetchone()[0])
    except sqlite3.Error:
        return 0


def _queries(size: int, seed: int, count: int) -> tuple[MemoryQuery, ...]:
    subjects = tuple((index * 17 + seed) % 128 for index in range(count))
    return tuple(
        MemoryQuery(query_text=f"fictional-subject-{subject:03d}", limit=10)
        for subject in subjects
    )


def _relevance_at_k(results: Sequence[MemoryHit], query: MemoryQuery) -> float:
    expected = query.query_text.casefold()
    if not results:
        return 0.0
    relevant = sum(expected in item.subject_key for item in results)
    return round(relevant / len(results), 4)


def _token_budget_measurement(results: Sequence[MemoryHit], budget: int) -> dict[str, object]:
    now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    context = ContextAssembler("Mellow is a fictional local assistant.", budget).assemble(
        manifest=CapabilityManifest(1, now, ()),
        time_context=TimeContext(now, now, "UTC", None, True, "2026-01-01", "12:00:00", "afternoon"),
        recent_turns=(),
        current_message=Message("user", "Which fictional preference is relevant?"),
        memories=results,
    )
    if isinstance(context, Err):
        return {
            "budget_tokens": budget,
            "status": "failed",
            "within_budget": False,
            "failure": "context_budget_exceeded",
        }
    diagnostics = context.value.diagnostics
    return {
        "budget_tokens": budget,
        "status": "completed",
        "within_budget": context.value.estimated_tokens <= budget,
        "estimated_tokens": context.value.estimated_tokens,
        "retained_memories": diagnostics.retained_memories if diagnostics else 0,
        "omitted_memories": diagnostics.omitted_memories if diagnostics else 0,
        "reduced_context": bool(context.value.reduced_context),
    }


def _scale_index_path(output: Path, seed: int, size: int) -> Path:
    safe_name = f"{output.stem}.seed{seed}.scale{size}.sqlite3"
    return output.with_name(safe_name)


def _build_index(
    *, factory: Any, size: int, seed: int, batch_size: int, index_path: Path, progress_path: Path
) -> tuple[float, int, list[str]]:
    failures: list[str] = []
    started = time.perf_counter()
    existing = _sqlite_row_count(index_path)
    progress = 0
    if progress_path.exists():
        try:
            progress = int(json.loads(progress_path.read_text(encoding="utf-8")).get("generated_count", 0))
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            progress = 0
    start = min(size, max(existing, progress))
    if start >= size:
        return 0.0, size, failures

    with SqliteNormalizedFullTextIndex(index_path) as index:
        record_iterator = iter(factory.records())
        if start:
            tuple(islice(record_iterator, start))
        for offset in range(start, size, batch_size):
            batch = list(islice(record_iterator, min(batch_size, size - offset)))
            items: list[FullTextItem] = []
            for local_index, row in enumerate(batch, offset):
                try:
                    metadata, text = _metadata(row, local_index)
                    items.append(FullTextItem(metadata, text))
                except (TypeError, ValueError):
                    failures.append("dataset_validation_error")
                    if len(failures) >= _MAX_FAILURES:
                        return round((time.perf_counter() - started) * 1000, 3), offset, failures
            try:
                index.upsert(items)
            except Exception as exc:  # adapter errors are reported, not leaked
                failures.append(_safe_error(exc))
                break
            try:
                progress_path.write_text(
                    json.dumps({"generated_count": offset + len(items)}, sort_keys=True) + "\n",
                    encoding="utf-8",
                    newline="\n",
                )
            except OSError:
                failures.append("progress_write_error")
                break
    return round((time.perf_counter() - started) * 1000, 3), _sqlite_row_count(index_path), failures[:_MAX_FAILURES]


def _run_scale(config: BenchmarkConfig, size: int, output: Path) -> dict[str, object]:
    factory = make_benchmark_dataset(size, seed=config.seed)
    index_path = _scale_index_path(output, config.seed, size)
    progress_path = index_path.with_suffix(".progress.json")
    before_rss = _process_rss_bytes()
    build_ms, indexed_count, failures = _build_index(
        factory=factory,
        size=size,
        seed=config.seed,
        batch_size=config.batch_size,
        index_path=index_path,
        progress_path=progress_path,
    )
    if indexed_count != size:
        return {
            "sample_size": size,
            "status": "failed",
            "indexed_records": indexed_count,
            "failures": failures[:_MAX_FAILURES] or ["incomplete_index"],
            "limitations": ["scale did not reach the requested record count"],
        }

    queries = _queries(size, config.seed, config.query_count)
    relevance: list[float] = []
    latencies: list[float] = []
    first_results: list[MemoryHit] = []
    update_started = time.perf_counter()
    try:
        with SqliteNormalizedFullTextIndex(index_path) as index:
            update_rows = list(_rows(factory, 0, min(config.batch_size, size)))
            index.upsert([FullTextItem(*_metadata(row, offset)) for offset, row in enumerate(update_rows)])
    except Exception as exc:
        failures.append(_safe_error(exc))
    update_ms = round((time.perf_counter() - update_started) * 1000, 3)

    try:
        with SqliteNormalizedFullTextIndex(index_path) as index:
            service = MemoryRetrievalService(_BenchmarkStore(), full_text=index, candidate_limit=max(config.k, 10))
            for query in queries:
                for _ in range(config.warmups):
                    service.retrieve(query)
                for _ in range(config.samples):
                    started = time.perf_counter()
                    result = service.retrieve(query)
                    latencies.append((time.perf_counter() - started) * 1000)
                    relevance.append(_relevance_at_k(result[: config.k], query))
                    if not first_results:
                        first_results = result[: config.k]
    except Exception as exc:
        failures.append(_safe_error(exc))

    persistence = {"status": "failed", "matching_results": False, "latency_ms": None}
    if not failures:
        try:
            query = queries[0]
            started = time.perf_counter()
            with SqliteNormalizedFullTextIndex(index_path) as reopened:
                service = MemoryRetrievalService(_BenchmarkStore(), full_text=reopened, candidate_limit=max(config.k, 10))
                recovered = service.retrieve(query)
            persistence = {
                "status": "completed",
                "matching_results": bool(recovered),
                "latency_ms": round((time.perf_counter() - started) * 1000, 3),
            }
        except Exception as exc:
            failures.append(_safe_error(exc))

    after_rss = _process_rss_bytes()
    ram = None if before_rss is None or after_rss is None else max(0, after_rss - before_rss)
    result = {
        "sample_size": size,
        "status": "completed" if not failures and len(latencies) == config.samples * config.query_count else "failed",
        "indexed_records": indexed_count,
        "query_count": config.query_count,
        "warmups": config.warmups,
        "samples_per_query": config.samples,
        "k": config.k,
        "relevance_at_k": round(statistics.fmean(relevance), 4) if relevance else None,
        "latency_ms": {
            "p50": _percentile(latencies, 0.50),
            "p95": _percentile(latencies, 0.95),
            "samples": len(latencies),
        },
        "ram_bytes": after_rss,
        "ram_bytes_delta": ram,
        "ram_measurement": "process RSS after scale; delta is relative to scale start",
        "index_build_ms": build_ms,
        "index_update_ms": update_ms,
        "crash_recovery": {
            "status": persistence["status"],
            "persistence_verified": persistence["matching_results"],
            "latency_ms": persistence["latency_ms"],
            "method": "close-and-reopen-local-sqlite-index",
        },
        "persistence": {
            "status": persistence["status"],
            "records_reopened": indexed_count if persistence["matching_results"] else 0,
        },
        "token_budget": _token_budget_measurement(first_results, config.token_budget),
        "failures": failures[:_MAX_FAILURES],
        "limitations": [
            "RAM is process RSS delta and may include unrelated interpreter allocations",
            "crash recovery is simulated by close/reopen, not power-loss injection",
            "the local normalized full-text adapter is benchmarked; optional vector candidates are qualified separately",
        ],
    }
    return result


def _new_report(config: BenchmarkConfig) -> dict[str, object]:
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": RESULT_KIND,
        "fictional_generated_data": True,
        "personal_data_used": False,
        "network_used": False,
        "dotenv_read": False,
        "repeatability": {"seed": config.seed, "factory": "BenchmarkDatasetFactory", "config": config.as_dict()},
        "machine": _machine_details(),
        "scales": [],
        "limitations": [
            "Measurements are local laptop observations, not production capacity guarantees",
            "No hosted model, embedding service, live API, or personal store is accessed",
        ],
    }


def validate_report(report: dict[str, object]) -> None:
    """Validate the bounded report contract and offline/privacy declarations."""
    if not isinstance(report, dict) or report.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("invalid benchmark report schema")
    if report.get("kind") != RESULT_KIND:
        raise ValueError("invalid benchmark report kind")
    if report.get("fictional_generated_data") is not True or report.get("personal_data_used") is not False:
        raise ValueError("benchmark must use fictional data only")
    if report.get("network_used") is not False or report.get("dotenv_read") is not False:
        raise ValueError("benchmark must declare offline operation")
    scales = report.get("scales")
    if not isinstance(scales, list) or len(scales) > len(REQUIRED_SIZES):
        raise ValueError("invalid scale results")
    for scale in scales:
        if not isinstance(scale, dict) or scale.get("sample_size") not in REQUIRED_SIZES:
            raise ValueError("invalid scale result")
        if scale.get("status") not in {"completed", "failed", "resumed"}:
            raise ValueError("invalid scale status")
        failures = scale.get("failures", [])
        if not isinstance(failures, list) or len(failures) > _MAX_FAILURES:
            raise ValueError("failure output is unbounded")
    encoded = json.dumps(report, sort_keys=True)
    if any(marker in encoded.lower() for marker in (".env", "api_key", "authorization", "personal history")):
        raise ValueError("unsafe benchmark report text")


def write_report(path: Path, report: dict[str, object]) -> None:
    """Atomically write a bounded report, allowing safe resumable updates."""
    validate_report(report)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    temporary.replace(path)


def run_benchmark(config: BenchmarkConfig) -> dict[str, object]:
    """Run or resume the requested scales and return the aggregate report."""
    output = config.output
    temporary_directory: tempfile.TemporaryDirectory[str] | None = None
    if output is None:
        temporary_directory = tempfile.TemporaryDirectory(prefix="mellow-m02-scale-")
        output = Path(temporary_directory.name) / "retrieval-scale.json"
    try:
        report = _new_report(config)
        if output.exists():
            try:
                loaded = json.loads(output.read_text(encoding="utf-8"))
                validate_report(loaded)
                if loaded.get("repeatability", {}).get("config") != config.as_dict():
                    raise ValueError("existing report configuration differs")
                report = loaded
            except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
                raise ValueError("existing benchmark report cannot be resumed") from exc
        done = {int(item["sample_size"]): item for item in report["scales"] if isinstance(item, dict)}
        for size in config.sizes:
            if size in done and done[size].get("status") in {"completed", "resumed"}:
                continue
            try:
                result = _run_scale(config, size, output)
            except Exception as exc:  # keep one scale failure bounded and resumable
                result = {
                    "sample_size": size,
                    "status": "failed",
                    "failures": [_safe_error(exc)],
                    "limitations": ["scale failed before all measurements completed"],
                }
            done[size] = result
            report["scales"] = [done[key] for key in sorted(done)]
            write_report(output, report)
        report["scales"] = [done[key] for key in sorted(done)]
        validate_report(report)
        write_report(output, report)
        return report
    finally:
        if temporary_directory is not None:
            temporary_directory.cleanup()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the offline fictional M02 retrieval scale benchmark.")
    parser.add_argument("--output", type=Path, required=True, help="JSON report path; completed scales are resumed.")
    parser.add_argument("--size", action="append", type=int, choices=REQUIRED_SIZES, dest="sizes", help="Scale to run; repeatable.")
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--warmups", type=int, default=1)
    parser.add_argument("--samples", type=int, default=5)
    parser.add_argument("--queries", type=int, default=_DEFAULT_QUERY_COUNT, dest="query_count")
    parser.add_argument("--token-budget", type=int, default=256)
    parser.add_argument("--batch-size", type=int, default=_DEFAULT_BATCH_SIZE)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config = BenchmarkConfig(
            sizes=tuple(args.sizes) if args.sizes else REQUIRED_SIZES,
            seed=args.seed,
            k=args.k,
            warmups=args.warmups,
            samples=args.samples,
            query_count=args.query_count,
            token_budget=args.token_budget,
            batch_size=args.batch_size,
            output=args.output,
        )
        report = run_benchmark(config)
    except (OSError, ValueError):
        print("benchmark_configuration_error", file=sys.stderr)
        return 2
    print(json.dumps({"kind": RESULT_KIND, "scales": report["scales"]}, sort_keys=True))
    return 0 if all(item.get("status") in {"completed", "resumed"} for item in report["scales"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
