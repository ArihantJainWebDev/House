"""SQLite adapter for the M02 Owner profile projection table."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable

from mellow.adapters.sqlite_memory_store import _enum_value, _record_time, format_timestamp
from mellow.memory.errors import FailureCode, MemoryFailure
from mellow.memory.types import (
    CommandId,
    ExchangeId,
    LifecycleState,
    MemoryHit,
    MemorySource,
    MemoryVersion,
    MemoryVersionId,
    ProfileProjection,
    ProfileProjectionId,
    RecordId,
    SensitivityClass,
    SourceId,
    SourceKind,
    VersionAuthor,
)
from mellow.profile.projector import ProfileCandidate
from mellow.shared.types import Err, Ok, Result


class SqliteProfileProjectionStore:
    """Persist profile projections on the same SQLite connection as memory."""

    def __init__(self, memory_store) -> None:
        self._store = memory_store

    @property
    def connection(self):
        connection = getattr(self._store, "connection", None)
        if connection is None:
            raise MemoryFailure(FailureCode.STORAGE)
        return connection

    def _decode(self, row) -> ProfileProjection:
        try:
            ids = json.loads(row[3])
            if not isinstance(ids, list):
                raise ValueError
            timestamp = _record_time(row[5])
            if timestamp is None:
                raise ValueError
            return ProfileProjection(
                ProfileProjectionId(row[0]), row[1], bytes(row[2]),
                tuple(RecordId(value) for value in ids), int(row[4]), timestamp,
            )
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise MemoryFailure(FailureCode.STORAGE, detail=exc) from exc

    def list_projections(self) -> Result[list[ProfileProjection], MemoryFailure]:
        try:
            rows = self.connection.execute(
                "SELECT projection_id, field_name, encrypted_value, supporting_record_ids_json, "
                "projection_version, updated_at FROM profile_projections ORDER BY field_name"
            ).fetchall()
            return Ok([self._decode(row) for row in rows])
        except MemoryFailure as error:
            return Err(error)
        except sqlite3.Error as exc:
            return Err(MemoryFailure(FailureCode.STORAGE, detail=exc))

    def replace_projections_in_transaction(
        self, transaction: object, projections: Iterable[ProfileProjection]
    ) -> None:
        connection = transaction
        if not isinstance(connection, sqlite3.Connection):
            raise MemoryFailure(FailureCode.VALIDATION)
        values = tuple(projections)
        if any(not isinstance(item, ProfileProjection) for item in values):
            raise MemoryFailure(FailureCode.VALIDATION)
        connection.execute("DELETE FROM profile_projections")
        connection.executemany(
            "INSERT INTO profile_projections "
            "(projection_id, field_name, encrypted_value, supporting_record_ids_json, projection_version, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [
                (
                    str(item.projection_id), item.field_name, item.encrypted_value,
                    json.dumps([str(record_id) for record_id in item.supporting_record_ids], separators=(",", ":")),
                    item.projection_version, format_timestamp(item.updated_at),
                )
                for item in values
            ],
        )

    def replace_projections(
        self, projections: Iterable[ProfileProjection]
    ) -> Result[None, MemoryFailure]:
        try:
            with self._store.transaction() as connection:
                self.replace_projections_in_transaction(connection, projections)
            return Ok(None)
        except MemoryFailure as error:
            return Err(error)
        except (sqlite3.Error, TypeError, ValueError) as exc:
            return Err(MemoryFailure(FailureCode.STORAGE, detail=exc))

    def current_profile_candidates(self, transaction: object) -> tuple[ProfileCandidate, ...]:
        """Read only current, non-forgotten records from the active transaction."""

        connection = transaction
        if not isinstance(connection, sqlite3.Connection):
            raise MemoryFailure(FailureCode.VALIDATION)
        rows = connection.execute(
            "SELECT r.record_id, r.current_version_id, r.source_id, r.sensitivity, r.lifecycle, "
            "r.updated_at, r.subject_key, r.record_kind, v.content_digest, v.created_at, "
            "v.encrypted_content, v.supersedes_id, v.author, s.source_kind, s.exchange_id, "
            "s.command_id, s.provenance_label, s.created_at "
            "FROM memory_records r JOIN memory_versions v ON v.version_id = r.current_version_id "
            "JOIN sources s ON s.source_id = r.source_id "
            "WHERE r.forgotten = 0 AND r.lifecycle != 'forgotten' "
            "AND v.version_id = r.current_version_id"
        ).fetchall()
        candidates: list[ProfileCandidate] = []
        for row in rows:
            updated = _record_time(row[5])
            version_time = _record_time(row[9])
            source_time = _record_time(row[17])
            sensitivity = _enum_value(SensitivityClass, row[3])
            lifecycle = _enum_value(LifecycleState, row[4])
            source_kind = _enum_value(SourceKind, row[13])
            author = _enum_value(VersionAuthor, row[12])
            if None in (updated, version_time, source_time, sensitivity, lifecycle, source_kind, author):
                raise MemoryFailure(FailureCode.STORAGE)
            source = MemorySource(
                SourceId(row[2]), source_kind, source_time,
                exchange_id=None if row[14] is None else ExchangeId(row[14]),
                command_id=None if row[15] is None else CommandId(row[15]),
                provenance_label=row[16],
            )
            hit = MemoryHit(
                RecordId(row[0]), MemoryVersionId(row[1]), SourceId(row[2]), 0.0,
                updated, sensitivity, lifecycle, 0, "", row[6], row[7],
            )
            version = MemoryVersion(
                MemoryVersionId(row[1]), RecordId(row[0]), SourceId(row[2]), row[8],
                version_time, bytes(row[10]),
                None if row[11] is None else MemoryVersionId(row[11]), author,
            )
            candidates.append(ProfileCandidate(hit, version, source))
        return tuple(candidates)

SqliteProfileStore = SqliteProfileProjectionStore
ProfileProjectionStoreAdapter = SqliteProfileProjectionStore

__all__ = [
    "ProfileProjectionStoreAdapter",
    "SqliteProfileProjectionStore",
    "SqliteProfileStore",
]
