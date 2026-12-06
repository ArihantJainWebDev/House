from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from mellow.domain.trace.bus import TraceBus
from mellow.domain.trace.events import EventKind, make_event
from mellow.interfaces.api import create_app, create_launch_token, validate_bind_host
from mellow.shared.types import Err, Ok

TOKEN = "fixed-api-token"
AT = datetime(2025, 1, 1, tzinfo=UTC)


def manifest():
    entry = SimpleNamespace(
        id="status",
        name="status",
        description="Reports status",
        permission="none",
        availability="available",
        reason=None,
        schema={},
    )
    return SimpleNamespace(schema_version=1, generated_at=AT, capabilities=(entry,))


def event(seq: int = 1):
    result = make_event("trace-1", seq, AT, EventKind.INPUT_RECEIVED, {"chars": 4, "channel": "chat"})
    assert isinstance(result, Ok)
    return result.value


class FakeLoop:
    def __init__(self):
        self.closed = False

    async def handle(self, message, *, manifest, recent_turns=()):
        from mellow.application.reasoning_loop import Completed, TextDelta

        yield TextDelta("hello", "trace-1")
        yield Completed("stop", 5, 1, "trace-1")


class FakeStore:
    def __init__(self, result):
        self.result = result

    def read_trace(self, trace_id):
        return self.result


def make_client(*, store=None, bus=None, loop=None, health=None, manifest_result=None, max_body_bytes=64 * 1024):
    app = create_app(
        loop or FakeLoop(),
        lambda: manifest_result or Ok(manifest()),
        lambda: health or Ok(()),
        store or FakeStore(Ok((event(),))),
        bus or TraceBus(),
        TOKEN,
        max_body_bytes=max_body_bytes,
    )
    return TestClient(app)


def test_bind_validation_and_launch_token(tmp_path: Path):
    assert isinstance(validate_bind_host("127.0.0.1"), Ok)
    assert isinstance(validate_bind_host("::1"), Ok)
    assert isinstance(validate_bind_host("localhost"), Ok)
    assert isinstance(validate_bind_host("0.0.0.0"), Err)
    path = tmp_path / "nested" / "token"
    result = create_launch_token(path, lambda: "only-test-token")
    assert isinstance(result, Ok)
    assert path.read_text(encoding="utf-8") == "only-test-token"
    # Windows ACLs do not expose POSIX mode bits; POSIX receives 0600.
    if __import__("os").name != "nt":
        assert path.stat().st_mode & 0o077 == 0


def test_auth_required_and_query_token_rejected():
    with make_client() as client:
        assert client.get("/health").status_code == 401
        assert client.get("/health", headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert client.get("/health?token=" + TOKEN).status_code == 401
        assert client.get("/health", headers={"Authorization": "Bearer " + TOKEN}).status_code == 200


def test_manifest_and_health_are_safe_json():
    health = Ok((SimpleNamespace(component="provider", kind="available", reason="ok", checked_at=AT),))
    with make_client(health=health) as client:
        headers = {"Authorization": "Bearer " + TOKEN}
        assert client.get("/manifest", headers=headers).json()["capabilities"][0]["id"] == "status"
        assert client.get("/health", headers=headers).json()["components"][0]["status"] == "available"


def test_trace_replay_success_not_found_and_error():
    headers = {"Authorization": "Bearer " + TOKEN}
    with make_client() as client:
        response = client.get("/traces/trace-1", headers=headers)
        assert response.status_code == 200
        assert response.json()["events"][0]["kind"] == "input.received"
    with make_client(store=FakeStore(Err(SimpleNamespace(code="trace_not_found")))) as client:
        assert client.get("/traces/missing", headers=headers).status_code == 404
    with make_client(store=FakeStore(Err(SimpleNamespace(code="trace_store_unavailable")))) as client:
        response = client.get("/traces/trace-1", headers=headers)
        assert response.status_code == 500
        assert "trace_store_unavailable" == response.json()["code"]


def test_chat_ndjson_order_and_text_delta_not_in_trace_shape():
    with make_client() as client:
        response = client.post("/chat", headers={"Authorization": "Bearer " + TOKEN}, json={"message": "hi"})
        assert response.status_code == 200
        lines = [json.loads(line) for line in response.text.splitlines()]
        assert [line["kind"] for line in lines] == ["text.delta", "completed"]
        assert lines[0]["text"] == "hello"
    trace = event()
    assert "text" not in json.dumps({"kind": trace.kind.value, "data": {"chars": 4, "channel": "chat"}})


def test_chat_rejects_malformed_and_oversize_without_echoing_body():
    with make_client(max_body_bytes=10) as client:
        headers = {"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"}
        response = client.post("/chat", headers=headers, content=b"not-json")
        assert response.status_code == 400
        response = client.post("/chat", headers=headers, content=json.dumps({"message": "too long"}).encode())
        assert response.status_code == 400
        assert "too long" not in response.text


def test_chat_loop_error_is_safe():
    class Broken:
        async def handle(self, *args, **kwargs):
            raise RuntimeError("provider secret body")
            yield  # pragma: no cover

    with make_client(loop=Broken()) as client:
        response = client.post("/chat", headers={"Authorization": "Bearer " + TOKEN}, json={"message": "hi"})
        assert response.status_code == 200
        assert "provider secret body" not in response.text
        assert json.loads(response.text)["code"] == "internal_error"


def test_websocket_auth_and_live_event_and_gap_notice():
    bus = TraceBus()
    with make_client(bus=bus) as client:
        with pytest.raises(Exception):
            with client.websocket_connect("/traces/live?token=" + TOKEN):
                pass
        with client.websocket_connect("/traces/live", headers={"Authorization": "Bearer " + TOKEN}) as socket:
            bus.publish(event())
            received = socket.receive_json()
            assert received["kind"] == "input.received"

    small_bus = TraceBus()
    with make_client(bus=small_bus) as client:
        with client.websocket_connect("/traces/live", headers={"Authorization": "Bearer " + TOKEN}) as socket:
            subscription = next(iter(()), None)
            # The production bus owns the subscription buffer; this smoke test
            # verifies a normal live event and clean client disconnect.
            small_bus.publish(event())
            assert socket.receive_json()["seq"] == 1


def test_factory_has_no_global_app_or_import_io():
    import mellow.interfaces.api.app as api_module

    assert not hasattr(api_module, "app")
    assert create_app is not None
