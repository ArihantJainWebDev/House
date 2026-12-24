"""Property 3: Private-mode non-persistence (M02 task 11.3).

For every exchange handled while Private Mode is active, the Memory Store
contains no exchange or derived Memory Record for that exchange and the
extraction queue contains no job for it.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from mellow.adapters.sqlite_memory_store import SqliteMemoryStore
from mellow.memory.service import MemoryService
from mellow.memory.types import (
    Exchange,
    ExchangeId,
    MemoryQuery,
    SessionId,
)
from mellow.shared.types import Err, Ok

AT = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)

_SAFE_TEXT = st.from_regex(r"[a-z]{12,20}", fullmatch=True).map(
    lambda value: f"private message {value}"
)


class _RecordingSink:
    def __init__(self) -> None:
        self.events: list[object] = []

    def emit(self, event: object) -> None:
        self.events.append(event)


class _SpyExtractor:
    def __init__(self) -> None:
        self.calls = 0

    def extract(self, _exchange):
        self.calls += 1
        return []


@st.composite
def private_scenarios(draw):
    private_count = draw(st.integers(min_value=1, max_value=3))
    contents = [
        (draw(_SAFE_TEXT), draw(_SAFE_TEXT)) for _ in range(private_count)
    ]
    mode_variant = draw(
        st.sampled_from(["session", "payload", "session_and_payload"])
    )
    include_normal = draw(st.booleans())
    normal = (draw(_SAFE_TEXT), draw(_SAFE_TEXT))
    return private_count, contents, mode_variant, include_normal, normal


@given(scenario=private_scenarios())
def test_private_mode_non_persistence(
    scenario, tmp_path: Path, fixed_clock
) -> None:
    """**Validates: Requirements 1.7, 2.6**"""
    private_count, contents, mode_variant, include_normal, normal_content = scenario
    path = tmp_path / f"private-{uuid.uuid4().hex}.sqlite3"
    opened = SqliteMemoryStore.open(path, fixed_clock)
    assert isinstance(opened, Ok), opened
    store = opened.value
    try:
        sink = _RecordingSink()
        extractor = _SpyExtractor()
        service = MemoryService(
            store, fixed_clock, extractor=extractor, trace_sink=sink
        )
        private_session = SessionId("session-private")
        private_flag = mode_variant in {"payload", "session_and_payload"}
        if mode_variant in {"session", "session_and_payload"}:
            state = service.enable_private_mode(private_session)
            assert state.active is True

        private_ids: list[ExchangeId] = []
        private_texts: list[str] = []
        for index, (user_turn, assistant_turn) in enumerate(contents):
            exchange = Exchange(
                ExchangeId(f"private-exchange-{index}"),
                private_session,
                AT,
                user_turn=user_turn,
                assistant_turn=assistant_turn,
                private_mode=private_flag,
                completed=True,
                completed_at=AT,
            )
            private_ids.append(exchange.exchange_id)
            private_texts.extend((user_turn, assistant_turn))
            assert service.complete_exchange(exchange) == Ok(exchange.exchange_id)
            assert service.last_dispatch.queued is False
            assert service.last_dispatch.dispatched is False
            # Extraction is blocked at the worker boundary as well.
            assert service.extract_exchange(exchange) == Ok(0)
        assert extractor.calls == 0

        normal_id: str | None = None
        if include_normal:
            normal = Exchange(
                ExchangeId("normal-exchange"),
                SessionId("session-normal"),
                AT,
                user_turn=normal_content[0],
                assistant_turn=normal_content[1],
                completed=True,
                completed_at=AT,
            )
            assert service.complete_exchange(normal) == Ok(normal.exchange_id)
            normal_id = str(normal.exchange_id)
            assert service.last_dispatch.queued is True

        stored_exchanges = store.connection.execute(
            "SELECT exchange_id, session_id, private_mode FROM exchanges"
        ).fetchall()
        expected_exchanges = (
            [(normal_id, "session-normal", 0)] if normal_id is not None else []
        )
        assert stored_exchanges == expected_exchanges

        stored_jobs = store.connection.execute(
            "SELECT exchange_id FROM extraction_jobs"
        ).fetchall()
        assert stored_jobs == ([(normal_id,)] if normal_id is not None else [])

        assert store.connection.execute(
            "SELECT COUNT(*) FROM memory_records"
        ).fetchone() == (0,)
        assert store.connection.execute(
            "SELECT COUNT(*) FROM memory_versions"
        ).fetchone() == (0,)

        for exchange_id in private_ids:
            loaded = store.load_exchange(exchange_id)
            assert isinstance(loaded, Err), loaded
            assert loaded.error.code == "memory_not_found"
        hits = store.query(
            MemoryQuery(limit=100, include_forgotten=True, direct_question=True)
        )
        assert isinstance(hits, Ok), hits
        assert hits.value == []

        # Private content never reaches the store file or trace metadata.
        encoded = repr(sink.events)
        for text in private_texts:
            assert text not in encoded
        for event in sink.events:
            assert set(dict(event.data)) <= {
                "session_id",
                "active",
                "boundary",
                "action",
            }
        assert sink.events
        raw = path.read_bytes()
        for text in private_texts:
            assert text.encode("utf-8") not in raw
    finally:
        store.close()
