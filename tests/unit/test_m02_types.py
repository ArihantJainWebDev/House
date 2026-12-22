from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta, timezone
import pickle

import pytest

from mellow.memory.errors import Failure, FailureCode, MemoryFailure, safe_message_for
from mellow.shared.errors import ValidationError
from mellow.memory.types import (
    BackupId,
    BackupManifest,
    BackupVerification,
    Exchange,
    ExchangeId,
    ExchangeState,
    ExtractionJob,
    ExtractionJobId,
    LifecycleState,
    MemoryHit,
    MemoryQuery,
    MemoryRecord,
    MemorySource,
    MemoryVersion,
    MemoryVersionId,
    ProfileProjection,
    ProfileProjectionId,
    QuotaLedger,
    RecordId,
    SensitivityClass,
    SessionId,
    SourceId,
    SourceKind,
    TopicState,
    VersionAuthor,
)

AT = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
IDS = {
    "exchange": ExchangeId("exchange-1"),
    "session": SessionId("session-1"),
    "record": RecordId("record-1"),
    "version": MemoryVersionId("version-1"),
    "source": SourceId("source-1"),
}


def source() -> MemorySource:
    return MemorySource(
        source_id=IDS["source"],
        source_kind=SourceKind.EXCHANGE,
        exchange_id=IDS["exchange"],
        created_at=AT,
        provenance_label="conversation",
    )


def test_ids_are_opaque_validated_values() -> None:
    assert isinstance(IDS["exchange"], str)
    assert str(IDS["exchange"]) == "exchange-1"
    with pytest.raises(ValidationError):
        ExchangeId("")
    with pytest.raises(ValidationError):
        ExchangeId("contains whitespace")
    with pytest.raises(ValidationError):
        ExchangeId("bad/value")


def test_domain_values_are_frozen_and_collections_are_copied() -> None:
    version = MemoryVersion(
        version_id=IDS["version"],
        record_id=IDS["record"],
        source_id=IDS["source"],
        content_digest="digest-1",
        created_at=AT,
        encrypted_content=bytearray(b"ciphertext"),
        author=VersionAuthor.EXTRACTOR,
    )
    with pytest.raises(FrozenInstanceError):
        version.content_digest = "changed"  # type: ignore[misc]
    assert version.encrypted_content == b"ciphertext"

    record_ids = [IDS["record"]]
    projection = ProfileProjection(
        projection_id=ProfileProjectionId("projection-1"),
        field_name="likes",
        encrypted_value=bytearray(b"encrypted"),
        supporting_record_ids=record_ids,
        projection_version=1,
        updated_at=AT,
    )
    record_ids.append(RecordId("record-2"))
    assert projection.supporting_record_ids == (IDS["record"],)
    assert isinstance(projection.supporting_record_ids, tuple)


def test_timestamps_normalise_to_timezone_aware_utc() -> None:
    local = datetime(2026, 1, 2, 8, 4, 5, tzinfo=timezone(timedelta(hours=5)))
    exchange = Exchange(IDS["exchange"], IDS["session"], local)
    hit = MemoryHit(
        IDS["record"], IDS["version"], IDS["source"], 0.8, local, SensitivityClass.NORMAL
    )
    assert exchange.created_at.tzinfo is UTC
    assert hit.created_at.tzinfo is UTC
    assert exchange.created_at == AT
    with pytest.raises(ValidationError):
        Exchange(IDS["exchange"], IDS["session"], datetime(2026, 1, 2))


def test_lifecycle_and_sensitivity_states_are_closed_enums() -> None:
    topic = TopicState("  Project X ", True, IDS["source"], AT)
    record = MemoryRecord(
        IDS["record"],
        " Person ",
        " Preference ",
        IDS["version"],
        IDS["source"],
        SensitivityClass.SENSITIVE,
        topic,
        AT,
        AT,
    )
    assert topic.topic_key == "project x"
    assert topic.lifecycle is LifecycleState.PAUSED
    assert record.subject_key == "person"
    assert record.record_kind == "preference"
    assert record.lifecycle is LifecycleState.ACTIVE
    assert set(SensitivityClass) == {
        SensitivityClass.NORMAL,
        SensitivityClass.PRIVATE,
        SensitivityClass.SENSITIVE,
        SensitivityClass.SECRET,
    }


def test_source_and_record_linkage_is_explicit() -> None:
    assert source().exchange_id == IDS["exchange"]
    with pytest.raises(ValidationError):
        MemorySource(SourceId("source-2"), SourceKind.EXCHANGE, AT)
    with pytest.raises(ValidationError):
        MemorySource(SourceId("source-3"), SourceKind.OWNER_COMMAND, AT)


def test_required_models_validate_ranges_and_states() -> None:
    with pytest.raises(ValidationError):
        MemoryQuery(limit=0)
    with pytest.raises(ValidationError):
        MemoryHit(IDS["record"], IDS["version"], IDS["source"], -1, AT, SensitivityClass.NORMAL)
    with pytest.raises(ValidationError):
        QuotaLedger("provider", AT, AT, request_count=-1)
    with pytest.raises(ValidationError):
        BackupManifest(BackupId("backup-1"), 0, "digest", "plaintext-digest", 0, AT, BackupVerification.VERIFIED, "key")

    job = ExtractionJob(ExtractionJobId("job-1"), IDS["exchange"], LifecycleState.QUEUED, 0, AT, AT)
    assert job.failure_code is None
    assert Exchange(IDS["exchange"], IDS["session"], AT, completed=True, completed_at=AT).state is ExchangeState.COMPLETED


def test_failure_codes_have_fixed_safe_strings() -> None:
    failure = MemoryFailure(FailureCode.STORAGE, detail="provider body and fake-secret")
    assert failure.code == FailureCode.STORAGE.value
    assert failure.failure_code is FailureCode.STORAGE
    assert str(failure) == f"{FailureCode.STORAGE.value}: {safe_message_for(FailureCode.STORAGE)}"
    assert "provider body" not in str(failure)
    assert "fake-secret" not in repr(failure)
    assert pickle.loads(pickle.dumps(failure)).failure_code is FailureCode.STORAGE

    value = Failure.from_code(FailureCode.BACKUP)
    assert str(value) == f"{FailureCode.BACKUP.value}: {safe_message_for(FailureCode.BACKUP)}"
    with pytest.raises(ValueError):
        Failure(FailureCode.BACKUP, "arbitrary provider response")
