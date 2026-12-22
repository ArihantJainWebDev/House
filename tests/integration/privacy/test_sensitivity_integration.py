"""Integration tests for Sensitivity Gate enforcement (task 6.2)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

from mellow.adapters.provider_fake import ScriptedChatModel, text_reply, tool_call_reply
from mellow.adapters.sqlite_memory_store import SqliteMemoryStore
from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.application.context_assembler import ContextAssembler
from mellow.application.reasoning_loop import Completed, Failed, ReasoningLoop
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
    ExtractionJobId,
    MemoryHit,
    MemoryRecord,
    MemorySource,
    MemoryVersion,
    MemoryVersionId,
    RecordId,
    SensitivityClass,
    SessionId,
    SourceId,
    SourceKind,
    TopicState,
)
from mellow.memory.worker import ExtractionWorker
from mellow.ports.chat_model import Message, ModelRef, ModelTask
from mellow.ports.health import HealthStatus
from mellow.ports.privacy import SensitivityDecision, SensitivityGate
from mellow.ports.tool import PermissionCategory, ToolContext, ToolResult
from mellow.profile.projector import SafeProfileSummary
from mellow.privacy import ConfiguredSensitivityGate
from mellow.shared.types import Err, Ok

AT = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)


class FixedClock:
    def now_utc(self) -> datetime:
        return AT


class Recorder:
    def record(self, _record: object) -> None:
        pass


class RecordingSink:
    def __init__(self) -> None:
        self.events: list[object] = []

    def emit(self, event: object) -> None:
        self.events.append(event)


class ObservationTool:
    """Fake local Tool that returns a planted sensitive payload."""

    def __init__(self, name: str, payload: dict[str, object]) -> None:
        self.name = name
        self.description = f"Fictional {name} tool"
        self.permission = PermissionCategory.NONE
        self.schema = {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
            "additionalProperties": False,
        }
        self.payload = payload
        self.calls: list[dict[str, object]] = []

    def health(self) -> HealthStatus:
        return HealthStatus.available(self.name)

    async def invoke(self, args: dict[str, object], context: ToolContext) -> ToolResult:
        del context
        self.calls.append(dict(args))
        return ToolResult.ok(dict(self.payload))


class RaisingGate:
    def assess(self, _content: str) -> SensitivityDecision:
        raise RuntimeError("fictional detector failure")

    def redact(self, _content: str) -> str:
        raise RuntimeError("fictional redactor failure")

    def redact_value(self, value: object) -> object:
        raise RuntimeError("fictional redactor failure")


def _time() -> TimeContext:
    return TimeContext(AT, AT, "UTC", None, True, "2025-01-01", "12:00:00", "day")


def _manifest(registry: ToolRegistry):
    health = {
        spec.name: HealthStatus.available(spec.name)
        for spec in registry.specifications()
    }
    built = build_manifest(registry, health, AT)
    assert isinstance(built, Ok), built
    return built.value


def _rig(
    tmp_path: Path,
    scripts,
    *,
    gate: SensitivityGate | None = None,
    refs: tuple[ModelRef, ...] = (ModelRef("groq", "fictional-hosted"),),
    registry: ToolRegistry | None = None,
    profile_provider=None,
    retrieval_service=None,
):
    clock = FixedClock()
    trace_store = SqliteTraceStore.open(tmp_path / "trace.sqlite3", clock)
    assert isinstance(trace_store, Ok), trace_store
    store = trace_store.value
    bus = TraceBus()
    emitter = TraceEmitter(store, bus, Redactor(), clock)
    model = ScriptedChatModel(
        scripts, provider=refs[0].provider, model=refs[0].model
    )
    provider = ProviderLayer(
        {ModelTask.CHAT: refs}, lambda _ref: model, clock, Recorder()
    )
    tools = registry or ToolRegistry()
    loop = ReasoningLoop(
        ContextAssembler("fictional test persona", 4000),
        provider,
        tools,
        _time,
        trace_emitter=emitter,
        sensitivity_gate=gate,
        profile_provider=profile_provider,
        retrieval_service=retrieval_service,
    )
    return loop, store, bus, model, tools


def _run(loop: ReasoningLoop, message: str, manifest, **kwargs):
    async def collect():
        return [
            event
            async for event in loop.handle(message, manifest=manifest, **kwargs)
        ]

    return asyncio.run(collect())


def _trace(store, trace_id):
    result = store.read_trace(trace_id)
    assert isinstance(result, Ok), result
    return result.value


def _sensitivity_events(trace):
    return [
        event for event in trace if event.kind is EventKind.MEMORY_SENSITIVITY
    ]


def test_hosted_request_redacts_secret_and_traces_safe_decision(
    tmp_path: Path, fictional_secrets
) -> None:
    gate = ConfiguredSensitivityGate()
    secret = fictional_secrets.credential
    loop, store, bus, model, _ = _rig(
        tmp_path, [text_reply("fictional reply")], gate=gate
    )
    try:
        events = _run(
            loop,
            f"please check password={secret} for me",
            _manifest(loop._registry),  # noqa: SLF001
        )
        assert isinstance(events[-1], Completed)
        sent = model.requests[0]
        assert secret not in repr(sent)
        user_message = next(
            message for message in sent.messages if message.role == "user"
        )
        assert "[redacted:credentials]" in user_message.content

        trace = _trace(store, events[-1].trace_id)
        decisions = _sensitivity_events(trace)
        assert len(decisions) == 1
        assert dict(decisions[0].data) == {
            "category": "credentials",
            "route": "local",
            "redacted": True,
        }
        assert secret not in repr(trace)
    finally:
        bus.close()
        store.close()


def test_context_recent_turns_profile_and_memory_are_gated_before_hosted_call(
    tmp_path: Path, fictional_secrets
) -> None:
    gate = ConfiguredSensitivityGate()
    owner_id = fictional_secrets.private_identifier
    auth_material = fictional_secrets.authentication_material

    class FakeRetrieval:
        def retrieve(self, _query):
            return [
                MemoryHit(
                    RecordId("memory-1"),
                    MemoryVersionId("version-1"),
                    SourceId("source-1"),
                    1.0,
                    AT,
                    SensitivityClass.NORMAL,
                    safe_summary=f"note mentions {auth_material}",
                    subject_key="owner",
                    record_kind="preference",
                )
            ]

    loop, store, bus, model, _ = _rig(
        tmp_path,
        [text_reply("fictional reply")],
        gate=gate,
        profile_provider=lambda: (
            SafeProfileSummary(
                "identity",
                (RecordId("profile-1"),),
                f"owner id {owner_id}",
            ),
        ),
        retrieval_service=FakeRetrieval(),
    )
    try:
        events = _run(
            loop,
            "what do you remember?",
            _manifest(loop._registry),  # noqa: SLF001
            recent_turns=(Message("user", f"earlier I said {owner_id}"),),
        )
        assert isinstance(events[-1], Completed)
        sent = model.requests[0]
        encoded = repr(sent)
        assert owner_id not in encoded
        assert auth_material not in encoded
        assert "[redacted:private_identifiers]" in encoded
        assert "[redacted:authentication]" in encoded

        trace = _trace(store, events[-1].trace_id)
        assert owner_id not in repr(trace)
        assert auth_material not in repr(trace)
        assert _sensitivity_events(trace)
        assert all(
            set(event.data) == {"category", "route", "redacted"}
            for event in _sensitivity_events(trace)
        )
    finally:
        bus.close()
        store.close()


def test_tool_result_and_screen_observation_are_redacted_before_next_hosted_call(
    tmp_path: Path, fictional_secrets
) -> None:
    gate = ConfiguredSensitivityGate()
    owner_id = fictional_secrets.private_identifier
    credential = fictional_secrets.credential
    tool = ObservationTool(
        "screen_observation",
        {"observation": f"screen shows {owner_id} and {credential}"},
    )
    registry = ToolRegistry()
    registry.register(tool)
    scripts = [
        tool_call_reply("screen-1", "screen_observation", '{"query":"capture"}'),
        text_reply("fictional done"),
    ]
    loop, store, bus, model, _ = _rig(
        tmp_path, scripts, gate=gate, registry=registry
    )
    try:
        events = _run(
            loop,
            "look at my screen",
            _manifest(registry),
        )
        assert isinstance(events[-1], Completed)
        assert len(model.requests) == 2
        second = repr(model.requests[1])
        assert owner_id not in second
        assert credential not in second
        assert "[redacted:private_identifiers]" in second
        assert "[redacted:credentials]" in second

        trace = _trace(store, events[-1].trace_id)
        assert owner_id not in repr(trace)
        assert credential not in repr(trace)
        decisions = _sensitivity_events(trace)
        assert decisions
        assert any(
            dict(event.data)
            == {"category": "credentials", "route": "local", "redacted": True}
            for event in decisions
        )
        tool_result_events = [
            event for event in trace if event.kind is EventKind.TOOL_RESULT
        ]
        assert tool_result_events
        for event in tool_result_events:
            encoded = repr(dict(event.data))
            assert owner_id not in encoded
            assert credential not in encoded
            assert "screen shows" not in encoded
    finally:
        bus.close()
        store.close()


def test_tool_invocation_trace_arguments_are_redacted(
    tmp_path: Path, fictional_secrets
) -> None:
    gate = ConfiguredSensitivityGate()
    owner_id = fictional_secrets.private_identifier
    tool = ObservationTool("status", {"ok": True})
    registry = ToolRegistry()
    registry.register(tool)
    scripts = [
        tool_call_reply(
            "call-1",
            "status",
            f'{{"query":"lookup {owner_id}"}}',
        ),
        text_reply("done"),
    ]
    loop, store, bus, model, _ = _rig(
        tmp_path, scripts, gate=gate, registry=registry
    )
    try:
        events = _run(
            loop,
            "status please",
            _manifest(registry),
        )
        assert isinstance(events[-1], Completed)
        trace = _trace(store, events[-1].trace_id)
        assert owner_id not in repr(trace)
        invoked = next(
            event for event in trace if event.kind is EventKind.TOOL_INVOKED
        )
        assert "[redacted:private_identifiers]" in repr(dict(invoked.data))
    finally:
        bus.close()
        store.close()


def test_local_route_uses_redacted_representation(
    tmp_path: Path, fictional_secrets
) -> None:
    gate = ConfiguredSensitivityGate()
    credential = fictional_secrets.credential
    loop, store, bus, model, _ = _rig(
        tmp_path,
        [text_reply("local reply")],
        gate=gate,
        refs=(ModelRef("local", "fictional-local"),),
    )
    try:
        events = _run(
            loop,
            f"local check password={credential}",
            _manifest(loop._registry),  # noqa: SLF001
        )
        assert isinstance(events[-1], Completed)
        assert credential not in repr(model.requests[0])
        assert "[redacted:credentials]" in repr(model.requests[0])
        decisions = _sensitivity_events(_trace(store, events[-1].trace_id))
        assert decisions
        assert dict(decisions[0].data)["route"] == "local"
    finally:
        bus.close()
        store.close()


def test_uncertain_content_fails_closed_before_any_provider_call(
    tmp_path: Path,
) -> None:
    gate = ConfiguredSensitivityGate()
    loop, store, bus, model, _ = _rig(
        tmp_path, [text_reply("should not be called")], gate=gate
    )
    try:
        events = _run(
            loop,
            "unclassifiable\x00content",
            _manifest(loop._registry),  # noqa: SLF001
        )
        assert isinstance(events[-1], Failed)
        assert events[-1].code == "sensitivity_local_required"
        assert "unclassifiable" not in events[-1].safe_message
        assert model.requests == ()
        trace = _trace(store, events[-1].trace_id)
        decisions = _sensitivity_events(trace)
        assert dict(decisions[0].data) == {
            "category": "unclassified",
            "route": "local",
            "redacted": False,
        }
        incomplete = trace[-1]
        assert incomplete.kind is EventKind.REPLY_INCOMPLETE
        assert incomplete.data["reason"] == "sensitivity"
        assert incomplete.data["error_code"] == "sensitivity_local_required"
    finally:
        bus.close()
        store.close()


def test_gate_failure_fails_closed_and_traces_safe_unclassified_event(
    tmp_path: Path,
) -> None:
    loop, store, bus, model, _ = _rig(
        tmp_path, [text_reply("should not be called")], gate=RaisingGate()
    )
    try:
        events = _run(
            loop,
            "anything at all",
            _manifest(loop._registry),  # noqa: SLF001
        )
        assert isinstance(events[-1], Failed)
        assert events[-1].code == "sensitivity_local_required"
        assert model.requests == ()
        trace = _trace(store, events[-1].trace_id)
        decisions = _sensitivity_events(trace)
        assert dict(decisions[0].data) == {
            "category": "unclassified",
            "route": "local",
            "redacted": False,
        }
    finally:
        bus.close()
        store.close()


def test_owner_defined_category_gets_same_loop_protection(
    tmp_path: Path, fictional_secrets
) -> None:
    gate = ConfiguredSensitivityGate(
        ("financial",),
        designated_values=(("financial", "fictional-financial-0001"),),
    )
    value = "fictional-financial-0001"
    loop, store, bus, model, _ = _rig(
        tmp_path, [text_reply("fictional reply")], gate=gate
    )
    try:
        events = _run(
            loop,
            f"my balance is {value}",
            _manifest(loop._registry),  # noqa: SLF001
        )
        assert isinstance(events[-1], Completed)
        assert value not in repr(model.requests[0])
        assert "[redacted:financial]" in repr(model.requests[0])
        decisions = _sensitivity_events(_trace(store, events[-1].trace_id))
        assert dict(decisions[0].data) == {
            "category": "financial",
            "route": "local",
            "redacted": True,
        }
    finally:
        bus.close()
        store.close()


def test_memory_service_rejects_sensitive_content_before_persistence(
    store_path: Path, fictional_secrets
) -> None:
    clock = FixedClock()
    opened = SqliteMemoryStore.open(store_path, clock)
    assert isinstance(opened, Ok), opened
    store = opened.value
    sink = RecordingSink()
    gate = ConfiguredSensitivityGate()
    service = MemoryService(
        store, clock, trace_sink=sink, sensitivity_gate=gate
    )
    try:
        credential = fictional_secrets.credential
        owner_id = fictional_secrets.private_identifier
        sensitive = Exchange(
            ExchangeId("exchange-sensitive"),
            SessionId("session-1"),
            AT,
            user_turn=f"password={credential}",
            assistant_turn=f"noted {owner_id}",
            completed=True,
            completed_at=AT,
        )
        result = service.complete_exchange(sensitive)
        assert isinstance(result, Err)
        assert result.error.failure_code is FailureCode.SENSITIVITY
        assert credential not in str(result.error)
        assert owner_id not in str(result.error)
        assert store.connection.execute("SELECT COUNT(*) FROM exchanges").fetchone() == (0,)
        assert store.connection.execute("SELECT COUNT(*) FROM extraction_jobs").fetchone() == (0,)
        assert service.last_dispatch.queued is False
        assert sink.events
        assert all(
            set(event.data) == {"category", "route", "redacted"}
            for event in sink.events
        )
        assert credential not in repr(sink.events)
        assert owner_id not in repr(sink.events)

        source = MemorySource(
            SourceId("source-sensitive"),
            SourceKind.SYSTEM,
            AT,
            provenance_label=f"note {owner_id}",
        )
        assert isinstance(service.append_source(source), Err)
        assert service.append_source(source).error.failure_code is FailureCode.SENSITIVITY

        normal = Exchange(
            ExchangeId("exchange-normal"),
            SessionId("session-1"),
            AT,
            user_turn="I like ambient music",
            assistant_turn="Noted",
            completed=True,
            completed_at=AT,
        )
        assert service.complete_exchange(normal) == Ok(normal.exchange_id)
    finally:
        store.close()


def test_extraction_worker_gates_exchange_before_local_extraction(
    store_path: Path,
) -> None:
    clock = FixedClock()
    opened = SqliteMemoryStore.open(store_path, clock)
    assert isinstance(opened, Ok), opened
    store = opened.value
    gate = ConfiguredSensitivityGate(("financial",))
    sink = RecordingSink()
    try:
        exchange = Exchange(
            ExchangeId("exchange-owner-category"),
            SessionId("session-1"),
            AT,
            user_turn="financial: fictional-balance-0001",
            assistant_turn="Noted",
            completed=True,
            completed_at=AT,
        )
        assert store.append_exchange(exchange) == Ok(exchange.exchange_id)
        assert isinstance(
            store.enqueue_extraction(
                exchange.exchange_id, ExtractionJobId("job-1"), AT
            ),
            Ok,
        )
        seen: list[str] = []

        class Extractor:
            def extract(self, loaded):
                seen.append(loaded.user_turn)
                return []

        service = MemoryService(store, clock, extractor=Extractor(), sensitivity_gate=gate)
        worker = ExtractionWorker(
            store,
            service,
            clock,
            extractor=Extractor(),
            sensitivity_gate=gate,
            trace_sink=sink,
        )
        run = worker.run_once()
        assert isinstance(run, Ok), run
        assert run.value is not None
        assert run.value.failure_code is None
        assert seen == ["[redacted:financial]"]
        assert "fictional-balance-0001" not in repr(seen)
        assert sink.events
        assert dict(sink.events[0].data) == {
            "category": "financial",
            "route": "local",
            "redacted": True,
        }
    finally:
        store.close()


def test_extraction_worker_fails_closed_when_gate_cannot_redact(
    store_path: Path,
) -> None:
    clock = FixedClock()
    opened = SqliteMemoryStore.open(store_path, clock)
    assert isinstance(opened, Ok), opened
    store = opened.value
    try:
        exchange = Exchange(
            ExchangeId("exchange-normal"),
            SessionId("session-1"),
            AT,
            user_turn="I like ambient music",
            assistant_turn="Noted",
            completed=True,
            completed_at=AT,
        )
        assert store.append_exchange(exchange) == Ok(exchange.exchange_id)
        assert isinstance(
            store.enqueue_extraction(
                exchange.exchange_id, ExtractionJobId("job-1"), AT
            ),
            Ok,
        )
        calls: list[object] = []

        class Extractor:
            def extract(self, loaded):
                calls.append(loaded)
                return []

        service = MemoryService(store, clock, extractor=Extractor())
        worker = ExtractionWorker(
            store,
            service,
            clock,
            extractor=Extractor(),
            sensitivity_gate=RaisingGate(),
        )
        run = worker.run_once()
        assert isinstance(run, Ok), run
        assert run.value is not None
        assert run.value.failure_code is FailureCode.SENSITIVITY
        assert calls == []
        row = store.connection.execute(
            "SELECT status, failure_code FROM extraction_jobs WHERE job_id = ?",
            ("job-1",),
        ).fetchone()
        assert row == ("retry_waiting", FailureCode.SENSITIVITY.value)
        assert store.connection.execute("SELECT COUNT(*) FROM memory_records").fetchone() == (0,)
    finally:
        store.close()


def test_extraction_worker_rejects_sensitive_derived_record_metadata(
    store_path: Path, fictional_secrets
) -> None:
    clock = FixedClock()
    opened = SqliteMemoryStore.open(store_path, clock)
    assert isinstance(opened, Ok), opened
    store = opened.value
    owner_id = fictional_secrets.private_identifier
    try:
        exchange = Exchange(
            ExchangeId("exchange-normal"),
            SessionId("session-1"),
            AT,
            user_turn="I like ambient music",
            assistant_turn="Noted",
            completed=True,
            completed_at=AT,
        )
        assert store.append_exchange(exchange) == Ok(exchange.exchange_id)
        assert isinstance(
            store.enqueue_extraction(
                exchange.exchange_id, ExtractionJobId("job-1"), AT
            ),
            Ok,
        )
        source_id = SourceId("source-1")
        record = MemoryRecord(
            RecordId("record-1"),
            owner_id,
            "preference",
            MemoryVersionId("version-1"),
            source_id,
            SensitivityClass.NORMAL,
            TopicState("music", False, source_id, AT),
            AT,
            AT,
        )

        class Extractor:
            def extract(self, _loaded):
                return [record]

        gate = ConfiguredSensitivityGate()
        service = MemoryService(store, clock, extractor=Extractor(), sensitivity_gate=gate)
        worker = ExtractionWorker(
            store, service, clock, extractor=Extractor(), sensitivity_gate=gate
        )
        run = worker.run_once()
        assert isinstance(run, Ok), run
        assert run.value is not None
        assert run.value.failure_code is FailureCode.SENSITIVITY
        assert store.connection.execute("SELECT COUNT(*) FROM memory_records").fetchone() == (0,)
    finally:
        store.close()


def test_no_plaintext_secret_in_store_trace_export_or_logs(
    tmp_path: Path, fictional_secrets, capsys
) -> None:
    gate = ConfiguredSensitivityGate()
    secret = fictional_secrets.credential
    owner_id = fictional_secrets.private_identifier
    trace_path = tmp_path / "trace.sqlite3"
    loop, store, bus, model, _ = _rig(
        tmp_path, [text_reply("fictional reply")], gate=gate
    )
    try:
        events = _run(
            loop,
            f"password={secret} and owner {owner_id}",
            _manifest(loop._registry),  # noqa: SLF001
        )
        assert isinstance(events[-1], Completed)
        assert secret not in repr(model.requests[0])
        assert owner_id not in repr(model.requests[0])
    finally:
        bus.close()
        store.close()
    captured = capsys.readouterr()
    assert secret not in captured.out
    assert secret not in captured.err
    assert owner_id not in captured.out
    assert owner_id not in captured.err
    trace_bytes = trace_path.read_bytes()
    assert secret.encode() not in trace_bytes
    assert owner_id.encode() not in trace_bytes

    clock = FixedClock()
    memory_path = tmp_path / "memory.sqlite3"
    opened = SqliteMemoryStore.open(memory_path, clock)
    assert isinstance(opened, Ok), opened
    memory = opened.value
    service = MemoryService(memory, clock, sensitivity_gate=gate)
    try:
        rejected = service.complete_exchange(
            Exchange(
                ExchangeId("exchange-rejected"),
                SessionId("session-1"),
                AT,
                user_turn=f"password={secret}",
                assistant_turn="noted",
                completed=True,
                completed_at=AT,
            )
        )
        assert isinstance(rejected, Err)
        assert rejected.error.failure_code is FailureCode.SENSITIVITY
        normal = Exchange(
            ExchangeId("exchange-normal"),
            SessionId("session-1"),
            AT,
            user_turn="I like ambient music",
            assistant_turn="Noted",
            completed=True,
            completed_at=AT,
        )
        assert service.complete_exchange(normal) == Ok(normal.exchange_id)
        destination = tmp_path / "export.sqlite3"
        exported = service.export(destination)
        assert isinstance(exported, Ok), exported
        export_bytes = destination.read_bytes()
        assert secret.encode() not in export_bytes
        assert owner_id.encode() not in export_bytes
    finally:
        memory.close()
    memory_bytes = memory_path.read_bytes()
    assert secret.encode() not in memory_bytes
    assert owner_id.encode() not in memory_bytes
