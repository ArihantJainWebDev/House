"""Offline O2/O3 benchmark for VectorIndex and Embedder candidates.

This tool is deliberately benchmark-only.  It uses generated fictional records,
local optional packages, and local-only model loading.  It never reads settings
or ``.env``, imports an earlier Mellow project, or makes network calls.
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import importlib
import json
import math
import os
import platform
import sqlite3
import struct
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Sequence

from mellow.ports.retrieval import Hit, IndexFilter, Vector, VectorIndex, VectorItem
from mellow.memory.types import RecordId

REQUIRED_SIZES = (1_000, 100_000, 1_000_000)
INDEX_CANDIDATES = ("sqlite-vec", "hnswlib", "LanceDB")
EMBEDDER_CANDIDATES = ("nomic-embed-text", "bge-small", "MiniLM")
REPORT_SCHEMA_VERSION = 1
RESULT_KIND = "m02-o2-o3-vector-embedding-benchmark"
_MAX_FAILURES = 8
_DEFAULT_DIMENSIONS = 32
_DEFAULT_BATCH_SIZE = 2_000


@dataclass(frozen=True, slots=True)
class BenchmarkConfig:
    """Bounded controls for a repeatable candidate run."""

    sizes: tuple[int, ...] = REQUIRED_SIZES
    seed: int = 20261202
    dimensions: int = _DEFAULT_DIMENSIONS
    batch_size: int = _DEFAULT_BATCH_SIZE
    query_count: int = 5
    samples: int = 5
    warmups: int = 1
    max_seconds_per_scale: float = 120.0
    probe_only: bool = False
    output: Path | None = None

    def __post_init__(self) -> None:
        if not self.sizes or any(isinstance(value, bool) or value < 1 for value in self.sizes):
            raise ValueError("sizes must contain positive integers")
        if any(value not in REQUIRED_SIZES for value in self.sizes) or len(set(self.sizes)) != len(self.sizes):
            raise ValueError("sizes must be unique values from 1000, 100000, or 1000000")
        for name in ("seed", "dimensions", "batch_size", "query_count", "samples"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if self.dimensions > 4096 or self.batch_size > 100_000:
            raise ValueError("benchmark controls exceed safe bounds")
        if isinstance(self.warmups, bool) or not isinstance(self.warmups, int) or not 0 <= self.warmups <= 20:
            raise ValueError("warmups must be between 0 and 20")
        if self.query_count > 100 or self.samples > 100:
            raise ValueError("sample controls exceed safe bounds")
        if not isinstance(self.max_seconds_per_scale, (int, float)) or not 1 <= self.max_seconds_per_scale <= 3600:
            raise ValueError("max_seconds_per_scale must be between 1 and 3600")
        if not isinstance(self.probe_only, bool):
            raise ValueError("probe_only must be a bool")
        if self.output is not None and not isinstance(self.output, Path):
            raise ValueError("output must be a pathlib.Path")

    def as_dict(self) -> dict[str, object]:
        return {
            "sizes": list(self.sizes),
            "seed": self.seed,
            "dimensions": self.dimensions,
            "batch_size": self.batch_size,
            "query_count": self.query_count,
            "samples": self.samples,
            "warmups": self.warmups,
            "max_seconds_per_scale": self.max_seconds_per_scale,
            "probe_only": self.probe_only,
        }


def _safe_failure(exc: BaseException) -> str:
    if isinstance(exc, (ImportError, ModuleNotFoundError)):
        return "dependency_unavailable"
    if isinstance(exc, (OSError, PermissionError)):
        return "local_runtime_error"
    if isinstance(exc, (sqlite3.Error, ValueError, TypeError)):
        return "candidate_runtime_error"
    return "candidate_error"


def _rss_bytes() -> int | None:
    if sys.platform == "win32":
        class _Counters(ctypes.Structure):
            _fields_ = [("cb", ctypes.c_ulong), ("page_fault_count", ctypes.c_ulong),
                        ("peak_working_set_size", ctypes.c_size_t), ("working_set_size", ctypes.c_size_t),
                        ("quota_peak_paged_pool_usage", ctypes.c_size_t), ("quota_paged_pool_usage", ctypes.c_size_t),
                        ("quota_peak_non_paged_pool_usage", ctypes.c_size_t), ("quota_non_paged_pool_usage", ctypes.c_size_t),
                        ("pagefile_usage", ctypes.c_size_t), ("peak_pagefile_usage", ctypes.c_size_t)]
        counters = _Counters()
        counters.cb = ctypes.sizeof(_Counters)
        ok = ctypes.windll.psapi.GetProcessMemoryInfo(
            ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb
        )
        return int(counters.working_set_size) if ok else None
    try:
        import resource
        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(value * (1024 if sys.platform != "darwin" else 1))
    except (ImportError, AttributeError, OSError):
        return None


def _machine() -> dict[str, object]:
    return {
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "cpu_count": os.cpu_count(),
    }


def _vector(seed: int, index: int, dimensions: int) -> Vector:
    """Create a stable, non-sensitive normalized vector without random state."""
    values: list[float] = []
    for component in range(dimensions):
        digest = hashlib.sha256(f"{seed}:{index}:{component}".encode("ascii")).digest()
        values.append((int.from_bytes(digest[:4], "big") / 2**31) - 1.0)
    norm = math.sqrt(sum(value * value for value in values))
    return tuple(value / norm for value in values)


def _record_id(index: int) -> RecordId:
    return RecordId(f"benchmark-record-{index:08d}")


def _percentile(values: Sequence[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = min(len(ordered) - 1, max(0, math.ceil(fraction * len(ordered)) - 1))
    return round(ordered[position], 3)


def _empty_scale(size: int, status: str, reason: str | None = None) -> dict[str, object]:
    return {
        "sample_size": size,
        "status": status,
        "measured_records": 0,
        "build_time_ms": None,
        "update_time_ms": None,
        "latency_ms": {"p50": None, "p95": None, "samples": 0},
        "recall_at_k": None,
        "ram_bytes": None,
        "ram_delta_bytes": None,
        "persistence": {"status": "not_measured", "records_reopened": 0},
        "crash_recovery": {"status": "not_measured", "persistence_verified": False, "latency_ms": None},
        "failures": [] if reason is None else [reason],
        "limitations": [],
    }


class _SqliteVecIndex:
    """Small sqlite-vec adapter implementing the VectorIndex port."""

    def __init__(self, path: Path, dimensions: int, capacity: int, *, module: Any) -> None:
        self._module = module
        self._connection = sqlite3.connect(path)
        self._module.load(self._connection)
        self._connection.execute(
            f"CREATE VIRTUAL TABLE IF NOT EXISTS vectors USING vec0(embedding float[{dimensions}])"
        )
        self._connection.commit()

    def upsert(self, items: list[VectorItem]) -> None:
        with self._connection:
            for item in items:
                blob = struct.pack(f"<{len(item.vector)}f", *item.vector)
                self._connection.execute(
                    "INSERT OR REPLACE INTO vectors(rowid, embedding) VALUES (?, ?)",
                    (int(str(item.record_id).rsplit("-", 1)[-1]) + 1, blob),
                )

    def delete(self, ids: list[RecordId]) -> None:
        with self._connection:
            self._connection.executemany(
                "DELETE FROM vectors WHERE rowid = ?",
                ((int(str(record_id).rsplit("-", 1)[-1]) + 1,) for record_id in ids),
            )

    def search(self, query: Vector, k: int, filter: IndexFilter) -> list[Hit]:
        blob = struct.pack(f"<{len(query)}f", *query)
        rows = self._connection.execute(
            "SELECT rowid, distance FROM vectors WHERE embedding MATCH ? AND k = ? ORDER BY distance",
            (blob, k),
        ).fetchall()
        return [Hit(_record_id(int(row[0]) - 1), 1.0 - float(row[1])) for row in rows]

    def close(self) -> None:
        self._connection.close()


class _HnswlibIndex:
    """hnswlib adapter implementing the VectorIndex port."""

    def __init__(self, path: Path, dimensions: int, capacity: int, *, module: Any, load: bool = False) -> None:
        import numpy as np
        self._np = np
        self._module = module
        self._path = path
        self._index = module.Index(space="cosine", dim=dimensions)
        if load:
            self._index.load_index(str(path), max_elements=capacity)
        else:
            self._index.init_index(max_elements=capacity, ef_construction=100, M=16)
        self._index.set_ef(max(32, 10))

    def upsert(self, items: list[VectorItem]) -> None:
        if not items:
            return
        vectors = self._np.asarray([item.vector for item in items], dtype=self._np.float32)
        labels = self._np.asarray([int(str(item.record_id).rsplit("-", 1)[-1]) for item in items], dtype=self._np.int64)
        self._index.add_items(vectors, labels, replace_deleted=True)

    def delete(self, ids: list[RecordId]) -> None:
        for record_id in ids:
            self._index.mark_deleted(int(str(record_id).rsplit("-", 1)[-1]))

    def search(self, query: Vector, k: int, filter: IndexFilter) -> list[Hit]:
        labels, distances = self._index.knn_query(self._np.asarray([query], dtype=self._np.float32), k=k)
        return [Hit(_record_id(int(label)), 1.0 - float(distance)) for label, distance in zip(labels[0], distances[0], strict=True)]

    def close(self) -> None:
        self._index.save_index(str(self._path))


class _LanceDbIndex:
    """LanceDB adapter implementing the VectorIndex port."""

    def __init__(self, path: Path, dimensions: int, capacity: int, *, module: Any, load: bool = False) -> None:
        self._module = module
        self._db = module.connect(str(path))
        self._table = None
        self._dimensions = dimensions
        if load:
            try:
                self._table = self._db.open_table("vectors")
            except Exception:
                self._table = None

    def upsert(self, items: list[VectorItem]) -> None:
        rows = [{"record_id": str(item.record_id), "vector": list(item.vector)} for item in items]
        if not rows:
            return
        if self._table is None:
            self._table = self._db.create_table("vectors", data=rows, mode="overwrite")
        else:
            ids = ", ".join(repr(row["record_id"]) for row in rows)
            try:
                self._table.delete(f"record_id IN ({ids})")
            except Exception:
                pass
            self._table.add(rows)

    def delete(self, ids: list[RecordId]) -> None:
        if self._table is not None and ids:
            values = ", ".join(repr(str(record_id)) for record_id in ids)
            self._table.delete(f"record_id IN ({values})")

    def search(self, query: Vector, k: int, filter: IndexFilter) -> list[Hit]:
        if self._table is None:
            return []
        rows = self._table.search(list(query)).limit(k).to_list()
        return [Hit(RecordId(str(row["record_id"])), 1.0 - float(row.get("_distance", 0.0))) for row in rows]

    def close(self) -> None:
        self._table = None


def _available_indexes() -> dict[str, tuple[bool, str | None, Any | None]]:
    result: dict[str, tuple[bool, str | None, Any | None]] = {}
    for name, module_name in (("sqlite-vec", "sqlite_vec"), ("hnswlib", "hnswlib"), ("LanceDB", "lancedb")):
        try:
            result[name] = (True, None, importlib.import_module(module_name))
        except (ImportError, ModuleNotFoundError):
            result[name] = (False, "dependency_unavailable", None)
        except Exception:
            result[name] = (False, "dependency_unavailable", None)
    return result


_MODEL_IDS = {
    "nomic-embed-text": "nomic-ai/nomic-embed-text-v1.5",
    "bge-small": "BAAI/bge-small-en-v1.5",
    "MiniLM": "sentence-transformers/all-MiniLM-L6-v2",
}


class _SentenceTransformerEmbedder:
    """Local-only SentenceTransformer implementation of the Embedder port."""

    def __init__(self, model: Any, name: str) -> None:
        self._model = model
        self.name = name

    def embed(self, texts: list[str], purpose: str) -> list[Vector]:
        prefix = "search_query: " if self.name == "nomic-embed-text" and purpose == "query" else "search_document: " if self.name == "nomic-embed-text" else ""
        values = self._model.encode([prefix + text for text in texts], normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)
        return [tuple(float(item) for item in row) for row in values]

    @property
    def dimensions(self) -> int:
        return int(self._model.get_sentence_embedding_dimension())

    @property
    def footprint_bytes(self) -> int | None:
        total = 0
        try:
            for parameter in self._model.parameters():
                total += int(parameter.numel() * parameter.element_size())
        except (AttributeError, TypeError, RuntimeError):
            return None
        return total or None


def _available_embedders(probe_only: bool) -> dict[str, tuple[bool, str | None, _SentenceTransformerEmbedder | None]]:
    if probe_only:
        return {name: (False, "probe_only", None) for name in EMBEDDER_CANDIDATES}
    try:
        package = importlib.import_module("sentence_transformers")
    except (ImportError, ModuleNotFoundError):
        return {name: (False, "sentence_transformers_package_unavailable", None) for name in EMBEDDER_CANDIDATES}
    # Offline flags prevent a library fallback from attempting a hub request.
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    result: dict[str, tuple[bool, str | None, _SentenceTransformerEmbedder | None]] = {}
    for name in EMBEDDER_CANDIDATES:
        try:
            model = package.SentenceTransformer(_MODEL_IDS[name], device="cpu", local_files_only=True)
            result[name] = (True, None, _SentenceTransformerEmbedder(model, name))
        except Exception:
            result[name] = (False, "local_model_unavailable", None)
    return result


def _new_index(name: str, root: Path, size: int, dimensions: int, available: dict[str, tuple[bool, str | None, Any | None]], *, load: bool = False) -> VectorIndex:
    module = available[name][2]
    path = root / f"{name.lower().replace('-', '_')}_{size}"
    if name == "sqlite-vec":
        return _SqliteVecIndex(path.with_suffix(".sqlite3"), dimensions, size, module=module)
    if name == "hnswlib":
        return _HnswlibIndex(path.with_suffix(".bin"), dimensions, size, module=module, load=load)
    return _LanceDbIndex(path, dimensions, size, module=module, load=load)


def _close_index(index: VectorIndex) -> None:
    close = getattr(index, "close", None)
    if callable(close):
        close()


def _run_index_scale(name: str, size: int, config: BenchmarkConfig, root: Path, available: dict[str, tuple[bool, str | None, Any | None]]) -> dict[str, object]:
    if not available[name][0]:
        return _empty_scale(size, "unavailable", available[name][1])
    started = time.perf_counter()
    deadline = started + config.max_seconds_per_scale
    index: VectorIndex | None = None
    measured = 0
    failures: list[str] = []
    before_rss = _rss_bytes()
    try:
        index = _new_index(name, root, size, config.dimensions, available)
        build_started = time.perf_counter()
        for offset in range(0, size, config.batch_size):
            if time.perf_counter() >= deadline:
                break
            end = min(size, offset + config.batch_size)
            index.upsert([VectorItem(_record_id(i), _vector(config.seed, i, config.dimensions)) for i in range(offset, end)])
            measured = end
        build_ms = round((time.perf_counter() - build_started) * 1000, 3)
        if measured != size:
            _close_index(index)
            return _empty_scale(size, "incomplete_time_budget", "scale_time_budget_exceeded") | {"measured_records": measured, "build_time_ms": build_ms, "limitations": ["candidate did not reach the requested scale before the configured time budget"]}
        update_items = [VectorItem(_record_id(i), _vector(config.seed + 1, i, config.dimensions)) for i in range(min(config.batch_size, size))]
        update_started = time.perf_counter()
        index.upsert(update_items)
        update_ms = round((time.perf_counter() - update_started) * 1000, 3)
        targets = tuple((query + 1) * max(1, size // (config.query_count + 1)) for query in range(config.query_count))
        latencies: list[float] = []
        hits: list[bool] = []
        for target in targets:
            query = _vector(config.seed, target, config.dimensions)
            for _ in range(config.warmups):
                index.search(query, 10, IndexFilter())
            for _ in range(config.samples):
                query_started = time.perf_counter()
                results = index.search(query, 10, IndexFilter())
                latencies.append((time.perf_counter() - query_started) * 1000)
                hits.append(_record_id(target) in {item.record_id for item in results})
        _close_index(index)
        index = _new_index(name, root, size, config.dimensions, available, load=True)
        recovery_started = time.perf_counter()
        recovered = index.search(_vector(config.seed, targets[0], config.dimensions), 10, IndexFilter())
        recovery_ms = round((time.perf_counter() - recovery_started) * 1000, 3)
        persistence_verified = _record_id(targets[0]) in {item.record_id for item in recovered}
        _close_index(index)
        index = None
        after_rss = _rss_bytes()
        return {
            "sample_size": size, "status": "completed", "measured_records": measured,
            "build_time_ms": build_ms, "update_time_ms": update_ms,
            "latency_ms": {"p50": _percentile(latencies, 0.50), "p95": _percentile(latencies, 0.95), "samples": len(latencies)},
            "recall_at_k": round(sum(hits) / len(hits), 4) if hits else None,
            "ram_bytes": after_rss,
            "ram_delta_bytes": None if before_rss is None or after_rss is None else max(0, after_rss - before_rss),
            "persistence": {"status": "completed" if persistence_verified else "failed", "records_reopened": size if persistence_verified else 0},
            "crash_recovery": {"status": "simulated_close_reopen", "persistence_verified": persistence_verified, "latency_ms": recovery_ms},
            "failures": failures, "limitations": ["crash recovery is close/reopen simulation, not power-loss injection", "RAM is process RSS and includes interpreter allocations"],
        }
    except Exception as exc:
        failures.append(_safe_failure(exc))
        return _empty_scale(size, "failed", failures[0]) | {"measured_records": measured, "limitations": ["candidate failed before all measurements completed"]}
    finally:
        if index is not None:
            try:
                _close_index(index)
            except Exception:
                pass


def _run_embedder_scale(name: str, embedder: _SentenceTransformerEmbedder | None, size: int, config: BenchmarkConfig, unavailable_reason: str | None = None) -> dict[str, object]:
    if embedder is None:
        return _empty_scale(size, "unavailable", unavailable_reason or "local_model_unavailable")
    started = time.perf_counter()
    deadline = started + config.max_seconds_per_scale
    measured = 0
    latencies: list[float] = []
    failures: list[str] = []
    try:
        for offset in range(0, size, config.batch_size):
            if time.perf_counter() >= deadline:
                break
            end = min(size, offset + config.batch_size)
            texts = [f"fictional memory item {i:08d} subject {(i + config.seed) % 128:03d}" for i in range(offset, end)]
            batch_started = time.perf_counter()
            vectors = embedder.embed(texts, "document")
            elapsed_ms = (time.perf_counter() - batch_started) * 1000
            if len(vectors) != len(texts):
                raise ValueError("embedding batch length mismatch")
            measured = end
            latencies.append(elapsed_ms)
        status = "completed" if measured == size else "incomplete_time_budget"
        return {
            "sample_size": size, "status": status, "measured_records": measured,
            "build_time_ms": round((time.perf_counter() - started) * 1000, 3) if status == "completed" else None,
            "update_time_ms": None, "latency_ms": {"p50": _percentile(latencies, 0.50), "p95": _percentile(latencies, 0.95), "samples": len(latencies)},
            "recall_at_k": None, "ram_bytes": _rss_bytes(), "ram_delta_bytes": None,
            "persistence": {"status": "not_applicable", "records_reopened": 0},
            "crash_recovery": {"status": "not_applicable", "persistence_verified": False, "latency_ms": None},
            "failures": failures, "limitations": ["embedder benchmark measures local batch encoding; vector persistence is qualified by O2 index runs"],
        }
    except Exception as exc:
        return _empty_scale(size, "failed", _safe_failure(exc)) | {"measured_records": measured, "limitations": ["model failed before all measurements completed"]}


def _candidate_report(name: str, available: bool, reason: str | None, scales: list[dict[str, object]], *, footprint: int | None = None, dimensions: int | None = None) -> dict[str, object]:
    return {"name": name, "port": "VectorIndex" if name in INDEX_CANDIDATES else "Embedder", "availability": "available" if available else "unavailable", "availability_reason": reason, "model_footprint_bytes": footprint, "dimensions": dimensions, "scales": scales}


def _new_report(config: BenchmarkConfig) -> dict[str, object]:
    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "kind": RESULT_KIND,
        "fictional_generated_data": True,
        "personal_data_used": False,
        "network_used": False,
        "dotenv_read": False,
        "repeatability": {"seed": config.seed, "config": config.as_dict()},
        "machine": _machine(),
        "index_candidates": [],
        "embedder_candidates": [],
        "decisions": {
            "O2": {"status": "blocked_unqualified", "selected": None, "reason": "no requested VectorIndex candidate completed in this environment"},
            "O3": {"status": "blocked_unqualified", "selected": None, "reason": "no requested Embedder candidate completed in this environment"},
        },
        "limitations": ["Unavailable candidates have no performance measurements", "Generated record content and model outputs are excluded from the report", "100k and 1M runs are bounded by max_seconds_per_scale"],
    }


def _completed_scale(scale: object, *, objective: str) -> bool:
    """Return whether one scale contains comparable evidence for an objective."""
    if not isinstance(scale, dict) or scale.get("status") != "completed":
        return False
    sample_size = scale.get("sample_size")
    if sample_size not in REQUIRED_SIZES or scale.get("measured_records") != sample_size:
        return False
    latency = scale.get("latency_ms")
    if not isinstance(latency, dict) or latency.get("p50") is None or latency.get("p95") is None:
        return False
    if objective == "O2":
        persistence = scale.get("persistence")
        recovery = scale.get("crash_recovery")
        return (
            isinstance(scale.get("recall_at_k"), (int, float))
            and isinstance(scale.get("build_time_ms"), (int, float))
            and isinstance(scale.get("update_time_ms"), (int, float))
            and isinstance(persistence, dict)
            and persistence.get("status") == "completed"
            and isinstance(recovery, dict)
            and recovery.get("persistence_verified") is True
        )
    return isinstance(scale.get("build_time_ms"), (int, float))


def validate_production_decisions(report: dict[str, object]) -> None:
    """Reject production selections without complete, comparable evidence.

    A report may deliberately leave O2/O3 ``blocked_unqualified``.  A named
    production candidate is valid only when it is available and has completed
    every required scale with the measurements needed by its port.  This keeps
    unavailable, partial, or otherwise incomparable runs from becoming an
    implicit production choice.
    """
    decisions = report.get("decisions")
    if not isinstance(decisions, dict) or set(decisions) != {"O2", "O3"}:
        raise ValueError("both O2 and O3 decisions are required")
    repeatability = report.get("repeatability")
    config = repeatability.get("config") if isinstance(repeatability, dict) else None
    if not isinstance(config, dict):
        raise ValueError("benchmark repeatability evidence is missing")

    candidates_by_objective = {
        "O2": report.get("index_candidates"),
        "O3": report.get("embedder_candidates"),
    }
    for objective, candidates in candidates_by_objective.items():
        decision = decisions[objective]
        if not isinstance(decision, dict):
            raise ValueError(f"{objective} decision evidence is invalid")
        status = decision.get("status")
        selected = decision.get("selected")
        if status == "blocked_unqualified":
            if selected is not None:
                raise ValueError(f"{objective} cannot select a blocked candidate")
            if not isinstance(decision.get("reason"), str) or not decision["reason"].strip():
                raise ValueError(f"{objective} blocked decision needs a reason")
            continue
        if status != "qualified" or not isinstance(selected, str) or not selected.strip():
            raise ValueError(f"{objective} production selection is not qualified")
        if list(config.get("sizes", ())) != list(REQUIRED_SIZES):
            raise ValueError(f"{objective} evidence does not cover comparable required scales")
        if not isinstance(candidates, list):
            raise ValueError(f"{objective} candidate evidence is missing")
        candidate = next((item for item in candidates if isinstance(item, dict) and item.get("name") == selected), None)
        if candidate is None or candidate.get("availability") != "available":
            raise ValueError(f"{objective} selected candidate evidence is missing")
        scales = candidate.get("scales")
        if not isinstance(scales, list) or len(scales) != len(REQUIRED_SIZES):
            raise ValueError(f"{objective} selected candidate scales are incomplete")
        if not all(_completed_scale(scale, objective=objective) for scale in scales):
            raise ValueError(f"{objective} selected candidate evidence is incomplete or incomparable")
        if objective == "O3" and (candidate.get("dimensions") is None or candidate.get("model_footprint_bytes") is None):
            raise ValueError("O3 selected candidate lacks model comparison evidence")


def validate_report(report: dict[str, object]) -> None:
    if not isinstance(report, dict) or report.get("schema_version") != REPORT_SCHEMA_VERSION or report.get("kind") != RESULT_KIND:
        raise ValueError("invalid vector benchmark report schema")
    if report.get("fictional_generated_data") is not True or report.get("personal_data_used") is not False or report.get("network_used") is not False or report.get("dotenv_read") is not False:
        raise ValueError("benchmark must declare fictional offline operation")
    for key, expected in (("index_candidates", INDEX_CANDIDATES), ("embedder_candidates", EMBEDDER_CANDIDATES)):
        candidates = report.get(key)
        if not isinstance(candidates, list) or len(candidates) != len(expected) or {item.get("name") for item in candidates if isinstance(item, dict)} != set(expected):
            raise ValueError("candidate list is incomplete")
        for candidate in candidates:
            if not isinstance(candidate, dict) or candidate.get("port") not in {"VectorIndex", "Embedder"} or candidate.get("availability") not in {"available", "unavailable"}:
                raise ValueError("invalid candidate availability")
            scales = candidate.get("scales")
            if not isinstance(scales, list) or [item.get("sample_size") for item in scales if isinstance(item, dict)] != list(REQUIRED_SIZES):
                raise ValueError("candidate must report every required scale")
            for scale in scales:
                if not isinstance(scale, dict) or scale.get("status") not in {"completed", "unavailable", "incomplete_time_budget", "failed", "not_run"}:
                    raise ValueError("invalid scale status")
                if not isinstance(scale.get("failures", []), list) or len(scale.get("failures", [])) > _MAX_FAILURES:
                    raise ValueError("failure output is unbounded")
    validate_production_decisions(report)
    serialized = json.dumps(report, sort_keys=True)
    if any(marker in serialized.lower() for marker in (".env", "api_key", "authorization", "personal history", "c:\\users\\")):
        raise ValueError("unsafe benchmark report text")


def write_report(path: Path, report: dict[str, object]) -> None:
    validate_report(report)
    if path.exists():
        raise FileExistsError(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    temporary.replace(path)


def run_benchmark(config: BenchmarkConfig) -> dict[str, object]:
    report = _new_report(config)
    indexes = _available_indexes()
    embedders = _available_embedders(config.probe_only)
    with tempfile.TemporaryDirectory(prefix="mellow-m02-vector-") as directory:
        root = Path(directory)
        for name in INDEX_CANDIDATES:
            available, reason, _ = indexes[name]
            scales = [_empty_scale(size, "not_run", "probe_only") for size in config.sizes] if config.probe_only else [_run_index_scale(name, size, config, root, indexes) for size in config.sizes]
            # Include required scales not selected by a bounded run as explicitly skipped.
            scales.extend(_empty_scale(size, "not_run", "scale_not_requested") for size in REQUIRED_SIZES if size not in config.sizes)
            scales.sort(key=lambda item: int(item["sample_size"]))
            report["index_candidates"].append(_candidate_report(name, available, reason, scales))
        for name in EMBEDDER_CANDIDATES:
            available, reason, embedder = embedders[name]
            scales = [_empty_scale(size, "not_run", "probe_only") for size in config.sizes] if config.probe_only else [_run_embedder_scale(name, embedder, size, config, reason) for size in config.sizes]
            scales.extend(_empty_scale(size, "not_run", "scale_not_requested") for size in REQUIRED_SIZES if size not in config.sizes)
            scales.sort(key=lambda item: int(item["sample_size"]))
            report["embedder_candidates"].append(_candidate_report(name, available, reason, scales, footprint=embedder.footprint_bytes if embedder else None, dimensions=embedder.dimensions if embedder else None))
    validate_report(report)
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the offline fictional M02 O2/O3 vector benchmark.")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--size", action="append", type=int, choices=REQUIRED_SIZES, dest="sizes")
    parser.add_argument("--seed", type=int, default=20261202)
    parser.add_argument("--dimensions", type=int, default=_DEFAULT_DIMENSIONS)
    parser.add_argument("--batch-size", type=int, default=_DEFAULT_BATCH_SIZE)
    parser.add_argument("--queries", type=int, default=5, dest="query_count")
    parser.add_argument("--samples", type=int, default=5)
    parser.add_argument("--warmups", type=int, default=1)
    parser.add_argument("--max-seconds-per-scale", type=float, default=120.0)
    parser.add_argument("--probe-only", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = run_benchmark(BenchmarkConfig(sizes=tuple(args.sizes) if args.sizes else REQUIRED_SIZES, seed=args.seed, dimensions=args.dimensions, batch_size=args.batch_size, query_count=args.query_count, samples=args.samples, warmups=args.warmups, max_seconds_per_scale=args.max_seconds_per_scale, probe_only=args.probe_only, output=args.output))
        write_report(args.output, report)
    except (OSError, ValueError):
        print("vector_benchmark_configuration_error", file=sys.stderr)
        return 2
    print(json.dumps({"kind": RESULT_KIND, "indexes": report["index_candidates"], "embedders": report["embedder_candidates"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
