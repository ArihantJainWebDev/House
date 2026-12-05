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
from mellow.shared.types import Err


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
    ) -> None:
        self._chains = chains
        self._factory = factory
        self._clock = clock
        self._recorder = recorder

    async def stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]:
        """Yield the events of the first model that serves the request.

        The same ``request`` object is sent unchanged to every fallback.
        """
        resolved = resolve_chain(request.task, self._chains)
        if isinstance(resolved, Err):
            yield resolved.error.to_error_event()
            return
        chain = resolved.value

        failures: list[ProviderError] = []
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

            if failure is None:
                return  # stream ended with no terminal event: incomplete, nothing to add
            failures.append(failure)
