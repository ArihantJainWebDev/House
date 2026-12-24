"""Deterministic, privacy-safe evaluation report cards and persistence.

The renderer consumes only the immutable shape models from ``models``.  It does
not read the clock, inspect provider output, or perform I/O.  Persistence is
opt-in: callers provide both a destination path and, when needed, a store that
implements the small ``EvaluationReportStore`` protocol.
"""

from __future__ import annotations

import json
import math
import os
import tempfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from mellow.evals.harness.models import (
    EvaluationRun,
    EvaluationVerdict,
    GroupResult,
    ScenarioResult,
)

SCHEMA_VERSION = 1
NOT_AVAILABLE = "NOT_AVAILABLE"
EM_DASH = "—"


class EvaluationReportStore(Protocol):
    """Minimal store boundary for task 7.6 wiring.

    The current SQLite trace adapter intentionally does not implement this
    method.  A future adapter can implement it without coupling this module to
    SQLite or changing the trace store contract.
    """

    def persist_evaluation_run(self, run: EvaluationRun) -> object:
        """Persist one immutable, fictional-data-only evaluation run."""
        ...


def _timestamp(value: datetime) -> str:
    """Return a deterministic UTC ISO timestamp using the required ``Z`` suffix."""
    at = value.astimezone(UTC)
    return at.isoformat(timespec="seconds").replace("+00:00", "Z")


def _quantile(values: Sequence[float], probability: float) -> float | None:
    if not values:
        return None
    ordered = sorted(float(value) for value in values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * weight


def aggregate_metrics(result: GroupResult) -> dict[str, float | int | None]:
    """Aggregate available group latency and token measurements.

    Missing measurements remain ``None``.  In particular, an absent token
    value is never represented as zero.
    """
    latencies = tuple(result.latency_ms)
    tokens = tuple(result.tokens)
    average_tokens = (sum(tokens) / len(tokens)) if tokens else None
    return {
        "latency_p50_ms": _quantile(latencies, 0.50),
        "latency_p95_ms": _quantile(latencies, 0.95),
        "token_average": average_tokens,
        "token_total": sum(tokens) if tokens else None,
    }


def _delta(run: EvaluationRun, group: GroupResult, previous: EvaluationRun | None) -> float | None:
    if previous is not None:
        prior = next((item.score for item in previous.group_results if item.group == group.group), None)
        return group.score - prior if prior is not None else None
    if group.delta is not None:
        return group.delta
    return run.previous_deltas.get(group.group)


def _score(value: float) -> str:
    return f"{value:.3f}"


def _metric(value: float | int | None, *, decimals: int = 2) -> str:
    if value is None:
        return EM_DASH
    return f"{value:.{decimals}f}"


def _delta_text(value: float | None) -> str:
    if value is None:
        return NOT_AVAILABLE
    if value == 0:
        return "="
    return f"{value:+.3f}"


def _verdict(value: EvaluationVerdict) -> str:
    return value.name


def render_report(run: EvaluationRun, previous: EvaluationRun | None = None) -> str:
    """Render one stable terminal report card without reading time or doing I/O."""
    lines = [
        f"EVAL RUN #{run.run_id} build {run.build_id} {_timestamp(run.started_at)}",
        "GROUP  PASS/TOTAL  SCORE  DELTA  LATENCY P50/P95 MS  TOKENS AVG/TOTAL  VERDICT",
    ]
    for group in run.group_results:
        passed = sum(1 for item in group.scenario_results if item.passed)
        total = len(group.scenario_results)
        metrics = aggregate_metrics(group)
        latency = f"{_metric(metrics['latency_p50_ms'])}/{_metric(metrics['latency_p95_ms'])}"
        tokens = f"{_metric(metrics['token_average'], decimals=1)}/{_metric(metrics['token_total'], decimals=0)}"
        lines.append(
            f"{group.group}  {passed}/{total}       {_score(group.score)}  "
            f"{_delta_text(_delta(run, group, previous))}  {latency}             {tokens}          {_verdict(EvaluationVerdict.PASS if group.passed else EvaluationVerdict.FAIL)}"
        )
        if group.annotations:
            rendered_annotations = " ".join(
                f"{key}={_annotation_text(group.annotations[key])}"
                for key in sorted(group.annotations)
            )
            lines.append(f"  {group.group} checks: {rendered_annotations}")
    lines.extend([
        f"OVERALL score {_score(run.overall_score)} verdict {_verdict(run.verdict)}",
    ])
    references = [(group.group, item) for group in run.group_results for item in group.references]
    if references:
        lines.append("BENCHMARK REFERENCES")
        lines.extend(f"{group}: {reference}" for group, reference in references)
    lines.append("")
    return "\n".join(lines)


def _annotation_text(value: object) -> str:
    if isinstance(value, bool):
        return "pass" if value else "fail"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


def _scenario_json(result: ScenarioResult) -> dict[str, object]:
    data: dict[str, object] = {
        "scenario_id": result.scenario_id,
        "score": result.score,
        "passed": result.passed,
        "latency_ms": result.latency_ms,
        "tokens": result.tokens,
    }
    if result.failure_code is not None:
        data["failure_code"] = result.failure_code
    return data


def run_to_json(run: EvaluationRun) -> dict[str, object]:
    """Convert a run to versioned JSON-safe data, omitting raw failure text."""
    groups: list[dict[str, object]] = []
    for group in run.group_results:
        entry: dict[str, object] = {
            "group": group.group,
            "score": group.score,
            "passed": group.passed,
            "pass_count": sum(1 for item in group.scenario_results if item.passed),
            "total": len(group.scenario_results),
            "baseline": group.baseline,
            "delta": group.delta,
            "latency_ms": list(group.latency_ms),
            "tokens": list(group.tokens),
            "scenario_results": [_scenario_json(item) for item in group.scenario_results],
        }
        if group.annotations:
            entry["annotations"] = dict(sorted(group.annotations.items()))
        if group.references:
            entry["references"] = list(group.references)
        groups.append(entry)
    return {
        "schema_version": SCHEMA_VERSION,
        "run": {
            "run_id": run.run_id,
            "build_id": run.build_id,
            "started_at": _timestamp(run.started_at),
            "overall_score": run.overall_score,
            "verdict": run.verdict.value,
            "previous_deltas": dict(sorted(run.previous_deltas.items())),
            "fictional_data": run.fictional_data,
        },
        "group_results": groups,
    }


# Public naming aliases keep the serialization boundary discoverable to later wiring.
def serialize_run(run: EvaluationRun) -> dict[str, object]:
    return run_to_json(run)


def persist_run_to_path(run: EvaluationRun, path: Path | str) -> Path:
    """Atomically create a JSON run file, refusing overwrite.

    The caller must explicitly provide ``path``.  Parent directories are
    created only for this requested path; no default location is used.
    """
    destination = Path(path)
    if destination.exists():
        raise FileExistsError("evaluation run path already exists")
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(run_to_json(run), handle, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        if destination.exists():
            raise FileExistsError("evaluation run path already exists")
        temporary.replace(destination)
    except BaseException:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return destination


def persist_run(store: EvaluationReportStore, run: EvaluationRun) -> object:
    """Persist a run through the explicit report-store boundary."""
    return store.persist_evaluation_run(run)


def load_run_json(path: Path | str) -> dict[str, object]:
    """Load and validate the outer versioned JSON shape for callers/tests."""
    with Path(path).open(encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict) or value.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("unsupported evaluation report schema")
    if not isinstance(value.get("run"), dict) or not isinstance(value.get("group_results"), list):
        raise ValueError("invalid evaluation report shape")
    return value
