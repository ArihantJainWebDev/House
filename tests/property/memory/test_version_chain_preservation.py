"""Property 2: version-chain preservation (M02 task 11.2).

For every valid supersession sequence for a record, the current version is the
last version in the chain and every superseded version remains available as
immutable history.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from mellow.adapters.sqlite_memory_store import SqliteMemoryStore
from mellow.memory.service import MemoryService
from mellow.memory.types import (
    MemoryQuery,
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

_SAFE_KEY = st.from_regex(r"[a-z0-9]{1,16}", fullmatch=True)
_AUTHORS = st.sampled_from(
    [VersionAuthor.OWNER, VersionAuthor.EXTRACTOR, VersionAuthor.SYSTEM]
)


@st.composite
def version_chains(draw):
    steps = draw(st.integers(min_value=0, max_value=4))
    chain_steps = []
    for _ in range(steps):
        chain_steps.append(
            (draw(_AUTHORS), draw(_SAFE_KEY), draw(_SAFE_KEY))
        )
    initial = (draw(_AUTHORS), draw(_SAFE_KEY), draw(_SAFE_KEY))
    return initial, chain_steps


@given(chain=version_chains(), topic=st.sampled_from(["music", "travel", "work"]))
def test_version_chain_preservation(
    chain, topic: str, tmp_path: Path, fixed_clock
) -> None:
    """**Validates: Requirements 1.4**"""
    initial_spec, step_specs = chain
    path = tmp_path / f"chain-{uuid.uuid4().hex}.sqlite3"
    opened = SqliteMemoryStore.open(path, fixed_clock)
    assert isinstance(opened, Ok), opened
    store = opened.value
    try:
        service = MemoryService(store, fixed_clock)
        record_id = RecordId("chain-record")
        source_id = SourceId("chain-source")
        source = MemorySource(
            source_id,
            SourceKind.SYSTEM,
            AT,
            provenance_label="version chain fixture",
        )
        initial_author, initial_digest, initial_content = initial_spec
        first = MemoryVersion(
            MemoryVersionId("chain-version-0"),
            record_id,
            source_id,
            f"digest-0-{initial_digest}",
            AT,
            f"cipher-0-{initial_content}".encode("utf-8"),
            author=initial_author,
        )
        record = MemoryRecord(
            record_id,
            "owner",
            "preference",
            first.version_id,
            source_id,
            SensitivityClass.NORMAL,
            TopicState(topic, False, source_id, AT),
            AT,
            AT,
        )
        assert service.append_record(
            record, source=source, version=first
        ) == Ok(record_id)

        expected_chain = [first]
        current = first
        for step_number, (author, digest, content) in enumerate(
            step_specs, start=1
        ):
            timestamp = AT + timedelta(seconds=step_number)
            version = MemoryVersion(
                MemoryVersionId(f"chain-version-{step_number}"),
                record_id,
                source_id,
                f"digest-{step_number}-{digest}",
                timestamp,
                f"cipher-{step_number}-{content}".encode("utf-8"),
                supersedes_id=current.version_id,
                author=author,
            )
            assert service.supersede(record_id, version) == Ok(None)
            expected_chain.append(version)
            current = version

        # The complete chain remains available as immutable history in order.
        history = service.inspect_versions(record_id)
        assert isinstance(history, Ok), history
        assert history.value == expected_chain
        assert history.value[0].supersedes_id is None
        assert history.value[-1] == current
        for previous, following in zip(history.value, history.value[1:]):
            assert following.supersedes_id == previous.version_id
            assert previous.source_id == source_id

        # Every version preserves its original digest and ciphertext.
        for expected in expected_chain:
            stored = next(
                item
                for item in history.value
                if item.version_id == expected.version_id
            )
            assert stored.content_digest == expected.content_digest
            assert stored.encrypted_content == expected.encrypted_content
            assert stored.created_at == expected.created_at
            assert stored.author is expected.author

        # The record's current version is the last version in the chain.
        hits = store.query(
            MemoryQuery(limit=100, include_forgotten=True, direct_question=True)
        )
        assert isinstance(hits, Ok), hits
        assert len(hits.value) == 1
        hit = hits.value[0]
        assert hit.version_id == expected_chain[-1].version_id
        assert hit.source_id == source_id
    finally:
        store.close()
