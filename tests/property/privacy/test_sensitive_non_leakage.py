"""Property 7: Sensitive-data non-leakage (M02 task 11.7).

For every generated request containing a configured Sensitive Data value, no
Hosted Model request, Memory Store content, Trace event, export, or log output
contains that value in plaintext.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from mellow.adapters.provider_fake import ScriptedChatModel, text_reply
from mellow.adapters.sqlite_memory_store import SqliteMemoryStore
from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.application.context_assembler import ContextAssembler
from mellow.application.reasoning_loop import Completed, ReasoningLoop
from mellow.domain.providers.layer import ProviderLayer
from mellow.domain.self_model.manifest import build_manifest
from mellow.domain.time_context import TimeContext
from mellow.domain.tooling.registry import ToolRegistry
from mellow.domain.trace.bus import TraceBus
from mellow.domain.trace.emitter import TraceEmitter
from mellow.domain.trace.events import EventKind
from mellow.domain.trace.redaction import Redactor
from mellow.memory.errors import FailureCode
from mellow.memory.service import MemoryService
from mellow.memory.types import (
    Exchange,
    ExchangeId,
    SessionId,
)
from mellow.ports.chat_model import Message, ModelRef, ModelTask
from mellow.ports.health import HealthStatus
from mellow.privacy import ConfiguredSensitivityGate
from mellow.shared.types import Err, Ok
from tests.fixtures.m02 import make_fictional_secrets

AT = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)

_SECRET_FIELDS = ("credential", "authentication_material", "private_identifier")
_TEMPLATES = (
    "please check {value} for me",
    "my saved value is {value}",
    "remember {value} exactly",
    "here it is: {value}",
)


class _FixedClock:
    def now_utc(self) -> datetime:
        return AT


class _Recorder:
    def record(self, _record: object) -> None:
        pass


class _RecordingSink:
    def __init__(self) -> None:
        self.events: list[object] = []

    def emit(self, event: object) -> None:
        self.events.append(event)


class _LogCapture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.messages.append(self.format(record))
        except Exception:  # pragma: no cover - formatting failure is safe
            self.messages.append(str(record.msg))


@st.composite
def sensitive_scenarios(draw):
    fields = draw(
        st.lists(
            st.sampled_from(_SECRET_FIELDS),
            min_size=1,
            max_size=len(_SECRET_FIELDS),
            unique=True,
        )
    )
    template = draw(st.sampled_from(_TEMPLATES))
    include_prior_turn = draw(st.booleans())
    return fields, template, include_prior_turn


def _time() -> TimeContext:
    return TimeContext(
        AT, AT, "UTC", None, True, "2025-01-01", "12:00:00", "day"
    )


def _manifest(registry: ToolRegistry):
    health = {
        spec.name: HealthStatus.available(spec.name)
        for spec in registry.specifications()
    }
    built = build_manifest(registry, health, AT)
    assert isinstance(built, Ok), built
    return built.value


def _prepare_small_page_database(path: Path) -> None:
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA page_size = 512")
        connection.execute("VACUUM")
    finally:
        connection.close()


@given(scenario=sensitive_scenarios())
def test_sensitive_data_never_leaks(
    scenario, tmp_path: Path, fixed_clock
) -> None:
    """**Validates: Requirements 5.1, 5.3, 5.5**"""
    fields, template, include_prior_turn = scenario
    secrets = make_fictional_secrets()
    values = {
        "credential": secrets.credential,
        "authentication_material": secrets.authentication_material,
        "private_identifier": secrets.private_identifier,
    }
    selected = [(field, values[field]) for field in fields]
    request_text = " and ".join(
        template.format(value=value) for _field, value in selected
    )
    assistant_text = f"noted {selected[0][1]}"
    secret_values = tuple(value for _field, value in selected)

    example_dir = tmp_path / f"privacy-{uuid.uuid4().hex}"
    example_dir.mkdir()
    memory_path = example_dir / "memory.sqlite3"
    _prepare_small_page_database(memory_path)
    trace_path = example_dir / "trace.sqlite3"
    export_path = example_dir / "export.sqlite3"
    memory_store = None
    trace_store = None
    bus = None
    handler = _LogCapture()
    root_logger = logging.getLogger()
    old_level = root_logger.level
    root_logger.addHandler(handler)
    root_logger.setLevel(logging.DEBUG)
    sink = _RecordingSink()
    try:
        clock = _FixedClock()
        gate = ConfiguredSensitivityGate()
        memory_open = SqliteMemoryStore.open(memory_path, clock)
        assert isinstance(memory_open, Ok), memory_open
        memory_store = memory_open.value
        memory_service = MemoryService(
            memory_store, clock, trace_sink=sink, sensitivity_gate=gate
        )
        exchange = Exchange(
            ExchangeId(f"exchange-sensitive-{uuid.uuid4().hex[:8]}"),
            SessionId("session-sensitive"),
            AT,
            user_turn=request_text,
            assistant_turn=assistant_text,
            completed=True,
            completed_at=AT,
        )
        rejected = memory_service.complete_exchange(exchange)
        exported = memory_service.export(export_path)

        trace_open = SqliteTraceStore.open(trace_path, clock)
        assert isinstance(trace_open, Ok), trace_open
        trace_store = trace_open.value
        bus = TraceBus()
        emitter = TraceEmitter(trace_store, bus, Redactor(), clock)
        model = ScriptedChatModel(
            [text_reply("fictional reply")],
            provider="groq",
            model="fictional-hosted",
        )
        provider = ProviderLayer(
            {ModelTask.CHAT: (ModelRef("groq", "fictional-hosted"),)},
            lambda _ref: model,
            clock,
            _Recorder(),
        )
        registry = ToolRegistry()
        loop = ReasoningLoop(
            ContextAssembler("fictional test persona", 4000),
            provider,
            registry,
            _time,
            trace_emitter=emitter,
            sensitivity_gate=gate,
        )

        prior_turn = (
            (Message("user", f"earlier context {selected[0][1]}"),)
            if include_prior_turn
            else ()
        )

        async def collect_with_turns():
            return [
                event
                async for event in loop.handle(
                    request_text,
                    manifest=_manifest(registry),
                    recent_turns=prior_turn,
                )
            ]

        events = asyncio.run(collect_with_turns())
        assert isinstance(events[-1], Completed), events[-1]
        hosted_request = repr(model.requests[0])
        completed_trace_id = events[-1].trace_id
        trace_read = trace_store.read_trace(completed_trace_id)
        assert isinstance(trace_read, Ok), trace_read
        trace = trace_read.value
        trace_repr = repr(trace)
        sensitivity_events = [
            event for event in trace if event.kind is EventKind.MEMORY_SENSITIVITY
        ]
        sink_repr = repr(sink.events)
        logged = "\n".join(handler.messages)
        rejection_repr = repr(rejected)
        export_manifest_repr = repr(exported)
    finally:
        if bus is not None:
            bus.close()
        if trace_store is not None:
            trace_store.close()
        if memory_store is not None:
            memory_store.close()
        root_logger.removeHandler(handler)
        root_logger.setLevel(old_level)

    assert isinstance(rejected, Err), rejected
    assert rejected.error.failure_code is FailureCode.SENSITIVITY
    assert isinstance(exported, Ok), exported
    assert sensitivity_events
    assert hosted_request
    for _field, value in selected:
        assert value not in hosted_request
        assert value not in rejection_repr
        assert value not in export_manifest_repr
        assert value not in trace_repr
        assert value not in sink_repr
        assert value not in logged
        for event in sensitivity_events:
            assert value not in repr(dict(event.data))
    assert "[redacted:" in hosted_request
    for event in sensitivity_events:
        assert set(event.data) == {"category", "route", "redacted"}

    # No on-disk artifact (Memory Store, Trace Store, encrypted export, WAL
    # sidecars) contains any planted sensitive value in plaintext.
    files = [item for item in example_dir.iterdir() if item.is_file()]
    assert export_path in files
    assert memory_path in files
    assert trace_path in files
    for artifact in files:
        raw = artifact.read_bytes()
        for _field, value in selected:
            assert value.encode("utf-8") not in raw, artifact.name
