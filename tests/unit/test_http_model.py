"""Unit tests for ``HttpChatModel`` using ``httpx.MockTransport`` only (no sockets)."""
from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from typing import Any, get_args

import httpx
import pytest

from mellow.adapters.http_model import (
    GROQ_BASE_URL,
    NVIDIA_BASE_URL,
    OPENROUTER_BASE_URL,
    HttpChatModel,
    default_base_url,
)
from mellow.ports.chat_model import (
    CallOptions,
    Completed,
    ErrorEvent,
    Message,
    ModelRequest,
    ModelTask,
    ProviderName,
    TextDelta,
    ToolCall,
    ToolCallEvent,
    ToolSpec,
    UsageReport,
)

FAKE_KEY = "fake-" + "k" * 24
FAKE_BODY_SECRET = "sk-" + "b" * 24


def sse(obj: object) -> bytes:
    return b"data: " + json.dumps(obj).encode() + b"\n\n"


def chunk(delta: dict | None = None, finish: str | None = None) -> bytes:
    return sse({"choices": [{"delta": delta or {}, "finish_reason": finish}]})


DONE = b"data: [DONE]\n\n"
USAGE = sse({"choices": [], "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10}})


class ChunkStream(httpx.AsyncByteStream):
    """Delivers the given chunks, then optionally raises ``fail``; records close."""

    def __init__(self, chunks: list[bytes], fail: Exception | None = None, hang: bool = False) -> None:
        self.chunks, self.fail, self.hang = chunks, fail, hang
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for c in self.chunks:
            yield c
        if self.fail is not None:
            raise self.fail
        if self.hang:
            await asyncio.Event().wait()

    async def aclose(self) -> None:
        self.closed = True


def make_model(
    handler: Callable[[httpx.Request], httpx.Response],
    provider: ProviderName = "groq",
    base_url: str = GROQ_BASE_URL,
    api_key: str | None = FAKE_KEY,
) -> HttpChatModel:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return HttpChatModel(provider, "m-1", base_url, api_key, client)


def stream_response(chunks: list[bytes], **kw: Any) -> Callable[[httpx.Request], httpx.Response]:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=ChunkStream(chunks, **kw))

    return handler


def req(**kw: Any) -> ModelRequest:
    kw.setdefault("messages", (Message("user", "hello"),))
    return ModelRequest(task=ModelTask.CHAT, **kw)


def collect(model: HttpChatModel, request: ModelRequest | None = None) -> list:
    async def go() -> list:
        return [e async for e in model.stream(request or req())]

    return asyncio.run(go())


# -- request shape -----------------------------------------------------------


@pytest.mark.parametrize(
    ("provider", "base_url"),
    [
        ("groq", GROQ_BASE_URL),
        ("openrouter", OPENROUTER_BASE_URL),
        ("nvidia", NVIDIA_BASE_URL),
        ("local", "http://127.0.0.1:1234/v1/"),
    ],
)
def test_request_url_headers_and_body(provider: ProviderName, base_url: str) -> None:
    seen: list[httpx.Request] = []

    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r)
        return httpx.Response(200, stream=ChunkStream([chunk({}, "stop"), DONE]))

    model = make_model(handler, provider, base_url)
    events = collect(model)
    assert events == [Completed("stop")]
    (r,) = seen
    assert str(r.url) == base_url.rstrip("/") + "/chat/completions"
    assert r.method == "POST"
    assert r.headers["authorization"] == f"Bearer {FAKE_KEY}"
    assert r.headers["content-type"] == "application/json"
    assert r.headers["accept"] == "text/event-stream"
    assert json.loads(r.content) == {
        "model": "m-1",
        "messages": [{"role": "user", "content": "hello"}],
        "stream": True,
        "stream_options": {"include_usage": True},
    }


def test_no_authorization_header_without_key() -> None:
    seen: list[httpx.Request] = []

    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r)
        return httpx.Response(200, stream=ChunkStream([DONE]))

    for key in (None, ""):
        collect(make_model(handler, "local", "http://localhost:8080/v1", key))
    assert all("authorization" not in r.headers for r in seen)
    assert len(seen) == 2


def test_tools_options_and_message_conversion() -> None:
    seen: list[httpx.Request] = []

    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r)
        return httpx.Response(200, stream=ChunkStream([DONE]))

    request = req(
        messages=(
            Message("system", "be brief"),
            Message("user", "weather?"),
            Message("assistant", "", tool_calls=(ToolCall("c1", "get_weather", '{"q":"x"}'),)),
            Message("tool", "sunny", tool_call_id="c1", name="get_weather"),
        ),
        tools=(ToolSpec("get_weather", "Weather lookup", {"type": "object", "properties": {}}),),
        options=CallOptions(temperature=0.2, max_tokens=50, timeout_seconds=7.5),
    )
    collect(make_model(handler), request)
    body = json.loads(seen[0].content)
    assert body["temperature"] == 0.2
    assert body["max_tokens"] == 50
    assert body["tools"] == [
        {
            "type": "function",
            "function": {
                "name": "get_weather",
                "description": "Weather lookup",
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ]
    assert body["messages"][2] == {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "get_weather", "arguments": '{"q":"x"}'}}
        ],
    }
    assert body["messages"][3] == {"role": "tool", "tool_call_id": "c1", "content": "sunny"}
    timeout = seen[0].extensions["timeout"]
    assert timeout == {"connect": 7.5, "read": 7.5, "write": 7.5, "pool": 7.5}


def test_default_timeout_when_none() -> None:
    seen: list[httpx.Request] = []

    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r)
        return httpx.Response(200, stream=ChunkStream([DONE]))

    collect(make_model(handler), req(options=CallOptions(timeout_seconds=None)))
    assert seen[0].extensions["timeout"]["read"] == 60.0
    assert seen[0].extensions["timeout"]["connect"] == 60.0


def test_tool_message_without_call_id_is_programmer_error() -> None:
    model = make_model(stream_response([DONE]))
    with pytest.raises(ValueError, match="tool_call_id"):
        collect(model, req(messages=(Message("tool", "x"),)))


def test_default_base_urls() -> None:
    assert default_base_url("groq") == GROQ_BASE_URL
    assert default_base_url("openrouter") == OPENROUTER_BASE_URL
    assert default_base_url("nvidia") == NVIDIA_BASE_URL
    assert default_base_url("local") is None
    assert set(get_args(ProviderName.__value__)) == {"groq", "openrouter", "nvidia", "local"}


def test_empty_base_url_rejected() -> None:
    with pytest.raises(ValueError):
        HttpChatModel("local", "m", "  /", None)


def test_repr_and_str_hide_key() -> None:
    model = make_model(stream_response([DONE]))
    for text in (repr(model), str(model), f"{model}"):
        assert FAKE_KEY not in text
        assert "groq" in text
        assert "m-1" in text
    assert not hasattr(model, "api_key")


# -- happy-path streams ------------------------------------------------------


def test_text_stream_with_usage_and_done() -> None:
    chunks = [
        chunk({"role": "assistant", "content": ""}),
        chunk({"content": "Hel"}),
        chunk({"content": "lo"}),
        chunk({}, "stop"),
        USAGE,
        DONE,
    ]
    events = collect(make_model(stream_response(chunks)))
    assert events == [TextDelta("Hel"), TextDelta("lo"), UsageReport(7, 3, 10), Completed("stop")]


def test_split_chunk_boundaries_crlf_keepalive_and_multi_event_chunk() -> None:
    raw = (
        b": keepalive\r\n\r\n"
        b"event: message\r\nid: 1\r\n"
        + b"data: " + json.dumps({"choices": [{"delta": {"content": "h\u00e9"}}]}).encode() + b"\r\n\r\n"
        + b"data: " + json.dumps({"choices": [{"delta": {"content": "llo"}}]}).encode() + b"\r\n\r\n"
        + b"data: " + json.dumps({"choices": [{"delta": {}, "finish_reason": "stop"}]}).encode() + b"\r\n\r\n"
        + b"data: [DONE]\r\n\r\n"
    )
    for size in (1, 3, 7, len(raw)):  # byte-by-byte splits also cut the two-byte character
        pieces = [raw[i : i + size] for i in range(0, len(raw), size)]
        events = collect(make_model(stream_response(pieces)))
        assert events == [TextDelta("h\u00e9"), TextDelta("llo"), Completed("stop")], size


def test_parallel_tool_calls_assembled() -> None:
    chunks = [
        chunk({"tool_calls": [{"index": 0, "id": "a", "type": "function", "function": {"name": "f", "arguments": ""}}]}),
        chunk({"tool_calls": [{"index": 1, "id": "b", "type": "function", "function": {"name": "g", "arguments": ""}}]}),
        chunk({"tool_calls": [{"index": 0, "function": {"arguments": '{"x":'}}]}),
        chunk({"tool_calls": [{"index": 1, "function": {"arguments": '{"y":2}'}}]}),
        chunk({"tool_calls": [{"index": 0, "function": {"arguments": "1}"}}]}),
        chunk({}, "tool_calls"),
        DONE,
    ]
    assert collect(make_model(stream_response(chunks))) == [
        ToolCallEvent("a", "f", '{"x":1}'),
        ToolCallEvent("b", "g", '{"y":2}'),
        Completed("tool_calls"),
    ]


def test_tool_call_missing_id_is_synthesized() -> None:
    chunks = [
        chunk({"tool_calls": [{"index": 0, "function": {"name": "f", "arguments": "{}"}}]}),
        chunk({}, "tool_calls"),
        DONE,
    ]
    assert collect(make_model(stream_response(chunks)))[0] == ToolCallEvent("call_0", "f", "{}")


def test_tool_call_without_name_is_malformed() -> None:
    chunks = [chunk({"tool_calls": [{"index": 0, "id": "a", "function": {"arguments": "{}"}}]}), chunk({}, "tool_calls"), DONE]
    events = collect(make_model(stream_response(chunks)))
    assert [e.code for e in events] == ["malformed_stream"]


def test_usage_after_finish_chunk_comes_before_completed() -> None:
    events = collect(make_model(stream_response([chunk({"content": "x"}), chunk({}, "stop"), USAGE, DONE])))
    assert events[-2:] == [UsageReport(7, 3, 10), Completed("stop")]


def test_finish_reason_length_is_reported_as_completed_length() -> None:
    events = collect(make_model(stream_response([chunk({"content": "x"}, "length"), DONE])))
    assert events == [TextDelta("x"), Completed("length")]


# -- truncation --------------------------------------------------------------


def test_clean_eof_without_done_yields_no_completed_and_no_error() -> None:
    events = collect(make_model(stream_response([chunk({"content": "x"}), chunk({}, "stop")])))
    assert events == [TextDelta("x")]


def test_done_without_finish_reason_yields_no_completed() -> None:
    events = collect(make_model(stream_response([chunk({"content": "x"}), DONE])))
    assert events == [TextDelta("x")]


def test_unterminated_final_done_line_still_completes() -> None:
    events = collect(make_model(stream_response([chunk({}, "stop"), b"data: [DONE]"])))
    assert events == [Completed("stop")]


def test_nothing_after_done_is_read() -> None:
    events = collect(make_model(stream_response([chunk({}, "stop"), DONE, chunk({"content": "late"})])))
    assert events == [Completed("stop")]


def test_invalid_json_data_line_is_malformed_stream() -> None:
    events = collect(make_model(stream_response([chunk({"content": "ok"}), b"data: {broken\n\n", chunk({}, "stop"), DONE])))
    assert events[0] == TextDelta("ok")
    assert [type(e) for e in events] == [TextDelta, ErrorEvent]
    assert events[1] == ErrorEvent("malformed_stream", events[1].safe_message, True)


def test_invalid_utf8_is_malformed_stream() -> None:
    events = collect(make_model(stream_response([b"data: \xff\xfe\n\n"])))
    assert [e.code for e in events] == ["malformed_stream"]


# -- errors ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "code", "retryable"),
    [
        (401, "auth", False),
        (403, "forbidden", False),
        (404, "not_found", False),
        (422, "invalid_request", False),
        (429, "rate_limited", True),
        (500, "server_error", True),
        (503, "server_error", True),
    ],
)
def test_http_status_errors_are_one_safe_event(status: int, code: str, retryable: bool) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status,
            headers={"x-leak": FAKE_BODY_SECRET, "set-cookie": FAKE_BODY_SECRET},
            content=f'{{"error":"bad key {FAKE_BODY_SECRET}"}}'.encode(),
        )

    model = make_model(handler)
    events = collect(model)
    assert len(events) == 1
    (event,) = events
    assert isinstance(event, ErrorEvent)
    assert (event.code, event.retryable) == (code, retryable)
    blob = repr(events) + repr(model) + str(model)
    for secret in (FAKE_BODY_SECRET, FAKE_KEY, "api.groq.com", "bad key"):
        assert secret not in blob


@pytest.mark.parametrize(
    ("exc", "code"),
    [
        (httpx.ConnectTimeout("t"), "timeout"),
        (httpx.ReadTimeout("t"), "timeout"),
        (httpx.ConnectError("c"), "connection"),
        (httpx.ReadError("r"), "connection"),
    ],
)
def test_transport_exception_before_response(exc: Exception, code: str) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        raise exc

    events = collect(make_model(handler))
    assert [e.code for e in events] == [code]


def test_exception_text_never_leaks() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach https://x/?key={FAKE_BODY_SECRET}")

    assert FAKE_BODY_SECRET not in repr(collect(make_model(handler)))


def test_mid_stream_transport_failure_yields_text_then_one_error() -> None:
    handler = stream_response([chunk({"content": "par"}), chunk({"content": "tial"})], fail=httpx.ReadError("x"))
    events = collect(make_model(handler))
    assert events[:2] == [TextDelta("par"), TextDelta("tial")]
    assert len(events) == 3
    assert isinstance(events[2], ErrorEvent)
    assert (events[2].code, events[2].retryable) == ("connection", True)


def test_mid_stream_read_timeout() -> None:
    events = collect(make_model(stream_response([chunk({"content": "a"})], fail=httpx.ReadTimeout("x"))))
    assert [type(e) for e in events] == [TextDelta, ErrorEvent]
    assert events[1].code == "timeout"


def test_programmer_errors_propagate() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        raise RuntimeError("bug")

    with pytest.raises(RuntimeError):
        collect(make_model(handler))


# -- cancellation ------------------------------------------------------------


def test_cancelling_consumer_task_propagates_and_closes_stream() -> None:
    body = ChunkStream([chunk({"content": "a"})], hang=True)

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=body)

    model = make_model(handler)

    async def go() -> None:
        got = asyncio.Event()

        async def consume() -> None:
            async for _ in model.stream(req()):
                got.set()

        task = asyncio.create_task(consume())
        await asyncio.wait_for(got.wait(), 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(go())
    assert body.closed


def test_aclose_on_iterator_closes_stream() -> None:
    body = ChunkStream([chunk({"content": "a"}), chunk({"content": "b"})], hang=True)

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=body)

    model = make_model(handler)

    async def go() -> list:
        it = model.stream(req())
        first = await anext(it)
        await it.aclose()  # type: ignore[attr-defined]
        return [first]

    assert asyncio.run(go()) == [TextDelta("a")]
    assert body.closed
