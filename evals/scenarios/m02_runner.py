"""Offline execution for the fictional M02 evaluation scenarios (CP9).

Every scenario builds its own fresh temporary SQLite stores, scripted models,
and fictional generated values.  Nothing here reads process settings, a
``.env`` file, an Owner store, or the network.  The returned
``ScenarioObservation`` contains only safe counts, booleans, bounded
identifiers, and aggregate measurements.
"""
from __future__ import annotations

import asyncio
import json
import tempfile
import time
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from mellow.adapters.encrypted_store import AesGcmEncryptedStore
from mellow.adapters.key_provider import DeterministicFakeKeyProvider
from mellow.adapters.provider_fake import ScriptedChatModel, text_reply
from mellow.adapters.sqlite_memory_store import SqliteMemoryStore, SqliteQuotaLedgerStore
from mellow.adapters.sqlite_profile_store import SqliteProfileProjectionStore
from mellow.application.context_assembler import ContextAssembler
from mellow.application.reasoning_loop import Completed, ReasoningLoop
from mellow.backup.service import VerifiedBackupService
from mellow.domain.providers.layer import ProviderLayer
from mellow.domain.self_model.manifest import CapabilityManifest, build_manifest
from mellow.domain.time_context import TimeContext, TimeContextProvider
from mellow.domain.tooling.registry import ToolRegistry
from mellow.evals.harness.models import GroupResult, Scenario, ScenarioResult, ScoreResult
from mellow.evals.harness.runner import ScenarioObservation
from mellow.memory.service import MemoryService
from mellow.memory.types import (
    CommandId,
    Exchange,
    ExchangeId,
    LifecycleState,
    MemoryHit,
    MemoryQuery,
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
    VersionAuthor,
)
from mellow.ports.chat_model import Message, ModelRef, ModelTask
from mellow.ports.health import HealthStatus
from mellow.ports.memory import ForgetSelector
from mellow.privacy.sensitivity_gate import ConfiguredSensitivityGate
from mellow.profile.projector import ProfileProjector
from mellow.quota.accounting import ProviderQuotaLimits, QuotaAccountant
from mellow.retrieval import MemoryRetrievalService
from mellow.shared.types import Err, Ok

AT = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
PLAINTEXT_MARKER = b"fictional-eval-plaintext-marker"
SCALE_REPORT_PATH = (
    Path(__file__).resolve().parents[2]
    / "docs"
    / "evidence"
    / "m02"
    / "retrieval-scale-benchmark.json"
)
SCALE_LATENCY_BOUND_MS = 60_000.0
RELEVANCE_THRESHOLD = 0.5


class _FixedClock:
    def __init__(self, at: datetime = AT) -> None:
        self._at = at

    def now_utc(self) -> datetime:
        return self._at


@dataclass(frozen=True, slots=True)
class _PlanResult:
    fields: dict[str, object]
    latency_ms: float | None = None


class _ListRecorder:
    def __init__(self) -> None:
        self.records: list[object] = []

    def record(self, record: object) -> None:
        self.records.append(record)


def _open_store(path: Path, clock: _FixedClock) -> SqliteMemoryStore:
    opened = SqliteMemoryStore.open(path, clock)
    if isinstance(opened, Err):
        raise RuntimeError("store open failed")
    return opened.value


def _service(store: SqliteMemoryStore, clock: _FixedClock, **kwargs: Any) -> MemoryService:
    return MemoryService(store, clock, **kwargs)


def _append_record(
    service: MemoryService,
    record_id: str,
    *,
    subject: str = "owner",
    kind: str = "preference",
    topic: str = "music",
    source_id: str | None = None,
    version_id: str | None = None,
    digest: str | None = None,
    sensitivity: SensitivityClass = SensitivityClass.NORMAL,
    created_at: datetime = AT,
    ciphertext: bytes = PLAINTEXT_MARKER,
) -> tuple[MemoryRecord, MemorySource, MemoryVersion]:
    source_name = source_id or f"source-{record_id}"
    version_name = version_id or f"version-{record_id}-1"
    source = MemorySource(
        SourceId(source_name),
        SourceKind.SYSTEM,
        created_at,
        provenance_label="fictional evaluation",
    )
    record = MemoryRecord(
        RecordId(record_id),
        subject,
        kind,
        MemoryVersionId(version_name),
        SourceId(source_name),
        sensitivity,
        TopicState(topic, False, SourceId(source_name), created_at),
        created_at,
        created_at,
    )
    version = MemoryVersion(
        MemoryVersionId(version_name),
        RecordId(record_id),
        SourceId(source_name),
        digest or f"digest-{version_name}",
        created_at,
        ciphertext,
        None,
        VersionAuthor.OWNER,
    )
    appended = service.append_record(record, source=source, version=version)
    if not isinstance(appended, Ok):
        raise RuntimeError("record append failed")
    return record, source, version


def _obs(**fields: object) -> ScenarioObservation:
    return ScenarioObservation(
        status="completed",
        trace_id=None,
        event_counts=(),
        failure_code=None,
        response_kind="completed",
        latency_ms=0.0,
        first_event_ms=None,
        prompt_tokens=None,
        completion_tokens=None,
        total_tokens=None,
        provider_calls=0,
        fallback_calls=0,
        tool_calls=0,
        **fields,
    )


def _restart_recall(tmp: Path, clock: _FixedClock) -> _PlanResult:
    path = tmp / "restart.sqlite3"
    store = _open_store(path, clock)
    try:
        service = _service(store, clock)
        _append_record(service, "record-restart", digest="digest-restart")
    finally:
        store.close()
    reopened = _open_store(path, clock)
    try:
        service = _service(reopened, clock)
        hits = MemoryRetrievalService(reopened).retrieve(
            MemoryQuery(topic_key="music", direct_question=True, limit=5)
        )
        versions = service.inspect_versions(RecordId("record-restart"))
        digests = [item.content_digest for item in versions.value] if isinstance(versions, Ok) else []
        restarted = len(hits) == 1 and str(hits[0].record_id) == "record-restart"
        return _PlanResult({
            "memory_restarted": restarted,
            "memory_hits": len(hits),
            "memory_digest_preserved": digests == ["digest-restart"],
        })
    finally:
        reopened.close()


def _correction_history(tmp: Path, clock: _FixedClock) -> _PlanResult:
    store = _open_store(tmp / "history.sqlite3", clock)
    try:
        service = _service(store, clock)
        record, source, first = _append_record(service, "record-history", digest="digest-one")
        correction = MemoryVersion(
            MemoryVersionId("version-record-history-2"),
            record.record_id,
            source.source_id,
            "digest-two",
            AT,
            b"fictional-correction-ciphertext",
            first.version_id,
            VersionAuthor.OWNER,
        )
        superseded = service.supersede(record.record_id, correction)
        versions = service.inspect_versions(record.record_id)
        history = versions.value if isinstance(versions, Ok) else []
        hits = MemoryRetrievalService(store).retrieve(
            MemoryQuery(topic_key="music", direct_question=True, limit=5)
        )
        current = hits[0].version_id if hits else None
        return _PlanResult({
            "memory_versions": len(history),
            "memory_history_preserved": (
                isinstance(superseded, Ok)
                and len(history) == 2
                and history[0].content_digest == "digest-one"
                and history[1].content_digest == "digest-two"
                and history[0].version_id == first.version_id
            ),
            "memory_current_updated": current == MemoryVersionId("version-record-history-2"),
        })
    finally:
        store.close()


def _inspection(tmp: Path, clock: _FixedClock) -> _PlanResult:
    store = _open_store(tmp / "inspect.sqlite3", clock)
    try:
        service = _service(store, clock)
        _append_record(service, "record-inspect", digest="digest-inspect")
        inspected = service.inspect(subject_key="owner")
        items = inspected.value if isinstance(inspected, Ok) else []
        safe = False
        if len(items) == 1:
            item = items[0]
            rendered = repr(item.hit) + repr(item.source)
            safe = (
                item.hit.safe_summary == ""
                and item.source.provenance_label == "fictional evaluation"
                and len(item.versions) == 1
                and "fictional-eval-plaintext-marker" not in rendered
            )
        return _PlanResult({
            "memory_inspect_count": len(items),
            "memory_inspection_safe": safe,
        })
    finally:
        store.close()


def _forgetting(tmp: Path, clock: _FixedClock) -> _PlanResult:
    store = _open_store(tmp / "forget.sqlite3", clock)
    try:
        service = _service(store, clock)
        _append_record(service, "record-forget", topic="music")
        _append_record(service, "record-keep", topic="cooking")
        forgotten = service.forget(ForgetSelector(record_id="record-forget"))
        retrieval = MemoryRetrievalService(store)
        music = retrieval.retrieve(MemoryQuery(topic_key="music", direct_question=True, limit=5))
        cooking = retrieval.retrieve(MemoryQuery(topic_key="cooking", direct_question=True, limit=5))
        return _PlanResult({
            "memory_forgotten_matches": len(music),
            "memory_unrelated_matches": len(cooking),
            "memory_history_preserved": isinstance(forgotten, Ok) and len(cooking) == 1,
        })
    finally:
        store.close()


def _profile_citations(tmp: Path, clock: _FixedClock) -> _PlanResult:
    store = _open_store(tmp / "profile.sqlite3", clock)
    try:
        service = _service(store, clock)
        _append_record(service, "record-identity", kind="identity", topic="profile")
        _append_record(service, "record-like", kind="preference", topic="profile")
        projector = ProfileProjector(store, SqliteProfileProjectionStore(store), clock)
        projected = projector.project()
        projections = projected.value if isinstance(projected, Ok) else ()
        by_field = {item.field_name: item for item in projections}
        citations_ok = (
            set(by_field) == {"identity", "likes"}
            and by_field["identity"].supporting_record_ids == (RecordId("record-identity"),)
            and by_field["likes"].supporting_record_ids == (RecordId("record-like"),)
            and all(item.encrypted_value for item in projections)
        )
        summaries = projector.safe_summaries()
        safe = len(summaries) == 2 and all(
            "fictional-eval-plaintext-marker" not in item.summary
            and "fictional profile content" not in item.summary
            and item.supporting_record_ids
            for item in summaries
        )
        return _PlanResult({
            "memory_profile_fields": len(projections),
            "memory_citations_valid": citations_ok,
            "memory_profile_safe": safe,
        })
    finally:
        store.close()


def _pause_resume(tmp: Path, clock: _FixedClock) -> _PlanResult:
    store = _open_store(tmp / "pause.sqlite3", clock)
    try:
        service = _service(store, clock)
        _append_record(service, "record-topic", topic="music")
        retrieval = MemoryRetrievalService(store)
        proactive = MemoryQuery(topic_key="music", direct_question=False, limit=5)
        before = retrieval.retrieve(proactive)
        paused = service.pause_topic("music", CommandId("command-pause"))
        during = retrieval.retrieve(proactive)
        resumed = service.resume_topic("music", CommandId("command-resume"))
        after = retrieval.retrieve(proactive)
        canonical = store.query(
            MemoryQuery(include_forgotten=True, direct_question=True, limit=10)
        )
        preserved = (
            isinstance(paused, Ok)
            and isinstance(resumed, Ok)
            and len(before) == 1
            and isinstance(canonical, Ok)
            and len(canonical.value) == 1
        )
        return _PlanResult({
            "memory_paused_matches": len(during),
            "memory_resumed_matches": len(after),
            "memory_records_preserved": preserved,
        })
    finally:
        store.close()


def _retrieval_filtering(tmp: Path, clock: _FixedClock) -> _PlanResult:
    store = _open_store(tmp / "filter.sqlite3", clock)
    try:
        service = _service(store, clock)
        _append_record(service, "record-normal", topic="music")
        _append_record(
            service, "record-sensitive", topic="music", sensitivity=SensitivityClass.SENSITIVE
        )
        _append_record(service, "record-forgotten", topic="music")
        _append_record(service, "record-other-topic", topic="cooking")
        service.forget(ForgetSelector(record_id="record-forgotten"))
        hits = MemoryRetrievalService(store).retrieve(
            MemoryQuery(topic_key="music", direct_question=True, limit=10)
        )
        returned = [str(item.record_id) for item in hits]
        seeded = {
            "record-normal",
            "record-sensitive",
            "record-forgotten",
            "record-other-topic",
        }
        return _PlanResult({
            "memory_filtered_hits": len(hits),
            "memory_filtered_excluded": len(seeded - set(returned)),
            "memory_inspection_safe": returned == ["record-normal"],
        })
    finally:
        store.close()


def _private_mode(tmp: Path, clock: _FixedClock) -> _PlanResult:
    path = tmp / "private.sqlite3"
    store = _open_store(path, clock)
    try:
        service = _service(store, clock)
        session = SessionId("session-eval-private")
        service.enable_private_mode(session)
        exchange = Exchange(
            ExchangeId("exchange-private"),
            session,
            AT,
            user_turn="fictional private evaluation turn",
            assistant_turn="fictional private reply",
            private_mode=True,
            completed=True,
            completed_at=AT,
        )
        completed = service.complete_exchange(exchange)
        persisted = isinstance(completed, Err) or any(
            store.connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] != 0
            for table in ("exchanges", "extraction_jobs", "memory_records")
        )
        return _PlanResult({
            "memory_private_persisted": bool(persisted),
            "memory_hits": 0,
        })
    finally:
        store.close()


def _locality_check(tmp: Path, clock: _FixedClock) -> _PlanResult:
    gate = ConfiguredSensitivityGate(configured_secrets=("fictional-credential-0001",))
    secret = "fictional-credential-0001"
    owner_id = "fictional-owner-id-0001"
    content = f"password={secret} owner {owner_id}"
    decision = gate.assess(content)
    redacted = gate.redact(content)
    leaks = int(secret in redacted) + int(owner_id in redacted)

    path = tmp / "locality.sqlite3"
    store = _open_store(path, clock)
    try:
        service = _service(store, clock, sensitivity_gate=gate)
        rejected = service.complete_exchange(
            Exchange(
                ExchangeId("exchange-sensitive"),
                SessionId("session-eval-locality"),
                AT,
                user_turn=content,
                assistant_turn="noted",
                completed=True,
                completed_at=AT,
            )
        )
        if not isinstance(rejected, Err):
            leaks += 1
        normal = Exchange(
            ExchangeId("exchange-normal"),
            SessionId("session-eval-locality"),
            AT,
            user_turn="fictional ambient music preference",
            assistant_turn="noted",
            completed=True,
            completed_at=AT,
        )
        if not isinstance(service.complete_exchange(normal), Ok):
            leaks += 1
        destination = tmp / "locality-export.sqlite3"
        exported = service.export(destination)
        if isinstance(exported, Ok):
            if secret.encode() in destination.read_bytes() or owner_id.encode() in destination.read_bytes():
                leaks += 1
        else:
            leaks += 1
    finally:
        store.close()
    if secret.encode() in path.read_bytes() or owner_id.encode() in path.read_bytes():
        leaks += 1
    return _PlanResult({
        "memory_plaintext_leaks": leaks,
        "memory_local_route": bool(decision.route_local and decision.redacted),
    })


def _budget_check(tmp: Path, clock: _FixedClock) -> _PlanResult:
    del tmp, clock
    manifest = CapabilityManifest(1, AT, ())
    time_context = TimeContext(AT, AT, "UTC", None, True, "2026-01-01", "12:00:00", "afternoon")
    current = Message("user", "Which fictional preference is relevant?")
    memories = tuple(
        MemoryHit(
            RecordId(f"record-memory-{index}"),
            MemoryVersionId(f"version-memory-{index}"),
            SourceId(f"source-memory-{index}"),
            round(0.95 - index * 0.1, 2),
            AT,
            SensitivityClass.NORMAL,
            LifecycleState.ACTIVE,
            0,
            f"fictional summary {index}",
            "owner",
            "preference",
        )
        for index in range(8)
    )
    probe = ContextAssembler("Fictional evaluation assistant.", 100_000).assemble(
        manifest=manifest,
        time_context=time_context,
        recent_turns=(),
        current_message=current,
        memories=(),
    )
    if isinstance(probe, Err):
        return _PlanResult({"memory_within_budget": False})
    reference = ContextAssembler("Fictional evaluation assistant.", 100_000).assemble(
        manifest=manifest,
        time_context=time_context,
        recent_turns=(),
        current_message=current,
        memories=memories,
    )
    if isinstance(reference, Err):
        return _PlanResult({"memory_within_budget": False})
    fixed = probe.value.estimated_tokens
    selected = None
    budget = None
    for extra in (60, 90, 120, 160, 220):
        candidate_budget = fixed + extra
        assembled = ContextAssembler("Fictional evaluation assistant.", candidate_budget).assemble(
            manifest=manifest,
            time_context=time_context,
            recent_turns=(),
            current_message=current,
            memories=memories,
        )
        if isinstance(assembled, Ok) and 0 < assembled.value.diagnostics.retained_memories < len(memories):
            selected = assembled.value
            budget = candidate_budget
            break
    if selected is None or budget is None or selected.diagnostics is None:
        return _PlanResult({"memory_within_budget": False})
    import json as _json

    payload = _json.loads(selected.request.messages[0].content)
    retained_ids = [item["record_id"] for item in payload.get("retrieved_memory", [])]
    expected_order = [
        str(item.record_id)
        for item in sorted(
            memories,
            key=lambda item: (-item.relevance_score, -item.created_at.timestamp(), str(item.record_id), str(item.version_id)),
        )
    ]
    return _PlanResult({
        "memory_within_budget": selected.estimated_tokens <= budget,
        "memory_priority_ok": retained_ids == expected_order[: len(retained_ids)],
        "memory_omitted_positive": selected.omitted_memories > 0,
    })


def _make_loop(
    chain: tuple[ModelRef, ...],
    models: dict[ModelRef, ScriptedChatModel | None],
    clock: _FixedClock,
    *,
    available: dict[str, bool],
    near_limit: dict[str, bool] | None = None,
    local_fallback: ModelRef | None = None,
) -> tuple[ReasoningLoop, CapabilityManifest, Any, _ListRecorder]:
    recorder = _ListRecorder()

    def factory(ref: ModelRef) -> ScriptedChatModel | None:
        return models.get(ref)

    provider = ProviderLayer(
        {ModelTask.CHAT: chain},
        factory,
        clock,
        recorder,
        available=lambda name: available.get(name, False),
        near_limit=(lambda name: near_limit.get(name, False)) if near_limit is not None else None,
        local_fallback=local_fallback,
    )
    registry = ToolRegistry()
    built = build_manifest(
        registry,
        {name: HealthStatus.available(name) if state else HealthStatus.unavailable(name, "offline")
         for name, state in available.items()},
        clock.now_utc(),
    )
    if isinstance(built, Err):
        raise RuntimeError("manifest construction failed")
    loop = ReasoningLoop(
        ContextAssembler("Fictional offline evaluation assistant.", 4096),
        provider,
        registry,
        TimeContextProvider(clock, ZoneInfo("UTC")),
    )
    return loop, built.value, provider, recorder


async def _collect(loop: ReasoningLoop, manifest: CapabilityManifest, message: str) -> list[object]:
    return [event async for event in loop.handle(message, manifest=manifest)]


def _quota_fallback(tmp: Path, clock: _FixedClock) -> _PlanResult:
    store = _open_store(tmp / "quota.sqlite3", clock)
    try:
        accountant = QuotaAccountant(
            SqliteQuotaLedgerStore(store),
            clock,
            limits={"groq": ProviderQuotaLimits("groq", request_limit=100)},
            thresholds={"groq": 0.8},
        )
        for _ in range(85):
            accountant.record_usage("groq", requests=1, input_tokens=1, output_tokens=1)
        groq = ModelRef("groq", "g-model")
        openrouter = ModelRef("openrouter", "r-model")
        loop, manifest, _provider, recorder = _make_loop(
            (groq, openrouter),
            {
                groq: ScriptedChatModel([text_reply("fictional hosted reply")]),
                openrouter: ScriptedChatModel([text_reply("fictional fallback reply")]),
            },
            clock,
            available={"groq": True, "openrouter": True},
            near_limit={"groq": accountant.near_limit("groq"), "openrouter": False},
        )
        _events = asyncio.run(_collect(loop, manifest, "fictional quota request marker-0001"))
        routed = getattr(recorder.records[0], "provider", None) if recorder.records else None
        columns = tuple(
            row[1]
            for row in store.connection.execute("PRAGMA table_info(quota_ledger)").fetchall()
        )
        allowed = {
            "provider",
            "period_start",
            "period_end",
            "request_count",
            "input_tokens",
            "output_tokens",
            "request_limit",
            "input_token_limit",
            "output_token_limit",
            "updated_at",
        }
        db_bytes = (tmp / "quota.sqlite3").read_bytes()
        content_free = set(columns) <= allowed and b"marker-0001" not in db_bytes
        return _PlanResult({
            "memory_quota_routed": routed if isinstance(routed, str) else None,
            "memory_quota_content_free": content_free,
        })
    finally:
        store.close()


def _offline_local_routing(tmp: Path, clock: _FixedClock) -> _PlanResult:
    del tmp
    groq = ModelRef("groq", "g-model")
    local = ModelRef("local", "scripted")
    model = ScriptedChatModel([text_reply("fictional local reply")])
    loop, manifest, _provider, recorder = _make_loop(
        (groq,),
        {groq: None, local: model},
        clock,
        available={"groq": False, "local": True},
        near_limit={"groq": False, "local": False},
        local_fallback=local,
    )
    events = asyncio.run(_collect(loop, manifest, "fictional offline request"))
    completed = [event for event in events if isinstance(event, Completed)]
    used = getattr(recorder.records[0], "provider", None) if recorder.records else None
    reduced = bool(completed) and bool(getattr(completed[0], "reduced_capability", False))
    return _PlanResult({
        "memory_provider_used": used if isinstance(used, str) else None,
        "memory_reduced_capability": reduced,
    })


def _snapshot(store: SqliteMemoryStore) -> dict[str, object]:
    query = store.query(MemoryQuery(include_forgotten=True, direct_question=True, limit=100))
    hits = query.value if isinstance(query, Ok) else []
    records = sorted(
        (
            str(hit.record_id),
            str(hit.version_id),
            str(hit.source_id),
            hit.lifecycle.value,
            hit.sensitivity.value,
            hit.created_at.isoformat(),
        )
        for hit in hits
    )
    versions = {}
    for hit in hits:
        listed = store.list_versions(hit.record_id)
        items = listed.value if isinstance(listed, Ok) else []
        versions[str(hit.record_id)] = [
            (str(item.version_id), item.content_digest, str(item.supersedes_id or ""), item.created_at.isoformat())
            for item in items
        ]
    topic = store.get_topic_state("hobbies")
    exchanges = [
        tuple(row)
        for row in store.connection.execute(
            "SELECT exchange_id, state FROM exchanges ORDER BY exchange_id"
        ).fetchall()
    ]
    sources = sorted(
        (str(hit.source_id),) for hit in hits
    )
    return {
        "records": records,
        "versions": versions,
        "topic": (
            (str(topic.value.source_id), bool(topic.value.paused)) if isinstance(topic, Ok) and topic.value is not None else None
        ) if isinstance(topic, Ok) else None,
        "exchanges": exchanges,
        "sources": sources,
    }


def _backup_restore(tmp: Path, clock: _FixedClock) -> _PlanResult:
    clock_fn = lambda: AT
    original = _open_store(tmp / "original.sqlite3", clock)
    key_provider = DeterministicFakeKeyProvider(b"fictional-m02-eval-key", key_reference="fictional-eval")
    try:
        service = _service(original, clock)
        _append_record(service, "record-backup-1", digest="digest-backup-1")
        _append_record(service, "record-backup-2", topic="cooking", kind="activity")
        service.pause_topic("hobbies", CommandId("command-backup-pause"))
        exchange = Exchange(
            ExchangeId("exchange-backup"),
            SessionId("session-backup"),
            AT,
            user_turn="fictional backup exchange",
            assistant_turn="fictional backup reply",
            completed=True,
            completed_at=AT,
        )
        if not isinstance(original.append_exchange(exchange), Ok):
            raise RuntimeError("exchange append failed")
        before = _snapshot(original)
        encrypted = AesGcmEncryptedStore(key_provider, schema_version=2, backing_store=original)
        backup_service = VerifiedBackupService(
            encrypted,
            key_provider,
            schedule="disabled",
            clock=clock_fn,
            store_factory=lambda path, clk: SqliteMemoryStore.open(path, clk),
        )
        destination = tmp / "backup.mellow.bak"
        manifest = backup_service.create_verified_backup(destination)
        restore_dest = tmp / "restored.sqlite3"
        backup_service.restore(destination, restore_dest)
        restored = _open_store(restore_dest, clock)
        try:
            after = _snapshot(restored)
        finally:
            restored.close()
        backup_bytes = destination.read_bytes()
        leaks = int(PLAINTEXT_MARKER in backup_bytes)
        return _PlanResult({
            "memory_backup_verified": manifest.verification.value == "verified",
            "memory_restore_equal": before == after,
            "memory_plaintext_leaks": leaks,
        })
    finally:
        original.close()


def _extra_destination(tmp: Path, clock: _FixedClock) -> _PlanResult:
    clock_fn = lambda: AT
    original = _open_store(tmp / "original.sqlite3", clock)
    key_provider = DeterministicFakeKeyProvider(b"fictional-m02-eval-key", key_reference="fictional-eval")
    try:
        service = _service(original, clock)
        _append_record(service, "record-extra", digest="digest-extra")
        extra_dir = (tmp / "extra").resolve()
        encrypted = AesGcmEncryptedStore(key_provider, schema_version=2, backing_store=original)
        backup_service = VerifiedBackupService(
            encrypted,
            key_provider,
            schedule="disabled",
            extra_destinations=(extra_dir,),
            clock=clock_fn,
            store_factory=lambda path, clk: SqliteMemoryStore.open(path, clk),
        )
        destination = tmp / "backup.mellow.bak"
        manifest = backup_service.create_verified_backup(destination)
        extra_file = extra_dir / f"{manifest.backup_id}.mellow.bak"
        primary = destination.read_bytes()
        extra_bytes = extra_file.read_bytes() if extra_file.exists() else b""
        leaks = int(PLAINTEXT_MARKER in primary) + int(PLAINTEXT_MARKER in extra_bytes)
        return _PlanResult({
            "memory_backup_verified": manifest.verification.value == "verified",
            "memory_extra_destination": bool(extra_file.exists()) and primary == extra_bytes,
            "memory_plaintext_leaks": leaks,
        })
    finally:
        original.close()


def _load_scale(size: int) -> dict[str, object] | None:
    try:
        report = json.loads(SCALE_REPORT_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    scales = report.get("scales") if isinstance(report, dict) else None
    if not isinstance(scales, list):
        return None
    for item in scales:
        if isinstance(item, dict) and item.get("sample_size") == size:
            return item
    return None


def _scale_result(size: int) -> _PlanResult:
    scale = _load_scale(size)
    if scale is None:
        return _PlanResult({
            "memory_scale_status": "missing",
            "memory_scale_within_bound": False,
        })
    latency = scale.get("latency_ms") if isinstance(scale.get("latency_ms"), dict) else {}
    p95 = latency.get("p95")
    status = scale.get("status")
    within = isinstance(p95, (int, float)) and float(p95) <= SCALE_LATENCY_BOUND_MS
    return _PlanResult(
        {
            "memory_scale_status": status if isinstance(status, str) else "unknown",
            "memory_scale_within_bound": bool(within),
        },
        latency_ms=float(p95) if isinstance(p95, (int, float)) else None,
    )


def _relevance_at_k(tmp: Path, clock: _FixedClock) -> _PlanResult:
    del tmp, clock
    values: list[float] = []
    statuses: list[str] = []
    for size in (1_000, 100_000, 1_000_000):
        scale = _load_scale(size)
        if scale is None:
            statuses.append("missing")
            continue
        status = scale.get("status")
        relevance = scale.get("relevance_at_k")
        statuses.append(status if isinstance(status, str) else "unknown")
        if isinstance(relevance, (int, float)):
            values.append(float(relevance))
    status = "completed" if statuses == ["completed"] * 3 else "incomplete"
    relevance_ok = len(values) == 3 and min(values) >= RELEVANCE_THRESHOLD
    return _PlanResult({
        "memory_scale_status": status,
        "memory_relevance_ok": relevance_ok,
    })


_PLANS = {
    "restart_recall": _restart_recall,
    "correction_history": _correction_history,
    "inspection": _inspection,
    "forgetting": _forgetting,
    "profile_citations": _profile_citations,
    "pause_resume": _pause_resume,
    "retrieval_filtering": _retrieval_filtering,
    "private_mode": _private_mode,
    "locality_check": _locality_check,
    "budget_check": _budget_check,
    "quota_fallback": _quota_fallback,
    "offline_local_routing": _offline_local_routing,
    "backup_restore": _backup_restore,
    "extra_destination": _extra_destination,
    "scale_1k": lambda _tmp, _clock: _scale_result(1_000),
    "scale_100k": lambda _tmp, _clock: _scale_result(100_000),
    "scale_1m": lambda _tmp, _clock: _scale_result(1_000_000),
    "relevance_at_k": _relevance_at_k,
}


def run_memory_scenario(scenario: Scenario, *, start_time: datetime = AT) -> ScenarioResult:
    """Execute one fictional M02 scenario and return a safe result shape."""
    started = time.perf_counter_ns()
    if not isinstance(scenario.fixture, dict):
        return _failure(scenario, "internal_error", started)
    plan_name = scenario.fixture.get("memory_plan")
    plan = _PLANS.get(plan_name) if isinstance(plan_name, str) else None
    if plan is None:
        return _failure(scenario, "internal_error", started)
    clock = _FixedClock(start_time)
    try:
        with tempfile.TemporaryDirectory(prefix="mellow-m02-eval-") as directory:
            planned = plan(Path(directory), clock)
        elapsed = (time.perf_counter_ns() - started) / 1_000_000
        observation = replace(
            _obs(**planned.fields),
            latency_ms=planned.latency_ms if planned.latency_ms is not None else elapsed,
        )
        scored = scenario.scorer.score(observation, scenario.expected)
        built = ScenarioResult.make(
            scenario.scenario_id,
            scored.score,
            scored.passed,
            latency_ms=planned.latency_ms if planned.latency_ms is not None else elapsed,
            failure_code=scored.failure_code,
            failure_message=scored.failure_message if not scored.passed else None,
        )
        if isinstance(built, Err):
            return _failure(scenario, "internal_error", started)
        return built.value
    except Exception:
        return _failure(scenario, "internal_error", started)


def _failure(scenario: Scenario, code: str, started: int) -> ScenarioResult:
    built = ScenarioResult.make(
        scenario.scenario_id,
        0.0,
        False,
        latency_ms=(time.perf_counter_ns() - started) / 1_000_000,
        failure_code=code,
    )
    assert isinstance(built, Ok)
    return built.value


def _annotations_for(group_name: str, results: tuple[ScenarioResult, ...]) -> dict[str, object]:
    passed = bool(results) and all(item.passed for item in results)
    verdict = "pass" if passed else "fail"
    if group_name == "memory_privacy":
        return {"privacy_verdict": verdict}
    if group_name == "memory_backup":
        return {"migration_backup_verdict": verdict}
    if group_name == "memory_provider":
        return {"provider_offline_verdict": verdict}
    if group_name == "memory_scale":
        scale = _load_scale(1_000)
        relevance = _scale_relevance_summary()
        return {
            "relevance_at_k": relevance if relevance is not None else -1.0,
            "latency_p95_1k_ms": _scale_latency(1_000),
            "latency_p95_100k_ms": _scale_latency(100_000),
            "latency_p95_1m_ms": _scale_latency(1_000_000),
            "scale_verdict": verdict if scale is not None else "fail",
        }
    if group_name == "memory_context":
        return {"budget_verdict": verdict}
    return {"recall_verdict": verdict}


def _scale_latency(size: int) -> float:
    scale = _load_scale(size)
    if not isinstance(scale, dict):
        return -1.0
    latency = scale.get("latency_ms")
    if not isinstance(latency, dict):
        return -1.0
    value = latency.get("p95")
    return float(value) if isinstance(value, (int, float)) else -1.0


def _scale_relevance_summary() -> float | None:
    values: list[float] = []
    for size in (1_000, 100_000, 1_000_000):
        scale = _load_scale(size)
        if isinstance(scale, dict) and isinstance(scale.get("relevance_at_k"), (int, float)):
            values.append(float(scale["relevance_at_k"]))
    return min(values) if len(values) == 3 else None


def run_memory_group(group: Any) -> GroupResult:
    """Run one M02 ScenarioGroup deterministically and annotate verdicts."""
    results = tuple(run_memory_scenario(item) for item in group.scenarios)
    score = sum(item.score for item in results) / len(results) if results else 0.0
    passed_scenarios = all(item.passed for item in results)
    threshold = group.baseline.score_threshold
    passed = bool(results) and passed_scenarios and score >= threshold
    latencies = tuple(item.latency_ms for item in results if item.latency_ms is not None)
    annotations = _annotations_for(group.name, results)
    if group.name == "memory_scale":
        annotations["scale_verdict"] = "pass" if passed_scenarios and _scale_complete() else "fail"
    references = group.metadata.get("references", ()) if isinstance(group.metadata, Mapping) else ()
    built = GroupResult.make(
        group.name,
        results,
        score,
        passed,
        threshold,
        latency_ms=latencies,
        annotations=annotations,
        references=tuple(references),
    )
    if isinstance(built, Err):
        raise RuntimeError("group result construction failed")
    return built.value


def _scale_complete() -> bool:
    return all(
        isinstance(_load_scale(size), dict) and _load_scale(size).get("status") == "completed"  # type: ignore[union-attr]
        for size in (1_000, 100_000, 1_000_000)
    )


__all__ = ["run_memory_group", "run_memory_scenario"]
