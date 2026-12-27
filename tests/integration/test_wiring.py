from __future__ import annotations

import json
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from starlette.testclient import TestClient

from mellow.bootstrap.settings import Settings
from mellow.bootstrap.wiring import build_core
from mellow.adapters.provider_fake import ScriptedChatModel, text_reply, tool_call_reply
from mellow.interfaces.launcher import launch
from mellow.shared.types import Err, Ok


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


def test_scripted_chat_keeps_history_per_session_without_persisting_it(tmp_path: Path) -> None:
    scripted = ScriptedChatModel(
        [text_reply("hello Arihant"), text_reply("You told me your name."), text_reply("fresh session")]
    )
    result = build_core(
        _settings(),
        store_path=tmp_path / "session.sqlite3",
        token="session-token",
        provider_mode="scripted",
        scripted_provider=scripted,
    )
    assert not isinstance(result, Err)
    core = result.value
    try:
        with TestClient(core.app) as client:
            headers = {"Authorization": "Bearer session-token"}
            first = client.post(
                "/chat", headers=headers, json={"session_id": "terminal-a", "message": "My name is Arihant Jain."}
            )
            second = client.post(
                "/chat", headers=headers, json={"session_id": "terminal-a", "message": "What is my name?"}
            )
            fresh = client.post(
                "/chat", headers=headers, json={"session_id": "terminal-b", "message": "What is my name?"}
            )
            assert first.status_code == second.status_code == fresh.status_code == 200

        second_messages = scripted.requests[1].messages
        fresh_messages = scripted.requests[2].messages
        assert any(message.role == "user" and message.content == "My name is Arihant Jain." for message in second_messages)
        assert any(message.role == "assistant" and message.content == "hello Arihant" for message in second_messages)
        assert all(message.content != "My name is Arihant Jain." for message in fresh_messages)
        assert all(message.content != "hello Arihant" for message in fresh_messages)
    finally:
        core.close()


    result = build_core(_settings(), store_path=tmp_path / "trace.sqlite3", token="wire-token")
    assert isinstance(result, Err)
    assert result.error.code == "no_chat_provider"
    assert not (tmp_path / "trace.sqlite3").exists()


def test_completed_exchange_is_recalled_after_core_restart(tmp_path: Path) -> None:
    store_path = tmp_path / "memory.sqlite3"
    token = "memory-token"
    # A realistic model answer is multi-line; Exchange rejects raw newlines,
    # so persistence must normalize it instead of silently dropping the turn.
    scripted = ScriptedChatModel(
        [text_reply("Noted.\n\nI will remember that."), text_reply("You like coffee.")]
    )

    first = build_core(
        _settings(),
        store_path=store_path,
        token=token,
        provider_mode="scripted",
        scripted_provider=scripted,
    )
    assert not isinstance(first, Err)
    first_core = first.value
    try:
        with TestClient(first_core.app) as client:
            response = client.post(
                "/chat",
                headers={"Authorization": f"Bearer {token}"},
                json={"session_id": "terminal-a", "message": "I like coffee"},
            )
            assert response.status_code == 200
            assert json.loads(response.text.splitlines()[-1])["kind"] == "completed"
    finally:
        first_core.close()

    restarted = build_core(
        _settings(),
        store_path=store_path,
        token=token,
        provider_mode="scripted",
        scripted_provider=scripted,
    )
    assert not isinstance(restarted, Err)
    second_core = restarted.value
    try:
        with TestClient(second_core.app) as client:
            response = client.post(
                "/chat",
                headers={"Authorization": f"Bearer {token}"},
                json={"session_id": "terminal-b", "message": "What do I like?"},
            )
            assert response.status_code == 200
            assert json.loads(response.text.splitlines()[-1])["kind"] == "completed"
        recall_messages = scripted.requests[-1].messages
        system = next(message.content for message in recall_messages if message.role == "system")
        assert "I like coffee" in system
    finally:
        second_core.close()


def test_wiring_exposes_memory_controls_to_chat_model(tmp_path: Path) -> None:
    scripted = ScriptedChatModel([text_reply("ok")])
    result = build_core(
        _settings(),
        store_path=tmp_path / "manifest.sqlite3",
        token="manifest-token",
        provider_mode="scripted",
        scripted_provider=scripted,
    )
    assert not isinstance(result, Err)
    core = result.value
    try:
        with TestClient(core.app) as client:
            headers = {"Authorization": "Bearer manifest-token"}
            response = client.post("/chat", headers=headers, json={"session_id": "s", "message": "hello"})
            assert response.status_code == 200
            capabilities = client.get("/manifest", headers=headers).json()["capabilities"]
        assert any(
            item["id"] == "memory_forget" and item["availability"] == "available"
            for item in capabilities
        )
        offered = {tool.name for tool in scripted.requests[0].tools}
        assert {"memory_forget", "memory_inspect", "private_mode"} <= offered
    finally:
        core.close()


def test_chat_memory_inspect_tool_round_succeeds_with_content_summary(tmp_path: Path) -> None:
    scripted = ScriptedChatModel(
        [
            text_reply("Noted."),
            tool_call_reply("call-inspect", "memory_inspect", '{"limit": 10}'),
            text_reply("You like coffee."),
        ]
    )
    result = build_core(
        _settings(),
        store_path=tmp_path / "inspect.sqlite3",
        token="inspect-token",
        provider_mode="scripted",
        scripted_provider=scripted,
    )
    assert not isinstance(result, Err)
    core = result.value
    try:
        with TestClient(core.app) as client:
            headers = {"Authorization": "Bearer inspect-token"}
            stored = client.post(
                "/chat",
                headers=headers,
                json={"session_id": "terminal-a", "message": "I like coffee"},
            )
            assert stored.status_code == 200
            asked = client.post(
                "/chat",
                headers=headers,
                json={"session_id": "terminal-a", "message": "What do I like?"},
            )
            assert asked.status_code == 200
            events = [json.loads(line) for line in asked.text.splitlines()]
            assert events[-1]["kind"] == "completed"
            assert "".join(item.get("text", "") for item in events) == "You like coffee."
        assert len(scripted.requests) == 3
        tool_message = next(
            message for message in scripted.requests[2].messages if message.role == "tool"
        )
        payload = json.loads(tool_message.content)
        assert payload["status"] == "ok"
        assert payload["error_code"] is None
        inspections = payload["data"]["inspections"]
        assert inspections[0]["safe_summary"] == "I like coffee"
        # Tool results re-enter the model context; keep them compact enough
        # that a recall turn stays within the free-tier token budget.
        assert len(tool_message.content) < 500
        assert "content_digest" not in tool_message.content
        assert "versions" not in tool_message.content
    finally:
        core.close()


def test_chat_memory_profile_tool_round_uses_empty_args_and_compact_payload(
    tmp_path: Path,
) -> None:
    scripted = ScriptedChatModel(
        [
            text_reply("Noted."),
            tool_call_reply("call-profile", "memory_profile", "{}"),
            text_reply("You like coffee."),
        ]
    )
    result = build_core(
        _settings(),
        store_path=tmp_path / "profile.sqlite3",
        token="profile-token",
        provider_mode="scripted",
        scripted_provider=scripted,
    )
    assert not isinstance(result, Err)
    core = result.value
    try:
        with TestClient(core.app) as client:
            headers = {"Authorization": "Bearer profile-token"}
            stored = client.post(
                "/chat",
                headers=headers,
                json={"session_id": "terminal-a", "message": "I like coffee"},
            )
            assert stored.status_code == 200
            asked = client.post(
                "/chat",
                headers=headers,
                json={"session_id": "terminal-a", "message": "What do I like?"},
            )
            assert asked.status_code == 200
            events = [json.loads(line) for line in asked.text.splitlines()]
            assert events[-1]["kind"] == "completed"
        assert len(scripted.requests) == 3
        tool_message = next(
            message for message in scripted.requests[2].messages if message.role == "tool"
        )
        payload = json.loads(tool_message.content)
        assert payload["status"] == "ok"
        assert payload["error_code"] is None
        assert "supporting_record_ids" not in tool_message.content
        assert len(tool_message.content) < 400
    finally:
        core.close()


def test_chat_forget_command_removes_memory_content_across_restart(tmp_path: Path) -> None:
    from mellow.memory.types import MemoryQuery

    store_path = tmp_path / "forget.sqlite3"
    token = "forget-token"
    scripted = ScriptedChatModel(
        [text_reply("Noted."), text_reply("I do not have a stored preference.")]
    )
    first = build_core(
        _settings(),
        store_path=store_path,
        token=token,
        provider_mode="scripted",
        scripted_provider=scripted,
    )
    assert not isinstance(first, Err)
    first_core = first.value
    try:
        with TestClient(first_core.app) as client:
            headers = {"Authorization": f"Bearer {token}"}
            stored = client.post(
                "/chat",
                headers=headers,
                json={"session_id": "terminal-a", "message": "I like coffee"},
            )
            assert stored.status_code == 200
            assert json.loads(stored.text.splitlines()[-1])["kind"] == "completed"
            forgotten = client.post(
                "/chat",
                headers=headers,
                json={"session_id": "terminal-a", "message": "Forget coffee"},
            )
            assert forgotten.status_code == 200
            events = [json.loads(line) for line in forgotten.text.splitlines()]
            assert "".join(item.get("text", "") for item in events).startswith("Forgotten.")
            assert events[-1]["kind"] == "completed"
        # The deterministic control command must not call the hosted model.
        assert len(scripted.requests) == 1
    finally:
        first_core.close()

    restarted = build_core(
        _settings(),
        store_path=store_path,
        token=token,
        provider_mode="scripted",
        scripted_provider=scripted,
    )
    assert not isinstance(restarted, Err)
    second_core = restarted.value
    try:
        with TestClient(second_core.app) as client:
            response = client.post(
                "/chat",
                headers={"Authorization": f"Bearer {token}"},
                json={"session_id": "terminal-b", "message": "What do I like?"},
            )
            assert response.status_code == 200
            assert json.loads(response.text.splitlines()[-1])["kind"] == "completed"
        system = next(
            message.content for message in scripted.requests[-1].messages if message.role == "system"
        )
        assert "I like coffee" not in system
        assert "Forget coffee" not in system
        active = second_core.memory_store.query(MemoryQuery(limit=100))
        assert isinstance(active, Ok)
        assert active.value == []
    finally:
        second_core.close()


def test_chat_private_mode_prevents_persistence_across_restart(tmp_path: Path) -> None:
    from mellow.memory.types import MemoryQuery

    store_path = tmp_path / "private.sqlite3"
    token = "private-token"
    scripted = ScriptedChatModel(
        [text_reply("Noted privately."), text_reply("I do not have that stored.")]
    )
    first = build_core(
        _settings(),
        store_path=store_path,
        token=token,
        provider_mode="scripted",
        scripted_provider=scripted,
    )
    assert not isinstance(first, Err)
    first_core = first.value
    try:
        with TestClient(first_core.app) as client:
            headers = {"Authorization": f"Bearer {token}"}
            enabled = client.post(
                "/chat",
                headers=headers,
                json={"session_id": "terminal-a", "message": "private mode on"},
            )
            assert enabled.status_code == 200
            enabled_text = "".join(
                json.loads(line).get("text", "") for line in enabled.text.splitlines()
            )
            assert "Private mode is ON" in enabled_text
            assert len(scripted.requests) == 0
            fact = client.post(
                "/chat",
                headers=headers,
                json={
                    "session_id": "terminal-a",
                    "message": "My favorite color is ultramarine",
                },
            )
            assert fact.status_code == 200
            assert json.loads(fact.text.splitlines()[-1])["kind"] == "completed"
            assert len(scripted.requests) == 1
    finally:
        first_core.close()

    restarted = build_core(
        _settings(),
        store_path=store_path,
        token=token,
        provider_mode="scripted",
        scripted_provider=scripted,
    )
    assert not isinstance(restarted, Err)
    second_core = restarted.value
    try:
        with TestClient(second_core.app) as client:
            response = client.post(
                "/chat",
                headers={"Authorization": f"Bearer {token}"},
                json={"session_id": "terminal-b", "message": "What is my favorite color?"},
            )
            assert response.status_code == 200
            assert json.loads(response.text.splitlines()[-1])["kind"] == "completed"
        system = next(
            message.content for message in scripted.requests[-1].messages if message.role == "system"
        )
        assert "ultramarine" not in system.casefold()
        active = second_core.memory_store.query(MemoryQuery(limit=100))
        assert isinstance(active, Ok)
        assert active.value == []
    finally:
        second_core.close()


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


def test_wiring_rejects_invalid_sensitivity_categories(tmp_path: Path) -> None:
    settings = Settings(
        owner_timezone=ZoneInfo("UTC"),
        chat_models=(),
        sensitivity_categories=("Bad Category",),
    )
    result = build_core(
        settings,
        store_path=tmp_path / "invalid.sqlite3",
        token="wire-token",
        provider_mode="scripted",
    )
    assert isinstance(result, Err)
    assert result.error.code == "sensitivity_categories_invalid"
    assert not (tmp_path / "invalid.sqlite3").exists()


def test_wiring_redacts_configured_provider_secret_before_scripted_model(
    tmp_path: Path,
) -> None:
    from mellow.bootstrap.settings import Secret

    configured = "fictional-configured-provider-value-0001"
    scripted = ScriptedChatModel([text_reply("fictional reply")])
    settings = Settings(
        owner_timezone=ZoneInfo("UTC"),
        chat_models=(),
        groq_api_key=Secret(configured),
    )
    result = build_core(
        settings,
        store_path=tmp_path / "configured.sqlite3",
        token="wire-token",
        provider_mode="scripted",
        scripted_provider=scripted,
    )
    assert not isinstance(result, Err), result
    core = result.value
    try:
        with TestClient(core.app) as client:
            response = client.post(
                "/chat",
                headers={"Authorization": "Bearer wire-token"},
                json={"message": f"please use {configured}"},
            )
            assert response.status_code == 200
        assert scripted.requests
        assert configured not in repr(scripted.requests[0])
        assert "[redacted:credentials]" in repr(scripted.requests[0])
        assert core.memory_service is not None
    finally:
        core.close()
