"""Immutable, fictional-data-only contracts for evaluation runs.

This module contains no runner, clock, persistence, provider, or model-output
logic.  Callers use the ``make_*`` factories when input comes from a boundary;
expected validation failures are returned as ``Err`` values.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Protocol, TypeVar

from mellow.shared.errors import ValidationError
from mellow.shared.types import Err, Ok, Result, utc_timestamp

MAX_IDENTIFIER_LENGTH = 64
MAX_MESSAGE_LENGTH = 200
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/+\-]*\Z")
_CODE = re.compile(r"[a-z0-9][a-z0-9_.\-]*\Z")
_SAFE_MESSAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 .,;:_()/+\-]*\Z")


class EvaluationVerdict(StrEnum):
    """The three outcomes needed by the build gate."""

    PASS = "pass"
    FAIL = "fail"
    NOT_AVAILABLE = "not_available"


@dataclass(frozen=True, slots=True)
class ScoreResult:
    """Shape-only score returned by a scorer after it consumes an observation."""

    score: float
    passed: bool
    failure_code: str | None = None
    failure_message: str | None = None


class Scorer(Protocol):
    """Pure scoring boundary; implementations must not perform provider I/O."""

    def score(self, observation: object, expected: object) -> ScoreResult:
        """Consume an observation and expected descriptor, returning shape only."""
        ...


ScorerCallable = Callable[[object, object], ScoreResult]
FixtureT = TypeVar("FixtureT")


def _invalid(message: str, code: str = "evaluation_model_invalid") -> Err[ValidationError]:
    return Err(ValidationError(message, code=code))


def _identifier(value: object, label: str) -> str | None:
    if not isinstance(value, str) or not 0 < len(value) <= MAX_IDENTIFIER_LENGTH:
        return None
    return value if _IDENTIFIER.fullmatch(value) else None


def _code(value: object, label: str) -> str | None:
    if not isinstance(value, str) or not 0 < len(value) <= MAX_IDENTIFIER_LENGTH:
        return None
    return value if _CODE.fullmatch(value) else None


def _score(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and 0 <= value <= 1


def _non_negative(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def _message(value: object) -> bool:
    return isinstance(value, str) and 0 < len(value) <= MAX_MESSAGE_LENGTH and _SAFE_MESSAGE.fullmatch(value) is not None


def _metadata(value: Mapping[str, object] | None) -> Mapping[str, object]:
    return MappingProxyType(dict(value or {}))


@dataclass(frozen=True, slots=True)
class Scenario:
    """One repeatable fictional case; fixture and expected are not owner data."""

    scenario_id: str
    group: str
    fixture: object
    expected: object
    scorer: Scorer | ScorerCallable
    timeout_seconds: float | None = None
    metadata: Mapping[str, object] = MappingProxyType({})

    @classmethod
    def make(
        cls,
        scenario_id: str,
        group: str,
        fixture: object,
        expected: object,
        scorer: Scorer | ScorerCallable,
        *,
        timeout_seconds: float | None = None,
        metadata: Mapping[str, object] | None = None,
    ) -> Result[Scenario, ValidationError]:
        if _identifier(scenario_id, "scenario id") is None or _identifier(group, "group") is None:
            return _invalid("scenario id and group must be short identifiers")
        if not callable(scorer) and not callable(getattr(scorer, "score", None)):
            return _invalid("scorer must provide a score callable")
        if timeout_seconds is not None and not _non_negative(timeout_seconds):
            return _invalid("timeout must be non-negative")
        return Ok(cls(scenario_id, group, fixture, expected, scorer, timeout_seconds, _metadata(metadata)))


@dataclass(frozen=True, slots=True)
class Baseline:
    """Explicit approved threshold and optional measurement bounds."""

    group: str
    score_threshold: float
    max_latency_ms: float | None = None
    max_tokens: int | None = None
    version: str = "initial"
    reason: str = ""

    @classmethod
    def make(cls, group: str, score_threshold: float, *, max_latency_ms: float | None = None,
             max_tokens: int | None = None, version: str = "initial", reason: str = "") -> Result[Baseline, ValidationError]:
        if _identifier(group, "group") is None or not _score(score_threshold):
            return _invalid("baseline group and score threshold are invalid")
        if max_latency_ms is not None and not _non_negative(max_latency_ms):
            return _invalid("baseline latency must be non-negative")
        if max_tokens is not None and (not isinstance(max_tokens, int) or isinstance(max_tokens, bool) or max_tokens < 0):
            return _invalid("baseline tokens must be non-negative")
        if _identifier(version, "version") is None or (reason and not _message(reason)):
            return _invalid("baseline metadata is invalid")
        return Ok(cls(group, float(score_threshold), max_latency_ms, max_tokens, version, reason))


@dataclass(frozen=True, slots=True)
class ScenarioResult:
    """Shape-only result. Raw output and prompt text have no fields here."""

    scenario_id: str
    score: float
    passed: bool
    latency_ms: float | None = None
    tokens: int | None = None
    failure_code: str | None = None
    failure_message: str | None = None

    @classmethod
    def make(cls, scenario_id: str, score: float, passed: bool, *, latency_ms: float | None = None,
             tokens: int | None = None, failure_code: str | None = None,
             failure_message: str | None = None) -> Result[ScenarioResult, ValidationError]:
        if _identifier(scenario_id, "scenario id") is None or not _score(score) or not isinstance(passed, bool):
            return _invalid("scenario result has invalid identity or score")
        if latency_ms is not None and not _non_negative(latency_ms):
            return _invalid("latency must be non-negative")
        if tokens is not None and (not isinstance(tokens, int) or isinstance(tokens, bool) or tokens < 0):
            return _invalid("tokens must be non-negative")
        if failure_code is not None and _code(failure_code, "failure code") is None:
            return _invalid("failure code must be a short code")
        if failure_message is not None and not _message(failure_message):
            return _invalid("failure message must be short and single-line")
        if passed and (failure_code is not None or failure_message is not None):
            return _invalid("a passed result cannot contain a failure")
        return Ok(cls(scenario_id, float(score), passed, latency_ms, tokens, failure_code, failure_message))


@dataclass(frozen=True, slots=True)
class ScenarioGroup:
    """Deterministically ordered scenarios with one baseline."""

    name: str
    scenarios: tuple[Scenario, ...]
    baseline: Baseline
    metadata: Mapping[str, object] = MappingProxyType({})

    @classmethod
    def make(cls, name: str, scenarios: Sequence[Scenario], baseline: Baseline,
             *, metadata: Mapping[str, object] | None = None) -> Result[ScenarioGroup, ValidationError]:
        if _identifier(name, "group") is None or baseline.group != name:
            return _invalid("scenario group name does not match its baseline")
        ordered = tuple(sorted(scenarios, key=lambda item: item.scenario_id))
        ids = [item.scenario_id for item in ordered]
        if len(ids) != len(set(ids)):
            return _invalid("scenario group contains duplicate scenario ids", "duplicate_scenario_id")
        if any(item.group != name for item in ordered):
            return _invalid("scenario belongs to a different group")
        return Ok(cls(name, ordered, baseline, _metadata(metadata)))


@dataclass(frozen=True, slots=True)
class GroupResult:
    """Aggregate result for one group, retaining only scenario result shapes."""

    group: str
    scenario_results: tuple[ScenarioResult, ...]
    score: float
    passed: bool
    baseline: float
    delta: float | None = None
    latency_ms: tuple[float, ...] = ()
    tokens: tuple[int, ...] = ()
    annotations: Mapping[str, object] = MappingProxyType({})
    references: tuple[str, ...] = ()

    @classmethod
    def make(cls, group: str, scenario_results: Sequence[ScenarioResult], score: float, passed: bool,
             baseline: float, *, delta: float | None = None, latency_ms: Sequence[float] = (),
             tokens: Sequence[int] = (), annotations: Mapping[str, object] | None = None,
             references: Sequence[str] = ()) -> Result[GroupResult, ValidationError]:
        if _identifier(group, "group") is None or not _score(score) or not _score(baseline) or not isinstance(passed, bool):
            return _invalid("group result has invalid identity, score, or baseline")
        if delta is not None and (not isinstance(delta, (int, float)) or isinstance(delta, bool) or not math.isfinite(delta)):
            return _invalid("group delta must be finite")
        if any(not _non_negative(value) for value in latency_ms) or any(
            not isinstance(value, int) or isinstance(value, bool) or value < 0 for value in tokens
        ):
            return _invalid("group measurements must be non-negative")
        extra = dict(annotations or {})
        if any(_identifier(str(key), "annotation key") is None for key in extra):
            return _invalid("group annotations require safe keys")
        for value in extra.values():
            if isinstance(value, str):
                if _identifier(value, "annotation value") is None:
                    return _invalid("group annotation values must be safe")
            elif isinstance(value, bool):
                continue
            elif isinstance(value, (int, float)):
                if not math.isfinite(float(value)):
                    return _invalid("group annotation measurements must be finite")
            elif value is not None:
                return _invalid("group annotation value is invalid")
        ordered_references = tuple(references)
        if any(
            not isinstance(item, str) or not item or len(item) > 200 or ".." in item
            for item in ordered_references
        ):
            return _invalid("group references are invalid")
        results = tuple(sorted(scenario_results, key=lambda item: item.scenario_id))
        return Ok(cls(group, results, float(score), passed, float(baseline), delta, tuple(latency_ms),
                      tuple(tokens), MappingProxyType(extra), ordered_references))


@dataclass(frozen=True, slots=True)
class EvaluationRun:
    """Immutable result envelope; timestamps are supplied by the caller."""

    run_id: str
    build_id: str
    started_at: datetime
    group_results: tuple[GroupResult, ...]
    overall_score: float
    verdict: EvaluationVerdict
    previous_deltas: Mapping[str, float] = MappingProxyType({})
    fictional_data: bool = True

    @classmethod
    def make(cls, run_id: str, build_id: str, started_at: datetime,
             group_results: Sequence[GroupResult], overall_score: float, verdict: EvaluationVerdict,
             *, previous_deltas: Mapping[str, float] | None = None,
             fictional_data: bool = True) -> Result[EvaluationRun, ValidationError]:
        if _identifier(run_id, "run id") is None or _identifier(build_id, "build id") is None:
            return _invalid("run and build ids must be short identifiers")
        if not isinstance(started_at, datetime):
            return _invalid("run timestamp must be a datetime")
        normalized = utc_timestamp(started_at)
        if isinstance(normalized, Err):
            return normalized
        if not _score(overall_score) or not isinstance(verdict, EvaluationVerdict):
            return _invalid("run score or verdict is invalid")
        if not isinstance(fictional_data, bool) or not fictional_data:
            return _invalid("evaluation runs require fictional data")
        deltas = dict(previous_deltas or {})
        if any(_identifier(key, "delta group") is None or not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value)
               for key, value in deltas.items()):
            return _invalid("run deltas must contain finite group scores")
        ordered = tuple(sorted(group_results, key=lambda item: item.group))
        return Ok(cls(run_id, build_id, normalized.value, ordered, float(overall_score), verdict,
                      MappingProxyType(deltas), True))
