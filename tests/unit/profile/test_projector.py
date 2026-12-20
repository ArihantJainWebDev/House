"""Focused tests for Owner profile projection and transactional updates."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from mellow.adapters.sqlite_memory_store import SqliteMemoryStore
from mellow.adapters.sqlite_profile_store import SqliteProfileProjectionStore
from mellow.memory.types import (
    MemoryRecord,
    MemorySource,
    MemoryVersion,
    MemoryQuery,
    MemoryVersionId,
    RecordId,
    SensitivityClass,
    SourceId,
    SourceKind,
    TopicState,
    VersionAuthor,
)
from mellow.memory.errors import FailureCode
from mellow.profile import ProfileProjector
from mellow.ports.memory import ForgetSelector
from mellow.shared.types import Err, Ok

AT = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)


class FixedClock:
    def now_utc(self):
        return AT


def open_store(path: Path):
    result = SqliteMemoryStore.open(path, FixedClock())
    assert isinstance(result, Ok), result
    return result.value


def add_record(store, record_id: str, kind: str, *, subject: str = "owner", source_id: str | None = None, version_id: str = "v1"):
    source_id = source_id or f"source-{record_id}"
    source = MemorySource(SourceId(source_id), SourceKind.SYSTEM, AT, provenance_label="fictional test")
    record = MemoryRecord(
        RecordId(record_id), subject, kind, MemoryVersionId(version_id), SourceId(source_id),
        SensitivityClass.NORMAL, TopicState("profile", False, SourceId(source_id), AT), AT, AT,
    )
    version = MemoryVersion(
        MemoryVersionId(version_id), RecordId(record_id), SourceId(source_id),
        f"digest-{version_id}", AT, b"fictional profile content", author=VersionAuthor.OWNER,
    )
    assert store.append_record(record, source=source, version=version) == Ok(record.record_id)
    return record, source


def test_projection_derives_supported_fields_and_record_citations(store_path: Path) -> None:
    store = open_store(store_path)
    try:
        add_record(store, "identity-1", "identity", version_id="v-identity")
        add_record(store, "activity-1", "activity", version_id="v-activity")
        add_record(store, "like-1", "preference", version_id="v-like")
        add_record(store, "dislike-1", "dislike", version_id="v-dislike")
        add_record(store, "other-1", "like", subject="someone-else", version_id="v-other")

        projection_store = SqliteProfileProjectionStore(store)
        projector = ProfileProjector(store, projection_store, FixedClock())
        result = projector.project()

        assert isinstance(result, Ok)
        assert [item.field_name for item in result.value] == ["identity", "activities", "likes", "dislikes"]
        assert {
            item.field_name: item.supporting_record_ids for item in result.value
        } == {
            "identity": (RecordId("identity-1"),),
            "activities": (RecordId("activity-1"),),
            "likes": (RecordId("like-1"),),
            "dislikes": (RecordId("dislike-1"),),
        }
        assert b"fictional profile content" not in result.value[0].encrypted_value
        summaries = projector.safe_summaries()
        summary_by_field = {item.field_name: item for item in summaries}
        assert summary_by_field["identity"].supporting_record_ids == (RecordId("identity-1"),)
        assert "fictional profile content" not in summary_by_field["identity"].summary
    finally:
        store.close()


def test_profile_citations_resolve_to_current_records_and_sources(store_path: Path) -> None:
    store = open_store(store_path)
    try:
        add_record(store, "identity-1", "identity", version_id="v-identity")
        add_record(store, "like-1", "preference", version_id="v-like")
        projector = ProfileProjector(store, SqliteProfileProjectionStore(store), FixedClock())
        result = projector.project()
        assert isinstance(result, Ok)

        hits = store.query(MemoryQuery(subject_key="owner", direct_question=True, limit=20))
        assert isinstance(hits, Ok)
        hits_by_id = {hit.record_id: hit for hit in hits.value}
        summaries = {summary.field_name: summary for summary in projector.safe_summaries()}

        assert summaries["identity"].supporting_record_ids == (RecordId("identity-1"),)
        assert summaries["likes"].supporting_record_ids == (RecordId("like-1"),)
        for summary in summaries.values():
            for record_id in summary.supporting_record_ids:
                hit = hits_by_id[record_id]
                source = store.get_source(hit.source_id)
                assert isinstance(source, Ok)
                assert source.value.source_id == hit.source_id
    finally:
        store.close()


def test_stale_versions_and_forgotten_records_are_excluded(store_path: Path) -> None:
    store = open_store(store_path)
    try:
        record, source = add_record(store, "owner-1", "like")
        correction_source = MemorySource(SourceId("correction-source"), SourceKind.SYSTEM, AT, provenance_label="correction")
        assert store.append_source(correction_source) == Ok(correction_source.source_id)
        correction = MemoryVersion(
            MemoryVersionId("v2"), record.record_id, correction_source.source_id,
            "digest-v2", AT + timedelta(seconds=1), b"corrected", MemoryVersionId("v1"), VersionAuthor.OWNER,
        )
        assert store.supersede(record.record_id, correction) == Ok(None)

        projection_store = SqliteProfileProjectionStore(store)
        projector = ProfileProjector(store, projection_store, FixedClock())
        assert isinstance(projector.project(), Ok)
        assert projection_store.list_projections().value[0].supporting_record_ids == (record.record_id,)
        assert b"digest-v1" not in projection_store.list_projections().value[0].encrypted_value

        assert store.forget(ForgetSelector(record_id=str(record.record_id))) == Ok(None)
        assert projection_store.list_projections().value[0].supporting_record_ids == ()
    finally:
        store.close()


def test_correction_and_forgetting_update_projection_in_same_transaction(store_path: Path) -> None:
    store = open_store(store_path)
    try:
        record, source = add_record(store, "owner-1", "like")
        projection_store = SqliteProfileProjectionStore(store)
        projector = ProfileProjector(store, projection_store, FixedClock())
        assert isinstance(projector.project(), Ok)
        first = projection_store.list_projections().value[0]

        correction_source = MemorySource(SourceId("correction-source"), SourceKind.SYSTEM, AT, provenance_label="correction")
        assert store.append_source(correction_source) == Ok(correction_source.source_id)
        correction = MemoryVersion(
            MemoryVersionId("v2"), record.record_id, correction_source.source_id,
            "digest-v2", AT + timedelta(seconds=1), b"corrected", MemoryVersionId("v1"), VersionAuthor.OWNER,
        )
        assert store.supersede(record.record_id, correction) == Ok(None)
        corrected = projection_store.list_projections().value[0]
        assert corrected.projection_version == first.projection_version + 1
        assert corrected.supporting_record_ids == (record.record_id,)

        assert store.forget(ForgetSelector(record_id=str(record.record_id))) == Ok(None)
        assert projection_store.list_projections().value[0].supporting_record_ids == ()
        assert store.query(MemoryQuery()).value == []
    finally:
        store.close()


def test_profile_projection_failure_rolls_back_record_write(store_path: Path) -> None:
    store = open_store(store_path)
    try:
        def fail(_transaction):
            from mellow.memory.errors import MemoryFailure
            raise MemoryFailure(FailureCode.STORAGE)

        store.set_profile_projector(fail)
        source = MemorySource(SourceId("source-owner-1"), SourceKind.SYSTEM, AT, provenance_label="test")
        record = MemoryRecord(
            RecordId("owner-1"), "owner", "like", MemoryVersionId("v1"), source.source_id,
            SensitivityClass.NORMAL, TopicState("profile", False, source.source_id, AT), AT, AT,
        )
        version = MemoryVersion(
            MemoryVersionId("v1"), record.record_id, source.source_id, "digest-v1", AT,
            b"fictional profile content", author=VersionAuthor.OWNER,
        )
        result = store.append_record(record, source=source, version=version)
        assert isinstance(result, Err)
        assert result.error.failure_code is FailureCode.STORAGE
        assert store.connection.execute("SELECT COUNT(*) FROM memory_records").fetchone() == (0,)
    finally:
        store.close()
