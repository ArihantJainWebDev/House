"""Focused tests for the M02 local retrieval candidate adapters."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from mellow.adapters.retrieval import (
    DeterministicLocalEmbedder,
    InMemoryNormalizedFullTextIndex,
    InMemoryVectorIndex,
    LocalRetrievalIndexer,
    SqliteNormalizedFullTextIndex,
    SqliteVectorIndex,
    metadata_from_record,
    normalize_full_text,
)
from mellow.memory.errors import FailureCode, MemoryFailure
from mellow.memory.types import (
    LifecycleState,
    MemoryRecord,
    MemoryVersion,
    MemoryVersionId,
    RecordId,
    SensitivityClass,
    SourceId,
    SourceKind,
    MemorySource,
    TopicState,
    VersionAuthor,
)
from mellow.ports.retrieval import CandidateMetadata, FullTextItem, IndexFilter, VectorItem

AT = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)


def metadata(
    record_id: str = "record-1",
    version_id: str = "version-1",
    *,
    topic_key: str | None = "music",
    forgotten: bool = False,
    token_count: int = 3,
) -> CandidateMetadata:
    return CandidateMetadata(
        RecordId(record_id),
        MemoryVersionId(version_id),
        SourceId("source-1"),
        "owner",
        "preference",
        topic_key,
        SensitivityClass.NORMAL,
        LifecycleState.FORGOTTEN if forgotten else LifecycleState.ACTIVE,
        forgotten,
        AT,
        token_count,
    )


def test_full_text_normalization_is_case_and_punctuation_stable() -> None:
    assert normalize_full_text("  Café, MUSIC!\n") == "café music"
    assert normalize_full_text("CAFE\u0301 music") == "café music"


def test_local_indexer_calls_embedder_with_document_purpose() -> None:
    full_text = InMemoryNormalizedFullTextIndex()
    vectors = InMemoryVectorIndex()
    embedder = DeterministicLocalEmbedder(dimensions=8)
    indexer = LocalRetrievalIndexer(full_text, vectors, embedder)

    indexer.upsert(metadata(), "I like Ambient Music")

    assert embedder.calls == [(("i like ambient music",), "document")]
    assert vectors.items[0].metadata == metadata()
    assert full_text.search("AMBIENT", 5, IndexFilter())[0].metadata == metadata()


def test_vector_index_upsert_update_and_delete() -> None:
    index = InMemoryVectorIndex()
    first = metadata()
    second = metadata(version_id="version-2")
    index.upsert([VectorItem(first.record_id, (1.0, 0.0), first)])
    index.upsert([VectorItem(second.record_id, (0.0, 1.0), second)])

    assert index.search((0.0, 1.0), 1, IndexFilter())[0].metadata == second
    index.delete([second.record_id])
    assert index.search((0.0, 1.0), 5, IndexFilter()) == []


def test_sqlite_vector_persistence_update_and_delete(tmp_path) -> None:
    path = tmp_path / "vectors.sqlite3"
    first = metadata()
    with SqliteVectorIndex(path) as index:
        index.upsert([VectorItem(first.record_id, (1.0, 0.0), first)])
    with SqliteVectorIndex(path) as reopened:
        assert reopened.search((1.0, 0.0), 1, IndexFilter())[0].metadata == first
        updated = metadata(version_id="version-2")
        reopened.upsert([VectorItem(updated.record_id, (0.0, 1.0), updated)])
        assert reopened.search((0.0, 1.0), 1, IndexFilter())[0].metadata == updated
        reopened.delete([updated.record_id])
        assert reopened.search((0.0, 1.0), 1, IndexFilter()) == []


def test_sqlite_full_text_persistence_and_forgotten_filter(tmp_path) -> None:
    path = tmp_path / "full-text.sqlite3"
    item = FullTextItem(metadata(), "ambient music")
    with SqliteNormalizedFullTextIndex(path) as index:
        index.upsert([item])
    with SqliteNormalizedFullTextIndex(path) as reopened:
        assert reopened.search("AMBIENT", 5, IndexFilter())[0].metadata == item.metadata
        forgotten = metadata(record_id="record-2", forgotten=True)
        reopened.upsert([FullTextItem(forgotten, "ambient music")])
        assert reopened.search("ambient", 5, IndexFilter())[0].metadata == item.metadata
        assert reopened.search("ambient", 5, IndexFilter(include_forgotten=True))[-1].metadata == forgotten


def test_superseded_upsert_and_forgotten_delete_hooks_update_both_indexes() -> None:
    full_text = InMemoryNormalizedFullTextIndex()
    vectors = InMemoryVectorIndex()
    indexer = LocalRetrievalIndexer(full_text, vectors, DeterministicLocalEmbedder(8))
    first = metadata()
    superseded = metadata(version_id="version-2")

    indexer.on_record_upserted(first, "old preference")
    indexer.on_record_superseded(superseded, "new preference")
    assert full_text.search("new", 5, IndexFilter())[0].metadata == superseded
    assert full_text.search("old", 5, IndexFilter()) == []
    assert vectors.search((0.0,) * 8, 5, IndexFilter())[0].metadata == superseded

    indexer.on_records_forgotten([superseded.record_id])
    assert full_text.search("new", 5, IndexFilter()) == []
    assert vectors.search((0.0,) * 8, 5, IndexFilter()) == []


def test_candidate_metadata_is_deterministic_and_content_free() -> None:
    record = MemoryRecord(
        RecordId("record-1"),
        "Owner",
        "Preference",
        MemoryVersionId("version-1"),
        SourceId("source-1"),
        SensitivityClass.NORMAL,
        TopicState("Music", False, SourceId("source-1"), AT),
        AT,
        AT,
    )
    version = MemoryVersion(
        MemoryVersionId("version-1"), RecordId("record-1"), SourceId("source-1"),
        "digest-1", AT, b"ciphertext", author=VersionAuthor.EXTRACTOR,
    )
    assert metadata_from_record(record, version) == metadata(token_count=0)
    assert "ciphertext" not in repr(metadata_from_record(record, version))


def test_embedding_failure_is_a_safe_typed_index_failure() -> None:
    class BrokenEmbedder:
        def embed(self, _texts, _purpose):
            raise RuntimeError("provider details must not escape")

    indexer = LocalRetrievalIndexer(
        InMemoryNormalizedFullTextIndex(), InMemoryVectorIndex(), BrokenEmbedder()
    )
    with pytest.raises(MemoryFailure) as failure:
        indexer.upsert(metadata(), "local text")
    assert failure.value.failure_code is FailureCode.INDEX
    assert "provider details" not in str(failure.value)
