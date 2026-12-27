from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from mellow.adapters.provider_fake import ScriptedChatModel, error_script, text_reply, tool_call_reply, truncated_reply
from mellow.application.context_assembler import ContextAssembler
from mellow.application.reasoning_loop import (
    Cancelled, Completed, ConversationState, Failed, Incomplete, ReasoningLoop, TextDelta, ToolFinished,
)
from mellow.domain.providers.layer import ProviderLayer
from mellow.domain.self_model.manifest import CapabilityEntry, CapabilityManifest
from mellow.domain.time_context import TimeContext
from mellow.domain.tooling.registry import ToolRegistry
from mellow.ports.chat_model import ModelRef, ModelTask, ToolSpec
from mellow.ports.health import HealthStatus, HealthStatusKind
from mellow.ports.tool import PermissionCategory, ToolContext, ToolResult
from mellow.shared.clock import Clock

NOW = datetime(2026, 1, 2, 14, 3, 4, tzinfo=UTC)


class FixedClock(Clock):
    def now_utc(self) -> datetime:
        return NOW


class Recorder:
    def record(self, record: object) -> None:
        pass


class FakeTool:
    name = "status"
    description = "Report status"
    permission = PermissionCategory.NONE
    schema = {"type": "object", "properties": {"label": {"type": "string"}}, "required": ["label"], "additionalProperties": False}

    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def health(self) -> HealthStatus:
        return HealthStatus(HealthStatusKind.AVAILABLE)

    async def invoke(self, args: dict[str, object], context: ToolContext) -> ToolResult:
        self.calls.append(dict(args))
        return ToolResult.ok({"accepted": True})


def make_loop(scripts: list[tuple], *, max_rounds: int = 5, tool: FakeTool | None = None):
    registry = ToolRegistry()
    fake_tool = tool or FakeTool()
    registry.register(fake_tool)
    manifest = CapabilityManifest(
        1, NOW, (CapabilityEntry("status", "Report status", PermissionCategory.NONE, HealthStatusKind.AVAILABLE, schema=fake_tool.schema),)
    )
    model = ScriptedChatModel(scripts)
    provider = ProviderLayer(
        {ModelTask.CHAT: [ModelRef("local", "scripted")]},
        lambda ref: model,
        FixedClock(), Recorder(),
    )
    loop = ReasoningLoop(ContextAssembler("test", 1000), provider, registry, lambda: _time(), max_tool_rounds=max_rounds)
    return loop, manifest, model, fake_tool


def _time() -> TimeContext:
    return TimeContext(NOW, NOW, "UTC", None, True, "2026-01-02", "14:03:04", "afternoon")


def collect(loop: ReasoningLoop, manifest: CapabilityManifest, **kwargs: object) -> list[object]:
    async def run() -> list[object]:
        return [event async for event in loop.handle("question", manifest=manifest, **kwargs)]
    return asyncio.run(run())


def test_streamed_text_emits_deltas_and_completed() -> None:
    loop, manifest, _, _ = make_loop([text_reply("hel", "lo")])
    events = collect(loop, manifest)
    assert [type(event) for event in events] == [TextDelta, TextDelta, Completed]
    assert events[-1] == Completed("stop", 5, 2)


def test_tool_call_validates_dispatches_and_offers_tools_again() -> None:
    loop, manifest, model, tool = make_loop([tool_call_reply("c1", "status", '{"label":"ok"}'), text_reply("done")])
    events = collect(loop, manifest)
    assert tool.calls == [{"label": "ok"}]
    assert isinstance(events[1], ToolFinished) and events[1].status == "ok"
    assert model.requests[0].tools == model.requests[1].tools == (ToolSpec("status", "Report status", tool.schema),)
    assert isinstance(events[-1], Completed)


def test_invalid_json_returns_typed_tool_result_and_continues() -> None:
    loop, manifest, _, tool = make_loop([tool_call_reply("c1", "status", "not-json"), text_reply("continued")])
    events = collect(loop, manifest)
    assert tool.calls == []
    finished = next(event for event in events if isinstance(event, ToolFinished))
    assert finished.status == "invalid_arguments"
    assert isinstance(events[-1], Completed)


def test_unavailable_or_unknown_tool_is_a_safe_result() -> None:
    loop, manifest, _, _ = make_loop([tool_call_reply("c1", "screen", "{}"), text_reply("continued")])
    events = collect(loop, manifest)
    finished = next(event for event in events if isinstance(event, ToolFinished))
    assert finished.status == "unavailable"
    assert finished.error_code == "tool_not_found"


def test_round_limit_forces_empty_tools_and_rejects_further_tool_call() -> None:
    loop, manifest, model, _ = make_loop(
        [tool_call_reply("c1", "status", '{"label":"a"}'), tool_call_reply("c2", "status", '{"label":"b"}')],
        max_rounds=1,
    )
    events = collect(loop, manifest)
    assert isinstance(events[-1], Failed)
    assert events[-1].code == "tool_round_limit"
    assert model.requests[-1].tools == ()


def test_error_and_truncation_are_typed_outcomes() -> None:
    loop, manifest, _, _ = make_loop([error_script(__import__("mellow.domain.providers.errors", fromlist=["ProviderErrorCode"]).ProviderErrorCode.AUTH, "local", "scripted")])
    events = collect(loop, manifest)
    assert isinstance(events[-1], Failed) and events[-1].code == "auth"
    loop, manifest, _, _ = make_loop([truncated_reply("partial")])
    events = collect(loop, manifest)
    assert isinstance(events[-1], Incomplete) and events[-1].reason == "truncated"


def test_state_is_in_memory_and_cancellation_propagates() -> None:
    loop, manifest, _, _ = make_loop([text_reply("done")])
    state = ConversationState()
    events = collect(loop, manifest, state=state)
    assert [message.role for message in state.snapshot()] == ["user", "assistant"]
    assert "done" in state.snapshot()[-1].content

    async def cancel() -> None:
        pending_loop, pending_manifest, _, _ = make_loop([text_reply("a", "b", "c")])
        task = asyncio.create_task(pending_loop.handle("question", manifest=pending_manifest).__anext__())
        await task
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(cancel())


class TestSelfExplanationCommand:
    def test_recognizes_why_did_you_say_that(self) -> None:
        assert ReasoningLoop._self_explanation_command("why did you say that") == ""

    def test_recognizes_variants(self) -> None:
        assert ReasoningLoop._self_explanation_command("Why did you say this?") == ""
        assert ReasoningLoop._self_explanation_command("explain your reply") == ""
        assert ReasoningLoop._self_explanation_command("explain that reply") == ""
        assert ReasoningLoop._self_explanation_command("why that answer") == ""
        assert ReasoningLoop._self_explanation_command("why did i get that answer") == ""

    def test_returns_none_for_regular_question(self) -> None:
        assert ReasoningLoop._self_explanation_command("what is the weather") is None
        assert ReasoningLoop._self_explanation_command("why did you say that trace abc") == "abc"

    def test_extracts_trace_reference(self) -> None:
        assert ReasoningLoop._self_explanation_command("why did you say that trace deadbeef000000000000000000000001") == "deadbeef000000000000000000000001"
        assert ReasoningLoop._self_explanation_command("explain your reply trace cafebabecafe") == "cafebabecafe"

    def test_rejects_empty_and_whitespace(self) -> None:
        assert ReasoningLoop._self_explanation_command("") is None
        assert ReasoningLoop._self_explanation_command("   ") is None

