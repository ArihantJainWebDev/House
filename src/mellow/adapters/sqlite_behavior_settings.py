"""SQLite implementation of the BehaviorSettings port (M03 task 6.2).

Stores bounded, named behavior settings in a new ``behavior_settings`` table
owned by the M03 self-awareness module.  Values are range-validated at
construction; the adapter stores only safe, bounded text.
"""

from __future__ import annotations

import sqlite3
from typing import Final

from mellow.learning.errors import FailureCode, LearningFailure
from mellow.learning.types import SettingKey, SettingValue
from mellow.ports.self_awareness import BehaviorSettings
from mellow.shared.types import Err, Ok, Result

_ERROR_MAP: Final[dict[str, FailureCode]] = {
    "sqlite_storage": FailureCode.STORAGE,
    "sqlite_schema_too_new": FailureCode.STORAGE,
    "sqlite_migration_failed": FailureCode.STORAGE,
}

_UPSERT_SETTING = (
    "INSERT INTO behavior_settings (key, value) VALUES (?, ?) "
    "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
)
_SELECT_SETTING = "SELECT value FROM behavior_settings WHERE key = ?"

# Closed set of bounded, range-validated settings a learned change may adjust.
_ALLOWED_KEYS: Final[frozenset[str]] = frozenset({"reply_detail", "tool_detail", "memory_recency_weight"})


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


class SqliteBehaviorSettings:
    """``BehaviorSettings`` backed by SQLite."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        """Create the behavior_settings table and seed defaults if not present."""
        try:
            self._conn.execute(
                """CREATE TABLE IF NOT EXISTS behavior_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )"""
            )
            # Seed defaults for the closed set of settings
            for key in sorted(_ALLOWED_KEYS):
                self._conn.execute(
                    "INSERT INTO behavior_settings (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO NOTHING",
                    (key, "0.500"),
                )
        except sqlite3.Error:
            pass

    def current(self, key: SettingKey) -> Result[SettingValue, LearningFailure]:
        """Return the current bounded value for one setting key."""
        if self._conn is None:
            return Err(LearningFailure(FailureCode.STORAGE))
        if not isinstance(key, SettingKey):
            return Err(LearningFailure(FailureCode.VALIDATION))
        if str(key) not in _ALLOWED_KEYS:
            return Err(LearningFailure(FailureCode.SETTING_RANGE))
        try:
            row = self._conn.execute(_SELECT_SETTING, (str(key),)).fetchone()
        except sqlite3.Error as exc:  # noqa: BLE001
            return Err(_map_error(exc))
        if row is None:
            return Err(LearningFailure(FailureCode.NOT_FOUND))
        return Ok(SettingValue(key, str(row[0])))

    def apply(self, key: SettingKey, value: SettingValue) -> Result[SettingValue, LearningFailure]:
        """Apply one setting value, returning the previous value.

        Rejects values outside the validated range or keys outside the closed
        set.  Never applies a value outside its range.
        """
        if self._conn is None:
            return Err(LearningFailure(FailureCode.STORAGE))
        if not isinstance(key, SettingKey) or not isinstance(value, SettingValue):
            return Err(LearningFailure(FailureCode.VALIDATION))
        if str(key) not in _ALLOWED_KEYS or str(value.key) not in _ALLOWED_KEYS:
            return Err(LearningFailure(FailureCode.SETTING_RANGE))
        if str(key) != str(value.key):
            return Err(LearningFailure(FailureCode.SETTING_RANGE))
        # Validate the value is a float in [0, 1]
        try:
            float_val = float(value.text)
        except (TypeError, ValueError):
            return Err(LearningFailure(FailureCode.SETTING_RANGE))
        if not 0.0 <= float_val <= 1.0:
            return Err(LearningFailure(FailureCode.SETTING_RANGE))
        # Get previous value
        previous = self.current(key)
        if isinstance(previous, Err):
            return Err(previous.error)
        previous_value = previous.value.text
        try:
            self._conn.execute(_UPSERT_SETTING, (str(key), value.text))
        except sqlite3.Error as exc:  # noqa: BLE001
            return Err(_map_error(exc))
        return Ok(SettingValue(key, previous_value))
