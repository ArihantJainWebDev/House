"""Unit tests for the pure SSE line splitter and chunk translator (no I/O)."""
from __future__ import annotations

import json

import pytest

from mellow.adapters.sse import LineSplitter, MalformedStreamError, StreamTranslator
from mellow.ports.chat_model import Completed, TextDelta, ToolCallEvent, UsageReport


def data(obj: object) -> str:
    return "data: " + json.dumps(obj)


def choice(delta: dict | None = None, finish: str | None = None) -> dict:
    return {"choices": [{"delta": delta or {}, "finish_reason": finish}]}


def run(lines: list[str]) -> list:
    t = StreamTranslator()
    out: list = []
    for line in lines:
        out.extend(t.feed_line(line))
    return out


def test_splitter_handles_crlf_and_split_chunks_and_multibyte() -> None:
    s = LineSplitter()
    raw = "data: héllo\r\n\r\ndata: x\n".encode()
    cut = raw.index("é".encode()) + 1  # split inside the two-byte character
    lines = s.feed(raw[:cut]) + s.feed(raw[cut:])
    assert lines == ["data: héllo", "", "data: x"]
    assert s.finish() == []


def test_splitter_flushes_unterminated_final_line() -> None:
    s = LineSplitter()
    assert s.feed(b"data: a") == []
    assert s.finish() == ["data: a"]


def test_splitter_invalid_utf8_raises() -> None:
    with pytest.raises(UnicodeDecodeError):
        LineSplitter().feed(b"\xff\xfe\n")


def test_non_data_lines_ignored() -> None:
    assert run(["", ": keepalive", "event: message", "id: 3", "retry: 5"]) == []


def test_text_usage_done_order() -> None:
    events = run(
        [
            data(choice({"content": "Hi"})),
            data(choice({"content": ""})),
            data(choice({}, "stop")),
            data({"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}}),
            "data: [DONE]",
        ]
    )
    assert events == [TextDelta("Hi"), UsageReport(3, 2, 5), Completed("stop")]


def test_tool_calls_assembled_in_index_order_with_synthesized_id() -> None:
    events = run(
        [
            data(choice({"tool_calls": [{"index": 1, "id": "b", "function": {"name": "two", "arguments": ""}}]})),
            data(choice({"tool_calls": [{"index": 0, "function": {"name": "one", "arguments": '{"a"'}}]})),
            data(choice({"tool_calls": [{"index": 0, "function": {"arguments": ":1}"}}]})),
            data(choice({"tool_calls": [{"index": 1, "function": {"arguments": "{}"}}]})),
            data(choice({}, "tool_calls")),
            "data: [DONE]",
        ]
    )
    assert events == [
        ToolCallEvent("call_0", "one", '{"a":1}'),
        ToolCallEvent("b", "two", "{}"),
        Completed("tool_calls"),
    ]


def test_fragments_without_index() -> None:
    events = run(
        [
            data(choice({"tool_calls": [{"id": "x", "function": {"name": "n", "arguments": "{"}}]})),
            data(choice({"tool_calls": [{"function": {"arguments": "}"}}]})),
            data(choice({"tool_calls": [{"id": "y", "function": {"name": "m", "arguments": "{}"}}]})),
            data(choice({}, "tool_calls")),
        ]
    )
    assert events == [ToolCallEvent("x", "n", "{}"), ToolCallEvent("y", "m", "{}")]


@pytest.mark.parametrize(
    "line",
    [
        "data: {not json",
        "data: []",
        data({"choices": "x"}),
        data({"choices": [1]}),
        data(choice({"content": 5})),
        data(choice({}, "")),
        data({"usage": {"prompt_tokens": -1}}),
        data({"error": {"message": "boom"}}),
        data(choice({"tool_calls": [{"index": 0, "function": {"arguments": "{}"}}]}, "tool_calls")),
    ],
)
def test_malformed_payloads_raise_without_payload_text(line: str) -> None:
    with pytest.raises(MalformedStreamError) as info:
        run([line])
    assert "boom" not in str(info.value)


def test_done_without_finish_reason_yields_no_completed() -> None:
    t = StreamTranslator()
    assert t.feed_line("data: [DONE]") == []
    assert t.finished


def test_end_of_stream_flushes_usage_but_never_completed() -> None:
    t = StreamTranslator()
    t.feed_line(data(choice({}, "stop")))
    t.feed_line(data({"usage": {"total_tokens": 4}}))
    assert t.end_of_stream() == [UsageReport(None, None, 4)]
