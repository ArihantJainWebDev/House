"""Explicit construction of the Mellow Core Service.

This module contains no import-time configuration or I/O.  ``build_core`` is
used by tests and development callers with injected settings; the ASGI factory
loads process settings only when Uvicorn calls it.
"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

from mellow.adapters.encrypted_store import AesGcmEncryptedStore
from mellow.adapters.http_model import HttpChatModel, default_base_url
from mellow.adapters.key_provider import WindowsDpapiKeyProvider, DeterministicFakeKeyProvider
from mellow.adapters.provider_fake import ScriptedChatModel, text_reply
from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.adapters.sqlite_memory_store import SqliteMemoryStore, SqliteQuotaLedgerStore
from mellow.adapters.sqlite_profile_store import SqliteProfileProjectionStore
from mellow.adapters.system_clock import SystemClock
from mellow.application.context_assembler import ContextAssembler
from mellow.application.queries import QueryContext, get_capability_manifest, get_health_report
from mellow.application.reasoning_loop import ReasoningLoop
from mellow.application.session import ConversationState
from mellow.domain.health.monitor import HealthMonitor
from mellow.domain.providers.layer import ProviderLayer
from mellow.domain.self_model.manifest import CapabilityManifest, build_manifest
from mellow.domain.time_context import TimeContextProvider
from mellow.domain.tooling.registry import ToolRegistry
from mellow.domain.trace.bus import TraceBus
from mellow.domain.trace.emitter import ContextTraceRecorder, TraceEmitter
from mellow.domain.trace.redaction import Redactor
from mellow.features.capability_status import register as register_capability_status
from mellow.features.memory_controls import register as register_memory_controls
from mellow.features.screen_stub import register as register_screen_stub
from mellow.interfaces.api.app import create_app as create_api_app
from mellow.backup.service import VerifiedBackupService
from mellow.memory.service import MemoryService
from mellow.privacy.sensitivity_gate import (
    ConfiguredSensitivityGate,
    SensitivityCategoryError,
)
from mellow.profile.projector import ProfileProjector
from mellow.quota.accounting import QuotaAccountant, ProviderQuotaLimits
from mellow.retrieval import MemoryRetrievalService
from mellow.ports.chat_model import ModelRef, ModelTask
from mellow.ports.health import HealthCheck, HealthStatus
from mellow.shared.errors import ConfigurationError, MellowError
from mellow.shared.types import Err, Ok, Result
from mellow.bootstrap.settings import Settings


class _ProviderHealth:
    def __init__(self, name: str, available: bool) -> None:
        self.name = name
        self._available = available

    async def check(self) -> HealthStatus:
        return HealthStatus.available(self.name) if self._available else HealthStatus.unavailable(self.name, "not_configured")


@dataclass(slots=True)
class CoreApplication:
    """All owned Core Service resources and the authenticated ASGI app."""

    app: Any
    reasoning_loop: ReasoningLoop
    registry: ToolRegistry
    health_monitor: HealthMonitor
    query_context: QueryContext
    manifest: CapabilityManifest
    trace_store: SqliteTraceStore
    memory_store: SqliteMemoryStore
    trace_bus: TraceBus
    trace_emitter: TraceEmitter
    provider: Any
    sessions: dict[str, ConversationState]
    memory_service: Any = None
    backup_service: Any = None
    self_model: Any = None
    learning_engine: Any = None

    def close(self) -> None:
        self.sessions.clear()
        self.trace_bus.close()
        self.trace_store.close()
        self.memory_store.close()
        if self.backup_service is not None:
            self.backup_service.cancel_scheduled_backups()
        close = getattr(self.provider, "aclose", None)
        # HttpChatModel clients are closed by the process shutdown boundary;
        # this synchronous method intentionally does not run an event loop.
        del close


def _model_factory(settings: Settings, scripted: ScriptedChatModel | None) -> Callable[[ModelRef], Any | None]:
    keys = {
        "groq": settings.groq_api_key,
        "openrouter": settings.openrouter_api_key,
        "nvidia": settings.nvidia_api_key,
    }

    def make(ref: ModelRef) -> Any | None:
        if scripted is not None:
            return scripted
        if ref.provider == "local":
            if not settings.local_base_url:
                return None
            return HttpChatModel(ref.provider, ref.model, settings.local_base_url)
        key = keys.get(ref.provider)
        base = default_base_url(ref.provider)
        if key is None or base is None:
            return None
        return HttpChatModel(ref.provider, ref.model, base, key.reveal())

    return make


def build_core(
    settings: Settings,
    *,
    store_path: Path,
    token: str,
    scripted_provider: ScriptedChatModel | None = None,
    provider_mode: str = "production",
    clock: Any | None = None,
) -> Result[CoreApplication, MellowError]:
    """Build one real Core Service from injected settings and resources.

    ``provider_mode='scripted'`` is an explicit offline/development mode.  It
    is never selected by default and never masks missing production providers.
    """
    if not isinstance(settings, Settings):
        return Err(ConfigurationError("settings are invalid", code="settings_invalid"))
    if not isinstance(token, str) or not token:
        return Err(ConfigurationError("launch token is invalid", code="token_invalid"))
    if provider_mode not in {"production", "scripted"}:
        return Err(ConfigurationError("provider mode is invalid", code="provider_mode_invalid"))
    if provider_mode == "scripted" and scripted_provider is None:
        scripted_provider = ScriptedChatModel(
            [text_reply("[scripted demo] I received your message and traced the request.")],
            repeat_last=True,
        )
    if provider_mode == "production" and not settings.chat_models:
        return Err(ConfigurationError("no chat provider is configured; set MELLOW_CHAT_MODELS", code="no_chat_provider"))
    if provider_mode == "scripted" and not settings.chat_models:
        chat_chain = (ModelRef("local", "scripted"),)
    else:
        chat_chain = tuple(ModelRef(ref.provider, ref.model) for ref in settings.chat_models)
    if not chat_chain:
        return Err(ConfigurationError("no chat provider is configured; set MELLOW_CHAT_MODELS", code="no_chat_provider"))

    now = clock or SystemClock()
    registry = ToolRegistry()
    register_capability_status(registry)
    register_screen_stub(registry)
    scripted = scripted_provider if provider_mode == "scripted" else None
    factory = _model_factory(settings, scripted)
    keys = {
        "groq": settings.groq_api_key,
        "openrouter": settings.openrouter_api_key,
        "nvidia": settings.nvidia_api_key,
    }
    try:
        sensitivity_gate = ConfiguredSensitivityGate(
            settings.sensitivity_categories,
            configured_secrets=tuple(
                secret.reveal() for secret in keys.values() if secret is not None
            ),
        )
    except SensitivityCategoryError:
        return Err(
            ConfigurationError(
                "sensitivity categories are invalid",
                code="sensitivity_categories_invalid",
            )
        )
    provider_checks: list[HealthCheck] = []
    for provider in sorted({ref.provider for ref in chat_chain}):
        available = provider_mode == "scripted" or (
            provider == "local" and settings.local_base_url is not None
        ) or (provider != "local" and keys.get(provider) is not None)
        provider_checks.append(_ProviderHealth(provider, available))

    # Use separate database files for trace store and memory store to avoid
    # schema version conflicts. Trace store only knows v1 migrations; memory store
    # applies v2. Sharing one file causes trace_schema_too_new on subsequent opens.
    trace_store_path = store_path.with_stem(f"{store_path.stem}.trace")
    store = SqliteTraceStore.open(trace_store_path, now)
    if isinstance(store, Err):
        return Err(store.error)
    memory = SqliteMemoryStore.open(store_path, now)
    if isinstance(memory, Err):
        store.value.close()
        return Err(memory.error)
    memory_projection_store = SqliteProfileProjectionStore(memory.value)
    profile_projector = ProfileProjector(memory.value, memory_projection_store, now)
    retrieval = MemoryRetrievalService(memory.value)

    # Key provider for encrypted store and backup
    key_path = store_path.with_suffix(".key")
    if provider_mode == "scripted":
        key_provider = DeterministicFakeKeyProvider(b"m02-test-key", key_reference="fake-m02")
    else:
        key_provider = WindowsDpapiKeyProvider(key_path, key_reference=settings.key_reference)

    # Encrypted store wrapper for encrypted export/backup
    encrypted_store = AesGcmEncryptedStore(
        key_provider,
        schema_version=2,
        backing_store=memory.value,
    )

    # Backup service uses encrypted store for encrypted exports
    backup_service = VerifiedBackupService(
        encrypted_store,
        key_provider,
        schedule=settings.backup_schedule,
        extra_destinations=settings.backup_destinations,
        clock=now.now_utc,
        store_factory=lambda path, clock: SqliteMemoryStore.open(path, clock),
    )
    if settings.backup_schedule != "disabled":
        backup_service.schedule_backups()

    # Quota accountant for provider usage tracking (uses the canonical SQLite store via adapter)
    quota_ledger_store = SqliteQuotaLedgerStore(memory.value)
    quota_accountant = QuotaAccountant(
        quota_ledger_store,
        now,
        limits={
            "groq": ProviderQuotaLimits("groq", request_limit=1000),
            "openrouter": ProviderQuotaLimits("openrouter", request_limit=1000),
            "nvidia": ProviderQuotaLimits("nvidia", request_limit=1000),
            "local": ProviderQuotaLimits("local", request_limit=1000),
        },
        thresholds={"groq": 0.8, "openrouter": 0.8, "nvidia": 0.8},
    )

    memory_projection_store = SqliteProfileProjectionStore(memory.value)
    profile_projector = ProfileProjector(memory.value, memory_projection_store, now)
    retrieval = MemoryRetrievalService(memory.value)
    bus = TraceBus()
    redactor = Redactor(secret.reveal() for secret in (settings.groq_api_key, settings.openrouter_api_key, settings.nvidia_api_key) if secret is not None)
    emitter = TraceEmitter(store.value, bus, redactor, now)
    assembler = ContextAssembler("Mellow is a local-first personal assistant.", settings.retrieval_budget)
    time_context = TimeContextProvider(now, settings.owner_timezone)
    provider = ProviderLayer(
        {ModelTask.CHAT: chat_chain, ModelTask.EVALUATION: tuple()}, factory, now, ContextTraceRecorder()
    )
    memory_service = MemoryService(
        memory.value, now, sensitivity_gate=sensitivity_gate
    )
    # M03 self-awareness service (tasks 2.3, 3.1): record builds and answer
    # "why did you say that" from stored traces.  Degrades silently so the
    # launch never fails because of the self-awareness store.
    self_model: SelfModelService | None = None
    learning_engine: LearningEngine | None = None
    try:
        from mellow.adapters.sqlite_behavior_settings import SqliteBehaviorSettings
        from mellow.adapters.sqlite_build_store import SqliteBuildStore
        from mellow.adapters.sqlite_evaluation_history import SqliteEvaluationHistoryStore
        from mellow.adapters.sqlite_feedback_store import SqliteFeedbackStore
        from mellow.adapters.sqlite_learned_change_store import SqliteLearnedChangeStore
        from mellow.domain.self_model.service import SelfModelService
        from mellow.learning.service import LearningEngine

        build_store = SqliteBuildStore(store.value.connection)
        eval_history = SqliteEvaluationHistoryStore(store.value.connection)
        feedback_store = SqliteFeedbackStore(store.value.connection)
        change_store = SqliteLearnedChangeStore(store.value.connection)
        settings = SqliteBehaviorSettings(store.value.connection)
        self_model = SelfModelService(build_store, evaluation_history_store=eval_history, trace_store=store.value)
        learning_engine = LearningEngine(feedback_store, change_store, settings)
    except Exception:
        self_model = None
        learning_engine = None
    loop = ReasoningLoop(
        assembler,
        provider,
        registry,
        time_context,
        trace_emitter=emitter,
        retrieval_service=retrieval,
        memory_service=memory_service,
        profile_provider=profile_projector.safe_summaries,
        sensitivity_gate=sensitivity_gate,
        self_model=self_model,
    )
    # Register memory controls after memory_service is created
    register_memory_controls(
        registry,
        memory_service,
        quota_accountant,
        backup_service,
        profile_projector,
        provider,
    )
    # Build the manifest after every feature tool is registered, so the
    # capability manifest and model tool list include memory controls.
    tool_checks = [_ToolHealth(registry.get(spec.name)) for spec in registry.specifications()]
    monitor = HealthMonitor(provider_checks, tool_checks, now)
    health: dict[str, HealthStatus] = {
        check.name: (
            HealthStatus.available(check.name)
            if check._available
            else HealthStatus.unavailable(check.name, "not_configured")
        )
        for check in provider_checks
    }  # type: ignore[attr-defined]
    health.update({check.name: check.tool.health() for check in tool_checks})
    built_manifest = build_manifest(registry, health, now.now_utc())
    if isinstance(built_manifest, Err):
        return Err(built_manifest.error)

    # M03 self-awareness (task 2.3): record the build, store its manifest, and
    # diff against the previous build. Every step degrades silently so a store
    # error never fails the launch.
    try:
        from mellow.learning.types import (
            Build,
            CapabilityEntry,
            diff_manifests,
            entries_from_manifest_json,
            manifest_json_for,
            mellow_records_for_diff,
            new_build_id,
        )
        from mellow.memory.types import (
            LifecycleState,
            MemoryRecord,
            MemorySource,
            MemoryVersion,
            MemoryVersionId,
            RecordId,
            SensitivityClass,
            SourceId,
            TopicState,
            VersionAuthor,
        )
        from mellow.ports.health import HealthStatusKind

        # self_model is created above, before the ReasoningLoop.
        if self_model is not None:

            def _m03_entries_from_m01_manifest(
                capabilities: Sequence,
            ) -> dict[str, CapabilityEntry]:
                """Convert m01 manifest capabilities to M03 comparable entries."""
                entries: dict[str, CapabilityEntry] = {}
                for entry in capabilities:
                    entries[entry.name] = CapabilityEntry(
                        name=entry.name,
                        available=entry.availability is HealthStatusKind.AVAILABLE,
                        description=entry.description,
                    )
                return entries

            previous_entries: dict[str, CapabilityEntry] = {}
            build_store = self_model._build_store
            latest = build_store.latest_build()
            if isinstance(latest, Ok) and latest.value is not None:
                previous_manifest = build_store.manifest_for(latest.value.build_id)
                if isinstance(previous_manifest, Ok) and previous_manifest.value is not None:
                    previous_entries = entries_from_manifest_json(previous_manifest.value)

            current_entries = _m03_entries_from_m01_manifest(built_manifest.value.capabilities)
            manifest_document = manifest_json_for(current_entries)

            built_at = now.now_utc()
            build = Build(
                build_id=new_build_id(),
                version_label="m03",
                commit="000000",
                built_at=built_at,
            )

            stored = self_model.record_build(build, manifest_document)
            if isinstance(stored, Ok):
                diff = diff_manifests(previous_entries, current_entries)
                if not diff.empty:
                    drafts = mellow_records_for_diff(diff, build.build_id)
                    timestamp = built_at
                    for draft in drafts:
                        try:
                            rid = RecordId(f"rec-m03-build-{str(build.build_id)}-{draft.kind.value}")
                            sid = SourceId(f"src-m03-build-{str(build.build_id)}-{draft.kind.value}")
                            vid = MemoryVersionId(f"ver-m03-build-{str(build.build_id)}-{draft.kind.value}")
                            source = MemorySource(
                                sid,
                                SourceKind.SYSTEM,
                                timestamp,
                                provenance_label=f"build:{str(build.build_id)}",
                            )
                            record = MemoryRecord(
                                rid,
                                "mellow",
                                draft.kind.value,
                                vid,
                                sid,
                                SensitivityClass.NORMAL,
                                TopicState("general", False, sid, timestamp),
                                timestamp,
                                timestamp,
                                lifecycle=LifecycleState.ACTIVE,
                            )
                            version = MemoryVersion(
                                vid,
                                rid,
                                sid,
                                f"digest-{str(build.build_id)}-{draft.kind.value}",
                                timestamp,
                                draft.content.encode("utf-8"),
                                author=VersionAuthor.SYSTEM,
                            )
                            memory_service.append_record(record, source=source, version=version)
                        except Exception:
                            pass
    except Exception:
        pass

    sessions: dict[str, ConversationState] = {}
    query = QueryContext(registry, built_manifest.value, health)
    app = create_api_app(
        loop,
        lambda: get_capability_manifest(query),
        lambda: get_health_report(query),
        store.value,
        bus,
        token,
        session_states=sessions,
        memory_service=memory_service,
        quota_accountant=quota_accountant,
        backup_service=backup_service,
        profile_projector=profile_projector,
        provider=provider,
    )
    return Ok(CoreApplication(app, loop, registry, monitor, query, built_manifest.value, store.value, memory.value, bus, emitter, provider, sessions, memory_service, backup_service, self_model, learning_engine))


@dataclass(slots=True)
class _ToolHealth:
    tool: Any

    @property
    def name(self) -> str:
        return self.tool.name


def build_application(*args: Any, **kwargs: Any) -> Result[CoreApplication, MellowError]:
    """Public factory alias used by bootstrap callers and integration tests."""
    return build_core(*args, **kwargs)


def create_app() -> Any:
    """Uvicorn factory: load environment-only settings and construct the app."""
    from mellow.bootstrap.settings import load_settings_from_process

    settings_result = load_settings_from_process(None)
    if isinstance(settings_result, Err):
        raise RuntimeError("Mellow configuration is invalid")
    mode = os.environ.get("MELLOW_PROVIDER_MODE", "production").strip().lower()
    store = Path(os.environ.get("MELLOW_STORE_PATH", str(Path.home() / "AppData" / "Local" / "Mellow" / "store.sqlite3")))
    token = os.environ.get("MELLOW_LAUNCH_TOKEN", "")
    result = build_core(settings_result.value, store_path=store, token=token, provider_mode=mode)
    if isinstance(result, Err):
        raise RuntimeError(result.error.safe_message)
    core = result.value

    @asynccontextmanager
    async def lifespan(_app: Any):
        try:
            yield
        finally:
            core.close()

    core.app.router.lifespan_context = lifespan
    return core.app


__all__ = ["CoreApplication", "build_application", "build_core", "create_app"]
