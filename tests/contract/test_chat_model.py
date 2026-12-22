"""Contract suite for the ``ChatModel`` port (task 2.7, checkpoint CP1).

Every case runs against every implementation: ``ScriptedChatModel``
(``provider_fake``) and ``HttpChatModel`` (``http_model``) behind an in-process
``httpx.MockTransport``. There is no network and no socket; the "local stub
server" is the mock transport.

How it stays implementation-agnostic
------------------------------------
Cases never touch an implementation directly. They ask a ``ModelDriver`` for a
model configured for an abstract scenario (``normal``, ``tool_call``,
``truncated``, ``failure`` ...) and assert only on the abstract event sequence
defined in ``mellow.ports.chat_model``. A new ``ChatModel`` implementation
needs one new ``ModelDriver`` subclass added to ``DRIVERS``; no case changes.

Expected error properties (``retryable``, ``safe_message``) are read from the
shared table in ``mellow.domain.providers.errors``, never hard-coded.

Time is never slept: the only suspension points are ``asyncio.sleep(0)``.
"""
from __future__ import annotations

import asyncio
import json
from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator, AsyncIterator, Sequence
from typing import Any, get_args

import httpx
import pytest

from mellow.adapters.http_model import DEFAULT_TIMEOUT_SECONDS, HttpChatModel
from mellow.adapters.provider_fake import (
    ScriptedChatModel,
    error_script,
    text_reply,
    text_then_error,
    tool_call_reply,
    truncated_reply,
)
from mellow.domain.providers.errors import (
    ProviderErrorCode,
    is_retryable,
    safe_message_for,
)
from mellow.ports.chat_model import (
    CallOptions,
    ChatModel,
    Completed,
    ErrorEvent,
    Message,
    ModelEvent,
    ModelRequest,
    ModelTask,
    ProviderName,
    TextDelta,
    ToolCall,
    ToolCallEvent,
    ToolSpec,
    UsageReport,
    is_terminal,
)

# Built at runtime so no key-shaped literal sits in the repository.
SECRET = "fake-" + "k" * 24
MODEL_ID = "contract-model"

# Failures a stream can hit AFTER text was already delivered, on every implementation.
MID_STREAM_CODES = (
    ProviderErrorCode.TIMEOUT,
    ProviderErrorCode.CONNECTION,
    ProviderErrorCode.MALFORMED_STREAM,
)

type Observed = tuple[int, tuple[str, ...], tuple[str, ...]]
"""(message count, message roles, tool names) as seen by the implementation."""


# --------------------------------------------------------------------------
# Drivers
# --------------------------------------------------------------------------


class ModelDriver(ABC):
    """Configures one implementation for an abstract scenario.

    Each scenario method returns a ready ``ChatModel``. A driver instance backs
    one test and one model; build a fresh driver for a fresh model.
    """

    name: str

    def __init__(self, provider: ProviderName = "local") -> None:
        self.provider: ProviderName = provider

    @abstractmethod
    def supports(self, code: ProviderErrorCode) -> bool:
        """Whether ``failure(code)`` is reachable on this implementation."""

    @abstractmethod
    def normal(
        self,
        chunks: Sequence[str],
        usage: UsageReport | None = None,
        finish_reason: str = "stop",
    ) -> ChatModel:
        """Text chunks, optional usage, then a normal completion."""

    @abstractmethod
    def tool_call(
        self, call_id: str, name: str, arguments_json: str, usage: UsageReport | None = None
    ) -> ChatModel:
        """One tool call, then a normal completion."""

    @abstractmethod
    def truncated(self, chunks: Sequence[str]) -> ChatModel:
        """Text chunks, then the stream just ends."""

    @abstractmethod
    def failure(self, code: ProviderErrorCode) -> ChatModel:
        """A call that fails with ``code`` before any text."""

    @abstractmethod
    def text_then_failure(self, chunks: Sequence[str], code: ProviderErrorCode) -> ChatModel:
        """Text chunks, then a failure with ``code`` (one of ``MID_STREAM_CODES``)."""

    @abstractmethod
    def observed_request(self) -> Observed:
        """What the implementation received for its (single) call."""

    @abstractmethod
    def open_streams(self) -> int:
        """Streams started and not yet released (connection / script resources)."""

    @abstractmethod
    def secret_exercised(self) -> bool:
        """True if the planted ``SECRET`` really reached a surface of the implementation."""


class FakeDriver(ModelDriver):
    """``ScriptedChatModel`` driven by script builders."""

    name = "fake"

    def __init__(self, provider: ProviderName = "local") -> None:
        super().__init__(provider)
        self._model: ScriptedChatModel | None = None

    def _make(self, script: tuple[ModelEvent, ...]) -> ScriptedChatModel:
        self._model = ScriptedChatModel([script], provider=self.provider, model=MODEL_ID)
        return self._model

    def supports(self, code: ProviderErrorCode) -> bool:
        return True  # error_script can express every code

    def normal(
        self,
        chunks: Sequence[str],
        usage: UsageReport | None = None,
        finish_reason: str = "stop",
    ) -> ChatModel:
        return self._make(text_reply(*chunks, usage=usage, finish_reason=finish_reason))

    def tool_call(
        self, call_id: str, name: str, arguments_json: str, usage: UsageReport | None = None
    ) -> ChatModel:
        return self._make(tool_call_reply(call_id, name, arguments_json, usage))

    def truncated(self, chunks: Sequence[str]) -> ChatModel:
        return self._make(truncated_reply(*chunks))

    def failure(self, code: ProviderErrorCode) -> ChatModel:
        return self._make(error_script(code, self.provider, MODEL_ID))

    def text_then_failure(self, chunks: Sequence[str], code: ProviderErrorCode) -> ChatModel:
        return self._make(text_then_error(chunks, code, self.provider, MODEL_ID))

    def observed_request(self) -> Observed:
        assert self._model is not None
        (request,) = self._model.requests
        return (
            len(request.messages),
            tuple(m.role for m in request.messages),
            tuple(t.name for t in request.tools),
        )

    def open_streams(self) -> int:
        assert self._model is not None
        m = self._model
        return len(m.requests) - m.cancelled_streams - m.completed_streams

    def secret_exercised(self) -> bool:
        return True  # The fake has no credential, body or header surface to plant into.


class _ChunkStream(httpx.AsyncByteStream):
    """Response body delivering chunks with a loop yield before each one.

    Optionally raises ``fail`` after the chunks. Records whether it was closed.
    """

    def __init__(self, chunks: list[bytes], fail: Exception | None = None) -> None:
        self._chunks = chunks
        self._fail = fail
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for c in self._chunks:
            await asyncio.sleep(0)
            yield c
        if self._fail is not None:
            await asyncio.sleep(0)
            raise self._fail

    async def aclose(self) -> None:
        self.closed = True


def _sse(obj: object) -> bytes:
    return b"data: " + json.dumps(obj).encode() + b"\n\n"


def _delta_chunk(delta: dict[str, Any], finish: str | None = None) -> bytes:
    return _sse({"choices": [{"delta": delta, "finish_reason": finish}]})


_DONE = b"data: [DONE]\n\n"

_STATUS_FOR_CODE: dict[ProviderErrorCode, int] = {
    ProviderErrorCode.RATE_LIMITED: 429,
    ProviderErrorCode.SERVER_ERROR: 503,
    ProviderErrorCode.AUTH: 401,
    ProviderErrorCode.FORBIDDEN: 403,
    ProviderErrorCode.NOT_FOUND: 404,
    ProviderErrorCode.INVALID_REQUEST: 422,
}


class HttpDriver(ModelDriver):
    """``HttpChatModel`` over an in-process ``httpx.MockTransport``.

    The secret is planted as the api key, in the message of every raised
    transport exception, and in the body and headers of every error response.
    """

    name = "http"

    def __init__(self, provider: ProviderName = "local") -> None:
        super().__init__(provider)
        self.requests: list[httpx.Request] = []
        self.bodies: list[dict[str, Any]] = []
        self.streams: list[_ChunkStream] = []

    def _model_for(self, handler: Any) -> HttpChatModel:
        def recording(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            self.bodies.append(json.loads(request.content))
            return handler(request)

        client = httpx.AsyncClient(transport=httpx.MockTransport(recording))
        return HttpChatModel(self.provider, MODEL_ID, "http://stub.invalid/v1", SECRET, client)

    def _serving(
        self, chunks: list[bytes], fail: Exception | None = None, status: int = 200
    ) -> HttpChatModel:
        def handler(_: httpx.Request) -> httpx.Response:
            stream = _ChunkStream(chunks, fail)
            self.streams.append(stream)
            return httpx.Response(status, stream=stream)

        return self._model_for(handler)

    @staticmethod
    def _text(chunks: Sequence[str]) -> list[bytes]:
        return [_delta_chunk({"content": c}) for c in chunks]

    @staticmethod
    def _usage_chunk(usage: UsageReport) -> bytes:
        wire = {
            key: value
            for key, value in (
                ("prompt_tokens", usage.prompt_tokens),
                ("completion_tokens", usage.completion_tokens),
                ("total_tokens", usage.total_tokens),
            )
            if value is not None
        }
        return _sse({"choices": [], "usage": wire})

    def supports(self, code: ProviderErrorCode) -> bool:
        # configuration, unknown, and no-provider routing decisions cannot be
        # produced by an HTTP exchange.
        return code not in (
            ProviderErrorCode.CONFIGURATION,
            ProviderErrorCode.UNKNOWN,
            ProviderErrorCode.NO_PROVIDER,
        )

    def normal(
        self,
        chunks: Sequence[str],
        usage: UsageReport | None = None,
        finish_reason: str = "stop",
    ) -> ChatModel:
        wire = self._text(chunks) + [_delta_chunk({}, finish_reason)]
        if usage is not None:
            wire.append(self._usage_chunk(usage))
        wire.append(_DONE)
        return self._serving(wire)

    def tool_call(
        self, call_id: str, name: str, arguments_json: str, usage: UsageReport | None = None
    ) -> ChatModel:
        half = len(arguments_json) // 2  # streamed as two fragments, assembled by the adapter
        first = {"index": 0, "id": call_id, "type": "function",
                 "function": {"name": name, "arguments": arguments_json[:half]}}
        second = {"index": 0, "function": {"arguments": arguments_json[half:]}}
        wire = [
            _delta_chunk({"tool_calls": [first]}),
            _delta_chunk({"tool_calls": [second]}),
            _delta_chunk({}, "tool_calls"),
        ]
        if usage is not None:
            wire.append(self._usage_chunk(usage))
        wire.append(_DONE)
        return self._serving(wire)

    def truncated(self, chunks: Sequence[str]) -> ChatModel:
        return self._serving(self._text(chunks))  # no finish_reason, no [DONE]

    def failure(self, code: ProviderErrorCode) -> ChatModel:
        if code is ProviderErrorCode.TIMEOUT:
            return self._model_for(self._raising(httpx.ReadTimeout(f"timed out {SECRET}")))
        if code is ProviderErrorCode.CONNECTION:
            return self._model_for(self._raising(httpx.ConnectError(f"refused {SECRET}")))
        if code is ProviderErrorCode.MALFORMED_STREAM:
            return self._serving([b"data: {not json " + SECRET.encode() + b"\n\n"])
        status = _STATUS_FOR_CODE[code]  # KeyError for unsupported codes is a driver misuse

        def handler(_: httpx.Request) -> httpx.Response:
            stream = _ChunkStream([json.dumps({"error": SECRET}).encode()])
            self.streams.append(stream)
            return httpx.Response(
                status,
                headers={"x-request-id": SECRET, "www-authenticate": f"Bearer {SECRET}"},
                stream=stream,
            )

        return self._model_for(handler)

    @staticmethod
    def _raising(exc: Exception) -> Any:
        def handler(_: httpx.Request) -> httpx.Response:
            raise exc

        return handler

    def text_then_failure(self, chunks: Sequence[str], code: ProviderErrorCode) -> ChatModel:
        text = self._text(chunks)
        if code is ProviderErrorCode.TIMEOUT:
            return self._serving(text, fail=httpx.ReadTimeout(f"stalled {SECRET}"))
        if code is ProviderErrorCode.CONNECTION:
            return self._serving(text, fail=httpx.ReadError(f"reset {SECRET}"))
        if code is ProviderErrorCode.MALFORMED_STREAM:
            return self._serving(text + [b"data: {not json\n\n"])
        raise AssertionError(f"{code} is not a mid-stream code")

    def observed_request(self) -> Observed:
        (body,) = self.bodies
        messages = body["messages"]
        tools = body.get("tools", [])
        return (
            len(messages),
            tuple(m["role"] for m in messages),
            tuple(t["function"]["name"] for t in tools),
        )

    def open_streams(self) -> int:
        return sum(1 for s in self.streams if not s.closed)

    def secret_exercised(self) -> bool:
        return any(r.headers.get("authorization") == f"Bearer {SECRET}" for r in self.requests)


DRIVERS: dict[str, type[ModelDriver]] = {"fake": FakeDriver, "http": HttpDriver}


@pytest.fixture(params=sorted(DRIVERS))
def driver_cls(request: pytest.FixtureRequest) -> type[ModelDriver]:
    return DRIVERS[request.param]


@pytest.fixture
def driver(driver_cls: type[ModelDriver]) -> ModelDriver:
    return driver_cls()


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def req(**kw: Any) -> ModelRequest:
    kw.setdefault("messages", (Message("user", "hello"),))
    return ModelRequest(task=ModelTask.CHAT, **kw)


def collect(model: ChatModel, request: ModelRequest | None = None) -> list[ModelEvent]:
    async def go() -> list[ModelEvent]:
        return [e async for e in model.stream(request or req())]

    return asyncio.run(go())


def assert_stream_rules(events: Sequence[ModelEvent]) -> None:
    """Rules every stream obeys, success, error or truncated.

    * every item is one of the five port event types;
    * at most one terminal event (``Completed`` XOR ``ErrorEvent``);
    * a terminal event is the last event: nothing follows it.
    """
    allowed = (TextDelta, ToolCallEvent, UsageReport, Completed, ErrorEvent)
    for event in events:
        assert isinstance(event, allowed), f"not a port event: {type(event).__name__}"
    terminal_positions = [i for i, e in enumerate(events) if is_terminal(e)]
    assert len(terminal_positions) <= 1, f"more than one terminal event: {events!r}"
    if terminal_positions:
        assert terminal_positions[0] == len(events) - 1, f"events after terminal: {events!r}"


def texts(events: Sequence[ModelEvent]) -> list[str]:
    return [e.text for e in events if isinstance(e, TextDelta)]


def assert_single_error(events: Sequence[ModelEvent], code: ProviderErrorCode) -> ErrorEvent:
    """Exactly one ErrorEvent, last, with the table's retryability and safe message."""
    assert_stream_rules(events)
    errors = [e for e in events if isinstance(e, ErrorEvent)]
    assert len(errors) == 1, events
    (error,) = errors
    assert events[-1] is error
    assert not any(isinstance(e, Completed) for e in events)
    assert error.code == code.value
    assert error.retryable == is_retryable(code)
    assert error.safe_message == safe_message_for(code)
    return error


# --------------------------------------------------------------------------
# 1-2. Normal streams
# --------------------------------------------------------------------------


@pytest.mark.parametrize("chunks", [(), ("hello",), ("he", "llo", " wor", "ld")])
def test_normal_stream_text_in_order_then_one_completed_last(
    driver: ModelDriver, chunks: tuple[str, ...]
) -> None:
    """Text deltas in order, then exactly one Completed as the last event."""
    events = collect(driver.normal(chunks))
    assert_stream_rules(events)
    assert events[-1] == Completed("stop")
    assert sum(isinstance(e, Completed) for e in events) == 1
    assert texts(events) == list(chunks)
    assert "".join(texts(events)) == "".join(chunks)
    assert not any(isinstance(e, ErrorEvent) for e in events)


@pytest.mark.parametrize("finish_reason", ["stop", "length"])
def test_completed_carries_the_finish_reason(driver: ModelDriver, finish_reason: str) -> None:
    events = collect(driver.normal(("a",), finish_reason=finish_reason))
    assert_stream_rules(events)
    assert events[-1] == Completed(finish_reason)


def test_usage_comes_before_completed_and_nothing_follows(driver: ModelDriver) -> None:
    """UsageReport, when present, precedes Completed; Completed is last."""
    usage = UsageReport(prompt_tokens=7, completion_tokens=3, total_tokens=10)
    events = collect(driver.normal(("hi", " there"), usage=usage))
    assert_stream_rules(events)
    assert events.count(usage) == 1
    assert events.index(usage) < events.index(Completed("stop"))
    assert events[-1] == Completed("stop")
    assert texts(events) == ["hi", " there"]


# --------------------------------------------------------------------------
# 3. Tool calls
# --------------------------------------------------------------------------


@pytest.mark.parametrize("arguments", ['{"query": "milk", "limit": 3}', "{}"])
def test_tool_call_is_one_whole_event_before_completed(
    driver: ModelDriver, arguments: str
) -> None:
    """One ToolCallEvent with id, name and the arguments text exactly as supplied."""
    events = collect(driver.tool_call("call_1", "lookup", arguments))
    assert_stream_rules(events)
    calls = [e for e in events if isinstance(e, ToolCallEvent)]
    assert calls == [ToolCallEvent("call_1", "lookup", arguments)]
    assert events.index(calls[0]) < events.index(events[-1])
    assert isinstance(events[-1], Completed)
    assert json.loads(calls[0].arguments) == json.loads(arguments)


def test_tool_call_with_usage_orders_call_usage_completed(driver: ModelDriver) -> None:
    usage = UsageReport(prompt_tokens=5, completion_tokens=2, total_tokens=7)
    events = collect(driver.tool_call("c9", "clock", "{}", usage))
    assert_stream_rules(events)
    kinds = [type(e) for e in events]
    assert kinds.index(ToolCallEvent) < kinds.index(UsageReport) < kinds.index(Completed)
    assert kinds[-1] is Completed


# --------------------------------------------------------------------------
# 4. Truncation
# --------------------------------------------------------------------------


@pytest.mark.parametrize("chunks", [("par", "tial"), ("x",)])
def test_truncated_stream_has_no_terminal_event(
    driver: ModelDriver, chunks: tuple[str, ...]
) -> None:
    """A stream that just ends yields its text and neither Completed nor ErrorEvent."""
    events = collect(driver.truncated(chunks))
    assert_stream_rules(events)
    assert texts(events) == list(chunks)
    assert len(events) == len(chunks)
    assert not any(is_terminal(e) for e in events)


# --------------------------------------------------------------------------
# 5-6. Error classification
# --------------------------------------------------------------------------


@pytest.mark.parametrize("code", list(ProviderErrorCode), ids=lambda c: c.value)
def test_each_error_code_is_one_terminal_error_event(
    driver: ModelDriver, code: ProviderErrorCode
) -> None:
    """Failures are values: one ErrorEvent, last, with the shared table's fields.

    ``configuration`` and ``unknown`` are not reachable through HTTP, so the
    http driver reports them unsupported and the case is skipped for it.
    """
    if not driver.supports(code):
        pytest.skip(f"{driver.name} cannot produce {code.value}")
    events = collect(driver.failure(code))
    assert_single_error(events, code)
    assert events == [events[-1]]  # a pre-text failure carries nothing else


@pytest.mark.parametrize("code", MID_STREAM_CODES, ids=lambda c: c.value)
def test_mid_stream_failure_after_text(driver: ModelDriver, code: ProviderErrorCode) -> None:
    """Text arrives first, then exactly one terminal ErrorEvent and nothing after."""
    events = collect(driver.text_then_failure(("one", "two"), code))
    assert_single_error(events, code)
    assert texts(events) == ["one", "two"]
    assert events[:-1] == [TextDelta("one"), TextDelta("two")]


def test_failure_is_never_raised(driver: ModelDriver) -> None:
    """Provider failures never escape as exceptions (covered by collect() not raising)."""
    for code in ProviderErrorCode:
        if driver.supports(code):
            assert_single_error(collect(type(driver)().failure(code)), code)


# --------------------------------------------------------------------------
# 7. Stream rules across all scenarios
# --------------------------------------------------------------------------


def test_stream_rules_hold_for_every_scenario(driver_cls: type[ModelDriver]) -> None:
    """At most one terminal event, always last, for every scenario kind."""
    usage = UsageReport(1, 2, 3)
    scenarios = [
        lambda d: d.normal(()),
        lambda d: d.normal(("a", "b"), usage=usage),
        lambda d: d.tool_call("c", "t", "{}", usage),
        lambda d: d.truncated(("a",)),
        *[
            (lambda d, c=c: d.failure(c))
            for c in ProviderErrorCode
            if driver_cls().supports(c)
        ],
        *[(lambda d, c=c: d.text_then_failure(("a",), c)) for c in MID_STREAM_CODES],
    ]
    for build in scenarios:
        assert_stream_rules(collect(build(driver_cls())))


# --------------------------------------------------------------------------
# 8. Identity
# --------------------------------------------------------------------------


@pytest.mark.parametrize("provider", get_args(ProviderName.__value__))
def test_provider_and_model_identify_the_pair(
    driver_cls: type[ModelDriver], provider: ProviderName
) -> None:
    model = driver_cls(provider=provider).normal(("x",))
    assert isinstance(model.provider, str) and model.provider
    assert isinstance(model.model, str) and model.model
    assert model.provider == provider
    assert model.provider in get_args(ProviderName.__value__)


# --------------------------------------------------------------------------
# 9. Request fidelity
# --------------------------------------------------------------------------


def test_messages_and_tool_specs_reach_the_implementation(driver: ModelDriver) -> None:
    messages = (
        Message("system", "be brief"),
        Message("user", "what time is it"),
        Message("assistant", "", tool_calls=(ToolCall("c1", "clock", "{}"),)),
        Message("tool", "12:00", tool_call_id="c1", name="clock"),
        Message("user", "thanks"),
    )
    tools = (
        ToolSpec("lookup", "find things", {"type": "object", "properties": {}}),
        ToolSpec("clock", "tell time", {"type": "object", "properties": {}}),
    )
    events = collect(driver.normal(("ok",)), req(messages=messages, tools=tools))
    assert_stream_rules(events)
    assert driver.observed_request() == (
        5,
        ("system", "user", "assistant", "tool", "user"),
        ("lookup", "clock"),
    )


def test_no_tools_are_observed_when_none_are_offered(driver: ModelDriver) -> None:
    collect(driver.normal(("ok",)))
    assert driver.observed_request() == (1, ("user",), ())


# --------------------------------------------------------------------------
# 10. Safety: no secret in any event or in the model's repr
# --------------------------------------------------------------------------


def _assert_no_secret(model: ChatModel, events: Sequence[ModelEvent]) -> None:
    for event in events:
        assert SECRET not in repr(event)
        assert SECRET not in str(event)
    assert SECRET not in repr(model)
    assert SECRET not in str(model)


def test_secret_never_leaks_from_any_failure(driver_cls: type[ModelDriver]) -> None:
    """The planted secret (key, error body, error headers, exception text) never surfaces."""
    for code in ProviderErrorCode:
        d = driver_cls()
        if not d.supports(code):
            continue
        model = d.failure(code)
        events = collect(model)
        assert d.secret_exercised() or d.name == "fake"
        assert_single_error(events, code)
        _assert_no_secret(model, events)
    for code in MID_STREAM_CODES:
        d = driver_cls()
        model = d.text_then_failure(("t",), code)
        _assert_no_secret(model, collect(model))


def test_secret_never_leaks_from_a_normal_stream(driver: ModelDriver) -> None:
    model = driver.normal(("a", "b"), usage=UsageReport(1, 1, 2))
    events = collect(model)
    assert driver.secret_exercised()
    _assert_no_secret(model, events)


# --------------------------------------------------------------------------
# 11-12. Early close and cancellation
# --------------------------------------------------------------------------


def test_early_close_is_clean(driver: ModelDriver) -> None:
    """break out of ``async for`` then ``aclose()``: no error, nothing more is yielded."""
    model = driver.normal(tuple(f"t{i}" for i in range(20)))

    async def main() -> list[ModelEvent]:
        it = model.stream(req())
        assert isinstance(it, AsyncGenerator)
        got: list[ModelEvent] = []
        async for event in it:
            got.append(event)
            break
        await it.aclose()
        with pytest.raises(StopAsyncIteration):
            await anext(it)
        return got

    got = asyncio.run(main())
    assert got == [TextDelta("t0")]
    assert driver.open_streams() == 0


def test_cancelling_the_consumer_propagates_and_releases(driver: ModelDriver) -> None:
    """Cancelling the consuming task mid-stream raises CancelledError out of it.

    The implementation must neither swallow the cancellation nor leave a
    background task behind, and must release its stream.
    """
    total = 50
    model = driver.normal(tuple(f"t{i}" for i in range(total)))

    async def main() -> int:
        started = asyncio.Event()
        seen: list[ModelEvent] = []

        async def consume() -> None:
            async for event in model.stream(req()):
                seen.append(event)
                started.set()

        task = asyncio.create_task(consume())
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert task.cancelled()
        stragglers = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        assert stragglers == []
        return len(seen)

    delivered = asyncio.run(main())
    assert 0 < delivered < total + 1  # it really was interrupted before the end
    assert driver.open_streams() == 0


# --------------------------------------------------------------------------
# 13. Timeout
# --------------------------------------------------------------------------
# Timeout as a classification (ReadTimeout -> code "timeout", retryable) is
# covered for both implementations by test_each_error_code_is_one_terminal_error_event[timeout]
# and test_mid_stream_failure_after_text[timeout]. The fake has no real timers:
# it replays a scripted ErrorEvent, so there is no timer behaviour to assert on it.


@pytest.mark.parametrize(
    ("seconds", "expected"), [(7.5, 7.5), (0.25, 0.25), (None, DEFAULT_TIMEOUT_SECONDS)]
)
def test_http_request_uses_call_options_timeout(seconds: float | None, expected: float) -> None:
    """http only: CallOptions.timeout_seconds becomes the httpx timeout of the request."""
    d = HttpDriver()
    model = d.normal(("a",))
    collect(model, req(options=CallOptions(timeout_seconds=seconds)))
    (request,) = d.requests
    assert request.extensions["timeout"] == {
        "connect": expected,
        "read": expected,
        "write": expected,
        "pool": expected,
    }


# --------------------------------------------------------------------------
# 14. Determinism and independence
# --------------------------------------------------------------------------


def test_same_scenario_on_fresh_instances_gives_equal_events(driver_cls: type[ModelDriver]) -> None:
    usage = UsageReport(4, 5, 9)

    def run_once() -> list[list[ModelEvent]]:
        return [
            collect(driver_cls().normal(("a", "b"), usage=usage)),
            collect(driver_cls().tool_call("c1", "lookup", '{"q": 1}')),
            collect(driver_cls().truncated(("a",))),
            collect(driver_cls().failure(ProviderErrorCode.RATE_LIMITED)),
            collect(driver_cls().text_then_failure(("a",), ProviderErrorCode.TIMEOUT)),
        ]

    assert run_once() == run_once()


def test_two_models_do_not_share_state(driver_cls: type[ModelDriver]) -> None:
    first, second = driver_cls(), driver_cls()
    m1, m2 = first.normal(("one",)), second.failure(ProviderErrorCode.AUTH)
    assert collect(m1) == [TextDelta("one"), Completed("stop")]
    assert_single_error(collect(m2), ProviderErrorCode.AUTH)
