"""Scripted-model routing scenarios for CP4 task 5.6.

These tests verify one native tool-calling path with fictional prompts. They do
not measure hosted-model tool selection quality.
"""
from __future__ import annotations

import asyncio
import inspect
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from mellow.adapters.provider_fake import ScriptedChatModel, text_reply, tool_call_reply
from mellow.application.context_assembler import ContextAssembler
from mellow.application.reasoning_loop import Completed, ReasoningLoop, TextDelta, ToolFinished
from mellow.domain.providers.layer import ProviderLayer
from mellow.domain.self_model.manifest import CapabilityManifest, build_manifest
from mellow.domain.time_context import TimeContextProvider
from mellow.domain.tooling.registry import ToolRegistry
from mellow.features.capability_status.tool import register as register_capability_status
from mellow.features.screen_stub.tool import register as register_screen
from mellow.ports.chat_model import ModelRef, ModelTask
from mellow.ports.health import HealthStatus
from mellow.shared.types import Ok

NOW = datetime(2026, 1, 2, 14, 3, 4, tzinfo=UTC)
CAPABILITY_PHRASES = (
    "What can you do?",
    "List your current abilities",
    "Which functions are available right now?",
    "Show me your registered capabilities",
    "Tell me what features you have.",
)
SCREEN_PHRASES = (
    "Can you see my screen?",
    "What am I looking at?",
    "Read what is on my display",
    "Can you inspect this?",
    "Do you have screen access?",
)


class FixedClock:
    def now_utc(self) -> datetime:
        return NOW


def _manifest(registry: ToolRegistry) -> CapabilityManifest:
    health = {
        spec.name: (
            registry.get(spec.name).health()  # type: ignore[union-attr]
            if registry.get(spec.name) is not None
            else HealthStatus.unavailable(spec.name, "not_implemented")
        )
        for spec in registry.specifications()
    }
    result = build_manifest(registry, health, NOW)
    assert isinstance(result, Ok), result
    return result.value


def _run_phrase(
    phrase: str,
    registry: ToolRegistry,
    scripts: tuple[tuple, ...],
) -> tuple[list[object], ScriptedChatModel]:
    model_ref = ModelRef("local", "scripted")
    model = ScriptedChatModel(scripts, provider=model_ref.provider, model=model_ref.model)
    provider = ProviderLayer(
        {ModelTask.CHAT: (model_ref,)},
        lambda ref: model if ref == model_ref else None,
        FixedClock(),
        _Recorder(),
    )
    loop = ReasoningLoop(
        ContextAssembler("fictional test persona", 4000),
        provider,
        registry,
        TimeContextProvider(FixedClock(), ZoneInfo("UTC")),
    )
    manifest = _manifest(registry)

    async def collect() -> list[object]:
        return [event async for event in loop.handle(phrase, manifest=manifest)]

    return asyncio.run(collect()), model


class _Recorder:
    def record(self, record: object) -> None:
        del record


def _table(results: list[dict[str, object]]) -> str:
    return "\n".join(
        f"{row['index']}: decision={row['decision']!r}, status={row['status']!r}, error={row['error']!r}"
        for row in results
    )


def test_capability_paraphrases_reach_the_same_tool_decision() -> None:
    results: list[dict[str, object]] = []
    for index, phrase in enumerate(CAPABILITY_PHRASES, start=1):
        registry = ToolRegistry()
        register_capability_status(registry)
        events, model = _run_phrase(
            phrase,
            registry,
            (
                tool_call_reply(f"capability-{index}", "capability_status", "{}"),
                text_reply("Capabilities reported."),
            ),
        )
        finished = next(event for event in events if isinstance(event, ToolFinished))
        results.append(
            {
                "index": index,
                "decision": finished.name,
                "status": finished.status,
                "error": finished.error_code,
            }
        )
        assert model.requests[0].tools, f"Routing result table:\n{_table(results)}"

    assert {row["decision"] for row in results} == {"capability_status"}, (
        "Equivalent fictional intents did not share one tool decision.\n"
        f"Routing result table:\n{_table(results)}"
    )
    assert {row["status"] for row in results} == {"ok"}, (
        f"Capability tool outcomes differed.\nRouting result table:\n{_table(results)}"
    )


def test_screen_paraphrases_reach_unavailable_screen_tool_without_nonexistence_claim() -> None:
    results: list[dict[str, object]] = []
    for index, phrase in enumerate(SCREEN_PHRASES, start=1):
        registry = ToolRegistry()
        register_screen(registry)
        events, _model = _run_phrase(
            phrase,
            registry,
            (
                tool_call_reply(f"screen-{index}", "screen_observation", "{}"),
                text_reply("Screen observation is unavailable right now."),
            ),
        )
        finished = next(event for event in events if isinstance(event, ToolFinished))
        output = "".join(event.text for event in events if isinstance(event, TextDelta)).lower()
        results.append(
            {
                "index": index,
                "decision": finished.name,
                "status": finished.status,
                "error": finished.error_code,
            }
        )
        assert finished.name == "screen_observation", f"Routing result table:\n{_table(results)}"
        assert finished.status == "unavailable", f"Routing result table:\n{_table(results)}"
        assert finished.error_code == "screen_unavailable", f"Routing result table:\n{_table(results)}"
        assert "nonexistent" not in output and "does not exist" not in output, (
            f"Screen routing denied a registered capability.\nRouting result table:\n{_table(results)}"
        )
        assert isinstance(events[-1], Completed), f"Routing result table:\n{_table(results)}"

    assert {row["decision"] for row in results} == {"screen_observation"}, (
        f"Screen paraphrases did not share one tool decision.\nRouting result table:\n{_table(results)}"
    )


def test_reasoning_loop_has_no_fixed_keyword_routing_constants() -> None:
    from mellow.application import reasoning_loop

    source = inspect.getsource(reasoning_loop)
    assert "KEYWORD_TRIGGERS" not in source
    assert "PHRASE_ROUTES" not in source
    assert "keyword_routing" not in source
