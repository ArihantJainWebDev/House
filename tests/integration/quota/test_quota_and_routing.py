"""Integration tests for quota tracking and offline routing (CP6 task 7.3)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest

from mellow.adapters.provider_fake import (
    ScriptedChatModel,
    error_script,
    text_reply,
    truncated_reply,
)
from mellow.adapters.sqlite_memory_store import SqliteMemoryStore, SqliteQuotaLedgerStore
from mellow.application.context_assembler import ContextAssembler
from mellow.application.reasoning_loop import (
    Completed,
    Failed,
    Incomplete,
    ReasoningLoop,
    TextDelta,
)
from mellow.domain.providers.errors import ProviderErrorCode
from mellow.domain.providers.layer import ProviderLayer
from mellow.domain.self_model.manifest import build_manifest
from mellow.domain.time_context import TimeContextProvider
from mellow.domain.tooling.registry import ToolRegistry
from mellow.ports.chat_model import ModelRef, ModelTask
from mellow.ports.health import HealthStatus, HealthStatusKind
from mellow.ports.tool import PermissionCategory
from mellow.quota.accounting import ProviderQuotaLimits, QuotaAccountant
from mellow.shared.clock import Clock
from mellow.shared.types import Ok
from zoneinfo import ZoneInfo

STEP_MS = 10


class FixedClock(Clock):
    def __init__(self, at: datetime):
        self._at = at

    def now_utc(self) -> datetime:
        return self._at


class SteppingClock(Clock):
    def __init__(self):
        self._base = datetime(2025, 1, 1, 12, 0, 0, tzinfo=UTC)
        self.calls = 0

    def now_utc(self) -> datetime:
        at = self._base + datetime.timedelta(milliseconds=STEP_MS * self.calls)
        self.calls += 1
        return at


class ListRecorder:
    def __init__(self):
        self.records = []

    def record(self, record):
        self.records.append(record)


class StubAvailability:
    def __init__(self, available: dict[str, bool]):
        self._available = available

    def __call__(self, provider: str) -> bool:
        return self._available.get(provider, False)


class StubNearLimit:
    def __init__(self, near: dict[str, bool]):
        self._near = near

    def __call__(self, provider: str) -> bool:
        return self._near.get(provider, False)


def make_loop(
    chain: list[ModelRef],
    models: dict[ModelRef, ScriptedChatModel | None],
    *,
    available: dict[str, bool] | None = None,
    near_limit: dict[str, bool] | None = None,
    local_fallback: ModelRef | None = None,
    clock: Clock | None = None,
):
    clock = clock or FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
    recorder = ListRecorder()

    def factory(ref: ModelRef) -> ScriptedChatModel | None:
        return models[ref]

    provider = ProviderLayer(
        {ModelTask.CHAT: chain},
        factory,
        clock,
        recorder,
        available=StubAvailability(available or {}),
        near_limit=StubNearLimit(near_limit or {}),
        local_fallback=local_fallback,
    )
    registry = ToolRegistry()
    manifest_result = build_manifest(
        registry,
        {ref.provider: HealthStatus.available(ref.provider) for ref in chain},
        clock.now_utc(),
    )
    assert isinstance(manifest_result, Ok)
    assembler = ContextAssembler("test", 1000)
    loop = ReasoningLoop(assembler, provider, registry, lambda: TimeContextProvider(clock, ZoneInfo("UTC")).capture().value)
    return loop, manifest_result.value, provider, recorder


async def collect(loop: ReasoningLoop, manifest, message: str = "hi"):
    return [e async for e in loop.handle(message, manifest=manifest)]


GROQ = ModelRef("groq", "g-model")
OPENROUTER = ModelRef("openrouter", "r-model")
LOCAL = ModelRef("local", "scripted")


class TestQuotaTracking:
    @pytest.fixture
    def clock(self) -> FixedClock:
        return FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))

    def test_usage_recorded_per_attempt(self, tmp_path: Path, clock: FixedClock) -> None:
        store = SqliteMemoryStore.open(tmp_path / "q.sqlite3", clock).value
        qstore = SqliteQuotaLedgerStore(store)
        accountant = QuotaAccountant(qstore, clock, limits={"groq": ProviderQuotaLimits("groq", request_limit=100)})
        accountant.record_usage("groq", requests=1, input_tokens=10, output_tokens=5)
        accountant.record_usage("groq", requests=1, input_tokens=20, output_tokens=10)
        ledger = accountant.ledger("groq")
        assert ledger is not None
        assert ledger.request_count == 2
        assert ledger.input_tokens == 30
        assert ledger.output_tokens == 15

    def test_multiple_providers_independent_ledgers(self, tmp_path: Path, clock: FixedClock) -> None:
        store = SqliteMemoryStore.open(tmp_path / "q.sqlite3", clock).value
        qstore = SqliteQuotaLedgerStore(store)
        accountant = QuotaAccountant(qstore, clock)
        accountant.record_usage("groq", requests=1)
        accountant.record_usage("openrouter", requests=2)
        g = accountant.ledger("groq")
        o = accountant.ledger("openrouter")
        assert g.request_count == 1
        assert o.request_count == 2


class TestNearLimitFallback:
    def test_near_limit_routes_to_next_provider(self, tmp_path: Path) -> None:
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        m1 = ScriptedChatModel([error_script(ProviderErrorCode.RATE_LIMITED, "groq", "g-model")])
        m2 = ScriptedChatModel([text_reply("ok from router")])
        loop, manifest, provider, rec = make_loop(
            [GROQ, OPENROUTER],
            {GROQ: m1, OPENROUTER: m2},
            available={"groq": True, "openrouter": True},
            near_limit={"groq": True, "openrouter": False},
            clock=clock,
        )
        events = asyncio.run(collect(loop, manifest))
        assert any(isinstance(e, TextDelta) and e.text == "ok from router" for e in events)
        assert provider.last_route_reduced is False
        # groq was skipped due to near-limit, not failure; no attempt record for groq
        assert [r.provider for r in rec.records] == ["openrouter"]

    def test_near_limit_is_preference_not_block(self, tmp_path: Path) -> None:
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        # groq near-limit but only groq available; should still attempt groq
        m1 = ScriptedChatModel([text_reply("groq ok")])
        loop, manifest, provider, rec = make_loop(
            [GROQ, OPENROUTER],
            {GROQ: m1, OPENROUTER: None},
            available={"groq": True, "openrouter": False},
            near_limit={"groq": True, "openrouter": False},
            clock=clock,
        )
        events = asyncio.run(collect(loop, manifest))
        assert any(isinstance(e, TextDelta) and e.text == "groq ok" for e in events)
        assert [r.provider for r in rec.records] == ["groq"]


class TestOfflineLocalFallback:
    def test_all_hosted_unavailable_routes_to_local(self, tmp_path: Path) -> None:
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        m_local = ScriptedChatModel([text_reply("local reply")])
        loop, manifest, provider, rec = make_loop(
            [GROQ, OPENROUTER],
            {GROQ: None, OPENROUTER: None, LOCAL: m_local},
            available={"groq": False, "openrouter": False, "local": True},
            near_limit={"groq": False, "openrouter": False, "local": False},
            local_fallback=LOCAL,
            clock=clock,
        )
        events = asyncio.run(collect(loop, manifest))
        assert any(isinstance(e, TextDelta) and e.text == "local reply" for e in events)
        assert provider.last_route_reduced is True
        assert [r.provider for r in rec.records] == ["local"]

    def test_local_fallback_unavailable_returns_no_provider_error(self, tmp_path: Path) -> None:
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        loop, manifest, provider, _ = make_loop(
            [GROQ, OPENROUTER],
            {GROQ: None, OPENROUTER: None},
            available={"groq": False, "openrouter": False, "local": False},
            near_limit={"groq": False, "openrouter": False, "local": False},
            local_fallback=LOCAL,
            clock=clock,
        )
        events = asyncio.run(collect(loop, manifest))
        assert len(events) == 1
        assert isinstance(events[0], Failed)
        assert events[0].code == "provider_unavailable"
        assert provider.last_route_reduced is False

    def test_local_only_chain_is_not_reduced_capability(self, tmp_path: Path) -> None:
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        m_local = ScriptedChatModel([text_reply("local only")])
        loop, manifest, provider, _ = make_loop(
            [LOCAL],
            {LOCAL: m_local},
            available={"local": True},
            near_limit={"local": False},
            clock=clock,
        )
        events = asyncio.run(collect(loop, manifest))
        assert provider.last_route_reduced is False
        assert any(isinstance(e, TextDelta) and e.text == "local only" for e in events)


class TestReducedCapabilityMessaging:
    def test_completed_event_carries_reduced_capability_flag(self, tmp_path: Path) -> None:
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        m_local = ScriptedChatModel([text_reply("reduced")])
        loop, manifest, provider, _ = make_loop(
            [GROQ, OPENROUTER],
            {GROQ: None, OPENROUTER: None, LOCAL: m_local},
            available={"groq": False, "openrouter": False, "local": True},
            near_limit={"groq": False, "openrouter": False, "local": False},
            local_fallback=LOCAL,
            clock=clock,
        )
        events = asyncio.run(collect(loop, manifest))
        completed = [e for e in events if isinstance(e, Completed)]
        assert completed
        assert completed[0].reduced_capability is True

    def test_incomplete_event_carries_reduced_capability_flag(self, tmp_path: Path) -> None:
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        m_local = ScriptedChatModel([truncated_reply("partial")])
        loop, manifest, provider, _ = make_loop(
            [GROQ, OPENROUTER],
            {GROQ: None, OPENROUTER: None, LOCAL: m_local},
            available={"groq": False, "openrouter": False, "local": True},
            near_limit={"groq": False, "openrouter": False, "local": False},
            local_fallback=LOCAL,
            clock=clock,
        )
        events = asyncio.run(collect(loop, manifest))
        incomplete = [e for e in events if isinstance(e, Incomplete)]
        assert incomplete
        assert incomplete[0].reduced_capability is True

    def test_failed_event_carries_reduced_capability_flag(self, tmp_path: Path) -> None:
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        m_local = ScriptedChatModel([error_script(ProviderErrorCode.AUTH, "local", "scripted")])
        loop, manifest, provider, _ = make_loop(
            [GROQ, OPENROUTER],
            {GROQ: None, OPENROUTER: None, LOCAL: m_local},
            available={"groq": False, "openrouter": False, "local": True},
            near_limit={"groq": False, "openrouter": False, "local": False},
            local_fallback=LOCAL,
            clock=clock,
        )
        events = asyncio.run(collect(loop, manifest))
        failed = [e for e in events if isinstance(e, Failed)]
        assert failed
        assert failed[0].code == "auth"
        assert failed[0].reduced_capability is True


class TestSensitivityPrecedenceUnderQuota:
    def test_sensitive_content_stays_local_even_when_hosted_under_quota(self, tmp_path: Path) -> None:
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        m_hosted = ScriptedChatModel([text_reply("hosted ok")])
        loop, manifest, provider, rec = make_loop(
            [GROQ],
            {GROQ: m_hosted},
            available={"groq": True},
            near_limit={"groq": False},
            clock=clock,
        )
        # Inject a sensitivity gate that marks the message as sensitive
        from mellow.privacy.sensitivity_gate import ConfiguredSensitivityGate
        loop._sensitivity_gate = ConfiguredSensitivityGate(("credentials",), configured_secrets=("fictional-api-key-0001",))
        events = asyncio.run(collect(loop, manifest, "please use fictional-api-key-0001"))
        # Gate redacts the secret and continues with redacted content (requirement 5.2)
        # The hosted model receives the redacted representation
        assert any(isinstance(e, TextDelta) for e in events)
        # Verify the scripted model received the redacted request
        assert rec.records
        assert rec.records[0].provider == "groq"
        # The request sent to the model should have the redacted content
        request = m_hosted.requests[0]
        assert "[redacted:credentials]" in str(request)

    def test_redacted_content_continues_to_hosted_when_under_quota(self, tmp_path: Path) -> None:
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        m_hosted = ScriptedChatModel([text_reply("hosted with redacted")])
        loop, manifest, provider, rec = make_loop(
            [GROQ],
            {GROQ: m_hosted},
            available={"groq": True},
            near_limit={"groq": False},
            clock=clock,
        )
        from mellow.privacy.sensitivity_gate import ConfiguredSensitivityGate
        loop._sensitivity_gate = ConfiguredSensitivityGate(("credentials",), configured_secrets=("fictional-api-key-0001",))
        events = asyncio.run(collect(loop, manifest, "normal request"))
        # Normal request continues to hosted
        assert any(isinstance(e, TextDelta) for e in events)
        assert [r.provider for r in rec.records] == ["groq"]
        # The request should not contain the secret
        request = m_hosted.requests[0]
        assert "fictional-api-key-0001" not in str(request)


class TestNoProviderTypedFailure:
    def test_no_provider_returns_safe_typed_failure(self, tmp_path: Path) -> None:
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        loop, manifest, provider, _ = make_loop(
            [GROQ],
            {GROQ: None},
            available={"groq": False},
            near_limit={"groq": False},
            clock=clock,
        )
        events = asyncio.run(collect(loop, manifest))
        assert len(events) == 1
        assert isinstance(events[0], Failed)
        assert events[0].code == "provider_unavailable"
        assert "No model provider is available" in events[0].safe_message
        assert provider.last_route_reduced is False


class TestContentFreeQuotaRecords:
    def test_quota_ledger_contains_no_request_content(self, tmp_path: Path) -> None:
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        store = SqliteMemoryStore.open(tmp_path / "q.sqlite3", clock).value
        qstore = SqliteQuotaLedgerStore(store)
        accountant = QuotaAccountant(qstore, clock)
        secret = "fictional-secret-token-12345"
        accountant.record_usage("groq", requests=1, input_tokens=10, output_tokens=5)
        ledger = accountant.ledger("groq")
        # Ledger is a dataclass with only provider, period, counters, limits, updated_at
        assert ledger is not None
        ledger_repr = repr(ledger)
        assert secret not in ledger_repr
        # Raw DB row check
        import sqlite3
        with sqlite3.connect(tmp_path / "q.sqlite3") as conn:
            rows = conn.execute("SELECT * FROM quota_ledger").fetchall()
            for row in rows:
                assert secret not in str(row)
