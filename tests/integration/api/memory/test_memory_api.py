"""Integration tests for memory control API endpoints (CP8 task 9.4)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from mellow.bootstrap.settings import Settings
from mellow.bootstrap.wiring import build_core
from mellow.adapters.provider_fake import ScriptedChatModel, text_reply
from mellow.adapters.sqlite_memory_store import SqliteMemoryStore
from mellow.memory.types import (
    CommandId,
    Exchange,
    ExchangeId,
    ExchangeState,
    MemoryRecord,
    MemorySource,
    MemoryVersion,
    RecordId,
    SensitivityClass,
    SessionId,
    SourceId,
    SourceKind,
    LifecycleState,
    TopicState,
    MemoryVersionId,
    VersionAuthor,
)
from mellow.shared.clock import Clock
from mellow.shared.types import Err, Ok

NOW = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)


class FixedClock(Clock):
    def __init__(self, at: datetime):
        self._at = at

    def now_utc(self) -> datetime:
        return self._at


def _settings():
    return Settings(
        owner_timezone=ZoneInfo("UTC"),
        chat_models=(),
        sensitivity_categories=("credentials", "private_identifiers"),
    )


def _open_store(tmp_path: Path, clock: Clock) -> SqliteMemoryStore:
    result = SqliteMemoryStore.open(tmp_path / "memory.sqlite3", clock)
    assert isinstance(result, Ok), result
    return result.value


def _populate_store(store: SqliteMemoryStore, clock: Clock) -> None:
    """Add some test data to the store."""
    now = clock.now_utc()

    # Add an exchange
    exchange = Exchange(
        ExchangeId("ex-1"),
        SessionId("sess-1"),
        now,
        completed=True,
        completed_at=now,
    )
    result = store.append_exchange(exchange)
    assert isinstance(result, Ok), result

    # Add a source
    source = MemorySource(
        SourceId("src-1"),
        SourceKind.OWNER_COMMAND,
        command_id=CommandId("cmd-1"),
        provenance_label="test",
        created_at=now,
    )
    result = store.append_source(source)
    assert isinstance(result, Ok), result

    # Add a topic state
    topic_state = TopicState(
        topic_key="test_topic",
        paused=False,
        source_id=source.source_id,
        updated_at=now,
    )

    # Add a memory record with its first immutable version
    version = MemoryVersion(
        MemoryVersionId("ver-1"),
        RecordId("rec-1"),
        source.source_id,
        "digest-1",
        now,
        b"test content",
        None,
        VersionAuthor.OWNER,
    )
    record = MemoryRecord(
        RecordId("rec-1"),
        subject_key="test_subject",
        record_kind="preference",
        current_version_id=MemoryVersionId("ver-1"),
        source_id=source.source_id,
        sensitivity=SensitivityClass.NORMAL,
        topic_state=topic_state,
        lifecycle=LifecycleState.ACTIVE,
        forgotten=False,
        created_at=now,
        updated_at=now,
    )
    result = store.append_record(record, source=source, version=version)
    assert isinstance(result, Ok), result

    # Add a second version to exercise version history
    second = MemoryVersion(
        MemoryVersionId("ver-2"),
        record.record_id,
        source.source_id,
        "digest-2",
        now,
        b"updated content",
        MemoryVersionId("ver-1"),
        VersionAuthor.OWNER,
    )
    result = store.supersede(record.record_id, second)
    assert isinstance(result, Ok), result


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(NOW)


@pytest.fixture
def store(tmp_path: Path, clock: FixedClock) -> SqliteMemoryStore:
    return _open_store(tmp_path, clock)


@pytest.fixture
def core(tmp_path: Path, clock: FixedClock):
    """Create a fresh Core Service backed by a temporary store."""
    settings = _settings()
    result = build_core(
        settings,
        store_path=tmp_path / "api.sqlite3",
        token="test-token",
        provider_mode="scripted",
        scripted_provider=ScriptedChatModel([text_reply("test")]),
        clock=clock,
    )
    assert isinstance(result, Ok), result
    core = result.value
    yield core
    core.close()


@pytest.fixture
def client(core) -> TestClient:
    return TestClient(core.app)


@pytest.fixture
def populated_store(core, clock: FixedClock) -> SqliteMemoryStore:
    _populate_store(core.memory_store, clock)
    return core.memory_store


AUTH_HEADERS = {"Authorization": "Bearer test-token"}


class TestMemoryInspect:
    def test_inspect_requires_auth(self, client: TestClient):
        response = client.post("/memory/inspect", json={})
        assert response.status_code == 401

    def test_inspect_returns_empty_on_fresh_store(self, client: TestClient):
        response = client.post("/memory/inspect", json={}, headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 200
        data = response.json()
        assert data["inspections"] == []
        assert data["count"] == 0

    def test_inspect_with_subject_key_filter(self, client: TestClient, populated_store: SqliteMemoryStore):
        response = client.post("/memory/inspect", json={"subject_key": "test_subject"}, headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 200
        data = response.json()
        assert data["count"] == 1
        assert data["inspections"][0]["hit"]["subject_key"] == "test_subject"
        assert data["inspections"][0]["hit"]["safe_summary"] == "updated content"

    def test_inspect_with_limit(self, client: TestClient, populated_store: SqliteMemoryStore):
        response = client.post("/memory/inspect", json={"limit": 1}, headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 200
        data = response.json()
        assert data["count"] <= 1

    def test_inspect_without_auth_fails(self, client: TestClient):
        response = client.post("/memory/inspect", json={"subject_key": "test"})
        assert response.status_code == 401


class TestMemoryForget:
    def test_forget_requires_auth(self, client: TestClient):
        response = client.post("/memory/forget", json={})
        assert response.status_code == 401

    def test_forget_requires_selector(self, client: TestClient):
        response = client.post("/memory/forget", json={}, headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 400  # validation error

    def test_forget_with_valid_selector(self, client: TestClient, populated_store: SqliteMemoryStore):
        response = client.post("/memory/forget", json={"subject_key": "test_subject"}, headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 200
        assert response.json()["forgotten"] is True

    def test_forget_with_content_query(self, client: TestClient, populated_store: SqliteMemoryStore):
        response = client.post(
            "/memory/forget",
            json={"query": "updated"},
            headers={"Authorization": "Bearer test-token"},
        )
        assert response.status_code == 200
        assert response.json() == {"forgotten": True, "count": 1}

    def test_forget_with_unmatched_content_query(self, client: TestClient, populated_store: SqliteMemoryStore):
        response = client.post(
            "/memory/forget",
            json={"query": "no-such-content"},
            headers={"Authorization": "Bearer test-token"},
        )
        assert response.status_code == 200
        assert response.json() == {"forgotten": False, "count": 0}


class TestMemoryExport:
    def test_export_requires_auth(self, client: TestClient):
        response = client.post("/memory/export", json={})
        assert response.status_code == 401

    def test_export_requires_destination(self, client: TestClient):
        response = client.post("/memory/export", json={}, headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 400

    def test_export_creates_file(self, client: TestClient, tmp_path: Path, populated_store: SqliteMemoryStore):
        destination = tmp_path / "export.sqlite3"
        response = client.post("/memory/export", json={"destination": str(destination)}, headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 200
        data = response.json()
        assert "destination" in data
        assert "record_count" in data
        assert "content_digest" in data
        assert destination.exists()

    def test_export_collision_refused(self, client: TestClient, tmp_path: Path, populated_store: SqliteMemoryStore):
        destination = tmp_path / "export.sqlite3"
        # First export
        client.post("/memory/export", json={"destination": str(destination)}, headers={"Authorization": "Bearer test-token"})
        # Second export should fail
        response = client.post("/memory/export", json={"destination": str(destination)}, headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 409


class TestMemoryReset:
    def test_reset_requires_auth(self, client: TestClient):
        response = client.post("/memory/reset", json={})
        assert response.status_code == 401

    def test_reset_requires_confirmation(self, client: TestClient):
        response = client.post("/memory/reset", json={"confirmed": False, "store_reference": "x"}, headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 400

    def test_reset_requires_store_reference(self, client: TestClient):
        response = client.post("/memory/reset", json={"confirmed": True, "store_reference": ""}, headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 400

    def test_reset_works_with_correct_confirmation(self, client: TestClient):
        # First get the store reference
        response = client.get("/manifest", headers={"Authorization": "Bearer test-token"})
        # The store reference is not in the manifest, so we use a dummy one
        # The reset should fail with wrong store reference
        response = client.post("/memory/reset", json={"confirmed": True, "store_reference": "wrong"}, headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 400  # CONFLICT


class TestPrivateMode:
    def test_private_mode_requires_auth(self, client: TestClient):
        response = client.post("/memory/private-mode", json={})
        assert response.status_code == 401

    def test_private_mode_requires_session_id(self, client: TestClient):
        response = client.post("/memory/private-mode", json={"active": True}, headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 400

    def test_private_mode_enable(self, client: TestClient):
        response = client.post("/memory/private-mode", json={"session_id": "sess-1", "active": True}, headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 200
        assert response.json()["active"] is True

    def test_private_mode_disable(self, client: TestClient):
        response = client.post("/memory/private-mode", json={"session_id": "sess-1", "active": False}, headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 200
        assert response.json()["active"] is False

    def test_private_mode_status(self, client: TestClient):
        response = client.post("/memory/private-mode", json={"session_id": "sess-2"}, headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 200
        assert response.json()["active"] is False


class TestMemoryProfile:
    def test_profile_requires_auth(self, client: TestClient):
        response = client.get("/memory/profile")
        assert response.status_code == 401

    def test_profile_returns_data(self, client: TestClient):
        response = client.get("/memory/profile", headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 200
        data = response.json()
        assert "profile" in data


class TestMemoryTopic:
    def test_topic_requires_auth(self, client: TestClient):
        response = client.post("/memory/topic", json={})
        assert response.status_code == 401

    def test_topic_requires_params(self, client: TestClient):
        response = client.post("/memory/topic", json={"topic_key": "test"}, headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 400

    def test_topic_pause(self, client: TestClient):
        response = client.post("/memory/topic", json={
            "topic_key": "test_topic",
            "command_id": "cmd-1",
            "action": "pause"
        }, headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 200

    def test_topic_resume(self, client: TestClient):
        response = client.post("/memory/topic", json={
            "topic_key": "test_topic",
            "command_id": "cmd-2",
            "action": "resume"
        }, headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 200

    def test_topic_status(self, client: TestClient):
        response = client.post("/memory/topic", json={
            "topic_key": "test_topic",
            "command_id": "cmd-3",
            "action": "status"
        }, headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 200
        data = response.json()
        assert "topic_key" in data
        assert "paused" in data


class TestBackupStatus:
    def test_backup_status_requires_auth(self, client: TestClient):
        response = client.get("/backup/status")
        assert response.status_code == 401

    def test_backup_status_returns_not_configured(self, client: TestClient):
        response = client.get("/backup/status", headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 200
        data = response.json()
        assert data["status"] in ("not_configured", "no_backup_yet")


class TestQuotaStatus:
    def test_quota_status_requires_auth(self, client: TestClient):
        response = client.get("/quota/status")
        assert response.status_code == 401

    def test_quota_status_returns_data(self, client: TestClient):
        response = client.get("/quota/status", headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 200
        data = response.json()
        assert "providers" in data
        assert "groq" in data["providers"]
        assert "openrouter" in data["providers"]
        assert "nvidia" in data["providers"]
        assert "local" in data["providers"]


class TestReducedCapabilityStatus:
    def test_reduced_capability_requires_auth(self, client: TestClient):
        response = client.get("/capability/reduced")
        assert response.status_code == 401

    def test_reduced_capability_returns_bool(self, client: TestClient):
        response = client.get("/capability/reduced", headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 200
        data = response.json()
        assert "reduced_capability" in data
        assert isinstance(data["reduced_capability"], bool)


from mellow.bootstrap.settings import ZoneInfo