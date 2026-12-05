"""End-to-end reasoning-loop behavior for CP4 task 5.5.

These tests use the real context assembler, provider layer, registry, generated
manifest, fixed-clock time context, and scripted model.  They intentionally
assert outcomes rather than duplicate the detailed CP2 trace-order contract.
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from mellow.adapters.provider_fake import (
    ScriptedChatModel,
    error_script,
    text_reply,
    tool_call_reply,
    truncated_reply,
)
from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.application.context_assembler import ContextAssembler
from mellow.application.reasoning_loop import (
    Cancelled,
    Completed,
    ConversationState,
    Failed,
    Incomplete,
    ReasoningLoop,
    TextDelta,
    ToolFinished,
)
from mellow.domain.providers.errors import ProviderErrorCode
from mellow.domain.providers.layer import ProviderLayer
from mellow.domain.self_model.manifest import CapabilityManifest, build_manifest
from mellow.domain.time_context import TimeContextProvider
from mellow.domain.tooling.registry import ToolRegistry
from mellow.domain.trace.bus import TraceBus
from mellow.domain.trace.emitter import ContextTraceRecorder, TraceEmitter
from mellow.domain.trace.events import EventKind
from mellow.domain.trace.redaction import Redactor
from mellow.features.screen_stub.tool import register as register_screen
from mellow.ports.chat_model import ModelRef, ModelTask
from mellow.ports.health import HealthStatus, HealthStatusKind
from mellow.ports.tool import PermissionCategory, ToolContext, ToolResult
from mellow.shared.types import Ok

NOW = datetime(2026, 1, 2, 14, 3, 4, tzinfo=UTC)


class FixedClock:
    def __init__(self, at: datetime = NOW) -> None:
        self.at = at

    def now_utc(self) -> datetime:
        return self.at


class StatusTool:
    name = "status"
    description = "Reports fictional status."
    permission = PermissionCategory.NONE
    schema = {
        "type": "object",
        "properties": {"label": {"type": "string"}},
        "required": ["label"],
        "additionalProperties": False,
    }

    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def health(self) -> HealthStatus:
        return HealthStatus.available(self.name)

    async def invoke(self, args: dict[str, object], context: ToolContext) -> ToolResult:
        self.calls.append(dict(args))
        return ToolResult.ok({"accepted": True})


def _manifest(registry: ToolRegistry, *, unavailable: bool = False) -> CapabilityManifest:
    health: dict[str, HealthStatus] = {}
    for spec in registry.specifications():
        tool = registry.get(spec.name)
        observed = tool.health() if tool is not None else None
        health[spec.name] = (
            observed
            if isinstance(observed, HealthStatus)
            else (
                HealthStatus.unavailable(spec.name, "not_implemented")
                if unavailable and spec.name == "screen_observation"
                else HealthStatus.available(spec.name)
            )
        )
    result = build_manifest(registry, health, NOW)
    assert isinstance(result, Ok), result
    return result.value


def _rig(
    scripts: list[tuple],
    *,
    registry: ToolRegistry | None = None,
    refs: tuple[ModelRef, ...] = (ModelRef("local", "scripted"),),
    models: dict[ModelRef, ScriptedChatModel] | None = None,
    max_rounds: int = 5,
    traced: bool = False,
    tmp_path: Path | None = None,
) -> tuple[ReasoningLoop, CapabilityManifest, ScriptedChatModel | None, ToolRegistry, object | None, TraceBus | None, object | None]:
    tools = registry or ToolRegistry()
    clock = FixedClock()
    model_map = models or {
        refs[0]: ScriptedChatModel(scripts, provider=refs[0].provider, model=refs[0].model)
    }
    recorder = ContextTraceRecorder()
    provider = ProviderLayer({ModelTask.CHAT: refs}, model_map.get, clock, recorder)
    emitter = None
    store = None
    bus = None
    if traced:
        assert tmp_path is not None
        opened = SqliteTraceStore.open(tmp_path / "trace.sqlite3", clock)
        assert isinstance(opened, Ok), opened
        store = opened.value
        bus = TraceBus()
        emitter = TraceEmitter(store, bus, Redactor(), clock)
    loop = ReasoningLoop(
        ContextAssembler("fictional test persona", 4000),
        provider,
        tools,
        TimeContextProvider(clock, ZoneInfo("UTC")),
        max_tool_rounds=max_rounds,
        trace_emitter=emitter,
    )
    return loop, _manifest(tools), model_map.get(refs[0]), tools, store, bus, emitter


def _collect(loop: ReasoningLoop, manifest: CapabilityManifest, **kwargs: object) -> list[object]:
    async def run() -> list[object]:
        return [event async for event in loop.handle("fictional owner request", manifest=manifest, **kwargs)]

    return asyncio.run(run())


def _close(store: object | None, bus: TraceBus | None) -> None:
    if bus is not None:
        bus.close()
    if store is not None:
        store.close()  # type: ignore[attr-defined]


def test_ordinary_reply_updates_in_memory_state_and_trace_shape(tmp_path: Path) -> None:
    state = ConversationState()
    loop, manifest, _model, _registry, store, bus, _emitter = _rig(
        [text_reply("hello", " world")], traced=True, tmp_path=tmp_path
    )
    try:
        events = _collect(loop, manifest, state=state)
        assert [type(event) for event in events] == [TextDelta, TextDelta, Completed]
        assert state.snapshot()[0].role == "user"
        assert state.snapshot()[-1].content == "hello world"
        trace_id = events[-1].trace_id
        assert trace_id is not None
        assert {event.trace_id for event in events} == {trace_id}
        trace = store.read_trace(trace_id)  # type: ignore[union-attr]
        assert isinstance(trace, Ok)
        assert trace.value[-1].kind is EventKind.REPLY_COMPLETED
        encoded = repr(trace.value)
        assert "fictional owner request" not in encoded and "hello" not in encoded
    finally:
        _close(store, bus)


def test_single_tool_call_dispatches_result_into_next_request() -> None:
    registry = ToolRegistry()
    tool = StatusTool()
    registry.register(tool)
    loop, manifest, model, _registry, store, bus, _emitter = _rig(
        [tool_call_reply("call-1", "status", '{"label":"check"}'), text_reply("done")],
        registry=registry,
    )
    try:
        events = _collect(loop, manifest)
        assert tool.calls == [{"label": "check"}]
        assert any(isinstance(event, ToolFinished) and event.status == "ok" for event in events)
        assert model is not None
        assert len(model.requests) == 2
        assert any(message.role == "tool" and '"status":"ok"' in message.content for message in model.requests[1].messages)
    finally:
        _close(store, bus)


def test_multiple_tool_rounds_reoffer_all_available_tools() -> None:
    registry = ToolRegistry()
    tool = StatusTool()
    registry.register(tool)
    loop, manifest, model, _registry, store, bus, _emitter = _rig(
        [
            tool_call_reply("call-1", "status", '{"label":"one"}'),
            tool_call_reply("call-2", "status", '{"label":"two"}'),
            text_reply("finished"),
        ],
        registry=registry,
    )
    try:
        events = _collect(loop, manifest)
        assert isinstance(events[-1], Completed)
        assert tool.calls == [{"label": "one"}, {"label": "two"}]
        assert model is not None
        assert len(model.requests) == 3
        assert all(tuple(spec.name for spec in request.tools) == ("status",) for request in model.requests)
    finally:
        _close(store, bus)


def test_round_limit_forces_empty_tools_and_returns_safe_limit_error() -> None:
    registry = ToolRegistry()
    registry.register(StatusTool())
    loop, manifest, model, _registry, store, bus, _emitter = _rig(
        [
            tool_call_reply("call-1", "status", '{"label":"one"}'),
            tool_call_reply("call-2", "status", '{"label":"still calling"}'),
        ],
        registry=registry,
        max_rounds=1,
    )
    try:
        events = _collect(loop, manifest)
        assert isinstance(events[-1], Failed)
        assert events[-1].code == "tool_round_limit"
        assert model is not None and model.requests[-1].tools == ()
    finally:
        _close(store, bus)


def test_unavailable_screen_stub_is_known_and_reported_unavailable() -> None:
    registry = ToolRegistry()
    register_screen(registry)
    loop, manifest, _model, _registry, store, bus, _emitter = _rig(
        [
            tool_call_reply("screen-1", "screen_observation", "{}"),
            text_reply("screen_observation is unavailable in this build"),
        ],
        registry=registry,
    )
    try:
        events = _collect(loop, manifest)
        finished = next(event for event in events if isinstance(event, ToolFinished))
        assert finished.status == "unavailable"
        assert finished.error_code == "screen_unavailable"
        assert isinstance(events[-1], Completed)
        assert "nonexistent" not in "".join(event.text for event in events if isinstance(event, TextDelta))
        assert manifest.get("screen_observation") is not None
        assert manifest.get("screen_observation").availability is HealthStatusKind.UNAVAILABLE  # type: ignore[union-attr]
    finally:
        _close(store, bus)


def test_provider_fallback_reuses_request_and_emits_one_final_answer() -> None:
    first = ModelRef("groq", "first")
    second = ModelRef("openrouter", "second")
    first_model = ScriptedChatModel(
        [error_script(ProviderErrorCode.TIMEOUT, "groq", "first")], provider="groq", model="first"
    )
    second_model = ScriptedChatModel([text_reply("fallback answer")], provider="openrouter", model="second")
    loop, manifest, _unused, _registry, store, bus, _emitter = _rig(
        [], refs=(first, second), models={first: first_model, second: second_model}
    )
    try:
        events = _collect(loop, manifest)
        assert [event.text for event in events if isinstance(event, TextDelta)] == ["fallback answer"]
        assert isinstance(events[-1], Completed)
        assert len(first_model.requests) == len(second_model.requests) == 1
        assert first_model.requests[0] == second_model.requests[0]
    finally:
        _close(store, bus)


def test_cancellation_propagates_and_closes_provider_stream() -> None:
    async def run() -> None:
        loop, manifest, model, _registry, store, bus, _emitter = _rig([text_reply("a", "b", "c", "d")])
        assert model is not None
        started = asyncio.Event()

        async def consume() -> None:
            async for event in loop.handle("cancel this", manifest=manifest):
                if isinstance(event, TextDelta):
                    started.set()

        task = asyncio.create_task(consume())
        await started.wait()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        assert model.cancelled_streams == 1
        assert not [pending for pending in asyncio.all_tasks() if pending is not asyncio.current_task() and not pending.done()]
        _close(store, bus)

    asyncio.run(run())


def test_truncated_stream_is_incomplete_without_false_completion() -> None:
    loop, manifest, _model, _registry, store, bus, _emitter = _rig([truncated_reply("partial")])
    try:
        events = _collect(loop, manifest)
        assert isinstance(events[-1], Incomplete)
        assert not any(isinstance(event, Completed) for event in events)
    finally:
        _close(store, bus)


def test_invalid_tool_arguments_are_typed_and_loop_continues() -> None:
    registry = ToolRegistry()
    tool = StatusTool()
    registry.register(tool)
    loop, manifest, model, _registry, store, bus, _emitter = _rig(
        [tool_call_reply("bad-1", "status", "not-json"), text_reply("continued")], registry=registry
    )
    try:
        events = _collect(loop, manifest)
        finished = next(event for event in events if isinstance(event, ToolFinished))
        assert finished.status == "invalid_arguments"
        assert finished.error_code == "invalid_arguments"
        assert tool.calls == []
        assert isinstance(events[-1], Completed)
        assert model is not None and any(message.role == "tool" for message in model.requests[1].messages)
    finally:
        _close(store, bus)
