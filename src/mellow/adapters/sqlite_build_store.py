"""SQLite implementation of the BuildStore port (M03 task 2.1).

The Build Store reuses the Trace Store's SQLite database and its existing
connection, so build recording and manifest storage share the same WAL file,
transactions, and migration sequence as the trace store.  A build is recorded
with its opaque ``build_id`` (a hex string) in the new ``builds.build_ref``
column, and its manifest JSON is stored in the new ``manifests`` table added
by migration v2.

Expected failures are returned as ``LearningFailure`` values; the adapter never
raises for storage errors so that startup build recording can degrade without
failing the launch (task 2.3).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Final

from mellow.adapters.sqlite_trace_store import (
    MIGRATION_FAILED,
    SCHEMA_TOO_NEW,
    STORE_UNAVAILABLE,
    format_timestamp,
    parse_timestamp,
)
from mellow.learning.errors import FailureCode, LearningFailure
from mellow.learning.types import Build, BuildId
from mellow.ports.self_awareness import BuildStore, ManifestDocument
from mellow.shared.types import Err, Ok, Result

_ERROR_MAP: Final[dict[str, FailureCode]] = {
    STORE_UNAVAILABLE: FailureCode.STORAGE,
    SCHEMA_TOO_NEW: FailureCode.STORAGE,
    MIGRATION_FAILED: FailureCode.STORAGE,
}

_INSERT_BUILD = (
    "INSERT INTO builds (version, commit_sha, built_at, build_ref) "
    "VALUES (?, ?, ?, ?)"
)
_INSERT_MANIFEST = (
    "INSERT INTO manifests (build_ref, manifest_json) VALUES (?, ?)"
)
_SELECT_LATEST_BUILD = (
    "SELECT version, commit_sha, built_at, build_ref FROM builds "
    "ORDER BY id DESC LIMIT 1"
)
_SELECT_MANIFEST_FOR = (
    "SELECT manifest_json FROM manifests WHERE build_ref = ?"
)
_SELECT_BUILDS_SINCE = (
    "SELECT version, commit_sha, built_at, build_ref FROM builds "
    "WHERE built_at > ? ORDER BY id ASC"
)


def _map_error(exc: sqlite3.Error, fallback_code: str = "self_awareness_storage") -> LearningFailure:
    if isinstance(exc, sqlite3.OperationalError):
        if "locked" in str(exc).casefold() or "busy" in str(exc).casefold():
            return LearningFailure(FailureCode.STORAGE)
        if "no such table" in str(exc).casefold():
            return LearningFailure(FailureCode.STORAGE)
    mapped = _ERROR_MAP.get(str(exc).casefold(), None)
    if mapped is not None:
        return LearningFailure(mapped)
    return LearningFailure(FailureCode.STORAGE)


def _row_to_build(version: object, commit_sha: object, built_at: object, build_ref: object) -> Build | None:
    if not isinstance(version, str) or not isinstance(build_ref, str):
        return None
    stamp = parse_timestamp(built_at)
    return Build(
        build_id=BuildId(build_ref),
        version_label=version,
        commit=str(commit_sha) if commit_sha is not None else "",
        built_at=stamp,
    )


class SqliteBuildStore:
    """``BuildStore`` backed by the Trace Store's SQLite connection."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        if conn is not None:
            self._ensure_schema()

    def _ensure_schema(self) -> None:
        """Create the manifests table and build_ref column if not already present.

        Idempotent: safe to call on every store open.  The trace store's own
        migration sequence owns the canonical schema; this only ensures the
        M03-specific objects exist when the Build Store is used without a
        trace-store migration that has already added them.
        """
        try:
            self._conn.execute("ALTER TABLE builds ADD COLUMN build_ref TEXT")
        except sqlite3.OperationalError:
            pass  # column already exists
        try:
            self._conn.execute(
                """CREATE TABLE IF NOT EXISTS manifests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    build_ref TEXT NOT NULL UNIQUE,
                    manifest_json TEXT NOT NULL
                )"""
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_manifests_build_ref ON manifests (build_ref)"
            )
        except sqlite3.Error:
            pass

    def append_build(
        self, build: Build, manifest_document: str
    ) -> Result[BuildId, LearningFailure]:
        """Append one build and its manifest, atomically.

        Returns the build's ``build_id`` on success.  Fails closed with a
        typed ``LearningFailure`` on any storage error; the caller decides
        whether to degrade.
        """
        if self._conn is None:
            return Err(LearningFailure(FailureCode.STORAGE))
        if not isinstance(build, Build):
            return Err(LearningFailure(FailureCode.VALIDATION))
        if not isinstance(manifest_document, str) or not manifest_document:
            return Err(LearningFailure(FailureCode.VALIDATION))
        stamp = format_timestamp(build.built_at) if build.built_at is not None else ""
        try:
            with self._conn:
                cursor = self._conn.execute(
                    _INSERT_BUILD,
                    (build.version_label, build.commit, stamp, str(build.build_id)),
                )
                self._conn.execute(
                    _INSERT_MANIFEST,
                    (str(build.build_id), manifest_document),
                )
                cursor.lastrowid
        except sqlite3.Error as exc:  # noqa: BLE001
            return Err(_map_error(exc))
        return Ok(build.build_id)

    def latest_build(self) -> Result[Build | None, LearningFailure]:
        """Return the most recently recorded build, or ``None`` when empty."""
        if self._conn is None:
            return Err(LearningFailure(FailureCode.STORAGE))
        try:
            row = self._conn.execute(_SELECT_LATEST_BUILD).fetchone()
        except sqlite3.Error as exc:  # noqa: BLE001
            return Err(_map_error(exc))
        if row is None:
            return Ok(None)
        build = _row_to_build(row[0], row[1], row[2], row[3])
        if build is None:
            return Err(LearningFailure(FailureCode.STORAGE))
        return Ok(build)

    def manifest_for(self, build_id: BuildId) -> Result[str | None, LearningFailure]:
        """Return the stored manifest JSON for ``build_id``, or ``None``."""
        if self._conn is None:
            return Err(LearningFailure(FailureCode.STORAGE))
        if not isinstance(build_id, str):
            return Err(LearningFailure(FailureCode.VALIDATION))
        try:
            row = self._conn.execute(_SELECT_MANIFEST_FOR, (str(build_id),)).fetchone()
        except sqlite3.Error as exc:  # noqa: BLE001
            return Err(_map_error(exc))
        if row is None:
            return Ok(None)
        document = row[0]
        return Ok(str(document) if isinstance(document, str) else None)

    def builds_since(self, since: datetime) -> Result[Sequence[Build], LearningFailure]:
        """Return builds recorded at or after ``since``, oldest first."""
        if self._conn is None:
            return Err(LearningFailure(FailureCode.STORAGE))
        if not isinstance(since, datetime) or since.tzinfo is None:
            return Err(LearningFailure(FailureCode.VALIDATION))
        stamp = format_timestamp(since)
        try:
            rows = self._conn.execute(_SELECT_BUILDS_SINCE, (stamp,)).fetchall()
        except sqlite3.Error as exc:  # noqa: BLE001
            return Err(_map_error(exc))
        builds: list[Build] = []
        for row in rows:
            build = _row_to_build(row[0], row[1], row[2], row[3])
            if build is not None:
                builds.append(build)
        return Ok(tuple(builds))
