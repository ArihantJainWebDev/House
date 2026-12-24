"""Offline scenario execution for the m01 evaluation harness.

The runner is deliberately an orchestration boundary.  It creates one scripted
model, clock, trace store, and Core Service dependency set per scenario, then
returns only the shape data needed by scoring and reporting.  Wall-clock
``perf_counter_ns`` is used for runner latency; trace and provider timing still
come from the injected clock.
"""

from __future__ import annotations

import asyncio
import inspect
import tempfile
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from mellow.adapters.provider_fake import Script, ScriptedChatModel
from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.evals.harness.models import (
    GroupResult,
    Scenario,
    ScenarioGroup,
    ScenarioResult,
    ScoreResult,
)
from mellow.shared.clock import Clock
from mellow.shared.types import Err, Ok


@dataclass(frozen=True, slots=True)
class BuildInfo:
    """Safe run context supplied by the caller; no repository or git I/O occurs."""

    build_id: str
    started_at: datetime


class FixedClock:
    """A deterministic clock for one isolated scenario."""

    def __init__(self, at: datetime) -> None:
        self._at = at.astimezone(UTC) if at.tzinfo is not None else at.replace(tzinfo=UTC)

    def now_utc(self) -> datetime:
        return self._at


@dataclass(frozen=True, slots=True)
class CoreDependencies:
    """Everything a Core Service factory may receive for one scenario."""

    model: ScriptedChatModel
    clock: Clock
    trace_store: SqliteTraceStore
    store_path: Path


class CoreServiceFactory(Protocol):
    def __call__(self, dependencies: CoreDependencies) -> object | Awaitable[object]: ...


@dataclass(frozen=True, slots=True)
class ScenarioObservation:
    """Safe observation shape passed to a scorer.

    It intentionally has no prompt, reply, exception text, provider body, or
    arbitrary model output field.
    """

    status: str
    trace_id: str | None
    event_counts: tuple[tuple[str, int], ...]
    failure_code: str | None
    response_kind: str | None
    latency_ms: float
    first_event_ms: float | None
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    provider_calls: int
    fallback_calls: int
    tool_calls: int
    # M02 memory observations.  These are safe counts, booleans, bounded
    # identifiers, and aggregate measurements only; no memory content has a
    # field here.
    memory_hits: int = 0
    memory_restarted: bool = False
    memory_digest_preserved: bool = False
    memory_versions: int = 0
    memory_history_preserved: bool = False
    memory_current_updated: bool = False
    memory_inspect_count: int = 0
    memory_inspection_safe: bool = False
    memory_forgotten_matches: int = -1
    memory_unrelated_matches: int = -1
    memory_profile_fields: int = 0
    memory_citations_valid: bool = False
    memory_profile_safe: bool = False
    memory_paused_matches: int = -1
    memory_resumed_matches: int = -1
    memory_records_preserved: bool = False
    memory_filtered_hits: int = -1
    memory_filtered_excluded: int = -1
    memory_private_persisted: bool = True
    memory_plaintext_leaks: int = 1
    memory_local_route: bool = False
    memory_within_budget: bool = False
    memory_priority_ok: bool = False
    memory_omitted_positive: bool = False
    memory_quota_routed: str | None = None
    memory_quota_content_free: bool = False
    memory_provider_used: str | None = None
    memory_reduced_capability: bool = False
    memory_backup_verified: bool = False
    memory_restore_equal: bool = False
    memory_extra_destination: bool = False
    memory_scale_status: str | None = None
    memory_scale_within_bound: bool = False
    memory_relevance_at_k: float | None = None
    memory_relevance_ok: bool = False


@dataclass(frozen=True, slots=True)
class RunnerConfig:
    timeout_seconds: float = 30.0
    start_time: datetime = datetime(2026, 1, 1, tzinfo=UTC)


def _fixture_value(fixture: object, key: str, default: Any) -> Any:
    return fixture.get(key, default) if isinstance(fixture, Mapping) else default


def _safe_code(value: object, default: str) -> str:
    candidate = getattr(value, "code", value)
    if isinstance(candidate, str) and candidate and all(c.islower() or c.isdigit() or c in "_.-" for c in candidate):
        return candidate[:64]
    return default


def _result(value: object) -> ScenarioResult:
    assert isinstance(value, ScenarioResult)
    return value


class ScenarioRunner:
    """Run scenarios against an injected Core Service factory, offline."""

    def __init__(
        self,
        core_factory: CoreServiceFactory,
        *,
        config: RunnerConfig | None = None,
        temp_root: Path | None = None,
    ) -> None:
        if config is not None and config.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self._factory = core_factory
        self._config = config or RunnerConfig()
        self._temp_root = temp_root

    async def run_scenario(self, scenario: Scenario, *, build_info: BuildInfo | None = None) -> ScenarioResult:
        """Execute one scenario and convert every expected failure to a safe result."""
        started = time.perf_counter_ns()
        model = self._make_model(scenario)
        trace_store: SqliteTraceStore | None = None
        service: object | None = None
        temporary = tempfile.TemporaryDirectory(dir=self._temp_root)
        try:
            path = Path(temporary.name) / "trace.sqlite3"
            clock = FixedClock((build_info.started_at if build_info else self._config.start_time))
            opened = SqliteTraceStore.open(path, clock)
            if isinstance(opened, Err):
                return self._failure(scenario, "internal_error", started)
            trace_store = opened.value
            deps = CoreDependencies(model, clock, trace_store, path)
            made = self._factory(deps)
            service = await made if inspect.isawaitable(made) else made
            observation = await self._execute(service, scenario, model, trace_store, started)
            try:
                scored = self._score(scenario, observation)
            except Exception:
                return self._failure(scenario, "scorer_error", started)
            return self._scored(scenario, scored, observation)
        except asyncio.TimeoutError:
            return self._failure(scenario, "timeout", started)
        except Exception:
            return self._failure(scenario, "internal_error", started)
        finally:
            close = getattr(service, "aclose", None) or getattr(service, "close", None)
            if close is not None:
                try:
                    value = close()
                    if inspect.isawaitable(value):
                        await value
                except Exception:
                    pass
            if trace_store is not None:
                trace_store.close()
            temporary.cleanup()

    async def run_group(self, group: ScenarioGroup, *, build_info: BuildInfo | None = None) -> GroupResult:
        """Run the model-defined deterministic order without parallel tasks."""
        results = tuple([await self.run_scenario(item, build_info=build_info) for item in group.scenarios])
        score = sum(item.score for item in results) / len(results) if results else 0.0
        passed = bool(results) and all(item.passed for item in results) and score >= group.baseline.score_threshold
        latencies = tuple(item.latency_ms for item in results if item.latency_ms is not None)
        tokens = tuple(item.tokens for item in results if item.tokens is not None)
        built = GroupResult.make(
            group.name, results, score, passed, group.baseline.score_threshold,
            latency_ms=latencies, tokens=tokens,
        )
        if isinstance(built, Err):
            raise RuntimeError("group result construction failed")
        return built.value

    async def run(self, target: Scenario | ScenarioGroup, *, build_info: BuildInfo | None = None) -> ScenarioResult | GroupResult:
        if isinstance(target, ScenarioGroup):
            return await self.run_group(target, build_info=build_info)
        return await self.run_scenario(target, build_info=build_info)

    @staticmethod
    def _make_model(scenario: Scenario) -> ScriptedChatModel:
        scripts = _fixture_value(scenario.fixture, "scripts", ())
        return ScriptedChatModel(tuple(tuple(script) for script in scripts), provider="local", model="scripted")

    async def _execute(
        self,
        service: object,
        scenario: Scenario,
        model: ScriptedChatModel,
        store: SqliteTraceStore,
        started: int,
    ) -> ScenarioObservation:
        fixture = scenario.fixture
        message = _fixture_value(fixture, "message", "fictional evaluation request")
        manifest = _fixture_value(fixture, "manifest", getattr(service, "evaluation_manifest", None))
        tools = _fixture_value(fixture, "available_tools", None)
        handler = getattr(service, "handle_scenario", None) or getattr(service, "handle", None)
        if handler is None:
            raise TypeError("core service has no handler")

        async def consume() -> ScenarioObservation:
            kwargs: dict[str, object] = {}
            if manifest is not None:
                kwargs["manifest"] = manifest
            if tools is not None:
                kwargs["available_tools"] = tools
            stream = handler(message, **kwargs)
            if inspect.isawaitable(stream):
                stream = await stream
            trace_id: str | None = None
            counts: dict[str, int] = {}
            response_kind: str | None = None
            failure_code: str | None = None

            async def record(event: object) -> None:
                nonlocal trace_id, response_kind, failure_code
                name = type(event).__name__.lower()
                counts[name] = counts.get(name, 0) + 1
                trace_id = trace_id or getattr(event, "trace_id", None)
                if name in {"completed", "incomplete", "failed", "cancelled"}:
                    response_kind = name
                if name == "failed":
                    failure_code = _safe_code(getattr(event, "code", None), "provider_failure")

            if hasattr(stream, "__aiter__"):
                async for event in stream:
                    await record(event)
            else:
                for event in stream:
                    await record(await event if inspect.isawaitable(event) else event)
            return self._observation(trace_id, counts, response_kind, failure_code, model, store, started)

        timeout = scenario.timeout_seconds or self._config.timeout_seconds
        task = asyncio.create_task(consume())
        try:
            return await asyncio.wait_for(task, timeout=timeout)
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    @staticmethod
    def _observation(trace_id: str | None, counts: Mapping[str, int], response_kind: str | None,
                     failure_code: str | None, model: ScriptedChatModel, store: SqliteTraceStore,
                     started: int) -> ScenarioObservation:
        calls: list[Mapping[str, object]] = []
        if trace_id:
            trace = store.read_trace(trace_id)
            if isinstance(trace, Ok):
                calls = [event.data for event in trace.value if event.kind.value == "model.call"]
        prompt_values = [int(item["prompt_tokens"]) for item in calls if isinstance(item.get("prompt_tokens"), int)]
        completion_values = [int(item["completion_tokens"]) for item in calls if isinstance(item.get("completion_tokens"), int)]
        total_values = [int(item["total_tokens"]) for item in calls if isinstance(item.get("total_tokens"), int)]
        prompt = sum(prompt_values) if prompt_values else None
        completion = sum(completion_values) if completion_values else None
        total = sum(total_values) if total_values else None
        first = [float(item["first_event_ms"]) for item in calls if isinstance(item.get("first_event_ms"), (int, float))]
        return ScenarioObservation(
            "completed" if response_kind == "completed" else (response_kind or "failed"), trace_id,
            tuple(sorted(counts.items())), failure_code, response_kind,
            (time.perf_counter_ns() - started) / 1_000_000, min(first) if first else None,
            prompt, completion, total, len(calls), sum(bool(item.get("fallback")) for item in calls),
            counts.get("toolstarted", 0),
        )

    @staticmethod
    def _score(scenario: Scenario, observation: ScenarioObservation) -> ScoreResult:
        scorer = scenario.scorer
        return scorer.score(observation, scenario.expected) if hasattr(scorer, "score") else scorer(observation, scenario.expected)

    @staticmethod
    def _scored(scenario: Scenario, score: ScoreResult, observation: ScenarioObservation) -> ScenarioResult:
        failure_code = score.failure_code
        failure_message = score.failure_message if not score.passed else None
        built = ScenarioResult.make(scenario.scenario_id, score.score, score.passed,
                                    latency_ms=observation.latency_ms, tokens=observation.total_tokens,
                                    failure_code=failure_code, failure_message=failure_message)
        if isinstance(built, Err):
            return ScenarioRunner._failure(scenario, "internal_error", time.perf_counter_ns())
        return built.value

    @staticmethod
    def _failure(scenario: Scenario, code: str, started: int) -> ScenarioResult:
        built = ScenarioResult.make(scenario.scenario_id, 0.0, False,
                                    latency_ms=(time.perf_counter_ns() - started) / 1_000_000,
                                    failure_code=code)
        assert isinstance(built, Ok)
        return built.value


async def run_scenario(scenario: Scenario, core_factory: CoreServiceFactory, *, build_info: BuildInfo | None = None,
                       config: RunnerConfig | None = None) -> ScenarioResult:
    """Convenience API for the 7.3 report and 7.4 gate callers."""
    return await ScenarioRunner(core_factory, config=config).run_scenario(scenario, build_info=build_info)
