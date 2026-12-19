"""SQLite request-boundary coverage for session-scoped Private Mode."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from mellow.adapters.sqlite_memory_store import SqliteMemoryStore
from mellow.memory.service import MemoryService
from mellow.memory.types import Exchange, ExchangeId, SessionId
from mellow.privacy import PrivateMode
from mellow.shared.types import Ok

AT = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)


class FixedClock:
    def now_utc(self):
        return AT


def open_store(path: Path):
    result = SqliteMemoryStore.open(path, FixedClock())
    assert isinstance(result, Ok), result
    return result.value


def exchange(exchange_id: str, session_id: str) -> Exchange:
    return Exchange(
        ExchangeId(exchange_id),
        SessionId(session_id),
        AT,
        user_turn="session content",
        assistant_turn="reply",
        completed=True,
        completed_at=AT,
    )


def test_private_mode_isolated_by_session_at_sqlite_request_boundary(store_path: Path) -> None:
    store = open_store(store_path)
    try:
        service = MemoryService(store, FixedClock(), private_mode=PrivateMode())
        service.enable_private_mode(SessionId("private-session"))

        assert service.complete_exchange(exchange("private-exchange", "private-session")) == Ok(
            ExchangeId("private-exchange")
        )
        assert service.complete_exchange(exchange("normal-exchange", "normal-session")) == Ok(
            ExchangeId("normal-exchange")
        )

        assert store.connection.execute("SELECT exchange_id FROM exchanges ORDER BY exchange_id").fetchall() == [
            ("normal-exchange",)
        ]
        assert store.connection.execute("SELECT exchange_id FROM extraction_jobs").fetchall() == [
            ("normal-exchange",)
        ]
    finally:
        store.close()


def test_private_mode_can_transition_back_to_persistence(store_path: Path) -> None:
    store = open_store(store_path)
    try:
        session = SessionId("session-1")
        service = MemoryService(store, FixedClock())
        service.enable_private_mode(session)
        service.disable_private_mode(session)

        assert service.complete_exchange(exchange("after-resume", "session-1")) == Ok(
            ExchangeId("after-resume")
        )
        assert store.connection.execute("SELECT exchange_id FROM exchanges").fetchall() == [
            ("after-resume",)
        ]
        assert store.connection.execute("SELECT exchange_id FROM extraction_jobs").fetchall() == [
            ("after-resume",)
        ]
    finally:
        store.close()
