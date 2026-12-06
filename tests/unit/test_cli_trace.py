from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Mapping

from mellow.interfaces.cli_trace import run_trace


class FakeClient:
    def __init__(self, streams: list[list[Mapping[str, object]]], replay_events: list[Mapping[str, object]] | None = None) -> None:
        self.streams = streams
        self.replay_events = replay_events or []
        self.calls: list[str | None] = []
        self.closed = False

    def live(self, trace_id: str | None = None) -> AsyncIterator[Mapping[str, object]]:
        self.calls.append(trace_id)
        events = self.streams.pop(0)

        async def stream() -> AsyncIterator[Mapping[str, object]]:
            for event in events:
                yield event
            if self.streams:
                raise ConnectionError("dropped")

        return stream()

    async def replay(self, trace_id: str) -> Mapping[str, object]:
        self.calls.append(trace_id)
        return {"events": self.replay_events}

    async def close(self) -> None:
        self.closed = True


def event(seq: int, kind: str, data: Mapping[str, object], trace_id: str = "t-1") -> Mapping[str, object]:
    return {"trace_id": trace_id, "seq": seq, "at": f"2026-01-01T00:00:0{seq}.000000Z", "kind": kind, "data": data}


def test_renders_kinds_tokens_fallback_errors_tools_persistence_and_gaps() -> None:
    output: list[str] = []
    client = FakeClient([[
        event(1, "model.call", {"provider": "p1", "model": "m", "task": "chat", "fallback": True, "outcome": "failed", "error_code": "timeout", "prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7, "latency_ms": 12.5, "persisted": True}),
        event(2, "tool.invoked", {"tool": "status", "call_id": "c1", "arguments": {"hostile": "do not print"}}),
        event(3, "tool.result", {"tool": "status", "call_id": "c1", "status": "error", "error_code": "tool_failed", "duration_ms": 2}),
        event(4, "reply.incomplete", {"reason": "error", "chars": 4, "chunks": 1, "error_code": "provider_unavailable", "store_error_code": "trace_store_busy"}),
        {"kind": "gap", "count": 2},
    ]])
    asyncio.run(run_trace(client, output.append, trace_filter="t-1", reconnect_delay=0, reconnect_attempts=0))
    text = "\n".join(output)
    assert "#1" in text and "model.call" in text and "provider=p1" in text
    assert "prompt_tokens=3" in text and "completion_tokens=4" in text and "total_tokens=7" in text
    assert "fallback=True" in text and "error_code=timeout" in text
    assert "tool=status" in text and "status=error" in text and "duration_ms=2" in text
    assert "persisted=True" in text and "store_error=trace_store_busy" in text and "GAP dropped=2" in text
    assert "do not print" not in text


def test_filters_trace_and_reconnects_without_duplicate_sequences() -> None:
    output: list[str] = []
    client = FakeClient([
        [event(1, "input.received", {"chars": 2, "channel": "chat"}), event(2, "reply.delta", {"chars": 2}), event(2, "reply.delta", {"chars": 99}, "other")],
        [event(1, "input.received", {"chars": 2, "channel": "chat"}), event(3, "reply.completed", {"finish_reason": "stop", "chars": 2, "chunks": 1})],
    ])
    asyncio.run(run_trace(client, output.append, trace_filter="t-1", reconnect_delay=0, reconnect_attempts=1))
    text = "\n".join(output)
    assert client.calls == ["t-1", "t-1"]
    assert text.count("#1 ") == 1 and text.count("#2 ") == 1 and "#3" in text
    assert "reconnecting attempt=1" in text
    assert "other" not in text


def test_replay_is_rendered_in_sequence_and_clean_stop_closes_client() -> None:
    output: list[str] = []
    client = FakeClient([], [event(2, "reply.completed", {"finish_reason": "stop", "chars": 1, "chunks": 1}), event(1, "input.received", {"chars": 1, "channel": "chat"})])
    asyncio.run(run_trace(client, output.append, trace_filter="t-1", replay=True))
    assert output[0].startswith("#2")
    assert not any(line.startswith("#1") for line in output)
    assert client.closed


def test_unknown_fields_and_raw_provider_body_never_render() -> None:
    output: list[str] = []
    client = FakeClient([[event(1, "model.call", {"provider": "p", "model": "m", "task": "chat", "fallback": False, "outcome": "ok", "prompt": "secret prompt", "raw_body": "secret body", "api_key": "secret key"})]])
    asyncio.run(run_trace(client, output.append, reconnect_delay=0, reconnect_attempts=0))
    text = "\n".join(output)
    assert "secret" not in text and "raw_body" not in text and "api_key" not in text
