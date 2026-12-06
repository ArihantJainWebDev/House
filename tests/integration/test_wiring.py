from __future__ import annotations

import json
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from starlette.testclient import TestClient

from mellow.bootstrap.settings import Settings
from mellow.bootstrap.wiring import build_core
from mellow.interfaces.launcher import launch
from mellow.shared.types import Err


def _settings(*, models=()) -> Settings:
    return Settings(owner_timezone=ZoneInfo("UTC"), chat_models=tuple(models))


def test_scripted_wiring_streams_chat_queries_and_live_trace(tmp_path: Path) -> None:
    result = build_core(_settings(), store_path=tmp_path / "trace.sqlite3", token="wire-token", provider_mode="scripted")
    assert not isinstance(result, Err)
    core = result.value
    try:
        with TestClient(core.app) as client:
            headers = {"Authorization": "Bearer wire-token"}
            with client.websocket_connect("/traces/live", headers=headers) as socket:
                response = client.post("/chat", headers=headers, json={"message": "hello"})
                assert response.status_code == 200
                lines = [json.loads(line) for line in response.text.splitlines()]
                assert lines[-1]["kind"] == "completed"
                trace_id = lines[-1]["trace_id"]
                assert trace_id
                first = socket.receive_json()
                assert first["trace_id"] == trace_id
                assert first["kind"] == "input.received"
                seen = [first]
                while seen[-1]["kind"] != "reply.completed":
                    seen.append(socket.receive_json())
                assert {event["kind"] for event in seen} >= {"input.received", "context.assembled", "model.call", "reply.completed"}
                assert all(event["trace_id"] == trace_id for event in seen)

            assert client.get("/manifest", headers=headers).status_code == 200
            assert client.get("/health", headers=headers).status_code == 200
            assert any(item["id"] == "screen_observation" and item["availability"] == "unavailable" for item in client.get("/manifest", headers=headers).json()["capabilities"])
    finally:
        core.close()


def test_production_without_provider_fails_before_core_resources(tmp_path: Path) -> None:
    result = build_core(_settings(), store_path=tmp_path / "trace.sqlite3", token="wire-token")
    assert isinstance(result, Err)
    assert result.error.code == "no_chat_provider"
    assert not (tmp_path / "trace.sqlite3").exists()


def test_wiring_import_has_no_startup_io(monkeypatch) -> None:
    import mellow.bootstrap.wiring as wiring

    monkeypatch.setattr(wiring.SqliteTraceStore, "open", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("import performed I/O")))
    assert wiring.build_application is not None


def test_launcher_token_is_shared_without_repr_exposure_and_duplicate_lock(tmp_path: Path) -> None:
    opened = []

    class Core:
        def terminate(self):
            pass

    def opener(command):
        opened.append(command)
        return object()

    kwargs = dict(
        store_path=tmp_path / "store.sqlite3",
        token_path=tmp_path / "launch.token",
        token_factory=lambda: "secret-launch-token",
        core_process_factory=lambda plan: Core(),
        health_probe=lambda plan: True,
        terminal_opener=opener,
        cleanup=lambda value: None,
        provider_mode="scripted",
    )
    first = launch(**kwargs)
    assert first.ok
    assert [command.argv[2] for command in opened] == ["mellow.interfaces.cli_chat", "mellow.interfaces.cli_trace"]
    assert opened[0].environment["MELLOW_LAUNCH_TOKEN"] == "secret-launch-token"
    assert "secret-launch-token" not in repr(opened[0])
    second = launch(**kwargs)
    assert second.status == "already_running"
    first.handle.shutdown()
