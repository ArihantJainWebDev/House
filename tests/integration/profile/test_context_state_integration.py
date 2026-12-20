"""M02 profile/topic integration through the M01 reasoning loop."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from mellow.adapters.provider_fake import ScriptedChatModel, text_reply, tool_call_reply
from mellow.adapters.sqlite_memory_store import SqliteMemoryStore
from mellow.application.context_assembler import ContextAssembler, estimate_message_tokens
from mellow.application.reasoning_loop import Completed, ReasoningLoop
from mellow.domain.providers.layer import ProviderLayer
from mellow.domain.self_model.manifest import build_manifest
from mellow.domain.time_context import TimeContextProvider
from mellow.domain.tooling.registry import ToolRegistry
from mellow.memory.service import MemoryService
from mellow.memory.types import (
    CommandId,
    MemoryHit,
    MemoryRecord,
    MemorySource,
    MemoryVersion,
    MemoryVersionId,
    RecordId,
    SensitivityClass,
    SourceId,
    SourceKind,
    TopicState,
    VersionAuthor,
)
from mellow.ports.chat_model import Completed as ModelCompleted
from mellow.ports.chat_model import Message, ModelRef, ModelRequest, ModelTask, TextDelta
from mellow.ports.health import HealthStatus
from mellow.ports.memory import ForgetSelector
from mellow.ports.privacy import SensitivityDecision
from mellow.ports.tool import PermissionCategory, ToolContext, ToolResult
from mellow.profile.projector import SafeProfileSummary
from mellow.retrieval import MemoryRetrievalService
from mellow.shared.types import Ok

AT = datetime(2026, 1, 2, 14, 3, 4, tzinfo=UTC)


class FixedClock:
    def now_utc(self) -> datetime:
        return AT


class InspectingModel:
    provider = "local"
    model = "inspecting"

    def __init__(self) -> None:
        self.requests: list[ModelRequest] = []

    def stream(self, request: ModelRequest):
        self.requests.append(request)

        async def events():
            yield TextDelta("ack")
            yield ModelCompleted("stop")

        return events()


class StatusTool:
    name = "status"
    description = "Return a fictional status"
    permission = PermissionCategory.NONE
    schema = {"type": "object", "additionalProperties": False}

    async def invoke(self, _args: dict[str, object], _context: ToolContext) -> ToolResult:
        return ToolResult.ok({"status": "fictional-ok"})


def _store(path: Path):
    opened = SqliteMemoryStore.open(path, FixedClock())
    assert isinstance(opened, Ok), opened
    return opened.value


def _record(
    store,
    record_id: str,
    topic: str,
    *,
    sensitivity: SensitivityClass = SensitivityClass.NORMAL,
    summary: str = "",
) -> MemoryHit:
    source_id = SourceId(f"source-{record_id}")
    version_id = MemoryVersionId(f"version-{record_id}")
    source = MemorySource(source_id, SourceKind.SYSTEM, AT, provenance_label="integration fixture")
    record = MemoryRecord(
        RecordId(record_id), "owner", "preference", version_id, source_id, sensitivity,
        TopicState(topic, False, source_id, AT), AT, AT,
    )
    version = MemoryVersion(
        version_id, record.record_id, source_id, f"digest-{record_id}", AT,
        b"encrypted integration fixture", author=VersionAuthor.SYSTEM,
    )
    assert store.append_record(record, source=source, version=version) == Ok(record.record_id)
    return MemoryHit(
        record.record_id, version_id, source_id, 1.0, AT, sensitivity,
        safe_summary=summary, subject_key="owner", record_kind="preference",
    )


def _rig(store, *, budget: int = 800, profile=()):
    model = InspectingModel()
    ref = ModelRef("local", "inspecting")
    provider = ProviderLayer({ModelTask.CHAT: (ref,)}, lambda _ref: model, FixedClock(), _Recorder())
    manifest = build_manifest(ToolRegistry(), {}, AT)
    assert isinstance(manifest, Ok), manifest
    loop = ReasoningLoop(
        ContextAssembler("fictional integration assistant", budget),
        provider,
        ToolRegistry(),
        TimeContextProvider(FixedClock(), ZoneInfo("UTC")),
        retrieval_service=MemoryRetrievalService(store),
        profile_provider=lambda: profile,
    )
    return loop, manifest.value, model


class _Recorder:
    def record(self, _record) -> None:
        pass


def _run(loop, manifest, *, state=None, direct_topic=False, topic_key=None):
    async def invoke():
        return [
            event
            async for event in loop.handle(
                "tell me about the topic",
                manifest=manifest,
                state=state,
                direct_topic=direct_topic,
                topic_key=topic_key,
            )
        ]

    return asyncio.run(invoke())


def _system(model: InspectingModel) -> str:
    return model.requests[-1].messages[0].content


def test_profile_is_in_every_reply_context_and_cites_supporting_records(store_path: Path) -> None:
    store = _store(store_path)
    try:
        profile = (SafeProfileSummary("likes", (RecordId("profile-like"),), "likes: tea"),)
        loop, manifest, model = _rig(store, profile=profile)
        assert isinstance(_run(loop, manifest)[-1], Completed)
        system = _system(model)
        assert '"profile"' in system
        assert '"field":"likes"' in system
        assert "profile-like" in system
        assert "likes: tea" in system
    finally:
        store.close()


def test_paused_topics_are_filtered_but_direct_topic_mode_overrides_pause(store_path: Path) -> None:
    store = _store(store_path)
    try:
        _record(store, "music", "music", summary="fictional music memory")
        service = MemoryService(store, FixedClock())
        assert isinstance(service.pause_topic("music", CommandId("pause-integration")), Ok)
        loop, manifest, model = _rig(store)

        _run(loop, manifest, topic_key="music")
        assert "fictional music memory" not in _system(model)
        _run(loop, manifest, direct_topic=True, topic_key="music")
        assert '"record_id":"music"' in _system(model)
    finally:
        store.close()


def test_direct_topic_mode_still_excludes_forgotten_and_sensitive_records(store_path: Path) -> None:
    store = _store(store_path)
    try:
        _record(store, "forgotten", "music", summary="forgotten memory")
        _record(store, "secret", "music", sensitivity=SensitivityClass.SENSITIVE, summary="secret memory")
        assert isinstance(store.forget(ForgetSelector(record_id="forgotten")), Ok)
        loop, manifest, model = _rig(store)
        _run(loop, manifest, direct_topic=True, topic_key="music")
        system = _system(model)
        assert "forgotten memory" not in system
        assert "secret memory" not in system
    finally:
        store.close()


def test_context_budget_keeps_profile_and_highest_relevance_memory(store_path: Path) -> None:
    store = _store(store_path)
    try:
        high = _record(store, "high", "music", summary="high relevance memory")
        low = _record(store, "low", "music", summary="low relevance memory")
        del low
        # The real store returns metadata; this focused fake retrieval result
        # keeps the assertion about deterministic ranking at the loop boundary.
        high_summary = "high relevance memory " * 10
        low_summary = "low relevance memory " * 10

        class RankedRetrieval:
            def retrieve(self, _query):
                return [
                    MemoryHit(high.record_id, high.version_id, high.source_id, 10.0, AT, high.sensitivity, safe_summary=high_summary),
                    MemoryHit(RecordId("low"), MemoryVersionId("version-low"), SourceId("source-low"), 1.0, AT, SensitivityClass.NORMAL, safe_summary=low_summary),
                ]

        model = InspectingModel()
        ref = ModelRef("local", "inspecting")
        provider = ProviderLayer({ModelTask.CHAT: (ref,)}, lambda _ref: model, FixedClock(), _Recorder())
        manifest = build_manifest(ToolRegistry(), {}, AT)
        assert isinstance(manifest, Ok)
        loop = ReasoningLoop(
            ContextAssembler("fictional integration assistant", 220), provider, ToolRegistry(),
            TimeContextProvider(FixedClock(), ZoneInfo("UTC")), retrieval_service=RankedRetrieval(),
            profile_provider=lambda: (SafeProfileSummary("likes", (RecordId("profile"),), "likes: tea"),),
        )
        _run(loop, manifest.value, direct_topic=True, topic_key="music")
        request = model.requests[-1]
        assert sum(estimate_message_tokens(message) for message in request.messages) <= 220
        assert "likes: tea" in request.messages[0].content
        assert high_summary in request.messages[0].content
        assert low_summary not in request.messages[0].content
    finally:
        store.close()


def test_session_state_does_not_cross_contaminate_profile_memory_context(store_path: Path) -> None:
    store = _store(store_path)
    try:
        from mellow.application.session import ConversationState

        loop, manifest, model = _rig(store)
        first = ConversationState()
        second = ConversationState()
        _run(loop, manifest, state=first)
        _run(loop, manifest, state=second)
        assert first.snapshot() and second.snapshot()
        assert len(model.requests[-1].messages) == 2
        assert all("tell me about the topic" not in message.content for message in model.requests[-1].messages[:-1])
    finally:
        store.close()


def test_sensitive_request_is_blocked_before_inspecting_hosted_model(store_path: Path) -> None:
    store = _store(store_path)
    try:
        class Gate:
            def assess(self, content: str):
                return SensitivityDecision(SensitivityClass.SENSITIVE, True, False, "fictional-secret")

        model = InspectingModel()
        ref = ModelRef("local", "inspecting")
        provider = ProviderLayer({ModelTask.CHAT: (ref,)}, lambda _ref: model, FixedClock(), _Recorder())
        manifest = build_manifest(ToolRegistry(), {}, AT)
        assert isinstance(manifest, Ok)
        loop = ReasoningLoop(
            ContextAssembler("fictional integration assistant", 800), provider, ToolRegistry(),
            TimeContextProvider(FixedClock(), ZoneInfo("UTC")), sensitivity_gate=Gate(),
        )
        events = _run(loop, manifest.value)
        assert events[-1].code == "sensitivity_local_required"
        assert model.requests == []
    finally:
        store.close()


def test_profile_is_retained_in_every_reassembled_reply_context(store_path: Path) -> None:
    """Every model request in one tool-calling reply carries the current profile."""
    store = _store(store_path)
    try:
        registry = ToolRegistry()
        registry.register(StatusTool())
        manifest = build_manifest(
            registry,
            {"status": HealthStatus.available("status")},
            AT,
        )
        assert isinstance(manifest, Ok)
        model = ScriptedChatModel([
            tool_call_reply("status-1", "status", "{}"),
            text_reply("done"),
        ])
        provider = ProviderLayer(
            {ModelTask.CHAT: (ModelRef("local", "scripted"),)},
            lambda _ref: model,
            FixedClock(),
            _Recorder(),
        )
        profile = (SafeProfileSummary("likes", (RecordId("profile-like"),), "likes: tea"),)
        loop = ReasoningLoop(
            ContextAssembler("fictional integration assistant", 800),
            provider,
            registry,
            TimeContextProvider(FixedClock(), ZoneInfo("UTC")),
            profile_provider=lambda: profile,
        )

        async def invoke():
            return [event async for event in loop.handle("question", manifest=manifest.value)]

        events = asyncio.run(invoke())

        assert isinstance(events[-1], Completed)
        assert len(model.requests) == 2
        for request in model.requests:
            system = request.messages[0].content
            assert '"field":"likes"' in system
            assert "profile-like" in system
            assert "likes: tea" in system
    finally:
        store.close()
