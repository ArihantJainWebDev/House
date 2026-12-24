"""Property 11: Schema migration preservation (M02 task 11.11).

For every supported schema version and valid store state, migrating to the
next schema version preserves all non-corrupt exchanges, records, versions,
sources, and lifecycle states.
"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from mellow.adapters.sqlite_memory_store import (
    M02_SCHEMA_VERSION,
    SqliteMemoryStore,
)
from mellow.memory.service import MemoryService
from mellow.memory.types import (
    CommandId,
    Exchange,
    ExchangeId,
    LifecycleState,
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
from mellow.shared.types import Ok

AT = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)

_TOPICS = ("music", "travel", "work")
_LIFECYCLES = ("active", "paused", "in_progress", "forgotten")


@st.composite
def schema_states(draw):
    schema_version = draw(st.sampled_from([1, 2]))
    if schema_version == 1:
        marker = draw(st.from_regex(r"[a-z]{6,16}", fullmatch=True))
        return 1, marker, None, None
    extra_exchanges = draw(st.integers(min_value=0, max_value=2))
    count = draw(st.integers(min_value=1, max_value=4))
    specs = []
    for _ in range(count):
        specs.append(
            (
                draw(
                    st.sampled_from(
                        [
                            SourceKind.SYSTEM,
                            SourceKind.EXCHANGE,
                            SourceKind.OWNER_COMMAND,
                        ]
                    )
                ),
                draw(st.integers(min_value=0, max_value=2)),
                draw(st.sampled_from(_LIFECYCLES)),
                draw(
                    st.sampled_from(
                        [
                            SensitivityClass.NORMAL,
                            SensitivityClass.PRIVATE,
                            SensitivityClass.SENSITIVE,
                            SensitivityClass.SECRET,
                        ]
                    )
                ),
                draw(st.sampled_from(_TOPICS)),
                draw(st.from_regex(r"[a-z]{4,12}", fullmatch=True)),
            )
        )
    pause_topic = draw(st.sampled_from([*_TOPICS, None]))
    return 2, specs, extra_exchanges, pause_topic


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
    hits = tuple(sorted(hits_result.value, key=lambda hit: str(hit.record_id)))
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
    return (
        tuple(exchanges),
        hits,
        tuple(versions),
        tuple(sources),
        tuple(topics),
    )


@given(state=schema_states())
def test_schema_migration_preservation(
    state, tmp_path: Path, fixed_clock
) -> None:
    """**Validates: Requirement 1.6**"""
    schema_version, first, second, third = state
    example_dir = tmp_path / f"migration-{uuid.uuid4().hex}"
    example_dir.mkdir()
    path = example_dir / "memory.sqlite3"

    if schema_version == 1:
        marker = first
        # A supported M01-only store carries trace rows and schema version 1.
        connection = sqlite3.connect(path)
        try:
            connection.execute(
                "CREATE TABLE schema_migrations ("
                "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
            connection.execute(
                "CREATE TABLE traces ("
                "id TEXT PRIMARY KEY, started_at TEXT NOT NULL, "
                "request_summary TEXT)"
            )
            connection.execute(
                "CREATE TABLE trace_events ("
                "trace_id TEXT NOT NULL REFERENCES traces (id), "
                "seq INTEGER NOT NULL CHECK (seq >= 1), at TEXT NOT NULL, "
                "kind TEXT NOT NULL, data_json TEXT NOT NULL, "
                "PRIMARY KEY (trace_id, seq))"
            )
            connection.execute(
                "INSERT INTO schema_migrations (version, applied_at) "
                "VALUES (1, '2025-01-01T12:00:00.000000Z')"
            )
            connection.execute(
                "INSERT INTO traces (id, started_at, request_summary) "
                "VALUES (?, '2025-01-01T12:00:00.000000Z', ?)",
                (f"trace-{marker}", f"chat, {len(marker)} chars"),
            )
            connection.execute(
                "INSERT INTO trace_events "
                "(trace_id, seq, at, kind, data_json) VALUES (?, 1, ?, ?, ?)",
                (
                    f"trace-{marker}",
                    "2025-01-01T12:00:00.000000Z",
                    "input.received",
                    f'{{"chars":{len(marker)},"channel":"chat"}}',
                ),
            )
            connection.commit()
        finally:
            connection.close()

        migrated = SqliteMemoryStore.open(path, fixed_clock)
        assert isinstance(migrated, Ok), migrated
        store = migrated.value
        try:
            assert store.schema_version == M02_SCHEMA_VERSION
            backup = path.with_name(path.name + ".pre-v2.bak")
            assert store.backups == (backup,)
            assert backup.exists()
            rows = store.connection.execute(
                "SELECT id, request_summary FROM traces"
            ).fetchall()
            assert rows == [(f"trace-{marker}", f"chat, {len(marker)} chars")]
            event_rows = store.connection.execute(
                "SELECT trace_id, kind FROM trace_events"
            ).fetchall()
            assert event_rows == [(f"trace-{marker}", "input.received")]
            migrations = [
                row[0]
                for row in store.connection.execute(
                    "SELECT version FROM schema_migrations ORDER BY version"
                ).fetchall()
            ]
            assert migrations == [1, 2]
        finally:
            store.close()

        backup_connection = sqlite3.connect(backup)
        try:
            backup_traces = backup_connection.execute(
                "SELECT id FROM traces"
            ).fetchall()
            assert backup_traces == [(f"trace-{marker}",)]
        finally:
            backup_connection.close()

        reopened = SqliteMemoryStore.open(path, fixed_clock)
        assert isinstance(reopened, Ok), reopened
        try:
            assert reopened.value.schema_version == M02_SCHEMA_VERSION
            assert reopened.value.backups == ()
        finally:
            reopened.value.close()
        return

    specs = first
    extra_exchanges = second
    pause_topic = third
    assert specs is not None and extra_exchanges is not None

    opened = SqliteMemoryStore.open(path, fixed_clock)
    assert isinstance(opened, Ok), opened
    store = opened.value
    exchange_ids: list[str] = []
    record_ids: list[str] = []
    source_ids: list[str] = []
    topic_keys: set[str] = set()
    try:
        for index in range(extra_exchanges):
            exchange = Exchange(
                ExchangeId(f"exchange-extra-{index}"),
                SessionId(f"session-extra-{index}"),
                AT + timedelta(seconds=index),
                user_turn=f"fictional user turn {index}",
                assistant_turn=f"fictional assistant turn {index}",
                completed=True,
                completed_at=AT + timedelta(seconds=index),
            )
            assert store.append_exchange(exchange) == Ok(exchange.exchange_id)
            exchange_ids.append(str(exchange.exchange_id))

        for index, (
            source_kind,
            extra_versions,
            lifecycle_name,
            sensitivity,
            topic,
            digest,
        ) in enumerate(specs):
            timestamp = AT + timedelta(seconds=20 + index * 10)
            record_id = RecordId(f"record-{index}")
            source_id = SourceId(f"source-{index}")
            version_id = MemoryVersionId(f"version-{index}-0")
            if source_kind is SourceKind.EXCHANGE:
                exchange_id = ExchangeId(f"exchange-record-{index}")
                exchange = Exchange(
                    exchange_id,
                    SessionId(f"session-record-{index}"),
                    timestamp,
                    user_turn=f"fictional exchange user {index}",
                    assistant_turn=f"fictional exchange assistant {index}",
                    completed=True,
                    completed_at=timestamp,
                )
                assert store.append_exchange(exchange) == Ok(exchange_id)
                exchange_ids.append(str(exchange_id))
                source = MemorySource(
                    source_id,
                    source_kind,
                    timestamp,
                    exchange_id=exchange_id,
                    provenance_label="conversation exchange",
                )
            elif source_kind is SourceKind.OWNER_COMMAND:
                source = MemorySource(
                    source_id,
                    source_kind,
                    timestamp,
                    command_id=CommandId(f"command-{index}"),
                    provenance_label="owner command",
                )
            else:
                source = MemorySource(
                    source_id,
                    source_kind,
                    timestamp,
                    provenance_label="system fixture",
                )
            initial_version = MemoryVersion(
                version_id,
                record_id,
                source_id,
                f"digest-{index}-0-{digest}",
                timestamp,
                f"cipher-{index}-0".encode("utf-8"),
                author=VersionAuthor.OWNER,
            )
            record = MemoryRecord(
                record_id,
                "owner",
                "preference",
                version_id,
                source_id,
                sensitivity,
                TopicState(topic, False, source_id, timestamp),
                timestamp,
                timestamp,
                lifecycle=LifecycleState.ACTIVE,
            )
            assert store.append_record(
                record, source=source, version=initial_version
            ) == Ok(record_id)
            source_ids.append(str(source_id))
            record_ids.append(str(record_id))
            topic_keys.add(topic)

            current = initial_version
            for step in range(1, extra_versions + 1):
                next_version = MemoryVersion(
                    MemoryVersionId(f"version-{index}-{step}"),
                    record_id,
                    source_id,
                    f"digest-{index}-{step}-{digest}",
                    timestamp + timedelta(seconds=step),
                    f"cipher-{index}-{step}".encode("utf-8"),
                    supersedes_id=current.version_id,
                    author=VersionAuthor.OWNER,
                )
                assert store.supersede(record_id, next_version) == Ok(None)
                current = next_version

            if lifecycle_name == "forgotten":
                assert store.forget(
                    ForgetSelector(record_id=str(record_id))
                ) == Ok(None)
            elif lifecycle_name != "active":
                assert store.update_lifecycle(
                    record_id, LifecycleState(lifecycle_name)
                ) == Ok(None)

        if pause_topic is not None:
            service = MemoryService(store, fixed_clock)
            paused = service.pause_topic(
                pause_topic, CommandId("migration-pause")
            )
            assert isinstance(paused, Ok), paused
            topic_keys.add(pause_topic)
            source_ids.append(str(paused.value.source_id))

        before = _snapshot(
            store,
            tuple(exchange_ids),
            tuple(record_ids),
            tuple(source_ids),
            tuple(sorted(topic_keys)),
        )
    finally:
        store.close()

    reopened = SqliteMemoryStore.open(path, fixed_clock)
    assert isinstance(reopened, Ok), reopened
    restored_store = reopened.value
    try:
        assert restored_store.schema_version == M02_SCHEMA_VERSION
        assert restored_store.backups == ()
        migrations = [
            row[0]
            for row in restored_store.connection.execute(
                "SELECT version FROM schema_migrations ORDER BY version"
            ).fetchall()
        ]
        assert migrations == [1, 2]
        after = _snapshot(
            restored_store,
            tuple(exchange_ids),
            tuple(record_ids),
            tuple(source_ids),
            tuple(sorted(topic_keys)),
        )
        assert after == before
    finally:
        restored_store.close()

    # A second reopen is also a no-op and still preserves all state.
    second_open = SqliteMemoryStore.open(path, fixed_clock)
    assert isinstance(second_open, Ok), second_open
    try:
        assert second_open.value.backups == ()
        assert _snapshot(
            second_open.value,
            tuple(exchange_ids),
            tuple(record_ids),
            tuple(source_ids),
            tuple(sorted(topic_keys)),
        ) == before
    finally:
        second_open.value.close()
