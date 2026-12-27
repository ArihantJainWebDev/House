"""SQLite implementation of the LearnedChangeStore port (M03 task 6.2).

Stores learned changes in a new ``learned_changes`` table owned by the M03
self-awareness module.  Append-oriented: revert adds state (marks the row
``reverted``) rather than rewriting history.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from mellow.learning.errors import FailureCode, LearningFailure
from mellow.learning.types import (
    ChangeId,
    ChangeState,
    FeedbackId,
    LearnedChange,
    SettingKey,
    SettingValue,
)
from mellow.ports.self_awareness import LearnedChangeStore
from mellow.shared.types import Err, Ok, Result

_ERROR_MAP: Final[dict[str, FailureCode]] = {
    "sqlite_storage": FailureCode.STORAGE,
    "sqlite_schema_too_new": FailureCode.STORAGE,
    "sqlite_migration_failed": FailureCode.STORAGE,
}

_INSERT_CHANGE = (
    "INSERT INTO learned_changes (id, target, before_text, after_text, reason, "
    "feedback_ids, state, created_at, reverted_at) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
)
_SELECT_ACTIVE_CHANGES = (
    "SELECT id, target, before_text, after_text, reason, feedback_ids, state, "
    "created_at, reverted_at FROM learned_changes WHERE state = 'active' ORDER BY id"
)
_SELECT_CHANGE = (
    "SELECT id, target, before_text, after_text, reason, feedback_ids, state, "
    "created_at, reverted_at FROM learned_changes WHERE id = ?"
)
_SELECT_ALL_CHANGES = (
    "SELECT id, target, before_text, after_text, reason, feedback_ids, state, "
    "created_at, reverted_at FROM learned_changes ORDER BY id"
)
_UPDATE_REVERTED = (
    "UPDATE learned_changes SET state = 'reverted', reverted_at = ? WHERE id = ?"
)


def _map_error(exc: sqlite3.Error) -> LearningFailure:
    if isinstance(exc, sqlite3.OperationalError):
        message = str(exc).casefold()
        if "locked" in message or "busy" in message:
            return LearningFailure(FailureCode.STORAGE)
        if "no such table" in message:
            return LearningFailure(FailureCode.STORAGE)
    mapped = _ERROR_MAP.get(str(exc).casefold(), None)
    if mapped is not None:
        return LearningFailure(mapped)
    return LearningFailure(FailureCode.STORAGE)


def _stamp(dt: datetime | None) -> str:
    if dt is None:
        return ""
    return dt.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _parse_stamp(text: object) -> datetime | None:
    if not isinstance(text, str) or not text:
        return None
    from mellow.domain.trace.events import parse_timestamp

    return parse_timestamp(text)


def _row_to_change(row) -> LearnedChange | None:
    if len(row) < 9:
        return None
    change_id, target, before_text, after_text, reason, feedback_ids, state, created_at, reverted_at = row
    if not isinstance(change_id, str) or not isinstance(target, str):
        return None
    try:
        target_key = SettingKey(target)
        before = SettingValue(target_key, str(before_text) if before_text is not None else "")
        after = SettingValue(target_key, str(after_text) if after_text is not None else "")
        change_state = ChangeState(state)
    except (TypeError, ValueError):
        return None
    try:
        fids = tuple(FeedbackId(f) for f in str(feedback_ids).split(",") if f) if feedback_ids else ()
    except (TypeError, ValueError):
        fids = ()
    return LearnedChange(
        change_id=ChangeId(change_id),
        target=target_key,
        before=before,
        after=after,
        reason=str(reason) if reason is not None else "",
        feedback_ids=fids,
        state=change_state,
        created_at=_parse_stamp(created_at),
        reverted_at=_parse_stamp(reverted_at),
    )


class SqliteLearnedChangeStore:
    """``LearnedChangeStore`` backed by SQLite."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        """Create the learned_changes table if not already present."""
        try:
            self._conn.execute(
                """CREATE TABLE IF NOT EXISTS learned_changes (
                    id TEXT PRIMARY KEY,
                    target TEXT NOT NULL,
                    before_text TEXT NOT NULL,
                    after_text TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    feedback_ids TEXT NOT NULL DEFAULT '',
                    state TEXT NOT NULL DEFAULT 'active',
                    created_at TEXT,
                    reverted_at TEXT
                )"""
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_learned_changes_state ON learned_changes (state)"
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_learned_changes_target ON learned_changes (target)"
            )
        except sqlite3.Error:
            pass

    def append(self, change: LearnedChange) -> Result[ChangeId, LearningFailure]:
        """Append one learned change.  Fails closed on storage errors."""
        if self._conn is None:
            return Err(LearningFailure(FailureCode.STORAGE))
        if not isinstance(change, LearnedChange):
            return Err(LearningFailure(FailureCode.VALIDATION))
        try:
            self._conn.execute(
                _INSERT_CHANGE,
                (
                    str(change.change_id),
                    str(change.target),
                    change.before.text,
                    change.after.text,
                    change.reason,
                    ",".join(str(f) for f in change.feedback_ids),
                    change.state.value,
                    _stamp(change.created_at),
                    _stamp(change.reverted_at),
                ),
            )
        except sqlite3.Error as exc:  # noqa: BLE001
            return Err(_map_error(exc))
        return Ok(change.change_id)

    def active(self) -> Result[Sequence[LearnedChange], LearningFailure]:
        """Return all active learned changes."""
        if self._conn is None:
            return Err(LearningFailure(FailureCode.STORAGE))
        try:
            rows = self._conn.execute(_SELECT_ACTIVE_CHANGES).fetchall()
        except sqlite3.Error as exc:  # noqa: BLE001
            return Err(_map_error(exc))
        changes: list[LearnedChange] = []
        for row in rows:
            change = _row_to_change(row)
            if change is not None:
                changes.append(change)
        return Ok(tuple(changes))

    def mark_reverted(
        self, change_id: ChangeId, reverted_at: datetime
    ) -> Result[LearnedChange, LearningFailure]:
        """Mark one change as reverted.  Fails closed on storage errors."""
        if self._conn is None:
            return Err(LearningFailure(FailureCode.STORAGE))
        if not isinstance(change_id, str):
            return Err(LearningFailure(FailureCode.VALIDATION))
        if not isinstance(reverted_at, datetime) or reverted_at.tzinfo is None:
            return Err(LearningFailure(FailureCode.VALIDATION))
        try:
            self._conn.execute(
                _UPDATE_REVERTED, (_stamp(reverted_at), str(change_id))
            )
        except sqlite3.Error as exc:  # noqa: BLE001
            return Err(_map_error(exc))
        # Return the updated change row
        try:
            row = self._conn.execute(_SELECT_CHANGE, (change_id,)).fetchone()
        except sqlite3.Error as exc:  # noqa: BLE001
            return Err(_map_error(exc))
        if row is None:
            return Err(LearningFailure(FailureCode.NOT_FOUND))
        change = _row_to_change(row)
        if change is None:
            return Err(LearningFailure(FailureCode.STORAGE))
        return Ok(change)

    def history(self) -> Result[Sequence[LearnedChange], LearningFailure]:
        """Return all learned changes (active and reverted)."""
        if self._conn is None:
            return Err(LearningFailure(FailureCode.STORAGE))
        try:
            rows = self._conn.execute(_SELECT_ALL_CHANGES).fetchall()
        except sqlite3.Error as exc:  # noqa: BLE001
            return Err(_map_error(exc))
        changes: list[LearnedChange] = []
        for row in rows:
            change = _row_to_change(row)
            if change is not None:
                changes.append(change)
        return Ok(tuple(changes))
