from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from starlette.testclient import TestClient

from mellow.application.reasoning_loop import Completed, Failed, TextDelta
from mellow.domain.trace.bus import TraceBus
from mellow.domain.trace.events import EventKind, make_event
from mellow.interfaces.api import create_app
from mellow.interfaces.cli_trace import run_trace
from mellow.interfaces.launcher import launch
from mellow.shared.types import Err, Ok

TOKEN = "integration-launch-token"
RAW_PROVIDER_BODY = "raw-provider-body-must-never-escape"
AT = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)


def _manifest() -> SimpleNamespace:
    entry = SimpleNamespace(
        id="status",
        description="Reports status",
        permission="none",
        availability="available",
        reason=None,
        schema={},
    )
    return SimpleNamespace(schema_version=1, generated_at=AT, capabilities=(entry,))


def _event(seq: int, *, trace_id: str = "trace-integration", kind: EventKind = EventKind.INPUT_RECEIVED):
    if kind is EventKind.INPUT_RECEIVED:
        data = {"chars": 2, "channel": "chat"}
    elif kind is EventKind.REPLY_COMPLETED:
        data = {"finish_reason": "stop", "chars": 1, "chunks": 1}
    else:
        data = {"chars": 1}
    result = make_event(trace_id, seq, AT, kind, data)
    assert isinstance(result, Ok)
    return result.value


def _assert_safe(response: httpx.Response) -> None:
    assert TOKEN not in response.text
    assert RAW_PROVIDER_BODY not in response.text


class FakeLoop:
    def __init__(self, events: list[object] | None = None) -> None:
        self.events = events or [TextDelta("hel", "trace-integration"), TextDelta("lo", "trace-integration"), Completed("stop", 5, 2, "trace-integration")]
        self.calls: list[str] = []
        self.closed = 0
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.block = False

    async def handle(self, message: str, *, manifest: object, recent_turns=()) -> AsyncIterator[object]:
        self.calls.append(message)
        self.started.set()
        try:
            for event in self.events:
                yield event
            if self.block:
                await self.release.wait()
        finally:
            self.closed += 1


class FakeStore:
    def __init__(self, events=()):
        self.events = tuple(events)

    def read_trace(self, trace_id: str):
        if trace_id != "trace-integration" or not self.events:
            return Err(SimpleNamespace(code="trace_not_found"))
        return Ok(self.events)


class SmallBus:
    """Use the real subscription implementation with a one-event buffer."""

    def __init__(self) -> None:
        self._bus = TraceBus()

    def subscribe(self):
        return self._bus.subscribe(max_buffered=1)

    def publish(self, event) -> None:
        self._bus.publish(event)



def _app(loop=None, *, bus=None, store=None):
    return create_app(
        loop or FakeLoop(),
        lambda: Ok(_manifest()),
        lambda: Ok(()),
        store or FakeStore((_event(1),)),
        bus or TraceBus(),
        TOKEN,
    )


def test_streamed_chat_and_safe_http_failures_use_asgi_transport() -> None:
    async def scenario() -> None:
        loop = FakeLoop()
        transport = httpx.ASGITransport(app=_app(loop))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            headers = {"Authorization": f"Bearer {TOKEN}"}
            response = await client.post("/chat", headers=headers, json={"message": "hello"})
            _assert_safe(response)
            assert response.status_code == 200
            lines = [json.loads(line) for line in response.text.splitlines()]
            assert [line["kind"] for line in lines] == ["text.delta", "text.delta", "completed"]
            assert "".join(line.get("text", "") for line in lines) == "hello"

            malformed = await client.post("/chat", headers=headers, content=b"not-json")
            _assert_safe(malformed)
            assert malformed.status_code == 400

            oversize = await client.post("/chat", headers=headers, json={"message": "x" * (64 * 1024)})
            _assert_safe(oversize)
            assert oversize.status_code == 400

    asyncio.run(scenario())


def test_no_provider_failure_is_safe_and_next_request_recovers() -> None:
    class RecoveringLoop(FakeLoop):
        def __init__(self) -> None:
            super().__init__()
            self.events_by_call = [
                [Failed("provider_unavailable", safe_message="No provider is available.")],
                [TextDelta("recovered", "trace-integration"), Completed("stop", 9, 1, "trace-integration")],
            ]

        async def handle(self, message: str, *, manifest: object, recent_turns=()) -> AsyncIterator[object]:
            self.calls.append(message)
            try:
                for event in self.events_by_call[min(len(self.calls) - 1, 1)]:
                    yield event
            finally:
                self.closed += 1

    async def scenario() -> None:
        loop = RecoveringLoop()
        transport = httpx.ASGITransport(app=_app(loop))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            headers = {"Authorization": f"Bearer {TOKEN}"}
            failed = await client.post("/chat", headers=headers, json={"message": "first"})
            recovered = await client.post("/chat", headers=headers, json={"message": "second"})
        _assert_safe(failed)
        _assert_safe(recovered)
        assert json.loads(failed.text)["code"] == "provider_unavailable"
        assert "recovered" in recovered.text
        assert loop.calls == ["first", "second"]

    asyncio.run(scenario())


def test_auth_manifest_health_replay_and_query_token_are_safe() -> None:
    async def scenario() -> None:
        transport = httpx.ASGITransport(app=_app())
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            missing = await client.get("/health")
            wrong = await client.get("/health", headers={"Authorization": "Bearer wrong"})
            query = await client.get(f"/health?token={TOKEN}")
            for response in (missing, wrong, query):
                _assert_safe(response)
                assert response.status_code == 401

            headers = {"Authorization": f"Bearer {TOKEN}"}
            manifest = await client.get("/manifest", headers=headers)
            health = await client.get("/health", headers=headers)
            replay = await client.get("/traces/trace-integration", headers=headers)
            unknown = await client.get("/traces/unknown", headers=headers)
            for response in (manifest, health, replay, unknown):
                _assert_safe(response)
            assert manifest.status_code == health.status_code == replay.status_code == 200
            assert replay.json()["events"][0]["seq"] == 1
            assert unknown.status_code == 404

    asyncio.run(scenario())


def test_live_trace_websocket_delivers_events_gap_and_rejects_query_auth() -> None:
    class ScriptedSubscription:
        def __init__(self) -> None:
            self.events = [_event(1), _event(3, kind=EventKind.REPLY_COMPLETED)]
            self.delivered = 0
            self.dropped_reads = 0
            self.closed = False
            self.finished = asyncio.Event()

        @property
        def dropped(self) -> int:
            value = 0 if self.dropped_reads == 0 else 1
            self.dropped_reads += 1
            return value

        async def __anext__(self):
            if self.events:
                self.delivered += 1
                return self.events.pop(0)
            await self.finished.wait()
            raise StopAsyncIteration

        def close(self) -> None:
            self.closed = True
            self.finished.set()

    class ScriptedBus:
        def __init__(self) -> None:
            self.subscription = ScriptedSubscription()

        def subscribe(self):
            return self.subscription

    bus = ScriptedBus()
    with TestClient(_app(bus=bus)) as client:
        with pytest.raises(Exception):
            with client.websocket_connect(f"/traces/live?token={TOKEN}"):
                pass
        with client.websocket_connect("/traces/live", headers={"Authorization": f"Bearer {TOKEN}"}) as socket:
            assert socket.receive_json()["seq"] == 1
            gap = socket.receive_json()
            assert gap == {"kind": "gap", "count": 1}
            assert socket.receive_json()["seq"] == 3
        assert bus.subscription.closed


def test_trace_cli_reconnects_through_injected_client_without_sleep() -> None:
    def event(seq: int) -> Mapping[str, object]:
        return {"trace_id": "trace-1", "seq": seq, "at": f"2025-01-01T12:00:0{seq}Z", "kind": "reply.delta", "data": {"chars": 1}}

    class ReconnectingClient:
        def __init__(self) -> None:
            self.calls = 0
            self.closed = False

        def live(self, trace_id=None):
            self.calls += 1
            async def stream():
                if self.calls == 1:
                    yield event(1)
                    raise ConnectionError("disconnect")
                yield event(1)
                yield {**event(2), "kind": "reply.completed", "data": {"chars": 1, "chunks": 1, "finish_reason": "stop"}}
            return stream()

        async def close(self):
            self.closed = True

    output: list[str] = []
    client = ReconnectingClient()
    asyncio.run(run_trace(client, output.append, trace_filter="trace-1", reconnect_delay=0, reconnect_attempts=1))
    text = "\n".join(output)
    assert client.calls == 2
    assert text.count("#1 ") == 1
    assert "#2" in text and "reconnecting attempt=1" in text
    assert client.closed


def test_chat_cancellation_closes_active_generator() -> None:
    async def scenario() -> None:
        loop = FakeLoop([TextDelta("partial", "trace-integration")])
        loop.block = True
        transport = httpx.ASGITransport(app=_app(loop))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            request = asyncio.create_task(client.post("/chat", headers={"Authorization": f"Bearer {TOKEN}"}, json={"message": "cancel"}))
            await loop.started.wait()
            request.cancel()
            try:
                await request
            except asyncio.CancelledError:
                pass
        assert loop.closed == 1

    asyncio.run(scenario())


def test_launcher_orders_core_readiness_then_chat_then_trace_and_rejects_bind_first(tmp_path: Path) -> None:
    calls: list[str] = []
    opened: list[object] = []
    store = tmp_path / "trace.sqlite3"

    class Process:
        def terminate(self):
            calls.append("cleanup")

    def factory(plan):
        calls.append("core")
        return Process()

    def probe(host, port):
        calls.append("ready")
        return True

    def opener(command):
        calls.append(command.argv[2].rsplit(".", 1)[-1])
        opened.append(command)
        return object()

    result = launch(
        store_path=store,
        token_path=tmp_path / "token",
        token_factory=lambda: TOKEN,
        core_process_factory=factory,
        health_probe=probe,
        terminal_opener=opener,
        cleanup=lambda value: calls.append("cleanup"),
    )
    assert result.ok
    assert calls[:4] == ["core", "ready", "cli_chat", "cli_trace"]
    assert len(opened) == 2
    assert result.handle is not None
    result.handle.shutdown()

    rejected_calls: list[str] = []
    rejected = launch(
        store_path=tmp_path / "rejected.sqlite3",
        host="192.0.2.1",
        token_writer=lambda *args: rejected_calls.append("token") or Ok(TOKEN),
        core_process_factory=lambda plan: rejected_calls.append("core"),
        health_probe=lambda *args: rejected_calls.append("ready") or True,
        terminal_opener=lambda command: rejected_calls.append("terminal"),
    )
    assert rejected.status == "failed"
    assert rejected.failure and rejected.failure.code == "bind_host_not_loopback"
    assert rejected_calls == []
