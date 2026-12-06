"""Property 8: every valid tool invocation is fully traced."""
from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

from hypothesis import given, settings, strategies as st

from mellow.adapters.provider_fake import ScriptedChatModel, text_reply, tool_call_reply
from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.application.context_assembler import ContextAssembler
from mellow.application.reasoning_loop import ReasoningLoop
from mellow.domain.providers.layer import ProviderLayer
from mellow.domain.self_model.manifest import CapabilityEntry, CapabilityManifest
from mellow.domain.time_context import TimeContext
from mellow.domain.tooling.registry import ToolRegistry
from mellow.domain.trace.bus import TraceBus
from mellow.domain.trace.emitter import ContextTraceRecorder, TraceEmitter
from mellow.domain.trace.events import EventKind
from mellow.domain.trace.redaction import Redactor
from mellow.ports.chat_model import ModelRef, ModelTask
from mellow.ports.health import HealthStatus, HealthStatusKind
from mellow.ports.tool import PermissionCategory, ToolContext, ToolResult
from mellow.shared.types import Ok


_TOOL_NAME = "fictional.echo"
_MODEL = ModelRef("fictional", "trace-property")


class FictionalEchoTool:
    """A side-effect-free registry tool used only by this property test."""

    name = _TOOL_NAME
    description = "Echoes fictional arguments for trace verification"
    permission = PermissionCategory.NONE
    schema = {
        "type": "object",
        "properties": {
            "text": {"type": "string"},
            "count": {"type": "integer", "minimum": 0, "maximum": 1000},
        },
        "required": ["text", "count"],
        "additionalProperties": False,
    }

    def health(self) -> HealthStatus:
        return HealthStatus.available(self.name)

    async def invoke(self, args: dict[str, object], context: ToolContext) -> ToolResult:
        del context
        # The duration is deterministic and comes from the actual fictional tool
        # result, so the property checks the complete registry-to-trace path.
        return ToolResult.ok({"echo": args["text"]}, duration_ms=float(args["count"]))


def _time_context() -> TimeContext:
    now = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)
    return TimeContext(now, now, "UTC", None, True, "2025-01-01", "12:00:00", "afternoon")


def _manifest() -> CapabilityManifest:
    return CapabilityManifest(
        schema_version=1,
        generated_at=datetime(2025, 1, 1, tzinfo=UTC),
        capabilities=(
            CapabilityEntry(
                name=_TOOL_NAME,
                description=FictionalEchoTool.description,
                permission=PermissionCategory.NONE,
                availability=HealthStatusKind.AVAILABLE,
                schema=FictionalEchoTool.schema,
            ),
        ),
    )


def _trace_events(tmp_path: Path, args: dict[str, object]):
    opened = SqliteTraceStore.open(tmp_path / "trace.sqlite3", _FixedClock())
    assert isinstance(opened, Ok)
    store = opened.value
    bus = TraceBus()
    emitter = TraceEmitter(store, bus, Redactor(), _FixedClock())
    recorder = ContextTraceRecorder()
    model = ScriptedChatModel(
        [
            tool_call_reply("fictional-call", _TOOL_NAME, json.dumps(args, sort_keys=True)),
            text_reply("fictional result"),
        ],
        provider=_MODEL.provider,
        model=_MODEL.model,
    )
    provider = ProviderLayer(
        {ModelTask.CHAT: (_MODEL,)},
        lambda ref: model if ref == _MODEL else None,
        _FixedClock(),
        recorder,
    )
    registry = ToolRegistry()
    registry.register(FictionalEchoTool())
    loop = ReasoningLoop(
        ContextAssembler("fictional test assistant", 4096),
        provider,
        registry,
        _time_context,
        trace_emitter=emitter,
    )

    async def run():
        events = [event async for event in loop.handle("fictional tool request", manifest=_manifest())]
        assert events
        trace_id = events[-1].trace_id
        assert trace_id is not None
        stored = store.read_trace(trace_id)
        assert isinstance(stored, Ok)
        return stored.value

    try:
        return asyncio.run(run())
    finally:
        bus.close()
        store.close()


class _FixedClock:
    def now_utc(self) -> datetime:
        return datetime(2025, 1, 1, 12, 0, tzinfo=UTC)


_TEXT = st.text(
    alphabet=st.characters(whitelist_categories=("Ll", "Lu", "Nd", "Zs")),
    min_size=1,
    max_size=32,
)
_ARGS = st.fixed_dictionaries({"text": _TEXT, "count": st.integers(min_value=0, max_value=1000)})


@settings(max_examples=100, deadline=None, print_blob=True)
@given(args=_ARGS)
def test_valid_tool_invocation_emits_matching_invoked_and_result_trace_events(
    tmp_path: Path, args: dict[str, object]
) -> None:
    """**Validates: Requirements 8.7**"""
    trace = _trace_events(tmp_path, args)
    invoked = [event for event in trace if event.kind is EventKind.TOOL_INVOKED]
    results = [event for event in trace if event.kind is EventKind.TOOL_RESULT]

    assert len(invoked) == 1
    assert len(results) == 1
    invocation, result = invoked[0], results[0]
    assert invocation.data["tool"] == result.data["tool"] == _TOOL_NAME
    assert invocation.data["arguments"] == args
    assert result.data["status"] == "ok"
    assert result.data["duration_ms"] == float(args["count"])
    assert invocation.data["call_id"] == result.data["call_id"]
