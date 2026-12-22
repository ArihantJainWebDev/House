"""Provider Layer: one streaming call routed over a task's provider chain.

Combines chain selection (``selection.py``) with the injected model objects and
emits exactly one ``ModelCallRecord`` per attempt (requirements 4.1, 4.2, 4.6).

Nothing here imports an adapter or a trace module. Concrete models arrive
through an injected ``ModelFactory`` and records leave through an injected
``ModelCallRecorder``. Time comes only from the injected ``Clock``. The layer
never logs or prints.

Fallback rule
-------------
A retryable ``ErrorEvent`` triggers failover ONLY IF NOTHING HAS BEEN
FORWARDED to the caller yet. ``TextDelta`` and ``ToolCallEvent`` are content.
A leading ``UsageReport`` is not content, but it is forwarded as it arrives.
Once content has been forwarded, retrying on another model would duplicate or
contradict what the caller already saw, so the error is forwarded as the
final event and the stream ends. A fatal error before content fails fast: one
``ErrorEvent`` is forwarded and later chain entries are never called.
When failover or fail-fast ends the call, exactly one final ``ErrorEvent`` is
forwarded, built from the decision's error.

Whether an error is retryable comes from the shared table in ``errors.py``
(through the error ``code``), not from the flag on the incoming event. An
unrecognised code is treated as ``unknown`` (fatal). Forwarded error events
are rebuilt from the table, so they carry only fixed safe messages.

Attempt bookkeeping
-------------------
Every attempt emits one record from a ``finally`` block, also on
cancellation. The record starts as ``error``/``unknown`` and is refined at
known points, so an unexpected exception from the factory or a model
propagates unchanged and is still recorded as ``error``/``unknown``.
After ``Completed``, the layer stops reading and closes the upstream stream.
Closing the consumer's iterator or cancelling its task records ``cancelled``
(unless a terminal event was already seen) and re-raises untouched.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from mellow.domain.providers.errors import ProviderError, ProviderErrorCode
from mellow.domain.providers.routing import RoutePlan, plan_route
from mellow.domain.providers.selection import (
    Exhausted,
    FailFast,
    TryNext,
    decide_next,
    resolve_chain,
)
from mellow.ports.chat_model import (
    ChatModel,
    Completed,
    ErrorEvent,
    ModelEvent,
    ModelRef,
    ModelRequest,
    ModelTask,
    TextDelta,
    ToolCallEvent,
    UsageReport,
)
from mellow.shared.clock import Clock
from mellow.shared.types import Err, Ok


class CallOutcome(StrEnum):
    """Closed set of attempt outcomes."""

    COMPLETED = "completed"
    INCOMPLETE = "incomplete"  # stream ended with no Completed and no ErrorEvent
    ERROR = "error"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class ModelCallRecord:
    """One model-call attempt. No free-text fields, so no secret can ride along."""

    task: ModelTask
    provider: str
    model: str
    fallback: bool
    outcome: CallOutcome
    error_code: str | None
    retryable: bool | None
    latency_ms: float
    first_event_ms: float | None
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    finish_reason: str | None


class ModelCallRecorder(Protocol):
    """Sink for per-attempt records. The trace layer adapts to this."""

    def record(self, record: ModelCallRecord) -> None: ...


type ModelFactory = Callable[[ModelRef], ChatModel | None]
"""Build the model for a chain entry. ``None`` means it cannot be built
(for example no API key), which is a fatal ``configuration`` failure."""


type AvailabilityPredicate = Callable[[str], bool]
"""Whether a provider is configured and reachable for routing."""


class UsageRecorder(Protocol):
    """Content-free per-attempt usage sink (requirement 8.1).

    ``record_usage`` receives only a provider name and counters; a recording
    failure must not break the stream, so implementations swallow their own
    storage errors (see ``mellow.quota.accounting.QuotaAccountant``).
    """

    def record_usage(
        self,
        provider: str,
        *,
        requests: int = 0,
        input_tokens: int = 0,
        output_tokens: int = 0,
    ) -> None: ...


def _ms(start_to_end_seconds: float) -> float:
    return start_to_end_seconds * 1000.0


def _code_of(event: ErrorEvent) -> ProviderErrorCode:
    try:
        return ProviderErrorCode(event.code)
    except ValueError:
        return ProviderErrorCode.UNKNOWN


class ProviderLayer:
    """Streams a request through the chain for ``request.task``."""

    def __init__(
        self,
        chains: Mapping[ModelTask, Sequence[ModelRef]],
        factory: ModelFactory,
        clock: Clock,
        recorder: ModelCallRecorder,
        *,
        available: AvailabilityPredicate | None = None,
        near_limit: AvailabilityPredicate | None = None,
        local_fallback: ModelRef | None = None,
        usage_recorder: UsageRecorder | None = None,
    ) -> None:
        self._chains = chains
        self._factory = factory
        self._clock = clock
        self._recorder = recorder
        self._available = available
        self._near_limit = near_limit
        self._local_fallback = local_fallback
        self._usage_recorder = usage_recorder
        self._last_route_reduced = False

    @property
    def last_route_reduced(self) -> bool:
        """Whether the most recent ``stream`` call served with reduced capability.

        True when the configured chain contains Hosted Model entries but the
        call was routed only to Local Models (requirements 8.3, 8.4).  The
        Reasoning Loop reads this after a successful stream and adds the
        reduced-capability status to the reply context.
        """
        return self._last_route_reduced

    class _RoutingError(Exception):
        """Internal exception to carry a ProviderError through synchronous planning."""
        def __init__(self, provider_error: ProviderError):
            self.provider_error = provider_error
            super().__init__(provider_error.safe_message)

    def _plan(self, chain: tuple[ModelRef, ...]) -> "Result[RoutePlan, ProviderError]":
        """Apply routing predicates, or pass the chain through when absent."""
        if self._available is None and self._near_limit is None and self._local_fallback is None:
            return Ok(RoutePlan(chain, False))
        return plan_route(
            chain,
            available=self._available or (lambda _provider: True),
            near_limit=self._near_limit or (lambda _provider: False),
            local_fallback=self._local_fallback,
        )

    def _resolve_plan(self, task: ModelTask) -> tuple[tuple[ModelRef, ...], bool]:
        """Synchronously compute the chain and reduced-capability flag for ``task``.

        Returns ``(chain, reduced_capability)``.  Raises ``_RoutingError`` on configuration error.
        """
        resolved = resolve_chain(task, self._chains)
        if isinstance(resolved, Err):
            if self._local_fallback is not None and (
                self._available is None or self._available(self._local_fallback.provider)
            ):
                self._last_route_reduced = True
                return (self._local_fallback,), True
            self._last_route_reduced = False
            raise self._RoutingError(resolved.error)
        plan = self._plan(resolved.value)
        if isinstance(plan, Err):
            self._last_route_reduced = False
            raise self._RoutingError(plan.error)
        self._last_route_reduced = plan.value.reduced_capability
        return plan.value.refs, plan.value.reduced_capability

    def stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]:
        """Yield the events of the first model that serves the request.

        The same ``request`` object is sent unchanged to every fallback.
        Routing (quota thresholds, availability, Local Model fallback) runs
        before the attempt loop; without injected predicates the plan is the
        configured chain unchanged, which preserves the M01 failover rules.
        """
        # Compute the plan synchronously so last_route_reduced is available
        # immediately for the caller (ReasoningLoop).
        try:
            chain, _ = self._resolve_plan(request.task)
        except self._RoutingError as error:
            provider_error = error.provider_error
            async def _error_gen():
                yield provider_error.to_error_event()
            return _error_gen()

        failures: list[ProviderError] = []

        async def _stream_gen() -> AsyncIterator[ModelEvent]:
            nonlocal failures
            while True:
                decision = decide_next(chain, failures)
                if isinstance(decision, FailFast | Exhausted):
                    yield decision.error.to_error_event()
                    return
                assert isinstance(decision, TryNext)  # noqa: S101 - closed union, for the type checker

                ref = decision.ref
                started = self._clock.now_utc()
                outcome = CallOutcome.ERROR
                error_code: str | None = ProviderErrorCode.UNKNOWN.value
                retryable: bool | None = False
                first_event_ms: float | None = None
                usage = UsageReport()
                finish_reason: str | None = None
                failure: ProviderError | None = None
                terminal = False
                content_forwarded = False
                upstream: AsyncIterator[ModelEvent] | None = None
                try:
                    model = self._factory(ref)
                    if model is None:
                        failure = ProviderError.of(
                            ProviderErrorCode.CONFIGURATION, ref.provider, ref.model
                        )
                        error_code, retryable = failure.code.value, failure.retryable
                    else:
                        upstream = model.stream(request)
                        outcome = CallOutcome.INCOMPLETE
                        error_code, retryable = None, None
                        async for event in upstream:
                            if first_event_ms is None:
                                first_event_ms = _ms(
                                    (self._clock.now_utc() - started).total_seconds()
                                )
                            if isinstance(event, UsageReport):
                                usage = event
                                yield event
                            elif isinstance(event, TextDelta | ToolCallEvent):
                                content_forwarded = True
                                yield event
                            elif isinstance(event, Completed):
                                terminal = True
                                outcome = CallOutcome.COMPLETED
                                finish_reason = event.finish_reason
                                yield event
                                return
                            elif isinstance(event, ErrorEvent):
                                terminal = True
                                code = _code_of(event)
                                failure = ProviderError.of(code, ref.provider, ref.model)
                                outcome = CallOutcome.ERROR
                                error_code, retryable = code.value, failure.retryable
                                if failure.retryable and not content_forwarded:
                                    break  # fail over; nothing was forwarded
                                yield failure.to_error_event()
                                return
                except (asyncio.CancelledError, GeneratorExit):
                    if not terminal:
                        outcome = CallOutcome.CANCELLED
                        error_code, retryable = None, None
                    raise
                finally:
                    try:
                        aclose = getattr(upstream, "aclose", None)
                        if aclose is not None:
                            await aclose()
                    finally:
                        ended = self._clock.now_utc()
                        self._recorder.record(
                            ModelCallRecord(
                                task=request.task,
                                provider=ref.provider,
                                model=ref.model,
                                fallback=decision.fallback,
                                outcome=outcome,
                                error_code=error_code,
                                retryable=retryable,
                                latency_ms=_ms((ended - started).total_seconds()),
                                first_event_ms=first_event_ms,
                                prompt_tokens=usage.prompt_tokens,
                                completion_tokens=usage.completion_tokens,
                                total_tokens=usage.total_tokens,
                                finish_reason=finish_reason,
                            )
                        )
                        self._record_usage(ref, outcome, usage)

                if failure is None:
                    return  # stream ended with no terminal event: incomplete, nothing to add
                failures.append(failure)

        return _stream_gen()

    def _record_usage(self, ref: ModelRef, outcome: CallOutcome, usage: UsageReport) -> None:
        """Report accepted requests and token usage to the quota accountant.

        Accepted means the attempt reached the provider and produced a first
        event or a terminal outcome; ``CANCELLED`` attempts without usage do
        not count.  Only provider names and counters cross this boundary
        (requirement 8.1: no request content, ever).  Recording failures are
        swallowed by the accountant and never break the stream.
        """
        recorder = self._usage_recorder
        if recorder is None:
            return
        try:
            input_tokens = usage.prompt_tokens if usage.prompt_tokens is not None else 0
            output_tokens = usage.completion_tokens if usage.completion_tokens is not None else 0
            accepted = outcome is not CallOutcome.CANCELLED or input_tokens or output_tokens
            if not accepted:
                return
            recorder.record_usage(
                ref.provider,
                requests=1,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
        except Exception:
            return  # accounting is an availability feature, never a stream failure
