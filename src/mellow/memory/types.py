"""Immutable, validated M02 memory-domain values.

These objects contain identifiers and metadata only.  Content fields are
explicitly named as encrypted values or digests; encryption and persistence
are implemented later behind ports.  Domain values never read the clock or
filesystem themselves.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Self

from mellow.memory.errors import FailureCode
from mellow.shared.errors import ValidationError


_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_SAFE_TEXT_RE = re.compile(r"^[^\x00\r\n]*$")


def _invalid() -> ValidationError:
    """Build a validation error without including the rejected value."""
    return ValidationError("memory value failed validation")


def _safe_text(value: str) -> str:
    if not isinstance(value, str) or not _SAFE_TEXT_RE.fullmatch(value):
        raise _invalid()
    return value


def _required_text(value: str) -> str:
    if not _safe_text(value).strip():
        raise _invalid()
    return value


def normalize_topic_key(value: str) -> str:
    """Return the stable key used for topic state and retrieval filters."""
    topic = _required_text(value).strip().casefold()
    if not topic:
        raise _invalid()
    return topic


def _optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    return _required_text(value)


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValidationError("memory timestamps must be timezone-aware UTC")
    return value.astimezone(UTC)


def _optional_utc(value: datetime | None) -> datetime | None:
    return None if value is None else _utc(value)


def _tuple_of[T](values: tuple[T, ...] | list[T]) -> tuple[T, ...]:
    if not isinstance(values, (tuple, list)):
        raise _invalid()
    return tuple(values)


class OpaqueId(str):
    """An opaque, non-empty identifier with no parseable meaning."""

    def __new__(cls, value: str) -> Self:
        if not isinstance(value, str) or not _ID_RE.fullmatch(value):
            raise ValidationError("memory identifiers must be opaque safe tokens")
        return str.__new__(cls, value)


class ExchangeId(OpaqueId):
    pass


class SessionId(OpaqueId):
    pass


class RecordId(OpaqueId):
    pass


class MemoryVersionId(OpaqueId):
    pass


class SourceId(OpaqueId):
    pass


class CommandId(OpaqueId):
    pass


class ProfileProjectionId(OpaqueId):
    pass


class ExtractionJobId(OpaqueId):
    pass


class BackupId(OpaqueId):
    pass


class LifecycleState(StrEnum):
    """States shared by append-only records and background work."""

    ACTIVE = "active"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    SUPERSEDED = "superseded"
    FORGOTTEN = "forgotten"
    PAUSED = "paused"
    QUEUED = "queued"
    LEASED = "leased"
    RETRY_WAITING = "retry_waiting"
    DEAD_LETTER = "dead_letter"
    VERIFIED = "verified"
    FAILED = "failed"


MemoryLifecycleState = LifecycleState


class SensitivityClass(StrEnum):
    """Storage and provider-routing sensitivity classification."""

    NORMAL = "normal"
    PRIVATE = "private"
    SENSITIVE = "sensitive"
    SECRET = "secret"


class SourceKind(StrEnum):
    EXCHANGE = "exchange"
    OWNER_COMMAND = "owner_command"
    SYSTEM = "system"


class VersionAuthor(StrEnum):
    OWNER = "owner"
    EXTRACTOR = "extractor"
    SYSTEM = "system"


class ExchangeState(StrEnum):
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FORGOTTEN = "forgotten"


class BackupVerification(StrEnum):
    PENDING = "pending"
    VERIFIED = "verified"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class MemorySource:
    """Provenance attached to every Memory Record and version."""

    source_id: SourceId
    source_kind: SourceKind
    created_at: datetime
    exchange_id: ExchangeId | None = None
    command_id: CommandId | None = None
    provenance_label: str = "unspecified"

    def __post_init__(self) -> None:
        if not isinstance(self.source_id, SourceId) or not isinstance(self.source_kind, SourceKind):
            raise _invalid()
        object.__setattr__(self, "created_at", _utc(self.created_at))
        if self.exchange_id is not None and not isinstance(self.exchange_id, ExchangeId):
            raise _invalid()
        if self.command_id is not None and not isinstance(self.command_id, CommandId):
            raise _invalid()
        _safe_text(self.provenance_label)
        if self.source_kind is SourceKind.EXCHANGE and self.exchange_id is None:
            raise _invalid()
        if self.source_kind is SourceKind.OWNER_COMMAND and self.command_id is None:
            raise _invalid()
        if self.source_kind is SourceKind.SYSTEM and (self.exchange_id is not None or self.command_id is not None):
            raise _invalid()

    @property
    def kind(self) -> SourceKind:
        return self.source_kind


@dataclass(frozen=True, slots=True)
class TopicState:
    """Owner-controlled proactive retrieval state for a normalized topic."""

    topic_key: str
    paused: bool
    source_id: SourceId
    updated_at: datetime

    def __post_init__(self) -> None:
        topic = normalize_topic_key(self.topic_key)
        if not isinstance(self.paused, bool) or not isinstance(self.source_id, SourceId):
            raise _invalid()
        object.__setattr__(self, "topic_key", topic)
        object.__setattr__(self, "updated_at", _utc(self.updated_at))

    @property
    def lifecycle(self) -> LifecycleState:
        return LifecycleState.PAUSED if self.paused else LifecycleState.ACTIVE


@dataclass(frozen=True, slots=True)
class Exchange:
    """Completed or in-progress conversation exchange metadata."""

    exchange_id: ExchangeId
    session_id: SessionId
    created_at: datetime
    user_turn: str = ""
    assistant_turn: str = ""
    private_mode: bool = False
    completed: bool = False
    completed_at: datetime | None = None
    state: ExchangeState = ExchangeState.IN_PROGRESS
    retention_state: LifecycleState = LifecycleState.ACTIVE

    def __post_init__(self) -> None:
        if not isinstance(self.exchange_id, ExchangeId) or not isinstance(self.session_id, SessionId):
            raise _invalid()
        _safe_text(self.user_turn)
        _safe_text(self.assistant_turn)
        if not isinstance(self.private_mode, bool) or not isinstance(self.completed, bool):
            raise _invalid()
        if not isinstance(self.state, ExchangeState) or not isinstance(self.retention_state, LifecycleState):
            raise _invalid()
        object.__setattr__(self, "created_at", _utc(self.created_at))
        object.__setattr__(self, "completed_at", _optional_utc(self.completed_at))
        if self.completed and self.completed_at is None:
            raise _invalid()
        if not self.completed and self.state is ExchangeState.COMPLETED:
            raise _invalid()
        if self.completed and self.state is ExchangeState.IN_PROGRESS:
            object.__setattr__(self, "state", ExchangeState.COMPLETED)


@dataclass(frozen=True, slots=True)
class MemoryVersion:
    """Immutable version metadata; supersession never overwrites this value."""

    version_id: MemoryVersionId
    record_id: RecordId
    source_id: SourceId
    content_digest: str
    created_at: datetime
    encrypted_content: bytes = b""
    supersedes_id: MemoryVersionId | None = None
    author: VersionAuthor = VersionAuthor.EXTRACTOR

    def __post_init__(self) -> None:
        if not isinstance(self.version_id, MemoryVersionId) or not isinstance(self.record_id, RecordId):
            raise _invalid()
        if not isinstance(self.source_id, SourceId) or not isinstance(self.author, VersionAuthor):
            raise _invalid()
        _required_text(self.content_digest)
        if not isinstance(self.encrypted_content, (bytes, bytearray, memoryview)):
            raise _invalid()
        if self.supersedes_id is not None and not isinstance(self.supersedes_id, MemoryVersionId):
            raise _invalid()
        object.__setattr__(self, "created_at", _utc(self.created_at))
        object.__setattr__(self, "encrypted_content", bytes(self.encrypted_content))


@dataclass(frozen=True, slots=True)
class MemoryRecord:
    """Current-record metadata with an immutable version chain behind it."""

    record_id: RecordId
    subject_key: str
    record_kind: str
    current_version_id: MemoryVersionId
    source_id: SourceId
    sensitivity: SensitivityClass
    topic_state: TopicState
    created_at: datetime
    updated_at: datetime
    lifecycle: LifecycleState = LifecycleState.ACTIVE
    forgotten: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.record_id, RecordId) or not isinstance(self.current_version_id, MemoryVersionId):
            raise _invalid()
        if not isinstance(self.source_id, SourceId):
            raise _invalid()
        _required_text(self.subject_key)
        _required_text(self.record_kind)
        if not isinstance(self.sensitivity, SensitivityClass) or not isinstance(self.topic_state, TopicState):
            raise _invalid()
        if not isinstance(self.lifecycle, LifecycleState) or not isinstance(self.forgotten, bool):
            raise _invalid()
        object.__setattr__(self, "subject_key", self.subject_key.strip().casefold())
        object.__setattr__(self, "record_kind", self.record_kind.strip().casefold())
        object.__setattr__(self, "created_at", _utc(self.created_at))
        object.__setattr__(self, "updated_at", _utc(self.updated_at))
        if self.forgotten and self.lifecycle is not LifecycleState.FORGOTTEN:
            object.__setattr__(self, "lifecycle", LifecycleState.FORGOTTEN)


@dataclass(frozen=True, slots=True)
class MemoryQuery:
    """Safe metadata query passed to a Memory Store or Retrieval Service."""

    query_text: str = ""
    subject_key: str | None = None
    topic_key: str | None = None
    limit: int = 20
    include_forgotten: bool = False
    direct_question: bool = False
    sensitivity: SensitivityClass | None = None
    source_id: str | None = None
    version_id: str | None = None

    def __post_init__(self) -> None:
        _safe_text(self.query_text)
        object.__setattr__(self, "query_text", self.query_text.strip())
        subject = _optional_text(self.subject_key)
        source = _optional_text(self.source_id)
        version = _optional_text(self.version_id)
        topic = _optional_text(self.topic_key)
        if subject is not None:
            object.__setattr__(self, "subject_key", subject.strip().casefold())
        if source is not None:
            object.__setattr__(self, "source_id", source.strip())
        if version is not None:
            object.__setattr__(self, "version_id", version.strip())
        if topic is not None:
            object.__setattr__(self, "topic_key", normalize_topic_key(topic))
        if not isinstance(self.limit, int) or isinstance(self.limit, bool) or self.limit < 1:
            raise _invalid()
        if not isinstance(self.include_forgotten, bool) or not isinstance(self.direct_question, bool):
            raise _invalid()
        if self.sensitivity is not None and not isinstance(self.sensitivity, SensitivityClass):
            raise _invalid()


@dataclass(frozen=True, slots=True)
class MemoryHit:
    """A retrieval result containing metadata and no plaintext memory content."""

    record_id: RecordId
    version_id: MemoryVersionId
    source_id: SourceId
    relevance_score: float
    created_at: datetime
    sensitivity: SensitivityClass
    lifecycle: LifecycleState = LifecycleState.ACTIVE
    token_count: int = 0
    safe_summary: str = ""
    subject_key: str = ""
    record_kind: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.record_id, RecordId) or not isinstance(self.version_id, MemoryVersionId):
            raise _invalid()
        if not isinstance(self.source_id, SourceId) or not isinstance(self.sensitivity, SensitivityClass):
            raise _invalid()
        if not isinstance(self.lifecycle, LifecycleState):
            raise _invalid()
        if not isinstance(self.relevance_score, (int, float)) or not math.isfinite(self.relevance_score):
            raise _invalid()
        if self.relevance_score < 0:
            raise _invalid()
        if not isinstance(self.token_count, int) or isinstance(self.token_count, bool) or self.token_count < 0:
            raise _invalid()
        _safe_text(self.safe_summary)
        _safe_text(self.subject_key)
        _safe_text(self.record_kind)
        object.__setattr__(self, "created_at", _utc(self.created_at))
        object.__setattr__(self, "subject_key", self.subject_key.strip().casefold())
        object.__setattr__(self, "record_kind", self.record_kind.strip().casefold())


@dataclass(frozen=True, slots=True)
class MemoryInspection:
    """Safe Owner inspection item with provenance and immutable history."""

    hit: MemoryHit
    source: MemorySource
    versions: tuple[MemoryVersion, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.hit, MemoryHit) or not isinstance(self.source, MemorySource):
            raise _invalid()
        versions = _tuple_of(self.versions)
        if not all(isinstance(item, MemoryVersion) for item in versions):
            raise _invalid()
        if self.hit.source_id != self.source.source_id:
            raise _invalid()
        if any(item.record_id != self.hit.record_id for item in versions):
            raise _invalid()
        object.__setattr__(self, "versions", versions)


@dataclass(frozen=True, slots=True)
class ProfileProjection:
    """Encrypted projection of one supported Owner profile field."""

    projection_id: ProfileProjectionId
    field_name: str
    encrypted_value: bytes
    supporting_record_ids: tuple[RecordId, ...]
    projection_version: int
    updated_at: datetime

    def __post_init__(self) -> None:
        if not isinstance(self.projection_id, ProfileProjectionId):
            raise _invalid()
        _required_text(self.field_name)
        if not isinstance(self.encrypted_value, (bytes, bytearray, memoryview)):
            raise _invalid()
        ids = _tuple_of(self.supporting_record_ids)
        if not all(isinstance(item, RecordId) for item in ids):
            raise _invalid()
        if not isinstance(self.projection_version, int) or isinstance(self.projection_version, bool) or self.projection_version < 1:
            raise _invalid()
        object.__setattr__(self, "encrypted_value", bytes(self.encrypted_value))
        object.__setattr__(self, "supporting_record_ids", ids)
        object.__setattr__(self, "updated_at", _utc(self.updated_at))


@dataclass(frozen=True, slots=True)
class ExtractionJob:
    """Durable extraction work item with safe retry state."""

    job_id: ExtractionJobId
    exchange_id: ExchangeId
    status: LifecycleState
    attempt_count: int
    created_at: datetime
    updated_at: datetime
    lease_owner: str | None = None
    lease_until: datetime | None = None
    next_attempt_at: datetime | None = None
    failure_code: FailureCode | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.job_id, ExtractionJobId) or not isinstance(self.exchange_id, ExchangeId):
            raise _invalid()
        if self.status not in {
            LifecycleState.QUEUED,
            LifecycleState.LEASED,
            LifecycleState.IN_PROGRESS,
            LifecycleState.RETRY_WAITING,
            LifecycleState.COMPLETED,
            LifecycleState.DEAD_LETTER,
            LifecycleState.FAILED,
        }:
            raise _invalid()
        if not isinstance(self.attempt_count, int) or isinstance(self.attempt_count, bool) or self.attempt_count < 0:
            raise _invalid()
        object.__setattr__(self, "created_at", _utc(self.created_at))
        object.__setattr__(self, "updated_at", _utc(self.updated_at))
        object.__setattr__(self, "lease_until", _optional_utc(self.lease_until))
        object.__setattr__(self, "next_attempt_at", _optional_utc(self.next_attempt_at))
        if self.lease_owner is not None:
            _required_text(self.lease_owner)
        if self.failure_code is not None and not isinstance(self.failure_code, FailureCode):
            raise _invalid()


@dataclass(frozen=True, slots=True)
class QuotaLedger:
    """Content-free usage totals for one provider and accounting period."""

    provider: str
    period_start: datetime
    period_end: datetime
    request_count: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    request_limit: int | None = None
    input_token_limit: int | None = None
    output_token_limit: int | None = None
    updated_at: datetime | None = None

    def __post_init__(self) -> None:
        _required_text(self.provider)
        start, end = _utc(self.period_start), _utc(self.period_end)
        if end < start:
            raise _invalid()
        object.__setattr__(self, "period_start", start)
        object.__setattr__(self, "period_end", end)
        timestamp = self.updated_at if self.updated_at is not None else end
        object.__setattr__(self, "updated_at", _utc(timestamp))
        for value in (self.request_count, self.input_tokens, self.output_tokens):
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise _invalid()
        for value in (self.request_limit, self.input_token_limit, self.output_token_limit):
            if value is not None and (not isinstance(value, int) or isinstance(value, bool) or value < 0):
                raise _invalid()


@dataclass(frozen=True, slots=True)
class BackupManifest:
    """Safe metadata describing an encrypted, verified backup snapshot."""

    backup_id: BackupId
    schema_version: int
    encrypted_payload_digest: str
    plaintext_digest: str
    record_count: int
    created_at: datetime
    verification: BackupVerification
    key_reference: str

    def __post_init__(self) -> None:
        if not isinstance(self.backup_id, BackupId) or not isinstance(self.verification, BackupVerification):
            raise _invalid()
        if not isinstance(self.schema_version, int) or isinstance(self.schema_version, bool) or self.schema_version < 1:
            raise _invalid()
        if not isinstance(self.record_count, int) or isinstance(self.record_count, bool) or self.record_count < 0:
            raise _invalid()
        _required_text(self.encrypted_payload_digest)
        _required_text(self.plaintext_digest)
        _required_text(self.key_reference)
        object.__setattr__(self, "created_at", _utc(self.created_at))


__all__ = [
    "BackupId",
    "BackupManifest",
    "BackupVerification",
    "CommandId",
    "Exchange",
    "ExchangeId",
    "ExchangeState",
    "ExtractionJob",
    "ExtractionJobId",
    "FailureCode",
    "LifecycleState",
    "MemoryHit",
    "MemoryInspection",
    "MemoryQuery",
    "MemoryRecord",
    "MemorySource",
    "MemoryVersion",
    "MemoryVersionId",
    "MemoryLifecycleState",
    "normalize_topic_key",
    "OpaqueId",
    "ProfileProjection",
    "ProfileProjectionId",
    "QuotaLedger",
    "RecordId",
    "SensitivityClass",
    "SessionId",
    "SourceId",
    "SourceKind",
    "TopicState",
    "VersionAuthor",
]
