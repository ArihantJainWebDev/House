"""Pure evaluation regression gate and explicit baseline updates."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Mapping

from mellow.evals.harness.models import Baseline, EvaluationRun, EvaluationVerdict
from mellow.shared.errors import ValidationError
from mellow.shared.types import Err, Ok, Result

_MAX_REASON_LENGTH = 200
_SAFE_REASON = re.compile(r"[A-Za-z0-9][A-Za-z0-9 .,;:_()/+\-]*\Z")


@dataclass(frozen=True, slots=True)
class GateResult:
    """Safe, deterministic output of a build evaluation gate."""

    verdict: EvaluationVerdict
    failure_codes: tuple[str, ...] = ()
    failing_groups: tuple[str, ...] = ()
    failing_tests: tuple[str, ...] = ()

    @property
    def passed(self) -> bool:
        return self.verdict is EvaluationVerdict.PASS

    @property
    def failures(self) -> tuple[str, ...]:
        """Compatibility alias for callers that call failures the result codes."""
        return self.failure_codes


@dataclass(frozen=True, slots=True)
class BaselineUpdate:
    """An append-only proposal; constructing one never changes the current baseline."""

    group: str
    old_threshold: float
    new_threshold: float
    old_version: str
    new_version: str
    timestamp: datetime | None
    reason: str
    actor: str


def _safe_reason(value: object) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value) <= _MAX_REASON_LENGTH
        and _SAFE_REASON.fullmatch(value) is not None
    )


def _safe_actor(value: object) -> bool:
    return isinstance(value, str) and value == "owner"


def evaluate_gate(
    run: EvaluationRun,
    baselines: Mapping[str, Baseline],
    tests_passed: bool = True,
    *,
    allow_unavailable: bool = False,
) -> GateResult:
    """Compare one immutable run with approved baselines without changing either input."""
    codes: set[str] = set()
    failing_groups: set[str] = set()
    failing_tests: set[str] = set()

    for group in sorted(run.group_results, key=lambda item: item.group):
        baseline = baselines.get(group.group)
        if baseline is None:
            codes.add(f"baseline_missing:{group.group}")
            failing_groups.add(group.group)
            continue
        if group.score < baseline.score_threshold:
            codes.add(f"evaluation_regression:{group.group}")
            failing_groups.add(group.group)
        failed = tuple(sorted(item.scenario_id for item in group.scenario_results if not item.passed))
        if failed:
            codes.add(f"scenario_failed:{group.group}")
            failing_groups.add(group.group)
            failing_tests.update(f"{group.group}:{scenario_id}" for scenario_id in failed)

    if not tests_passed:
        codes.add("offline_tests_failed")

    if codes:
        return GateResult(
            EvaluationVerdict.FAIL,
            tuple(sorted(codes)),
            tuple(sorted(failing_groups)),
            tuple(sorted(failing_tests)),
        )

    if run.verdict is EvaluationVerdict.NOT_AVAILABLE:
        if allow_unavailable:
            return GateResult(EvaluationVerdict.NOT_AVAILABLE)
        return GateResult(EvaluationVerdict.FAIL, ("evaluation_unavailable",))

    return GateResult(EvaluationVerdict.PASS)


def propose_baseline_update(
    current: Baseline,
    measured: Baseline,
    reason: str,
    actor: str = "owner",
    *,
    timestamp: datetime | None = None,
) -> Result[BaselineUpdate, ValidationError]:
    """Create an authorized baseline change record, including deliberate lowerings."""
    if current.group != measured.group:
        return Err(ValidationError("baseline groups must match", code="baseline_group_mismatch"))
    if not _safe_reason(reason):
        return Err(ValidationError("baseline update requires a safe reason", code="baseline_reason_required"))
    if not _safe_actor(actor):
        return Err(ValidationError("baseline update requires owner authorization", code="baseline_actor_required"))
    if timestamp is not None and (timestamp.tzinfo is None or timestamp.utcoffset() is None):
        return Err(ValidationError("baseline timestamp must be timezone-aware", code="baseline_timestamp_invalid"))
    if not math.isfinite(measured.score_threshold):
        return Err(ValidationError("baseline threshold must be finite", code="baseline_threshold_invalid"))
    return Ok(
        BaselineUpdate(
            group=current.group,
            old_threshold=current.score_threshold,
            new_threshold=measured.score_threshold,
            old_version=current.version,
            new_version=measured.version,
            timestamp=timestamp,
            reason=reason,
            actor=actor,
        )
    )
