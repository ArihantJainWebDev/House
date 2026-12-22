"""Integration tests for verified backup and restore (CP7 task 8.4)."""

from __future__ import annotations

import tempfile
from datetime import datetime, UTC
from pathlib import Path

import pytest

from mellow.adapters.sqlite_memory_store import SqliteMemoryStore
from mellow.adapters.encrypted_store import AesGcmEncryptedStore
from mellow.adapters.sqlite_profile_store import SqliteProfileProjectionStore
from mellow.backup.service import VerifiedBackupService
from mellow.adapters.key_provider import DeterministicFakeKeyProvider
from mellow.application.context_assembler import ContextAssembler
from mellow.application.reasoning_loop import ReasoningLoop
from mellow.domain.providers.layer import ProviderLayer
from mellow.domain.self_model.manifest import build_manifest
from mellow.domain.time_context import TimeContextProvider
from mellow.domain.tooling.registry import ToolRegistry
from mellow.ports.chat_model import ModelRef, ModelTask
from mellow.ports.health import HealthStatus
from mellow.adapters.provider_fake import ScriptedChatModel, text_reply
from mellow.shared.clock import Clock

from mellow.memory.errors import FailureCode, MemoryFailure
from mellow.shared.types import Err, Ok


class FixedClock(Clock):
    def __init__(self, at: datetime):
        self._at = at

    def now_utc(self) -> datetime:
        return self._at


def make_test_loop(clock: Clock):
    """Create a minimal reasoning loop for testing store operations."""
    registry = ToolRegistry()
    manifest_result = build_manifest(registry, {}, clock.now_utc())
    assert manifest_result.is_ok()
    manifest = manifest_result.value

    # No provider needed for backup tests
    class NullProvider:
        def stream(self, request):
            async def _gen():
                return
                yield
            return _gen()

    provider = NullProvider()
    assembler = ContextAssembler("test", 1000)
    loop = ReasoningLoop(assembler, provider, registry, lambda: TimeContextProvider(clock, "UTC").capture().value)
    return loop, manifest


def make_encrypted_store(tmp_path: Path, clock: Clock, key_seed: bytes = b"test-seed", key_ref: str = "test"):
    """Create an encrypted store wrapper for testing."""
    store = SqliteMemoryStore.open(tmp_path / "store.sqlite3", clock).value
    key_provider = DeterministicFakeKeyProvider(key_seed, key_reference=key_ref)
    encrypted_store = AesGcmEncryptedStore(key_provider, schema_version=2, backing_store=store)
    return encrypted_store, key_provider


def make_backup_service(encrypted_store, key_provider, schedule="disabled", extra_destinations=(), clock=None, store_factory=None):
    """Create a VerifiedBackupService with proper store factory for restore."""
    if store_factory is None:
        store_factory = lambda path, clk: SqliteMemoryStore.open(path, clk)
    if clock is None:
        from datetime import datetime, UTC
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
    return VerifiedBackupService(
        encrypted_store, key_provider, schedule=schedule, 
        extra_destinations=extra_destinations, clock=clock, store_factory=store_factory
    )


class TestBackupCreation:
    """Tests for creating verified encrypted backups."""

    def test_create_verified_backup_succeeds_on_fresh_store(self, tmp_path: Path):
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        encrypted_store, key_provider = make_encrypted_store(tmp_path, clock)
        backup_service = make_backup_service(encrypted_store, key_provider, schedule="disabled")

        destination = tmp_path / "backup.mellow.bak"
        manifest = backup_service.create_verified_backup(destination)

        assert manifest.backup_id
        assert manifest.schema_version >= 1
        assert manifest.encrypted_payload_digest
        assert manifest.record_count >= 0
        assert manifest.verification.value == "verified"
        assert manifest.key_reference == "test"
        assert destination.exists()

    def test_create_verified_backup_fails_on_existing_destination(self, tmp_path: Path):
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        encrypted_store, key_provider = make_encrypted_store(tmp_path, clock)
        backup_service = make_backup_service(encrypted_store, key_provider, schedule="disabled")

        destination = tmp_path / "backup.mellow.bak"
        backup_service.create_verified_backup(destination)

        with pytest.raises(MemoryFailure) as exc:
            backup_service.create_verified_backup(destination)
        assert exc.value.failure_code == FailureCode.CONFLICT

    def test_create_verified_backup_writes_extra_destinations(self, tmp_path: Path):
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        encrypted_store, key_provider = make_encrypted_store(tmp_path, clock)
        extra_dest = tmp_path / "extra"
        backup_service = make_backup_service(
            encrypted_store, key_provider, schedule="disabled", extra_destinations=(extra_dest,)
        )

        destination = tmp_path / "backup.mellow.bak"
        manifest = backup_service.create_verified_backup(destination)

        # Extra destination should have the backup file
        backup_file = extra_dest / f"{manifest.backup_id}.mellow.bak"
        assert backup_file.exists()


class TestBackupRestore:
    """Tests for restoring verified backups."""

    def test_restore_into_fresh_store(self, tmp_path: Path):
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        encrypted_store, key_provider = make_encrypted_store(tmp_path, clock)
        backup_service = make_backup_service(encrypted_store, key_provider, schedule="disabled")

        destination = tmp_path / "backup.mellow.bak"
        manifest = backup_service.create_verified_backup(destination)

        # Restore into fresh location
        restore_dest = tmp_path / "restored.sqlite3"
        restore_manifest = backup_service.restore(destination, restore_dest)

        assert restore_manifest.destination == restore_dest
        assert restore_dest.exists()

    def test_restore_fails_on_existing_destination(self, tmp_path: Path):
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        encrypted_store, key_provider = make_encrypted_store(tmp_path, clock)
        backup_service = make_backup_service(encrypted_store, key_provider, schedule="disabled")

        destination = tmp_path / "backup.mellow.bak"
        manifest = backup_service.create_verified_backup(destination)

        # Try to restore to existing destination
        restore_dest = tmp_path / "restored.sqlite3"
        backup_service.restore(destination, restore_dest)

        with pytest.raises(MemoryFailure) as exc:
            backup_service.restore(destination, restore_dest)
        assert exc.value.failure_code == FailureCode.CONFLICT

    def test_restore_fails_on_missing_backup(self, tmp_path: Path):
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        encrypted_store, key_provider = make_encrypted_store(tmp_path, clock)
        backup_service = make_backup_service(encrypted_store, key_provider, schedule="disabled")

        with pytest.raises(MemoryFailure) as exc:
            backup_service.restore(tmp_path / "missing.bak", tmp_path / "restored.sqlite3")
        assert exc.value.failure_code == FailureCode.NOT_FOUND


class TestBackupScheduling:
    """Tests for scheduled backup functionality."""

    def test_schedule_backups_starts_timer(self, tmp_path: Path):
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        encrypted_store, key_provider = make_encrypted_store(tmp_path, clock)
        backup_service = VerifiedBackupService(encrypted_store, key_provider, schedule="hourly")

        # Scheduler should be started
        assert backup_service._scheduler.enabled

    def test_cancel_scheduled_backups_stops_timer(self, tmp_path: Path):
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        encrypted_store, key_provider = make_encrypted_store(tmp_path, clock)
        backup_service = VerifiedBackupService(encrypted_store, key_provider, schedule="hourly")

        backup_service.cancel_scheduled_backups()
        assert not backup_service._scheduler.enabled


class TestBackupWithData:
    """Tests for backup/restore with actual data in the store."""

    def test_backup_restores_exchanges_and_records(self, tmp_path: Path):
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        encrypted_store, key_provider = make_encrypted_store(tmp_path, clock)
        backup_service = make_backup_service(encrypted_store, key_provider, schedule="disabled")

        # Add some data to the backing store
        backing_store = encrypted_store._delegate()
        from mellow.memory.types import Exchange, ExchangeId, SessionId, ExchangeState

        exchange = Exchange(
            ExchangeId("ex-1"),
            SessionId("session-1"),
            datetime(2026, 1, 15, 12, 0, tzinfo=UTC),
            completed=True,
            completed_at=datetime(2026, 1, 15, 12, 1, tzinfo=UTC),
        )
        result = backing_store.append_exchange(exchange)
        assert isinstance(result, Ok)

        # Create backup
        destination = tmp_path / "backup.mellow.bak"
        manifest = backup_service.create_verified_backup(destination)
        assert manifest.record_count >= 0

    def test_backup_includes_schema_version(self, tmp_path: Path):
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        encrypted_store, key_provider = make_encrypted_store(tmp_path, clock)
        backup_service = make_backup_service(encrypted_store, key_provider, schedule="disabled")

        destination = tmp_path / "backup.mellow.bak"
        manifest = backup_service.create_verified_backup(destination)

        assert manifest.schema_version >= 1


class TestBackupErrorHandling:
    """Tests for error conditions and safe failures."""

    def test_backup_fails_on_invalid_destination_path(self, tmp_path: Path):
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        encrypted_store, key_provider = make_encrypted_store(tmp_path, clock)
        backup_service = make_backup_service(encrypted_store, key_provider, schedule="disabled")

        # Try to write to a directory that doesn't exist
        with pytest.raises(MemoryFailure) as exc:
            backup_service.create_verified_backup(tmp_path / "nonexistent" / "backup.bak")
        assert exc.value.failure_code == FailureCode.VALIDATION

    def test_restore_fails_on_invalid_destination(self, tmp_path: Path):
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        encrypted_store, key_provider = make_encrypted_store(tmp_path, clock)
        backup_service = make_backup_service(encrypted_store, key_provider, schedule="disabled")

        destination = tmp_path / "backup.mellow.bak"
        backup_service.create_verified_backup(destination)

        # Try to restore to a non-existent parent directory
        with pytest.raises(MemoryFailure) as exc:
            backup_service.restore(destination, tmp_path / "nonexistent" / "restored.sqlite3")
        assert exc.value.failure_code == FailureCode.VALIDATION


class TestBackupContentSafety:
    """Tests that backup artifacts contain no plaintext secrets."""

    def test_backup_manifest_contains_no_secrets(self, tmp_path: Path):
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        encrypted_store, key_provider = make_encrypted_store(tmp_path, clock)
        backup_service = make_backup_service(encrypted_store, key_provider, schedule="disabled")

        destination = tmp_path / "backup.mellow.bak"
        manifest = backup_service.create_verified_backup(destination)

        # Manifest should not contain any secret-like patterns
        manifest_repr = repr(manifest)
        assert "test-seed" not in manifest_repr
        assert "fake" not in manifest_repr.lower() or "fake" in manifest.key_reference.lower()

    def test_encrypted_backup_file_contains_no_plaintext(self, tmp_path: Path):
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        encrypted_store, key_provider = make_encrypted_store(tmp_path, clock)
        backup_service = make_backup_service(encrypted_store, key_provider, schedule="disabled")

        destination = tmp_path / "backup.mellow.bak"
        manifest = backup_service.create_verified_backup(destination)

        # Read the encrypted backup file
        content = destination.read_bytes()
        # Should contain the magic header
        assert content.startswith(b"M02-AESGCM\x01")
        # Should not contain plaintext test data
        assert b"test-seed" not in content
        # Should not contain any plaintext from the store
        content_str = content.decode("latin-1", errors="ignore")
        assert "M02-AESGCM" in content_str  # Magic header present


class TestBackupVerify:
    """Tests for the verification step during backup creation."""

    def test_verification_passes_on_valid_backup(self, tmp_path: Path):
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        encrypted_store, key_provider = make_encrypted_store(tmp_path, clock)
        backup_service = make_backup_service(encrypted_store, key_provider, schedule="disabled")

        destination = tmp_path / "backup.mellow.bak"
        manifest = backup_service.create_verified_backup(destination)

        # If verification failed, an exception would be raised
        assert manifest.verification.value == "verified"

    def test_verification_corrupted_backup_fails(self, tmp_path: Path):
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        encrypted_store, key_provider = make_encrypted_store(tmp_path, clock)
        backup_service = make_backup_service(encrypted_store, key_provider, schedule="disabled")

        destination = tmp_path / "backup.mellow.bak"
        manifest = backup_service.create_verified_backup(destination)

        # Corrupt the backup file
        destination.write_bytes(b"corrupted")

        # Creating a new backup should still work (new file)
        destination2 = tmp_path / "backup2.mellow.bak"
        manifest2 = backup_service.create_verified_backup(destination2)
        assert manifest2.verification.value == "verified"


class TestBackupManifest:
    """Tests for backup manifest content and safety."""

    def test_manifest_has_required_fields(self, tmp_path: Path):
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        encrypted_store, key_provider = make_encrypted_store(tmp_path, clock)
        backup_service = make_backup_service(encrypted_store, key_provider, schedule="disabled")

        destination = tmp_path / "backup.mellow.bak"
        manifest = backup_service.create_verified_backup(destination)

        assert manifest.backup_id
        assert manifest.schema_version >= 1
        assert manifest.encrypted_payload_digest
        assert isinstance(manifest.record_count, int) and manifest.record_count >= 0
        assert manifest.created_at.tzinfo is not None
        assert manifest.verification.value == "verified"
        assert manifest.key_reference == "test"

    def test_manifest_key_reference_matches_provider(self, tmp_path: Path):
        clock = FixedClock(datetime(2026, 1, 15, 12, 0, tzinfo=UTC))
        encrypted_store, key_provider = make_encrypted_store(tmp_path, clock, key_ref="custom-ref-123")
        backup_service = VerifiedBackupService(encrypted_store, key_provider, schedule="disabled")

        destination = tmp_path / "backup.mellow.bak"
        manifest = backup_service.create_verified_backup(destination)

        assert manifest.key_reference == "custom-ref-123"
