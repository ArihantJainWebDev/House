"""Content-free provider quota accounting (requirement 8.1).

The accountant is the M02 enforcement point for quota tracking: it turns
accepted requests and reported token usage into durable ``QuotaLedger``
totals, and answers one routing question -- has a provider reached its
configured threshold fraction of a known limit?

Content-free by construction
----------------------------

The only inputs are a provider name, three counters, and timestamps.  The
``QuotaLedger`` value and the ``quota_ledger`` table have no free-text
fields, so no request content, Sensitive Data, or provider body can ride
along (design: Property 10, quota accounting).

Accounting period
-----------------

One UTC calendar day.  Provider free-tier daily limits reset on a fixed
UTC boundary, so the period is computed from the UTC day containing the
recorded instant, independent of the Owner's timezone.

Failure policy
--------------

Quota tracking is an availability feature, not a privacy boundary, so it
fails open with a counter rather than failing the request:

* ``record_usage`` swallows storage failures and increments
  ``record_failures``; a reply is never failed by accounting.
* ``near_limit`` answers ``False`` when the ledger cannot be read; the
  consequence of a missed threshold is a provider ``rate_limited`` error,
  which the existing failover handles.  Sensitive Data protection is
  unaffected: the Sensitivity Gate runs before any provider call
  regardless of quota state (requirement 5 stays authoritative).
"""

from __future__ import annotations

import threading
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from mellow.memory.types import QuotaLedger
from mellow.ports.clock import Clock
from mellow.ports.quota import QuotaLedgerStore
from mellow.shared.errors import ValidationError

DEFAULT_QUOTA_THRESHOLD = 0.8
"""Used for a provider with limits but no configured threshold."""


@dataclass(frozen=True, slots=True)
class ProviderQuotaLimits:
    """Known limits for one provider; ``None`` means no known limit."""

    provider: str
    request_limit: int | None = None
    input_token_limit: int | None = None
    output_token_limit: int | None = None


def quota_period(at: datetime) -> tuple[datetime, datetime]:
    """Return the UTC calendar-day period ``(start, end)`` containing ``at``."""
    if not isinstance(at, datetime) or at.tzinfo is None or at.utcoffset() is None:
        raise ValidationError("quota period needs a timezone-aware instant")
    start = at.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=1)


class QuotaAccountant:
    """Track accepted requests and reported usage against known limits."""

    def __init__(
        self,
        store: QuotaLedgerStore,
        clock: Clock,
        *,
        limits: Mapping[str, ProviderQuotaLimits] | None = None,
        thresholds: Mapping[str, float] | None = None,
    ) -> None:
        if not callable(getattr(store, "load", None)) or not callable(getattr(store, "record", None)):
            raise ValidationError("quota store must implement the QuotaLedgerStore port")
        if not callable(getattr(clock, "now_utc", None)):
            raise ValidationError("clock must implement the Clock port")
        checked_limits: dict[str, ProviderQuotaLimits] = {}
        for provider, limit in dict(limits or {}).items():
            if not isinstance(limit, ProviderQuotaLimits):
                raise ValidationError("quota limits must be ProviderQuotaLimits values")
            checked_limits[str(provider)] = limit
        checked_thresholds: dict[str, float] = {}
        for provider, threshold in dict(thresholds or {}).items():
            if (
                isinstance(threshold, bool)
                or not isinstance(threshold, int | float)
                or not 0 < float(threshold) <= 1.0
            ):
                raise ValidationError("quota thresholds must be between 0 and 1")
            checked_thresholds[str(provider)] = float(threshold)
        self._store = store
        self._clock = clock
        self._limits = checked_limits
        self._thresholds = checked_thresholds
        self._lock = threading.Lock()
        self._record_failures = 0

    @property
    def record_failures(self) -> int:
        """Storage failures swallowed by ``record_usage`` so far."""
        return self._record_failures

    def limits_for(self, provider: str) -> ProviderQuotaLimits | None:
        """Return the configured limits for ``provider``, if any."""
        return self._limits.get(provider)

    def near_limit(self, provider: str) -> bool:
        """True when usage in the current period reached the threshold of a limit.

        Reading failures answer ``False`` (see module docstring): quota is an
        availability feature and the provider's own ``rate_limited`` errors
        remain the hard boundary.
        """
        try:
            limits = self._limits.get(provider)
            if limits is None:
                return False
            threshold = self._thresholds.get(provider, DEFAULT_QUOTA_THRESHOLD)
            ledger = self.ledger(provider)
            if ledger is None:
                return False
            for value, limit in (
                (ledger.request_count, limits.request_limit),
                (ledger.input_tokens, limits.input_token_limit),
                (ledger.output_tokens, limits.output_token_limit),
            ):
                if limit is not None and limit > 0 and value >= threshold * limit:
                    return True
            return False
        except Exception:
            return False

    def ledger(self, provider: str, at: datetime | None = None) -> QuotaLedger | None:
        """Return the stored ledger for ``provider`` in a period, or ``None``."""
        try:
            moment = at if at is not None else self._clock.now_utc()
            return self._store.load(provider, moment)
        except Exception:
            return None

    def record_usage(
        self,
        provider: str,
        *,
        requests: int = 0,
        input_tokens: int = 0,
        output_tokens: int = 0,
        at: datetime | None = None,
    ) -> None:
        """Add one accepted request and its reported token usage.

        The read-modify-write is serialised so concurrent attempts cannot
        lose counters.  Storage failures are swallowed and counted; they
        never fail the caller's stream.
        """
        if not isinstance(provider, str) or not provider.strip() or "\x00" in provider:
            raise ValidationError("provider must be a non-empty name")
        for value in (requests, input_tokens, output_tokens):
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValidationError("usage counters must be non-negative integers")
        try:
            moment = at if at is not None else self._clock.now_utc()
            start, end = quota_period(moment)
            with self._lock:
                existing = self._store.load(provider, moment)
                limits = self._limits.get(provider)
                ledger = QuotaLedger(
                    provider=provider,
                    period_start=start,
                    period_end=end,
                    request_count=(existing.request_count if existing else 0) + requests,
                    input_tokens=(existing.input_tokens if existing else 0) + input_tokens,
                    output_tokens=(existing.output_tokens if existing else 0) + output_tokens,
                    request_limit=(
                        limits.request_limit
                        if limits is not None
                        else (existing.request_limit if existing else None)
                    ),
                    input_token_limit=(
                        limits.input_token_limit
                        if limits is not None
                        else (existing.input_token_limit if existing else None)
                    ),
                    output_token_limit=(
                        limits.output_token_limit
                        if limits is not None
                        else (existing.output_token_limit if existing else None)
                    ),
                    updated_at=moment,
                )
                self._store.record(ledger)
        except Exception:
            self._record_failures += 1
