"""Property 5: Backup round trip (M02 task 11.5).

For every valid encrypted Memory Store state, creating a verified backup and
restoring it with the correct key produces an equivalent set of exchanges,
records, versions, sources, profile inputs, and topic states.
"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from mellow.adapters.encrypted_store import AesGcmEncryptedStore
from mellow.adapters.key_provider import DeterministicFakeKeyProvider
from mellow.adapters.sqlite_memory_store import SqliteMemoryStore
from mellow.adapters.sqlite_profile_store import SqliteProfileProjectionStore
from mellow.backup.service import VerifiedBackupService
from mellow.memory.service import MemoryService
from mellow.memory.types import (
    CommandId,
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
from mellow.ports.memory import ForgetSelector
from mellow.profile import ProfileProjector
from mellow.shared.types import Ok

AT = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)

_SAFE_TEXT = st.from_regex(r"[A-Za-z][A-Za-z0-9 ]{0,16}", fullmatch=True)
_TOPICS = st.sampled_from(["music", "travel", "work"])
_SUBJECTS = st.sampled_from(["owner", "self", "friend"])
_KINDS = st.sampled_from(["identity", "activity", "preference", "dislike", "note"])


@st.composite
def encrypted_store_states(draw):
    exchange_count = draw(st.integers(min_value=0, max_value=2))
    exchanges = [
        (draw(_SAFE_TEXT), draw(_SAFE_TEXT)) for _ in range(exchange_count)
    ]
    record_count = draw(st.integers(min_value=1, max_value=3))
    records = []
    for _ in range(record_count):
        records.append(
            (
                draw(_SUBJECTS),
                draw(_KINDS),
                draw(_TOPICS),
                draw(st.integers(min_value=0, max_value=1)),
                draw(st.booleans()),
                draw(_SAFE_TEXT),
            )
        )
    pause_topic = draw(st.booleans())
    return exchanges, records, pause_topic


def _prepare_small_page_database(path: Path) -> None:
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA page_size = 512")
        connection.execute("VACUUM")
    finally:
        connection.close()


def _snapshot(
    store: SqliteMemoryStore,
    exchange_ids: tuple[str, ...],
    record_ids: tuple[str, ...],
    source_ids: tuple[str, ...],
    topic_keys: tuple[str, ...],
) -> tuple:
    exchanges = []
    for exchange_id in exchange_ids:
        loaded = store.load_exchange(ExchangeId(exchange_id))
        assert isinstance(loaded, Ok), loaded
        exchanges.append(loaded.value)
    hits_result = store.query(
        MemoryQuery(limit=1_000, include_forgotten=True, direct_question=True)
    )
    assert isinstance(hits_result, Ok), hits_result
    hits = tuple(
        sorted(hits_result.value, key=lambda hit: str(hit.record_id))
    )
    versions = []
    for record_id in record_ids:
        listed = store.list_versions(RecordId(record_id))
        assert isinstance(listed, Ok), listed
        versions.append((record_id, tuple(listed.value)))
    sources = []
    for source_id in source_ids:
        source = store.get_source(SourceId(source_id))
        assert isinstance(source, Ok), source
        sources.append((source_id, source.value))
    topics = []
    for topic_key in topic_keys:
        state = store.get_topic_state(topic_key)
        assert isinstance(state, Ok), state
        topics.append((topic_key, state.value))
    projections = SqliteProfileProjectionStore(store).list_projections()
    assert isinstance(projections, Ok), projections
    return (
        tuple(exchanges),
        hits,
        tuple(versions),
        tuple(sources),
        tuple(topics),
        tuple(projections.value),
    )


@given(state=encrypted_store_states())
def test_encrypted_backup_round_trip(
    state, tmp_path: Path, fixed_clock
) -> None:
    """**Validates: Requirements 3.3, 3.4**"""
    exchanges, record_specs, pause_topic = state
    example_dir = tmp_path / f"backup-{uuid.uuid4().hex}"
    example_dir.mkdir()
    path = example_dir / "memory.sqlite3"
    _prepare_small_page_database(path)
    opened = SqliteMemoryStore.open(path, fixed_clock)
    assert isinstance(opened, Ok), opened
    store = opened.value
    try:
        key_provider = DeterministicFakeKeyProvider(
            b"m02-cp10-property-5-key", key_reference="property-backup-key"
        )
        encrypted = AesGcmEncryptedStore(
            key_provider, schema_version=2, backing_store=store
        )
        service = MemoryService(store, fixed_clock)

        exchange_ids: list[str] = []
        for index, (user_turn, assistant_turn) in enumerate(exchanges):
            exchange = Exchange(
                ExchangeId(f"backup-exchange-{index}"),
                SessionId(f"session-{index}"),
                AT + timedelta(seconds=index),
                user_turn=user_turn,
                assistant_turn=assistant_turn,
                completed=True,
                completed_at=AT + timedelta(seconds=index),
            )
            assert store.append_exchange(exchange) == Ok(exchange.exchange_id)
            exchange_ids.append(str(exchange.exchange_id))

        record_ids: list[str] = []
        source_ids: list[str] = []
        topic_keys: set[str] = set()
        plaintexts: dict[tuple[str, str], bytes] = {}
        forgotten_ids: list[str] = []
        for index, (
            subject,
            record_kind,
            topic,
            correction_count,
            forget,
            content,
        ) in enumerate(record_specs):
            timestamp = AT + timedelta(seconds=10 + index)
            record_id = RecordId(f"backup-record-{index}")
            source_id = SourceId(f"backup-source-{index}")
            source = MemorySource(
                source_id,
                SourceKind.SYSTEM,
                AT,
                provenance_label="backup fixture",
            )
            version_id = MemoryVersionId(f"backup-version-{index}-0")
            version = MemoryVersion(
                version_id,
                record_id,
                source_id,
                f"digest-{index}-0-{content}",
                timestamp,
                b"",
                author=VersionAuthor.OWNER,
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
            assert store.append_source(source) == Ok(source_id)
            plaintext = f"fictional memory plaintext {index}-0-{content}".encode("utf-8")
            plaintexts[(str(record_id), str(version_id))] = plaintext
            ciphertext = encrypted.encrypt_content(
                plaintext,
                record_id=str(record_id),
                version_id=str(version_id),
            )
            assert ciphertext != plaintext
            version = MemoryVersion(
                version_id,
                record_id,
                source_id,
                version.content_digest,
                timestamp,
                ciphertext,
                author=VersionAuthor.OWNER,
            )
            assert store.append_record(
                record, source=source, version=version
            ) == Ok(record_id)
            current = version
            for step in range(1, correction_count + 1):
                corrected_version_id = MemoryVersionId(
                    f"backup-version-{index}-{step}"
                )
                correction_time = timestamp + timedelta(seconds=step)
                correction_plaintext = (
                    f"fictional memory plaintext {index}-{step}-{content}".encode(
                        "utf-8"
                    )
                )
                plaintexts[(str(record_id), str(corrected_version_id))] = (
                    correction_plaintext
                )
                correction_ciphertext = encrypted.encrypt_content(
                    correction_plaintext,
                    record_id=str(record_id),
                    version_id=str(corrected_version_id),
                )
                corrected = MemoryVersion(
                    corrected_version_id,
                    record_id,
                    source_id,
                    f"digest-{index}-{step}-{content}",
                    correction_time,
                    correction_ciphertext,
                    supersedes_id=current.version_id,
                    author=VersionAuthor.OWNER,
                )
                assert store.supersede(record_id, corrected) == Ok(None)
                current = corrected
            if forget:
                forgotten_ids.append(str(record_id))
            record_ids.append(str(record_id))
            source_ids.append(str(source_id))
            topic_keys.add(topic)

        for record_id in forgotten_ids:
            assert service.forget(
                ForgetSelector(record_id=record_id)
            ) == Ok(None)

        if pause_topic and record_ids:
            paused_topic = record_specs[0][2]
            paused = service.pause_topic(
                paused_topic, CommandId("backup-pause-command")
            )
            assert isinstance(paused, Ok), paused
            topic_keys.add(paused_topic)
            state_source = store.get_source(paused.value.source_id)
            assert isinstance(state_source, Ok), state_source
            source_ids.append(str(paused.value.source_id))

        projector = ProfileProjector(
            store, SqliteProfileProjectionStore(store), fixed_clock
        )
        projected = projector.project()
        assert isinstance(projected, Ok), projected

        before = _snapshot(
            store,
            tuple(exchange_ids),
            tuple(record_ids),
            tuple(source_ids),
            tuple(sorted(topic_keys)),
        )

        backup_service = VerifiedBackupService(
            encrypted,
            key_provider,
            schedule="disabled",
            clock=fixed_clock,
            store_factory=lambda destination, clock: SqliteMemoryStore.open(
                destination, clock
            ),
        )
        backup_path = example_dir / "memory.mellow.bak"
        manifest = backup_service.create_verified_backup(backup_path)
        assert manifest.verification.value == "verified"
        assert backup_path.exists()
        backup_bytes = backup_path.read_bytes()
        for plaintext in plaintexts.values():
            assert plaintext not in backup_bytes

        restored_path = example_dir / "restored.sqlite3"
        restore_manifest = backup_service.restore(backup_path, restored_path)
        assert restore_manifest.destination == restored_path.absolute()
        assert restored_path.exists()

        reopened = SqliteMemoryStore.open(restored_path, fixed_clock)
        assert isinstance(reopened, Ok), reopened
        restored_store = reopened.value
        try:
            after = _snapshot(
                restored_store,
                tuple(exchange_ids),
                tuple(record_ids),
                tuple(source_ids),
                tuple(sorted(topic_keys)),
            )
            assert after == before

            # Restored ciphertext still decrypts with the same key.
            versions_by_id = {
                record_id: versions for record_id, versions in after[2]
            }
            for record_id, versions in versions_by_id.items():
                for version in versions:
                    plaintext = plaintexts[(record_id, str(version.version_id))]
                    assert (
                        encrypted.decrypt_content(
                            version.encrypted_content,
                            record_id=record_id,
                            version_id=str(version.version_id),
                        )
                        == plaintext
                    )
        finally:
            restored_store.close()
    finally:
        store.close()
