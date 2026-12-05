"""Provider Layer: fallback, fail-fast, cancellation and per-attempt records."""

from __future__ import annotations

import asyncio
import dataclasses
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest

from mellow.adapters.provider_fake import (
    ScriptedChatModel,
    error_script,
    text_reply,
    text_then_error,
    truncated_reply,
)
from mellow.domain.providers.errors import ProviderErrorCode as Code
from mellow.domain.providers.layer import (
    CallOutcome,
    ModelCallRecord,
    ProviderLayer,
)
from mellow.ports.chat_model import (
    ChatModel,
    Completed,
    ErrorEvent,
    Message,
    ModelEvent,
    ModelRef,
    ModelRequest,
    ModelTask,
    ProviderName,
    TextDelta,
    UsageReport,
)

STEP_MS = 10
GROQ = ModelRef("groq", "g-model")
ROUTER = ModelRef("openrouter", "r-model")
NVIDIA = ModelRef("nvidia", "n-model")


class SteppingClock:
    """Each ``now_utc()`` call returns a time ``STEP_MS`` later than the last."""

    def __init__(self) -> None:
        self._base = datetime(2025, 1, 1, 12, 0, 0, tzinfo=UTC)
        self.calls = 0

    def now_utc(self) -> datetime:
        at = self._base + timedelta(milliseconds=STEP_MS * self.calls)
        self.calls += 1
        return at


class ListRecorder:
    def __init__(self) -> None:
        self.records: list[ModelCallRecord] = []

    def record(self, record: ModelCallRecord) -> None:
        self.records.append(record)


class BlockingModel:
    """Model whose stream never yields, to test task cancellation."""

    provider: ProviderName = "groq"
    model = "g-model"

    def __init__(self) -> None:
        self.closed = False

    def stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]:
        return self._run()

    async def _run(self) -> AsyncIterator[ModelEvent]:
        try:
            await asyncio.Event().wait()
            yield Completed("stop")  # pragma: no cover
        finally:
            self.closed = True


def _request(content: str = "hi", task: ModelTask = ModelTask.CHAT) -> ModelRequest:
    return ModelRequest(task=task, messages=(Message("user", content),))


def _fake(ref: ModelRef, *scripts: tuple[ModelEvent, ...]) -> ScriptedChatModel:
    return ScriptedChatModel(scripts, provider=ref.provider, model=ref.model)


def _setup(
    chain: list[ModelRef], models: dict[ModelRef, ChatModel | None]
) -> tuple[ProviderLayer, ListRecorder, list[ModelRef]]:
    recorder = ListRecorder()
    built: list[ModelRef] = []

    def factory(ref: ModelRef) -> ChatModel | None:
        built.append(ref)
        return models[ref]

    layer = ProviderLayer({ModelTask.CHAT: chain}, factory, SteppingClock(), recorder)
    return layer, recorder, built


def _collect(layer: ProviderLayer, request: ModelRequest) -> list[ModelEvent]:
    async def run() -> list[ModelEvent]:
        return [e async for e in layer.stream(request)]

    return asyncio.run(run())


def test_first_model_succeeds() -> None:
    usage = UsageReport(3, 4, 7)
    m1 = _fake(GROQ, text_reply("a", "b", usage=usage))
    layer, rec, _ = _setup([GROQ, ROUTER], {GROQ: m1, ROUTER: None})
    events = _collect(layer, _request())
    assert events == [TextDelta("a"), TextDelta("b"), usage, Completed("stop")]
    assert len(rec.records) == 1
    r = rec.records[0]
    assert (r.task, r.provider, r.model, r.fallback) == (ModelTask.CHAT, "groq", "g-model", False)
    assert r.outcome is CallOutcome.COMPLETED
    assert (r.prompt_tokens, r.completion_tokens, r.total_tokens) == (3, 4, 7)
    assert r.finish_reason == "stop"
    assert r.error_code is None and r.retryable is None
    # clock calls: start (0), first event (1), end (2)
    assert r.first_event_ms == STEP_MS
    assert r.latency_ms == 2 * STEP_MS


def test_tokens_none_when_not_reported() -> None:
    layer, rec, _ = _setup([GROQ], {GROQ: _fake(GROQ, text_reply("a"))})
    _collect(layer, _request())
    r = rec.records[0]
    assert (r.prompt_tokens, r.completion_tokens, r.total_tokens) == (None, None, None)


def test_retryable_error_first_falls_over() -> None:
    m1 = _fake(GROQ, error_script(Code.RATE_LIMITED, "groq", "g-model"))
    m2 = _fake(ROUTER, text_reply("ok"))
    layer, rec, _ = _setup([GROQ, ROUTER], {GROQ: m1, ROUTER: m2})
    events = _collect(layer, _request())
    assert events == [TextDelta("ok"), Completed("stop")]
    assert [r.fallback for r in rec.records] == [False, True]
    assert [r.provider for r in rec.records] == ["groq", "openrouter"]
    assert rec.records[0].outcome is CallOutcome.ERROR
    assert rec.records[0].error_code == "rate_limited"
    assert rec.records[0].retryable is True
    assert rec.records[1].outcome is CallOutcome.COMPLETED


def test_fatal_error_fails_fast() -> None:
    m1 = _fake(GROQ, error_script(Code.AUTH, "groq", "g-model"))
    m2 = _fake(ROUTER, text_reply("never"))
    layer, rec, built = _setup([GROQ, ROUTER], {GROQ: m1, ROUTER: m2})
    events = _collect(layer, _request())
    assert len(events) == 1
    assert isinstance(events[0], ErrorEvent) and events[0].code == "auth"
    assert m2.requests == ()
    assert built == [GROQ]
    assert len(rec.records) == 1 and rec.records[0].retryable is False


def test_full_chain_retryable_exhaustion_one_final_error() -> None:
    m1 = _fake(GROQ, error_script(Code.TIMEOUT, "groq", "g-model"))
    m2 = _fake(ROUTER, error_script(Code.SERVER_ERROR, "openrouter", "r-model"))
    layer, rec, _ = _setup([GROQ, ROUTER], {GROQ: m1, ROUTER: m2})
    events = _collect(layer, _request())
    assert len(events) == 1
    assert isinstance(events[0], ErrorEvent)
    assert events[0].code == "server_error" and events[0].retryable is True
    assert len(rec.records) == 2


def test_error_after_text_is_not_failed_over() -> None:
    m1 = _fake(GROQ, text_then_error(["partial"], Code.CONNECTION, "groq", "g-model"))
    m2 = _fake(ROUTER, text_reply("other"))
    layer, rec, built = _setup([GROQ, ROUTER], {GROQ: m1, ROUTER: m2})
    events = _collect(layer, _request())
    assert events[0] == TextDelta("partial")
    assert isinstance(events[1], ErrorEvent) and len(events) == 2
    assert m2.requests == () and built == [GROQ]
    assert len(rec.records) == 1
    assert rec.records[0].outcome is CallOutcome.ERROR


def test_usage_then_error_counts_as_no_content() -> None:
    usage = UsageReport(1, None, None)
    m1 = _fake(GROQ, (usage, *error_script(Code.RATE_LIMITED, "groq", "g-model")))
    m2 = _fake(ROUTER, text_reply("ok"))
    layer, rec, _ = _setup([GROQ, ROUTER], {GROQ: m1, ROUTER: m2})
    events = _collect(layer, _request())
    assert events == [usage, TextDelta("ok"), Completed("stop")]
    assert len(rec.records) == 2
    assert rec.records[0].prompt_tokens == 1


def test_truncated_stream_is_incomplete_and_not_failed_over() -> None:
    m1 = _fake(GROQ, truncated_reply("a", "b"))
    m2 = _fake(ROUTER, text_reply("other"))
    layer, rec, _ = _setup([GROQ, ROUTER], {GROQ: m1, ROUTER: m2})
    events = _collect(layer, _request())
    assert events == [TextDelta("a"), TextDelta("b")]
    assert m2.requests == ()
    assert len(rec.records) == 1
    assert rec.records[0].outcome is CallOutcome.INCOMPLETE


def test_consumer_close_records_cancelled_and_closes_upstream() -> None:
    m1 = _fake(GROQ, text_reply("a", "b", "c"))
    layer, rec, _ = _setup([GROQ], {GROQ: m1})

    async def run() -> None:
        gen = layer.stream(_request())
        assert await gen.__anext__() == TextDelta("a")
        await gen.aclose()

    asyncio.run(run())
    assert m1.cancelled_streams == 1 and m1.completed_streams == 0
    assert len(rec.records) == 1
    assert rec.records[0].outcome is CallOutcome.CANCELLED


def test_task_cancellation_propagates_and_is_recorded() -> None:
    blocking = BlockingModel()
    layer, rec, _ = _setup([GROQ], {GROQ: blocking})

    async def run() -> None:
        async def consume() -> None:
            async for _ in layer.stream(_request()):
                pass

        task = asyncio.create_task(consume())
        for _ in range(3):
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
    assert blocking.closed
    assert len(rec.records) == 1
    assert rec.records[0].outcome is CallOutcome.CANCELLED


def test_empty_chain_yields_configuration_error_and_creates_no_model() -> None:
    layer, rec, built = _setup([], {})
    events = _collect(layer, _request())
    assert len(events) == 1
    assert isinstance(events[0], ErrorEvent) and events[0].code == "configuration"
    assert built == [] and rec.records == []


def test_unconfigured_task_yields_configuration_error() -> None:
    layer, rec, built = _setup([GROQ], {GROQ: None})
    events = _collect(layer, _request(task=ModelTask.EVALUATION))
    assert [e.code for e in events if isinstance(e, ErrorEvent)] == ["configuration"]
    assert built == [] and rec.records == []


def test_factory_none_is_fatal_configuration_attempt() -> None:
    m2 = _fake(ROUTER, text_reply("never"))
    layer, rec, built = _setup([GROQ, ROUTER], {GROQ: None, ROUTER: m2})
    events = _collect(layer, _request())
    assert len(events) == 1
    assert isinstance(events[0], ErrorEvent) and events[0].code == "configuration"
    assert built == [GROQ] and m2.requests == ()
    assert len(rec.records) == 1
    r = rec.records[0]
    assert r.outcome is CallOutcome.ERROR and r.error_code == "configuration"
    assert r.retryable is False and r.first_event_ms is None and r.fallback is False


def test_unexpected_exception_propagates_and_is_recorded() -> None:
    class Boom:
        provider: ProviderName = "groq"
        model = "g-model"

        def stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]:
            raise RuntimeError("programmer error")

    layer, rec, _ = _setup([GROQ, ROUTER], {GROQ: Boom(), ROUTER: None})
    with pytest.raises(RuntimeError):
        _collect(layer, _request())
    assert len(rec.records) == 1
    assert rec.records[0].outcome is CallOutcome.ERROR
    assert rec.records[0].error_code == "unknown"


def test_same_request_reaches_every_fallback() -> None:
    m1 = _fake(GROQ, error_script(Code.TIMEOUT, "groq", "g-model"))
    m2 = _fake(ROUTER, error_script(Code.CONNECTION, "openrouter", "r-model"))
    m3 = _fake(NVIDIA, text_reply("ok"))
    layer, rec, _ = _setup([GROQ, ROUTER, NVIDIA], {GROQ: m1, ROUTER: m2, NVIDIA: m3})
    request = _request("same")
    _collect(layer, request)
    assert m1.requests == m2.requests == m3.requests == (request,)
    assert [r.fallback for r in rec.records] == [False, True, True]


def test_no_secret_in_records_or_errors() -> None:
    secret = "sk-" + "".join(chr(97 + i % 26) for i in range(24))
    m1 = _fake(GROQ, text_then_error([secret], Code.CONNECTION, "groq", "g-model"))
    layer, rec, _ = _setup([GROQ], {GROQ: m1})
    events = _collect(layer, _request(secret))
    errors = [e for e in events if isinstance(e, ErrorEvent)]
    assert errors and all(secret not in repr(e) for e in errors)
    assert all(secret not in repr(r) for r in rec.records)


def test_records_are_frozen() -> None:
    layer, rec, _ = _setup([GROQ], {GROQ: _fake(GROQ, text_reply("a"))})
    _collect(layer, _request())
    with pytest.raises(dataclasses.FrozenInstanceError):
        rec.records[0].provider = "x"  # type: ignore[misc]
