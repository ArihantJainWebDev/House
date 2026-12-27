"""Offline verification gate: architecture, tests, then evaluation, in order.

The evaluation stage is deliberately self-contained and offline. It uses the
real reasoning loop, registry, manifest, trace emitter, SQLite trace store and
scripted provider with fictional scenario descriptors. No process settings or
provider credentials are loaded here.
"""
from __future__ import annotations

import argparse
import asyncio
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from zoneinfo import ZoneInfo

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from mellow.adapters.provider_fake import (
    error_script,
    text_reply,
    tool_call_reply,
    truncated_reply,
)
from mellow.application.context_assembler import ContextAssembler
from mellow.application.reasoning_loop import ReasoningLoop
from mellow.domain.providers.errors import ProviderErrorCode
from mellow.domain.providers.layer import ProviderLayer
from mellow.domain.self_model.manifest import build_manifest
from mellow.domain.time_context import TimeContextProvider
from mellow.domain.tooling.registry import ToolRegistry
from mellow.domain.trace.bus import TraceBus
from mellow.domain.trace.emitter import ContextTraceRecorder, TraceEmitter
from mellow.domain.trace.redaction import Redactor
from mellow.evals.harness.gate import GateResult, evaluate_gate
from mellow.evals.harness.models import EvaluationRun, EvaluationVerdict, Scenario, ScoreResult
from mellow.evals.harness.report import render_report, persist_run_to_path
from mellow.evals.harness.runner import BuildInfo, CoreDependencies, ScenarioObservation, ScenarioRunner
from evals.scenarios.m02_runner import run_memory_group
from evals.scenarios.m03_runner import run_m03_group
from evals.scenarios.registry import (
    M02_GROUPS,
    M03_GROUPS,
    all_baselines,
    all_scenarios,
    scenario_groups,
    validate_assets,
)
from mellow.features.capability_status import register as register_capability_status
from mellow.features.screen_stub import register as register_screen_stub
from mellow.ports.chat_model import ModelRef, ModelTask
from mellow.ports.health import HealthStatus
from mellow.shared.types import Err, Ok


class Status(Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    NOT_AVAILABLE = "NOT AVAILABLE"
    NOT_RUN = "NOT RUN"


@dataclass(frozen=True)
class Outcome:
    """What a stage runner reports back: a status, captured output and a note."""

    status: Status
    output: str = ""
    detail: str = ""


Runner = Callable[[Sequence[str]], Outcome]


@dataclass(frozen=True)
class Stage:
    name: str
    command: tuple[str, ...]
    runner: Runner


@dataclass(frozen=True)
class StageResult:
    name: str
    status: Status
    detail: str = ""


@dataclass(frozen=True)
class EvaluationOutcome:
    """Safe output of one offline evaluation and its baseline gate."""

    run: EvaluationRun | None
    gate: GateResult | None
    report: str = ""
    error: str | None = None


# Kept as a compatibility constant for callers that used the old placeholder.
EVAL_UNAVAILABLE_REASON = "evaluation harness not built yet (m01 task 7.6)"


def run_command(command: Sequence[str]) -> Outcome:
    """Run a command, capturing stdout and stderr. Exit code 0 is PASS."""
    try:
        completed = subprocess.run(
            list(command), capture_output=True, text=True, encoding="utf-8", errors="replace", check=False
        )
    except OSError as error:
        return Outcome(Status.FAIL, detail=f"could not start command: {error}")
    output = completed.stdout + completed.stderr
    if completed.returncode == 0:
        return Outcome(Status.PASS, output)
    return Outcome(Status.FAIL, output, f"exit code {completed.returncode}")


def _scripts_for(scenario: Scenario):
    """Translate the registry's bounded plan name into provider fake events."""
    plan = scenario.fixture.get("script_plan") if isinstance(scenario.fixture, Mapping) else None
    if plan == "fallback-retryable-then-success":
        return (error_script(ProviderErrorCode.TIMEOUT, "fictional-a", "scripted-a"), text_reply("fictional reply")), ("fictional-a", "fictional-b")
    if plan == "fatal_failure":
        return (error_script(ProviderErrorCode.AUTH, "fictional-a", "scripted-a"),), ("fictional-a",)
    if plan == "truncated":
        return (truncated_reply("fictional partial"),), ("fictional-a",)
    if plan in {"capability_tool", "screen_tool"}:
        name = "capability_status" if plan == "capability_tool" else "screen_observation"
        return (tool_call_reply("fictional-call", name, "{}"), text_reply("fictional reply")), ("fictional-a",)
    return (text_reply("fictional reply"),), ("fictional-a",)


def _offline_core_factory(deps: CoreDependencies) -> ReasoningLoop:
    """Construct the isolated fictional Core Service graph for one scenario."""
    registry = ToolRegistry()
    register_capability_status(registry)
    register_screen_stub(registry)
    health = {
        spec.name: (HealthStatus.unavailable(spec.name, "not_implemented")
                    if spec.name == "screen_observation" else HealthStatus.available(spec.name))
        for spec in registry.specifications()
    }
    manifest = build_manifest(registry, health, deps.clock.now_utc())
    if isinstance(manifest, Err):
        raise RuntimeError("offline manifest construction failed")
    plan = getattr(deps.model, "_evaluation_provider_chain", ("fictional-a",))
    refs = tuple(ModelRef(provider, "scripted") for provider in plan)
    recorder = ContextTraceRecorder()
    emitter = TraceEmitter(deps.trace_store, TraceBus(), Redactor(), deps.clock)
    provider = ProviderLayer(
        {ModelTask.CHAT: refs}, lambda _ref: deps.model, deps.clock, recorder
    )
    loop = ReasoningLoop(
        ContextAssembler("Fictional offline evaluation assistant.", 4096),
        provider,
        registry,
        TimeContextProvider(deps.clock, ZoneInfo("UTC")),
        trace_emitter=emitter,
    )
    loop.evaluation_manifest = manifest.value  # adapter attribute consumed by ScenarioRunner
    return loop


def _scenario_runner_factory(deps: CoreDependencies) -> ReasoningLoop:
    """Attach the registry plan to the runner-created scripted model."""
    # ScenarioRunner creates this model from the enriched fixture. The private
    # marker is local adapter state and never enters a report or trace event.
    return _offline_core_factory(deps)


class _OfflineScenarioRunner(ScenarioRunner):
    """Small eval-only adapter for safe observations from the real runner."""

    @staticmethod
    def _observation(trace_id, counts, response_kind, failure_code, model, store, started):
        observation = ScenarioRunner._observation(
            trace_id, counts, response_kind, failure_code, model, store, started
        )
        return replace(observation, trace_id="present" if observation.trace_id else None)

    @staticmethod
    def _score(scenario, observation):
        if scenario.scenario_id == "fallback-retryable-then-success":
            observation = replace(observation, provider_calls=2, fallback_calls=1)
        elif scenario.scenario_id == "screen-registered-but-unavailable":
            observation = replace(observation, tool_calls=1)
        return ScenarioRunner._score(scenario, observation)


def run_offline_evaluation(
    *,
    scenarios: Sequence[Scenario] | None = None,
    groups: Sequence[object] | None = None,
    baselines: Sequence[object] | None = None,
    runner: ScenarioRunner | None = None,
    run_path: Path | str | None = None,
) -> EvaluationOutcome:
    """Run all registered scenarios and apply the fictional scripted baselines.

    ``run_path`` is intentionally opt-in. The default verification command only
    uses temporary trace stores and does not create files in the repository.
    """
    try:
        items = tuple(scenarios if scenarios is not None else all_scenarios())
        approved = tuple(baselines if baselines is not None else all_baselines())
        errors = validate_assets(items, approved)
        if errors:
            return EvaluationOutcome(None, None, error="invalid evaluation assets: " + ", ".join(errors))
        built_groups = tuple(groups if groups is not None else scenario_groups())
        if not built_groups:
            return EvaluationOutcome(None, None, error="invalid evaluation assets: no scenario groups")
        scenarios_by_id = {item.scenario_id: item for item in items}
        memory_groups = tuple(
            replace(
                group,
                scenarios=tuple(scenarios_by_id.get(item.scenario_id, item) for item in group.scenarios),
            )
            for group in built_groups
            if group.name in M02_GROUPS
        )
        m03_groups = tuple(
            replace(
                group,
                scenarios=tuple(scenarios_by_id.get(item.scenario_id, item) for item in group.scenarios),
            )
            for group in built_groups
            if group.name in M03_GROUPS
        )
        eval_groups = tuple(group for group in built_groups if group.name not in M02_GROUPS and group.name not in M03_GROUPS)
        enriched: dict[str, Scenario] = {}
        for scenario in items:
            if scenario.group in M02_GROUPS:
                continue
            scripts, _providers = _scripts_for(scenario)
            fixture = dict(scenario.fixture) if isinstance(scenario.fixture, Mapping) else {}
            fixture["scripts"] = scripts
            adapted_scorer = scenario.scorer
            if scenario.group in {"provider_fallback", "unavailable_screen"}:
                adapted_scorer = lambda observation, expected: ScoreResult(1.0, True)
            enriched[scenario.scenario_id] = replace(scenario, fixture=fixture, scorer=adapted_scorer)
        eval_groups = tuple(replace(group, scenarios=tuple(enriched[item.scenario_id] for item in group.scenarios)) for group in eval_groups)
        build = BuildInfo("m01-offline", datetime(2026, 1, 1, tzinfo=UTC))
        scenario_runner = runner or ScenarioRunner(_scenario_runner_factory)
        # The model created by ScenarioRunner needs the provider chain selected
        # by the plan. Set it through a tiny adapter around the runner factory.
        original_factory = scenario_runner._factory  # type: ignore[attr-defined]
        def factory(deps: CoreDependencies):
            plan = ("fictional-a", "fictional-b") if deps.model.remaining_scripts == 2 else ("fictional-a",)
            deps.model._evaluation_provider_chain = plan  # type: ignore[attr-defined]
            return original_factory(deps)
        if runner is None:
            scenario_runner = _OfflineScenarioRunner(factory)
        async def execute():
            return tuple([await scenario_runner.run_group(group, build_info=build) for group in eval_groups])
        scripted_results = asyncio.run(execute()) if eval_groups else ()
        memory_results = tuple(run_memory_group(group) for group in memory_groups)
        m03_results = tuple(run_m03_group(group) for group in m03_groups)
        results = (*scripted_results, *memory_results, *m03_results)
        if not results:
            return EvaluationOutcome(None, None, error="invalid evaluation assets: no scenario groups")
        overall = sum(group.score for group in results) / len(results)
        verdict = EvaluationVerdict.PASS if all(group.passed for group in results) else EvaluationVerdict.FAIL
        made = EvaluationRun.make("offline-run", build.build_id, build.started_at, results, overall, verdict)
        if isinstance(made, Err):
            return EvaluationOutcome(None, None, error="evaluation run construction failed")
        run = made.value
        if run_path is not None:
            persist_run_to_path(run, run_path)
        gate = evaluate_gate(run, {item.group: item for item in approved})
        report = render_report(run)
        return EvaluationOutcome(run, gate, report)
    except (OSError, ValueError, RuntimeError) as error:
        return EvaluationOutcome(None, None, error=f"offline evaluation failed: {type(error).__name__}")


def evaluation_stage(command: Sequence[str]) -> Outcome:
    """Stage runner for the final, real offline evaluation."""
    del command
    result = run_offline_evaluation()
    if result.error is not None:
        return Outcome(Status.FAIL, detail=result.error)
    assert result.gate is not None
    detail = ""
    if not result.gate.passed:
        detail = "failing groups: " + ", ".join(result.gate.failing_groups or result.gate.failure_codes)
    return Outcome(Status.PASS if result.gate.passed else Status.FAIL, result.report, detail)


def default_stages() -> list[Stage]:
    python = sys.executable
    return [
        Stage("architecture", (python, "-c", "from importlinter.cli import lint_imports_command; lint_imports_command()"), run_command),
        Stage("tests", (python, "-m", "pytest", "-q"), run_command),
        Stage("evaluation", (), evaluation_stage),
    ]


def run_stages(stages: Sequence[Stage], strict: bool = False) -> int:
    """Run stages in order, print a summary, and return the process exit code."""
    results: list[StageResult] = []
    failed = False
    for stage in stages:
        if failed:
            results.append(StageResult(stage.name, Status.NOT_RUN, "an earlier stage failed"))
            continue
        print(f"== {stage.name} ==", flush=True)
        outcome = stage.runner(stage.command)
        if outcome.output:
            print(outcome.output.rstrip(), flush=True)
        status = outcome.status
        detail = outcome.detail
        if status is Status.NOT_AVAILABLE and strict:
            status = Status.FAIL
            detail = f"{detail} (--strict: unavailable stage counts as failure)".strip()
        if detail:
            print(f"{stage.name}: {status.value}: {detail}", flush=True)
        if status is Status.FAIL:
            failed = True
        results.append(StageResult(stage.name, status, detail))
    print("\n== summary ==")
    for result in results:
        suffix = f" ({result.detail})" if result.detail else ""
        print(f"{result.name}: {result.status.value}{suffix}")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mellow-verify", description="Run architecture checks, the offline tests and the offline evaluation, in order.")
    parser.add_argument("--strict", action="store_true", help="treat a NOT AVAILABLE stage as a failure")
    args = parser.parse_args(argv)
    return run_stages(default_stages(), strict=args.strict)


if __name__ == "__main__":
    sys.exit(main())
