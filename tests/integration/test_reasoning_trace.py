"""Focused task 5.4 trace wiring tests."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from zoneinfo import ZoneInfo

from mellow.adapters.provider_fake import ScriptedChatModel, error_script, text_reply, tool_call_reply, truncated_reply
from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.application.context_assembler import ContextAssembler
from mellow.application.reasoning_loop import Completed, Incomplete, ReasoningLoop, TextDelta, ToolFinished
from mellow.domain.providers.errors import ProviderErrorCode
from mellow.domain.providers.layer import ProviderLayer
from mellow.domain.self_model.manifest import CapabilityEntry, CapabilityManifest
from mellow.domain.time_context import TimeContext
from mellow.domain.tooling.registry import ToolRegistry
from mellow.domain.trace.bus import TraceBus
from mellow.domain.trace.emitter import ContextTraceRecorder, TraceEmitter
from mellow.domain.trace.events import EventKind
from mellow.domain.trace.redaction import Redactor
from mellow.ports.chat_model import ModelRef, ModelTask
from mellow.ports.health import HealthStatusKind
from mellow.ports.tool import PermissionCategory, ToolContext, ToolResult
from mellow.shared.types import Ok


class FixedClock:
    def now_utc(self) -> datetime:
        return datetime(2025, 1, 2, 3, 4, 5, tzinfo=UTC)


class StatusTool:
    name = "status"
    description = "Reports status"
    permission = PermissionCategory.NONE
    schema = {"type": "object", "properties": {"value": {"type": "string"}}, "required": ["value"], "additionalProperties": False}

    def health(self):
        from mellow.ports.health import HealthStatus
        return HealthStatus(HealthStatusKind.AVAILABLE)

    async def invoke(self, args, context: ToolContext) -> ToolResult:
        return ToolResult.ok({"ok": True}, duration_ms=2.0)


def _manifest(registry: ToolRegistry) -> CapabilityManifest:
    if not registry.specifications():
        return CapabilityManifest(1, datetime(2025, 1, 2, tzinfo=UTC), ())
    entry = CapabilityEntry("status", "Reports status", PermissionCategory.NONE, HealthStatusKind.AVAILABLE, schema=registry.specifications()[0].schema)
    return CapabilityManifest(1, datetime(2025, 1, 2, tzinfo=UTC), (entry,))


def _time() -> TimeContext:
    now = datetime(2025, 1, 2, 3, 4, 5, tzinfo=UTC)
    return TimeContext(now, now, "UTC", None, True, "2025-01-02", "03:04:05", "night")


def _rig(tmp_path: Path, scripts, *, refs=(ModelRef("local", "scripted"),), models=None, registry=None):
    clock = FixedClock()
    opened = SqliteTraceStore.open(tmp_path / "trace.sqlite3", clock)
    assert isinstance(opened, Ok)
    store = opened.value
    bus = TraceBus()
    emitter = TraceEmitter(store, bus, Redactor(), clock)
    recorder = ContextTraceRecorder()
    model_map = models or {refs[0]: ScriptedChatModel(scripts, provider=refs[0].provider, model=refs[0].model)}
    provider = ProviderLayer({ModelTask.CHAT: refs}, model_map.get, clock, recorder)
    tools = registry or ToolRegistry()
    assembler = ContextAssembler("test persona", 4000)
    loop = ReasoningLoop(assembler, provider, tools, _time, trace_emitter=emitter)
    return loop, store, bus, recorder, tools


def _run(loop, message):
    async def collect():
        return [event async for event in loop.handle(message, manifest=_manifest(loop._registry))]  # noqa: SLF001
    return asyncio.run(collect())


def _events(store, trace_id):
    result = store.read_trace(trace_id)
    assert isinstance(result, Ok), result
    return result.value


def test_normal_reply_is_ordered_persisted_and_shape_only(tmp_path: Path) -> None:
    loop, store, bus, _recorder, registry = _rig(tmp_path, [text_reply("hello", " world")])
    try:
        events = _run(loop, "owner prompt " + "secret")
        trace_id = events[-1].trace_id
        assert trace_id is not None
        trace = _events(store, trace_id)
        assert [event.kind for event in trace] == [
            EventKind.INPUT_RECEIVED, EventKind.CONTEXT_ASSEMBLED,
            EventKind.REPLY_DELTA, EventKind.REPLY_DELTA, EventKind.MODEL_CALL,
            EventKind.REPLY_COMPLETED,
        ]
        assert isinstance(events[-1], Completed)
        encoded = repr(trace)
        assert "owner prompt" not in encoded and "hello" not in encoded and "secret" not in encoded
        assert all(event.trace_id == trace_id for event in events)
    finally:
        bus.close(); store.close()


def test_tool_invocation_trace_precedes_result_and_model_calls_share_trace(tmp_path: Path) -> None:
    registry = ToolRegistry(); registry.register(StatusTool())
    scripts = [tool_call_reply("call-1", "status", '{"value":"query"}'), text_reply("done")]
    loop, store, bus, recorder, _ = _rig(tmp_path, scripts, registry=registry)
    try:
        events = _run(loop, "ask")
        trace = _events(store, events[-1].trace_id)
        kinds = [event.kind for event in trace]
        assert kinds.index(EventKind.TOOL_INVOKED) < kinds.index(EventKind.TOOL_RESULT)
        assert kinds.count(EventKind.MODEL_CALL) == 2
        invoked = next(event for event in trace if event.kind is EventKind.TOOL_INVOKED)
        assert invoked.data["arguments"] == {"value": "query"}
        assert recorder.unattached_records == 0
    finally:
        bus.close(); store.close()


def test_provider_fallback_has_two_ordered_model_calls(tmp_path: Path) -> None:
    first, second = ModelRef("first", "one"), ModelRef("second", "two")
    models = {
        first: ScriptedChatModel([error_script(ProviderErrorCode.TIMEOUT, "first", "one")], provider="first", model="one"),
        second: ScriptedChatModel([text_reply("ok")], provider="second", model="two"),
    }
    loop, store, bus, _recorder, _ = _rig(tmp_path, [], refs=(first, second), models=models)
    try:
        events = _run(loop, "ask")
        calls = [event for event in _events(store, events[-1].trace_id) if event.kind is EventKind.MODEL_CALL]
        assert [(call.data["provider"], call.data["fallback"]) for call in calls] == [("first", False), ("second", True)]
    finally:
        bus.close(); store.close()


def test_truncated_stream_emits_incomplete(tmp_path: Path) -> None:
    loop, store, bus, _recorder, _ = _rig(tmp_path, [truncated_reply("partial")])
    try:
        events = _run(loop, "ask")
        assert isinstance(events[-1], Incomplete)
        trace = _events(store, events[-1].trace_id)
        assert trace[-1].kind is EventKind.REPLY_INCOMPLETE
        assert trace[-1].data["reason"] == "truncated"
    finally:
        bus.close(); store.close()
