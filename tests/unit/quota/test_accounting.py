"""Unit tests for content-free quota accounting (requirement 8.1)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from mellow.memory.types import QuotaLedger
from mellow.ports.quota import QuotaLedgerStore
from mellow.quota.accounting import (
    DEFAULT_QUOTA_THRESHOLD,
    ProviderQuotaLimits,
    QuotaAccountant,
    quota_period,
)
from mellow.shared.clock import Clock
from mellow.shared.errors import ValidationError
from mellow.shared.types import Err, Ok


class FixedClock(Clock):
    def __init__(self, at: datetime):
        self._at = at

    def now_utc(self) -> datetime:
        return self._at


class StubLedgerStore(QuotaLedgerStore):
    """In-memory stub that stores exactly one ledger per provider/period."""

    def __init__(self):
        self._ledgers: dict[str, QuotaLedger] = {}

    def load(self, provider: str, at: datetime) -> QuotaLedger | None:
        key = self._period_key(at)
        return self._ledgers.get(f"{provider}:{key}")

    def record(self, ledger: QuotaLedger) -> None:
        key = self._period_key(ledger.period_start)
        self._ledgers[f"{ledger.provider}:{key}"] = ledger

    @staticmethod
    def _period_key(start: datetime) -> str:
        return start.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()


class TestQuotaPeriod:
    def test_utc_day_boundary(self) -> None:
        noon = datetime(2026, 1, 15, 12, 30, tzinfo=UTC)
        start, end = quota_period(noon)
        assert start == datetime(2026, 1, 15, 0, 0, tzinfo=UTC)
        assert end == datetime(2026, 1, 16, 0, 0, tzinfo=UTC)

    def test_midnight_is_start_of_day(self) -> None:
        start, end = quota_period(datetime(2026, 2, 3, 0, 0, tzinfo=UTC))
        assert start == datetime(2026, 2, 3, 0, 0, tzinfo=UTC)
        assert end == datetime(2026, 2, 4, 0, 0, tzinfo=UTC)

    def test_naive_datetime_raises(self) -> None:
        with pytest.raises(ValidationError):
            quota_period(datetime(2026, 1, 1))


class TestProviderQuotaLimits:
    def test_limits_are_optional(self) -> None:
        limits = ProviderQuotaLimits(provider="groq")
        assert limits.request_limit is None
        assert limits.input_token_limit is None
        assert limits.output_token_limit is None


class TestQuotaAccountant:
    @pytest.fixture
    def clock(self) -> FixedClock:
        return FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))

    @pytest.fixture
    def store(self) -> StubLedgerStore:
        return StubLedgerStore()

    @pytest.fixture
    def limits(self) -> dict[str, ProviderQuotaLimits]:
        return {
            "groq": ProviderQuotaLimits("groq", request_limit=1000, input_token_limit=50000, output_token_limit=20000),
            "openrouter": ProviderQuotaLimits("openrouter", request_limit=500),
        }

    @pytest.fixture
    def thresholds(self) -> dict[str, float]:
        return {"groq": 0.8, "openrouter": 0.9}

    @pytest.fixture
    def accountant(self, clock, store, limits, thresholds) -> QuotaAccountant:
        return QuotaAccountant(store, clock, limits=limits, thresholds=thresholds)

    def test_no_limits_means_never_near_limit(self, accountant) -> None:
        # provider with no limits configured
        assert accountant.near_limit("nvidia") is False

    def test_below_threshold_is_not_near_limit(self, accountant) -> None:
        accountant.record_usage("groq", requests=700, input_tokens=30000, output_tokens=10000)
        assert accountant.near_limit("groq") is False

    def test_at_threshold_is_near_limit(self, accountant) -> None:
        accountant.record_usage("groq", requests=800)  # 800 >= 0.8 * 1000
        assert accountant.near_limit("groq") is True

    def test_above_threshold_is_near_limit(self, accountant) -> None:
        accountant.record_usage("groq", requests=900)
        assert accountant.near_limit("groq") is True

    def test_threshold_applies_per_counter(self, accountant) -> None:
        # requests below threshold, but input tokens at threshold
        accountant.record_usage("groq", requests=700, input_tokens=40000)  # 40000 >= 0.8 * 50000
        assert accountant.near_limit("groq") is True

    def test_output_tokens_threshold(self, accountant) -> None:
        accountant.record_usage("groq", requests=500, output_tokens=16000)  # 16000 >= 0.8 * 20000
        assert accountant.near_limit("groq") is True

    def test_default_threshold_when_not_configured(self, clock, store, limits) -> None:
        accountant = QuotaAccountant(store, clock, limits=limits)  # no thresholds -> default 0.8
        accountant.record_usage("openrouter", requests=400)  # 400 >= 0.8 * 500
        assert accountant.near_limit("openrouter") is True

    def test_cumulative_requests_and_tokens(self, accountant) -> None:
        accountant.record_usage("groq", requests=1, input_tokens=100, output_tokens=50)
        accountant.record_usage("groq", requests=2, input_tokens=200, output_tokens=100)
        ledger = accountant.ledger("groq")
        assert ledger is not None
        assert ledger.request_count == 3
        assert ledger.input_tokens == 300
        assert ledger.output_tokens == 150

    def test_separate_providers_independent(self, accountant) -> None:
        accountant.record_usage("groq", requests=800)
        accountant.record_usage("openrouter", requests=300)
        assert accountant.near_limit("groq") is True
        assert accountant.near_limit("openrouter") is False

    def test_ledger_contains_limits_from_config(self, accountant) -> None:
        accountant.record_usage("groq", requests=1)
        ledger = accountant.ledger("groq")
        assert ledger is not None
        assert ledger.request_limit == 1000
        assert ledger.input_token_limit == 50000
        assert ledger.output_token_limit == 20000

    def test_ledger_updated_at_is_monotonic(self, clock, store, limits) -> None:
        accountant = QuotaAccountant(store, clock, limits=limits)
        accountant.record_usage("groq", requests=1)
        ledger1 = accountant.ledger("groq")
        accountant._clock = FixedClock(datetime(2026, 1, 15, 13, 0, tzinfo=UTC))
        accountant.record_usage("groq", requests=1)
        ledger2 = accountant.ledger("groq")
        assert ledger2.updated_at >= ledger1.updated_at

    def test_fails_open_on_read(self, clock, store, limits) -> None:
        # Store returns None on read failure; near_limit must answer False
        class FailingStore(StubLedgerStore):
            def load(self, provider: str, at: datetime) -> QuotaLedger | None:
                raise RuntimeError("db down")

        accountant = QuotaAccountant(FailingStore(), clock, limits=limits)
        assert accountant.near_limit("groq") is False

    def test_fails_open_on_write(self, clock, limits) -> None:
        # Recording failure is swallowed; accountant still usable
        class WriteFailingStore(StubLedgerStore):
            def record(self, ledger: QuotaLedger) -> None:
                raise RuntimeError("db down")

        accountant = QuotaAccountant(WriteFailingStore(), clock, limits=limits)
        accountant.record_usage("groq", requests=1)
        # No exception, and failures counted
        assert accountant.record_failures == 1

    def test_validation_rejects_negative_counters(self, accountant) -> None:
        with pytest.raises(ValidationError):
            accountant.record_usage("groq", requests=-1)
        with pytest.raises(ValidationError):
            accountant.record_usage("groq", input_tokens=-1)
        with pytest.raises(ValidationError):
            accountant.record_usage("groq", output_tokens=-1)

    def test_validation_rejects_bool_counters(self, accountant) -> None:
        with pytest.raises(ValidationError):
            accountant.record_usage("groq", requests=True)  # bool is subclass of int


class TestQuotaLedgerValidation:
    def test_negative_counters_rejected(self) -> None:
        now = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
        start, end = quota_period(now)
        with pytest.raises(ValidationError):
            QuotaLedger("p", start, end, request_count=-1)

    def test_bool_counters_rejected(self) -> None:
        now = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
        start, end = quota_period(now)
        with pytest.raises(ValidationError):
            QuotaLedger("p", start, end, request_count=True)

    def test_negative_limits_rejected(self) -> None:
        now = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
        start, end = quota_period(now)
        with pytest.raises(ValidationError):
            QuotaLedger("p", start, end, request_limit=-1)


class TestQuotaAccountantConstructor:
    def test_rejects_invalid_thresholds(self) -> None:
        clock = FixedClock(datetime(2026, 1, 1, tzinfo=UTC))
        store = StubLedgerStore()
        with pytest.raises(ValidationError):
            QuotaAccountant(store, clock, thresholds={"groq": 1.1})
        with pytest.raises(ValidationError):
            QuotaAccountant(store, clock, thresholds={"groq": 0})
        with pytest.raises(ValidationError):
            QuotaAccountant(store, clock, thresholds={"groq": -0.1})
        with pytest.raises(ValidationError):
            QuotaAccountant(store, clock, thresholds={"groq": True})
