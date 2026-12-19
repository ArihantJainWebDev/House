"""M02 storage-upgrade and selected O1 encryption integration coverage."""

from __future__ import annotations

import shutil
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from mellow.adapters.encrypted_store import AesGcmEncryptedStore
from mellow.adapters.key_provider import WindowsDpapiKeyProvider
from mellow.adapters.sqlite_memory_store import M02_SCHEMA_VERSION, MIGRATIONS, SqliteMemoryStore
from mellow.adapters.sqlite_trace_store import MIGRATIONS as M01_MIGRATIONS
from mellow.memory.errors import FailureCode, MemoryFailure
from mellow.memory.types import (
    MemoryRecord,
    MemorySource,
    MemoryVersion,
    MemoryVersionId,
    RecordId,
    SensitivityClass,
    SourceId,
    SourceKind,
    TopicState,
    VersionAuthor,
)
from mellow.shared.types import Ok

AT = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)


def open_store(path: Path, fixed_clock, *, migrations=MIGRATIONS):
    result = SqliteMemoryStore.open(path, fixed_clock, migrations=migrations)
    assert isinstance(result, Ok), result
    return result.value


def test_populated_m01_rows_survive_upgrade_to_the_m02_schema(store_path: Path, fixed_clock) -> None:
    legacy_result = SqliteMemoryStore.open(store_path, fixed_clock, migrations=M01_MIGRATIONS)
    assert isinstance(legacy_result, Ok), legacy_result
    legacy = legacy_result.value
    try:
        connection = legacy.connection
        assert connection is not None
        connection.execute(
            "INSERT INTO traces (id, started_at, request_summary) VALUES (?, ?, ?)",
            ("trace-before-m02", "2025-01-01T12:00:00.000000Z", "chat, 21 chars"),
        )
    finally:
        legacy.close()

    upgraded = open_store(store_path, fixed_clock)
    try:
        assert upgraded.schema_version == M02_SCHEMA_VERSION
        with sqlite3.connect(store_path) as connection:
            assert connection.execute(
                "SELECT id, started_at, request_summary FROM traces WHERE id = ?",
                ("trace-before-m02",),
            ).fetchone() == (
                "trace-before-m02",
                "2025-01-01T12:00:00.000000Z",
                "chat, 21 chars",
            )
            assert connection.execute("SELECT COUNT(*) FROM memory_records").fetchone() == (0,)
    finally:
        upgraded.close()


@pytest.mark.skipif(sys.platform != "win32", reason="selected O1 key provider requires Windows DPAPI")
def test_selected_o1_dpapi_adapter_protects_sqlite_content_and_fails_closed(
    store_path: Path, fixed_clock, tmp_path: Path
) -> None:
    key_path = tmp_path / "selected-o1.protected-key"
    copied_path = tmp_path / "copied-store.sqlite3"
    wrong_key_path = tmp_path / "wrong-o1.protected-key"
    plaintext = b"fictional-selected-o1-private-memory"
    record_id = RecordId("record-selected-o1")
    version_id = MemoryVersionId("version-selected-o1")
    source = MemorySource(
        SourceId("source-selected-o1"),
        SourceKind.SYSTEM,
        AT,
        provenance_label="selected O1 integration",
    )
    record = MemoryRecord(
        record_id,
        "owner",
        "preference",
        version_id,
        source.source_id,
        SensitivityClass.NORMAL,
        TopicState("music", False, source.source_id, AT),
        AT,
        AT,
    )

    provider = WindowsDpapiKeyProvider(key_path, key_reference="test-selected-o1")
    provider.load_or_create()
    store = open_store(store_path, fixed_clock)
    try:
        encrypted = AesGcmEncryptedStore(
            provider,
            schema_version=M02_SCHEMA_VERSION,
            store_path=store_path,
        )
        payload = encrypted.encrypt_content(
            plaintext,
            record_id=str(record_id),
            version_id=str(version_id),
        )
        version = MemoryVersion(
            version_id,
            record_id,
            source.source_id,
            "digest-selected-o1-version",
            AT,
            payload,
            author=VersionAuthor.OWNER,
        )
        assert store.append_record(record, source=source, version=version) == Ok(record_id)
        stored = store.list_versions(record_id)
        assert isinstance(stored, Ok)
        assert stored.value[0].encrypted_content != plaintext
        assert encrypted.decrypt_content(
            stored.value[0].encrypted_content,
            record_id=str(record_id),
            version_id=str(version_id),
        ) == plaintext
    finally:
        store.close()

    shutil.copy2(store_path, copied_path)
    assert plaintext not in copied_path.read_bytes()

    wrong_provider = WindowsDpapiKeyProvider(wrong_key_path, key_reference="test-wrong-o1")
    wrong_provider.load_or_create()
    wrong_encrypted = AesGcmEncryptedStore(
        wrong_provider,
        schema_version=M02_SCHEMA_VERSION,
        store_path=copied_path,
    )
    with sqlite3.connect(copied_path) as connection:
        copied_payload = connection.execute(
            "SELECT encrypted_content FROM memory_versions WHERE version_id = ?",
            (str(version_id),),
        ).fetchone()[0]
    with pytest.raises(MemoryFailure) as wrong_key_failure:
        wrong_encrypted.decrypt_content(
            bytes(copied_payload),
            record_id=str(record_id),
            version_id=str(version_id),
        )
    assert wrong_key_failure.value.failure_code is FailureCode.AUTHENTICATION

    original_provider = WindowsDpapiKeyProvider(key_path, key_reference="test-selected-o1")
    authorized = AesGcmEncryptedStore(
        original_provider,
        schema_version=M02_SCHEMA_VERSION,
        store_path=copied_path,
    )
    tampered = bytearray(copied_payload)
    tampered[-1] ^= 0x01
    with pytest.raises(MemoryFailure) as tamper_failure:
        authorized.decrypt_content(
            bytes(tampered),
            record_id=str(record_id),
            version_id=str(version_id),
        )
    assert tamper_failure.value.failure_code is FailureCode.AUTHENTICATION

    key_path.unlink()
    lost_key_provider = WindowsDpapiKeyProvider(key_path, key_reference="test-selected-o1")
    lost_key = AesGcmEncryptedStore(
        lost_key_provider,
        schema_version=M02_SCHEMA_VERSION,
        store_path=copied_path,
    )
    with pytest.raises(MemoryFailure) as key_loss:
        lost_key.decrypt_content(
            bytes(copied_payload),
            record_id=str(record_id),
            version_id=str(version_id),
        )
    assert key_loss.value.failure_code is FailureCode.KEY_UNAVAILABLE
    assert not key_path.exists()
