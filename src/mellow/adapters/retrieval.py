"""Offline retrieval adapters for local full-text and vector candidates.

The adapters in this module are intentionally local and deterministic.  They
implement the M02 retrieval ports without importing a provider, model SDK, or
network client.  Production index libraries can replace these adapters behind
the same ports after the scale benchmark selects them.
"""

from __future__ import annotations

import hashlib
import math
import re
import sqlite3
import unicodedata
from datetime import datetime
from pathlib import Path

from mellow.memory.errors import FailureCode, MemoryFailure
from mellow.memory.types import (
    LifecycleState,
    MemoryRecord,
    MemoryVersion,
    MemoryVersionId,
    RecordId,
    SensitivityClass,
    SourceId,
)
from mellow.ports.retrieval import (
    CandidateMetadata,
    FullTextHit,
    FullTextIndex,
    FullTextItem,
    Hit,
    IndexFilter,
    Vector,
    VectorIndex,
    VectorItem,
)

_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)


def normalize_full_text(value: str) -> str:
    """Normalize local index text with stable Unicode and token rules."""

    if not isinstance(value, str) or "\x00" in value:
        raise MemoryFailure(FailureCode.VALIDATION)
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(_TOKEN_RE.findall(normalized))


normalize_candidate_text = normalize_full_text


def _tokens(value: str) -> tuple[str, ...]:
    return tuple(token for token in normalize_full_text(value).split(" ") if token)


def _metadata_allowed(metadata: CandidateMetadata, filter: IndexFilter) -> bool:
    forgotten = metadata.forgotten or metadata.lifecycle is LifecycleState.FORGOTTEN
    if forgotten and not filter.include_forgotten:
        return False
    if filter.topic_key is not None and metadata.topic_key != filter.topic_key.strip().casefold():
        return False
    if filter.sensitivity is not None and metadata.sensitivity is not filter.sensitivity:
        return False
    return True


def _candidate_order(score: float, metadata: CandidateMetadata) -> tuple[float, float, str, str]:
    return (-score, -metadata.created_at.timestamp(), str(metadata.record_id), str(metadata.version_id))


def metadata_from_record(
    record: MemoryRecord,
    version: MemoryVersion,
    *,
    token_count: int = 0,
) -> CandidateMetadata:
    """Create deterministic index metadata from canonical record values."""

    if not isinstance(record, MemoryRecord) or not isinstance(version, MemoryVersion):
        raise MemoryFailure(FailureCode.VALIDATION)
    if version.record_id != record.record_id or version.version_id != record.current_version_id:
        raise MemoryFailure(FailureCode.VALIDATION)
    return CandidateMetadata(
        record.record_id,
        version.version_id,
        record.source_id,
        record.subject_key,
        record.record_kind,
        record.topic_state.topic_key,
        record.sensitivity,
        record.lifecycle,
        record.forgotten,
        record.updated_at,
        token_count,
    )


class InMemoryNormalizedFullTextIndex:
    """Deterministic offline full-text candidate index used by tests."""

    def __init__(self) -> None:
        self._items: dict[RecordId, FullTextItem] = {}

    @property
    def items(self) -> tuple[FullTextItem, ...]:
        return tuple(self._items[key] for key in sorted(self._items, key=str))

    def upsert(self, items: list[FullTextItem]) -> None:
        if not isinstance(items, list) or any(not isinstance(item, FullTextItem) for item in items):
            raise MemoryFailure(FailureCode.VALIDATION)
        for item in items:
            normalized = normalize_full_text(item.normalized_text)
            self._items[item.metadata.record_id] = FullTextItem(item.metadata, normalized)

    def delete(self, ids: list[RecordId]) -> None:
        if not isinstance(ids, list) or any(not isinstance(item, RecordId) for item in ids):
            raise MemoryFailure(FailureCode.VALIDATION)
        for record_id in ids:
            self._items.pop(record_id, None)

    def search(self, query: str, k: int, filter: IndexFilter) -> list[FullTextHit]:
        if not isinstance(k, int) or isinstance(k, bool) or k < 1:
            raise MemoryFailure(FailureCode.VALIDATION)
        if not isinstance(filter, IndexFilter):
            raise MemoryFailure(FailureCode.VALIDATION)
        query_tokens = set(_tokens(query))
        candidates: list[FullTextHit] = []
        for item in self._items.values():
            if not _metadata_allowed(item.metadata, filter):
                continue
            document_tokens = set(item.normalized_text.split())
            score = 0.0 if not query_tokens else len(query_tokens & document_tokens) / len(query_tokens)
            if query_tokens and score == 0.0:
                continue
            candidates.append(FullTextHit(item.metadata, score))
        candidates.sort(key=lambda hit: _candidate_order(hit.score, hit.metadata))
        return candidates[:k]


class SqliteNormalizedFullTextIndex:
    """Persistent local full-text adapter with deterministic Python scoring.

    The adapter uses a small ordinary SQLite table rather than requiring an
    optional FTS extension.  This keeps offline tests portable while leaving
    the ``FullTextIndex`` port available for a measured FTS implementation.
    """

    def __init__(self, path: Path | str) -> None:
        self._path = Path(path)
        try:
            self._connection = sqlite3.connect(self._path)
            self._connection.execute(
                "CREATE TABLE IF NOT EXISTS retrieval_full_text ("
                "record_id TEXT PRIMARY KEY, version_id TEXT NOT NULL, source_id TEXT NOT NULL, "
                "subject_key TEXT NOT NULL, record_kind TEXT NOT NULL, topic_key TEXT, "
                "sensitivity TEXT NOT NULL, lifecycle TEXT NOT NULL, forgotten INTEGER NOT NULL, "
                "created_at TEXT NOT NULL, token_count INTEGER NOT NULL, normalized_text TEXT NOT NULL)"
            )
            self._connection.commit()
        except sqlite3.Error as exc:
            raise MemoryFailure(FailureCode.INDEX, detail=exc) from exc

    def upsert(self, items: list[FullTextItem]) -> None:
        if not isinstance(items, list) or any(not isinstance(item, FullTextItem) for item in items):
            raise MemoryFailure(FailureCode.VALIDATION)
        try:
            with self._connection:
                for item in items:
                    metadata = item.metadata
                    self._connection.execute(
                        "INSERT INTO retrieval_full_text VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                        "ON CONFLICT(record_id) DO UPDATE SET version_id=excluded.version_id, "
                        "source_id=excluded.source_id, subject_key=excluded.subject_key, "
                        "record_kind=excluded.record_kind, topic_key=excluded.topic_key, "
                        "sensitivity=excluded.sensitivity, lifecycle=excluded.lifecycle, "
                        "forgotten=excluded.forgotten, created_at=excluded.created_at, "
                        "token_count=excluded.token_count, normalized_text=excluded.normalized_text",
                        (
                            str(metadata.record_id), str(metadata.version_id), str(metadata.source_id),
                            metadata.subject_key, metadata.record_kind, metadata.topic_key,
                            metadata.sensitivity.value, metadata.lifecycle.value, int(metadata.forgotten),
                            metadata.created_at.isoformat(), metadata.token_count,
                            normalize_full_text(item.normalized_text),
                        ),
                    )
        except sqlite3.Error as exc:
            raise MemoryFailure(FailureCode.INDEX, detail=exc) from exc

    def delete(self, ids: list[RecordId]) -> None:
        if not isinstance(ids, list) or any(not isinstance(item, RecordId) for item in ids):
            raise MemoryFailure(FailureCode.VALIDATION)
        try:
            with self._connection:
                self._connection.executemany(
                    "DELETE FROM retrieval_full_text WHERE record_id = ?",
                    ((str(record_id),) for record_id in ids),
                )
        except sqlite3.Error as exc:
            raise MemoryFailure(FailureCode.INDEX, detail=exc) from exc

    def _items(self) -> tuple[FullTextItem, ...]:
        try:
            rows = self._connection.execute(
                "SELECT record_id, version_id, source_id, subject_key, record_kind, topic_key, "
                "sensitivity, lifecycle, forgotten, created_at, token_count, normalized_text "
                "FROM retrieval_full_text"
            ).fetchall()
            return tuple(
                FullTextItem(
                    CandidateMetadata(
                        RecordId(row[0]), MemoryVersionId(row[1]), SourceId(row[2]), row[3], row[4], row[5],
                        SensitivityClass(row[6]), LifecycleState(row[7]), bool(row[8]), datetime.fromisoformat(row[9]), int(row[10]),
                    ),
                    row[11],
                )
                for row in rows
            )
        except (sqlite3.Error, TypeError, ValueError) as exc:
            raise MemoryFailure(FailureCode.INDEX, detail=exc) from exc

    def search(self, query: str, k: int, filter: IndexFilter) -> list[FullTextHit]:
        index = InMemoryNormalizedFullTextIndex()
        index.upsert(list(self._items()))
        return index.search(query, k, filter)

    def close(self) -> None:
        self._connection.close()

    def __enter__(self) -> "SqliteNormalizedFullTextIndex":
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()


class InMemoryVectorIndex:
    """Deterministic cosine vector index used for offline tests."""

    def __init__(self) -> None:
        self._items: dict[RecordId, VectorItem] = {}
        self._dimension: int | None = None

    @property
    def items(self) -> tuple[VectorItem, ...]:
        return tuple(self._items[key] for key in sorted(self._items, key=str))

    def upsert(self, items: list[VectorItem]) -> None:
        if not isinstance(items, list) or any(not isinstance(item, VectorItem) for item in items):
            raise MemoryFailure(FailureCode.VALIDATION)
        for item in items:
            if self._dimension is None:
                self._dimension = len(item.vector)
            if len(item.vector) != self._dimension:
                raise MemoryFailure(FailureCode.INDEX)
            self._items[item.record_id] = item

    def delete(self, ids: list[RecordId]) -> None:
        if not isinstance(ids, list) or any(not isinstance(item, RecordId) for item in ids):
            raise MemoryFailure(FailureCode.VALIDATION)
        for record_id in ids:
            self._items.pop(record_id, None)
        if not self._items:
            self._dimension = None

    @staticmethod
    def _cosine(left: Vector, right: Vector) -> float:
        left_norm = math.sqrt(sum(value * value for value in left))
        right_norm = math.sqrt(sum(value * value for value in right))
        if left_norm == 0 or right_norm == 0:
            return 0.0
        return sum(a * b for a, b in zip(left, right, strict=True)) / (left_norm * right_norm)

    def search(self, query: Vector, k: int, filter: IndexFilter) -> list[Hit]:
        if not isinstance(query, tuple) or not query or any(not math.isfinite(value) for value in query):
            raise MemoryFailure(FailureCode.VALIDATION)
        if not isinstance(k, int) or isinstance(k, bool) or k < 1 or not isinstance(filter, IndexFilter):
            raise MemoryFailure(FailureCode.VALIDATION)
        if self._dimension is not None and len(query) != self._dimension:
            raise MemoryFailure(FailureCode.INDEX)
        hits: list[Hit] = []
        for item in self._items.values():
            if item.metadata is not None and not _metadata_allowed(item.metadata, filter):
                continue
            score = self._cosine(query, item.vector)
            hits.append(Hit(item.record_id, score, item.metadata))
        hits.sort(
            key=lambda hit: _candidate_order(hit.score, hit.metadata)
            if hit.metadata is not None
            else (-hit.score, 0.0, str(hit.record_id), "")
        )
        return hits[:k]


class SqliteVectorIndex:
    """Persistent SQLite vector adapter for local/offline operation."""

    def __init__(self, path: Path | str) -> None:
        self._path = Path(path)
        try:
            self._connection = sqlite3.connect(self._path)
            self._connection.execute(
                "CREATE TABLE IF NOT EXISTS retrieval_vectors ("
                "record_id TEXT PRIMARY KEY, vector TEXT NOT NULL, metadata TEXT)"
            )
            self._connection.commit()
        except sqlite3.Error as exc:
            raise MemoryFailure(FailureCode.INDEX, detail=exc) from exc

    def upsert(self, items: list[VectorItem]) -> None:
        if not isinstance(items, list) or any(not isinstance(item, VectorItem) for item in items):
            raise MemoryFailure(FailureCode.VALIDATION)
        try:
            import json

            with self._connection:
                for item in items:
                    metadata = item.metadata
                    encoded = None if metadata is None else json.dumps({
                        "version_id": str(metadata.version_id), "source_id": str(metadata.source_id),
                        "subject_key": metadata.subject_key, "record_kind": metadata.record_kind,
                        "topic_key": metadata.topic_key, "sensitivity": metadata.sensitivity.value,
                        "lifecycle": metadata.lifecycle.value, "forgotten": metadata.forgotten,
                        "created_at": metadata.created_at.isoformat(), "token_count": metadata.token_count,
                    }, sort_keys=True, separators=(",", ":"))
                    self._connection.execute(
                        "INSERT INTO retrieval_vectors(record_id, vector, metadata) VALUES (?, ?, ?) "
                        "ON CONFLICT(record_id) DO UPDATE SET vector=excluded.vector, metadata=excluded.metadata",
                        (str(item.record_id), json.dumps(item.vector, separators=(",", ":")), encoded),
                    )
        except sqlite3.Error as exc:
            raise MemoryFailure(FailureCode.INDEX, detail=exc) from exc

    def delete(self, ids: list[RecordId]) -> None:
        if not isinstance(ids, list) or any(not isinstance(item, RecordId) for item in ids):
            raise MemoryFailure(FailureCode.VALIDATION)
        try:
            with self._connection:
                self._connection.executemany(
                    "DELETE FROM retrieval_vectors WHERE record_id = ?",
                    ((str(record_id),) for record_id in ids),
                )
        except sqlite3.Error as exc:
            raise MemoryFailure(FailureCode.INDEX, detail=exc) from exc

    def _load(self) -> list[VectorItem]:
        import json
        from mellow.memory.types import MemoryVersionId, SensitivityClass, SourceId

        try:
            rows = self._connection.execute(
                "SELECT record_id, vector, metadata FROM retrieval_vectors"
            ).fetchall()
            items: list[VectorItem] = []
            for row in rows:
                raw = json.loads(row[1])
                metadata = None
                if row[2] is not None:
                    data = json.loads(row[2])
                    metadata = CandidateMetadata(
                        RecordId(row[0]), MemoryVersionId(data["version_id"]), SourceId(data["source_id"]),
                        data["subject_key"], data["record_kind"], data["topic_key"],
                        SensitivityClass(data["sensitivity"]), LifecycleState(data["lifecycle"]),
                        bool(data["forgotten"]), datetime.fromisoformat(data["created_at"]), int(data["token_count"]),
                    )
                items.append(VectorItem(RecordId(row[0]), tuple(float(value) for value in raw), metadata))
            return items
        except (sqlite3.Error, TypeError, ValueError, KeyError, json.JSONDecodeError) as exc:
            raise MemoryFailure(FailureCode.INDEX, detail=exc) from exc

    def search(self, query: Vector, k: int, filter: IndexFilter) -> list[Hit]:
        index = InMemoryVectorIndex()
        index.upsert(self._load())
        return index.search(query, k, filter)

    def close(self) -> None:
        self._connection.close()

    def __enter__(self) -> "SqliteVectorIndex":
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()


class DeterministicLocalEmbedder:
    """Small deterministic local embedder for tests and offline development."""

    def __init__(self, dimensions: int = 32) -> None:
        if not isinstance(dimensions, int) or isinstance(dimensions, bool) or dimensions < 1:
            raise MemoryFailure(FailureCode.VALIDATION)
        self.dimensions = dimensions
        self.calls: list[tuple[tuple[str, ...], str]] = []

    def embed(self, texts: list[str], purpose: str) -> list[Vector]:
        if purpose not in {"query", "document"} or not isinstance(texts, list):
            raise MemoryFailure(FailureCode.VALIDATION)
        if any(not isinstance(text, str) for text in texts):
            raise MemoryFailure(FailureCode.VALIDATION)
        self.calls.append((tuple(texts), purpose))
        vectors: list[Vector] = []
        for text in texts:
            values = [0.0] * self.dimensions
            for token in _tokens(text):
                digest = hashlib.sha256(token.encode("utf-8")).digest()
                bucket = int.from_bytes(digest[:4], "big") % self.dimensions
                sign = 1.0 if digest[4] & 1 else -1.0
                values[bucket] += sign
            norm = math.sqrt(sum(value * value for value in values))
            vectors.append(tuple(value / norm for value in values) if norm else tuple(values))
        return vectors


class LocalRetrievalIndexer:
    """Coordinate local embedding, full-text persistence, and vector hooks."""

    def __init__(self, full_text: FullTextIndex, vectors: VectorIndex, embedder) -> None:
        if not all(hasattr(value, name) for value, name in (
            (full_text, "upsert"), (vectors, "upsert"), (embedder, "embed")
        )):
            raise MemoryFailure(FailureCode.VALIDATION)
        self.full_text = full_text
        self.vectors = vectors
        self.embedder = embedder

    def upsert(self, metadata: CandidateMetadata, text: str) -> None:
        if not isinstance(metadata, CandidateMetadata) or not isinstance(text, str):
            raise MemoryFailure(FailureCode.VALIDATION)
        normalized = normalize_full_text(text)
        try:
            vectors = self.embedder.embed([normalized], "document")
            if not isinstance(vectors, list) or len(vectors) != 1:
                raise MemoryFailure(FailureCode.INDEX)
            item = VectorItem(metadata.record_id, tuple(vectors[0]), metadata)
            self.full_text.upsert([FullTextItem(metadata, normalized)])
            self.vectors.upsert([item])
        except MemoryFailure:
            raise
        except Exception as exc:  # noqa: BLE001 - adapter failures are typed
            raise MemoryFailure(FailureCode.INDEX, detail=exc) from exc

    index = upsert
    update = upsert
    on_record_upserted = upsert
    on_record_superseded = upsert

    def delete(self, ids: list[RecordId]) -> None:
        if not isinstance(ids, list) or any(not isinstance(item, RecordId) for item in ids):
            raise MemoryFailure(FailureCode.VALIDATION)
        try:
            self.full_text.delete(ids)
            self.vectors.delete(ids)
        except MemoryFailure:
            raise
        except Exception as exc:  # noqa: BLE001 - adapter failures are typed
            raise MemoryFailure(FailureCode.INDEX, detail=exc) from exc

    on_records_forgotten = delete

    def on_record_forgotten(self, record_id: RecordId) -> None:
        self.delete([record_id])

    def __call__(self, operation: str, record_ids: tuple[RecordId, ...]) -> None:
        """Accept the canonical store's secondary-index delete notification."""

        if operation == "delete":
            self.delete(list(record_ids))
        elif operation != "upsert":
            raise MemoryFailure(FailureCode.VALIDATION)


NormalizedFullTextIndex = InMemoryNormalizedFullTextIndex
LocalVectorIndex = InMemoryVectorIndex
LocalEmbedder = DeterministicLocalEmbedder


__all__ = [
    "CandidateMetadata",
    "DeterministicLocalEmbedder",
    "InMemoryNormalizedFullTextIndex",
    "InMemoryVectorIndex",
    "LocalEmbedder",
    "LocalRetrievalIndexer",
    "LocalVectorIndex",
    "NormalizedFullTextIndex",
    "SqliteNormalizedFullTextIndex",
    "SqliteVectorIndex",
    "metadata_from_record",
    "normalize_candidate_text",
    "normalize_full_text",
]
