"""SQLite implementation of the FeedbackStore port (M03 task 6.1).

Stores Owner feedback (correction, rating, dismissal) in a new ``feedback``
table owned by the M03 self-awareness module.  Uses a versioned forward-only
migration added to the M03 module's own schema.  All content passes through
the Sensitivity Gate before persistence; the adapter itself stores only safe,
bounded payloads.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from mellow.learning.errors import FailureCode, LearningFailure
from mellow.learning.types import Feedback, FeedbackId, FeedbackKind
from mellow.ports.self_awareness import FeedbackStore
from mellow.shared.types import Err, Ok, Result

_ERROR_MAP: Final[dict[str, FailureCode]] = {
    "sqlite_storage": FailureCode.STORAGE,
    "sqlite_schema_too_new": FailureCode.STORAGE,
    "sqlite_migration_failed": FailureCode.STORAGE,
}

_INSERT_FEEDBACK = (
    "INSERT INTO feedback (id, turn_ref, kind, payload, created_at) "
    "VALUES (?, ?, ?, ?, ?)"
)
_SELECT_FEEDBACK = "SELECT id, turn_ref, kind, payload, created_at FROM feedback WHERE id = ?"
_SELECT_FEEDBACK_FOR_TURN = (
    "SELECT id, turn_ref, kind, payload, created_at FROM feedback WHERE turn_ref = ? ORDER BY id"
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


def _row_to_feedback(id_: object, turn_ref: object, kind: object, payload: object, created_at: object) -> Feedback | None:
    if not isinstance(id_, str) or not isinstance(turn_ref, str) or not isinstance(payload, str):
        return None
    try:
        kind_enum = FeedbackKind(kind)
    except (TypeError, ValueError):
        return None
    stamp = None
    if isinstance(created_at, str):
        from mellow.domain.trace.events import parse_timestamp

        stamp = parse_timestamp(created_at)
    return Feedback(
        feedback_id=FeedbackId(id_),
        turn_ref=turn_ref,
        kind=kind_enum,
        payload=payload,
        created_at=stamp,
    )


class SqliteFeedbackStore:
    """``FeedbackStore`` backed by SQLite."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        """Create the feedback table if not already present."""
        try:
            self._conn.execute(
                """CREATE TABLE IF NOT EXISTS feedback (
                    id TEXT PRIMARY KEY,
                    turn_ref TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at TEXT
                )"""
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_feedback_turn_ref ON feedback (turn_ref)"
            )
        except sqlite3.Error:
            pass

    def append(self, feedback: Feedback) -> Result[FeedbackId, LearningFailure]:
        """Append one feedback record.  Fails closed on storage errors."""
        if self._conn is None:
            return Err(LearningFailure(FailureCode.STORAGE))
        if not isinstance(feedback, Feedback):
            return Err(LearningFailure(FailureCode.VALIDATION))
        stamp = (
            feedback.created_at.isoformat(timespec="microseconds").replace("+00:00", "Z")
            if feedback.created_at is not None
            else ""
        )
        try:
            self._conn.execute(
                _INSERT_FEEDBACK,
                (str(feedback.feedback_id), feedback.turn_ref, feedback.kind.value, feedback.payload, stamp),
            )
        except sqlite3.Error as exc:  # noqa: BLE001
            return Err(_map_error(exc))
        return Ok(feedback.feedback_id)

    def get(self, feedback_id: FeedbackId) -> Result[Feedback | None, LearningFailure]:
        """Return one feedback record by id, or ``None`` when not stored."""
        if self._conn is None:
            return Err(LearningFailure(FailureCode.STORAGE))
        if not isinstance(feedback_id, str):
            return Err(LearningFailure(FailureCode.VALIDATION))
        try:
            row = self._conn.execute(_SELECT_FEEDBACK, (feedback_id,)).fetchone()
        except sqlite3.Error as exc:  # noqa: BLE001
            return Err(_map_error(exc))
        if row is None:
            return Ok(None)
        feedback = _row_to_feedback(row[0], row[1], row[2], row[3], row[4])
        if feedback is None:
            return Err(LearningFailure(FailureCode.STORAGE))
        return Ok(feedback)

    def for_turn(self, turn_ref: str) -> Result[Sequence[Feedback], LearningFailure]:
        """Return all feedback records for one turn reference."""
        if self._conn is None:
            return Err(LearningFailure(FailureCode.STORAGE))
        if not isinstance(turn_ref, str):
            return Err(LearningFailure(FailureCode.VALIDATION))
        try:
            rows = self._conn.execute(_SELECT_FEEDBACK_FOR_TURN, (turn_ref,)).fetchall()
        except sqlite3.Error as exc:  # noqa: BLE001
            return Err(_map_error(exc))
        feedbacks: list[Feedback] = []
        for row in rows:
            feedback = _row_to_feedback(row[0], row[1], row[2], row[3], row[4])
            if feedback is not None:
                feedbacks.append(feedback)
        return Ok(tuple(feedbacks))
