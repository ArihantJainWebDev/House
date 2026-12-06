"""Focused offline contracts for the task 7.2 scenario runner."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from mellow.adapters.provider_fake import text_reply
from mellow.application.context_assembler import ContextAssembler
from mellow.application.reasoning_loop import ReasoningLoop
from mellow.domain.providers.layer import ProviderLayer
from mellow.domain.self_model.manifest import build_manifest
from mellow.domain.time_context import TimeContextProvider
from mellow.domain.tooling.registry import ToolRegistry
from mellow.domain.trace.bus import TraceBus
from mellow.domain.trace.emitter import ContextTraceRecorder, TraceEmitter
from mellow.domain.trace.redaction import Redactor
from mellow.evals.harness.models import Baseline, Scenario, ScenarioGroup, ScoreResult
from mellow.evals.harness.runner import CoreDependencies, RunnerConfig, ScenarioRunner
from mellow.ports.chat_model import ModelRef, ModelTask
from mellow.ports.health import HealthStatus
from mellow.shared.types import Ok
from zoneinfo import ZoneInfo


NOW = datetime(2026, 1, 1, 12, tzinfo=UTC)


def make_scenario(identifier: str, scripts: tuple[tuple, ...], *, threshold: float = 0.5) -> Scenario:
    def score(observation: object, expected: object) -> ScoreResult:
        assert expected == "completed"
        passed = getattr(observation, "response_kind", None) == "completed"
        return ScoreResult(1.0 if passed else 0.0, passed, None if passed else "wrong_outcome")

    result = Scenario.make(identifier, "runner", {"scripts": scripts, "message": "fictional request"}, "completed", score)
    assert isinstance(result, Ok)
    return result.value


def core_factory(deps: CoreDependencies) -> ReasoningLoop:
    registry = ToolRegistry()
    health = {spec.name: HealthStatus.available(spec.name) for spec in registry.specifications()}
    manifest_result = build_manifest(registry, health, NOW)
    assert isinstance(manifest_result, Ok)
    recorder = ContextTraceRecorder()
    provider = ProviderLayer(
        {ModelTask.CHAT: (ModelRef("local", "scripted"),)},
        lambda _ref: deps.model,
        deps.clock,
        recorder,
    )
    loop = ReasoningLoop(
        ContextAssembler("fictional evaluation persona", 4000),
        provider,
        registry,
        TimeContextProvider(deps.clock, ZoneInfo("UTC")),
        trace_emitter=TraceEmitter(deps.trace_store, TraceBus(), Redactor(), deps.clock),
    )
    loop.evaluation_manifest = manifest_result.value  # type: ignore[attr-defined]
    return loop


def test_runner_executes_scripted_core_and_captures_safe_token_shape() -> None:
    scenario = make_scenario("pass", (text_reply("fictional reply"),))
    result = asyncio.run(ScenarioRunner(core_factory).run_scenario(scenario))
    assert result.passed is True
    assert result.failure_code is None
    assert result.latency_ms is not None
    assert result.tokens is None


def test_runner_group_order_and_aggregation_are_deterministic() -> None:
    first = make_scenario("z-last", (text_reply("z"),))
    second = make_scenario("a-first", (text_reply("a"),))
    baseline = Baseline.make("runner", 0.5)
    assert isinstance(baseline, Ok)
    group = ScenarioGroup.make("runner", [first, second], baseline.value)
    assert isinstance(group, Ok)
    result = asyncio.run(ScenarioRunner(core_factory).run_group(group.value))
    assert [item.scenario_id for item in result.scenario_results] == ["a-first", "z-last"]
    assert result.passed is True
    assert result.score == 1.0


class HangingService:
    def handle(self, *_args: object, **_kwargs: object):
        async def stream():
            await asyncio.sleep(60)
            yield object()

        return stream()


def test_timeout_is_safe_and_cleans_the_consumer_task() -> None:
    scenario = make_scenario("timeout", (text_reply("never used"),))
    runner = ScenarioRunner(lambda _deps: HangingService(), config=RunnerConfig(timeout_seconds=0.01))
    result = asyncio.run(runner.run_scenario(scenario))
    assert result.passed is False
    assert result.failure_code == "timeout"


def test_scorer_failure_does_not_escape() -> None:
    def broken(_observation: object, _expected: object) -> ScoreResult:
        raise RuntimeError("raw fictional scorer detail")

    made = Scenario.make("score-failure", "runner", {"scripts": (text_reply("x"),)}, "unused", broken)
    assert isinstance(made, Ok)
    result = asyncio.run(ScenarioRunner(core_factory).run_scenario(made.value))
    assert result.failure_code == "scorer_error"
    assert "raw" not in repr(result)
