"""Property 1: append-only preservation (M02 task 11.1).

For every valid sequence of exchange and Memory Record append operations,
every previously appended record and version remains addressable with its
original source and content digest after all later operations.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from mellow.adapters.sqlite_memory_store import SqliteMemoryStore
from mellow.memory.types import (
    Exchange,
    ExchangeId,
    MemoryQuery,
    MemoryRecord,
    MemorySource,
    MemoryVersion,
    MemoryVersionId,
    RecordId,
    SensitivityClass,
    SessionId,
    SourceId,
    SourceKind,
    TopicState,
    VersionAuthor,
)
from mellow.shared.types import Ok

AT = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)

_SAFE_TEXT = st.from_regex(r"[A-Za-z][A-Za-z0-9 ]{0,20}", fullmatch=True)
_SAFE_KEY = st.from_regex(r"[a-z][a-z0-9-]{0,12}", fullmatch=True)
_SAFE_TOPIC = st.sampled_from(["music", "travel", "work", "food"])


@st.composite
def append_sequences(draw):
    count = draw(st.integers(min_value=1, max_value=5))
    operations = []
    for _ in range(count):
        kind = draw(st.sampled_from(["exchange", "record"]))
        if kind == "exchange":
            operations.append(
                ("exchange", draw(_SAFE_TEXT), draw(_SAFE_TEXT))
            )
        else:
            operations.append(
                (
                    "record",
                    draw(_SAFE_KEY),
                    draw(_SAFE_KEY),
                    draw(_SAFE_TOPIC),
                    draw(_SAFE_TEXT),
                )
            )
    return operations


@given(operations=append_sequences())
def test_append_only_preservation(
    operations, tmp_path: Path, fixed_clock
) -> None:
    """**Validates: Requirements 1.1, 1.2, 1.5**"""
    path = tmp_path / f"append-{uuid.uuid4().hex}.sqlite3"
    opened = SqliteMemoryStore.open(path, fixed_clock)
    assert isinstance(opened, Ok), opened
    store = opened.value
    exchanges: dict[ExchangeId, Exchange] = {}
    records: list[tuple[MemoryRecord, MemorySource, MemoryVersion]] = []
    try:
        for index, operation in enumerate(operations):
            timestamp = AT + timedelta(seconds=index)
            if operation[0] == "exchange":
                _, user_turn, assistant_turn = operation
                exchange = Exchange(
                    ExchangeId(f"exchange-{index}"),
                    SessionId(f"session-{index}"),
                    timestamp,
                    user_turn=user_turn,
                    assistant_turn=assistant_turn,
                    completed=True,
                    completed_at=timestamp,
                )
                assert store.append_exchange(exchange) == Ok(exchange.exchange_id)
                exchanges[exchange.exchange_id] = exchange
            else:
                _, subject, record_kind, topic, content = operation
                record_id = RecordId(f"record-{index}")
                version_id = MemoryVersionId(f"version-{index}")
                source_id = SourceId(f"source-{index}")
                # Mix source kinds while keeping every exchange reference valid.
                if exchanges and index % 2 == 0:
                    exchange_id = next(reversed(exchanges))
                    source = MemorySource(
                        source_id,
                        SourceKind.EXCHANGE,
                        timestamp,
                        exchange_id=exchange_id,
                        provenance_label="conversation exchange",
                    )
                else:
                    source = MemorySource(
                        source_id,
                        SourceKind.SYSTEM,
                        timestamp,
                        provenance_label="owner note",
                    )
                record = MemoryRecord(
                    record_id,
                    subject,
                    record_kind,
                    version_id,
                    source_id,
                    SensitivityClass.NORMAL,
                    TopicState(topic, False, source_id, timestamp),
                    timestamp,
                    timestamp,
                )
                version = MemoryVersion(
                    version_id,
                    record_id,
                    source_id,
                    f"digest-{index}-{content}",
                    timestamp,
                    content.encode("utf-8"),
                    author=VersionAuthor.OWNER,
                )
                assert store.append_record(
                    record, source=source, version=version
                ) == Ok(record_id)
                records.append((record, source, version))

        # Every earlier exchange remains addressable with its original content.
        for exchange_id, exchange in exchanges.items():
            loaded = store.load_exchange(exchange_id)
            assert isinstance(loaded, Ok), loaded
            assert loaded.value == exchange

        # Every earlier record and version remains addressable unchanged.
        hits_result = store.query(
            MemoryQuery(limit=1_000, include_forgotten=True, direct_question=True)
        )
        assert isinstance(hits_result, Ok), hits_result
        hits = {hit.record_id: hit for hit in hits_result.value}
        assert set(hits) == {record.record_id for record, _source, _version in records}
        for record, source, version in records:
            hit = hits[record.record_id]
            assert hit.version_id == version.version_id
            assert hit.source_id == record.source_id
            assert hit.subject_key == record.subject_key
            assert hit.record_kind == record.record_kind
            assert hit.sensitivity is SensitivityClass.NORMAL

            versions_result = store.list_versions(record.record_id)
            assert isinstance(versions_result, Ok), versions_result
            assert versions_result.value == [version]
            assert versions_result.value[0].content_digest == version.content_digest

            source_result = store.get_source(source.source_id)
            assert isinstance(source_result, Ok), source_result
            assert source_result.value == source
    finally:
        store.close()
