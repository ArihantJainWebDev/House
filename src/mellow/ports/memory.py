"""Injected ports for durable M02 memory operations.

Only domain values and standard-library boundary types appear here. Concrete
stores, encryption libraries, model SDKs, filesystems, and network clients are
adapters selected by bootstrap.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol

from mellow.memory.errors import MemoryFailure
from mellow.memory.types import (
    Exchange,
    ExchangeId,
    ExtractionJob,
    ExtractionJobId,
    MemoryHit,
    MemoryQuery,
    MemoryRecord,
    MemorySource,
    MemoryVersion,
    RecordId,
    SourceId,
    TopicState,
)
from mellow.shared.types import Result


@dataclass(frozen=True, slots=True)
class ForgetSelector:
    """Owner-selected metadata for a state-backed forget operation."""

    subject_key: str | None = None
    source_id: str | None = None
    record_id: str | None = None
    version_id: str | None = None


@dataclass(frozen=True, slots=True)
class ResetConfirmation:
    """Explicit confirmation tied to one active store identity."""

    store_reference: str
    confirmed: bool


@dataclass(frozen=True, slots=True)
class ExportManifest:
    """Safe result metadata for a collision-safe local export."""

    destination: Path
    record_count: int
    content_digest: str
    plaintext_digest: str | None = None
    backup_id: str | None = None


class MemoryStore(Protocol):
    """Canonical source-of-truth boundary for exchanges and memory records."""

    @property
    def store_reference(self) -> str: ...

    def append_exchange(self, exchange: Exchange) -> Result[ExchangeId, MemoryFailure]: ...

    def append_source(self, source: MemorySource) -> Result[SourceId, MemoryFailure]: ...

    def enqueue_extraction(
        self,
        exchange_id: ExchangeId,
        job_id: ExtractionJobId,
        queued_at: datetime,
    ) -> Result[ExtractionJob, MemoryFailure]: ...

    def append_record(
        self,
        record: MemoryRecord,
        *,
        source: MemorySource | None = None,
        version: MemoryVersion | None = None,
    ) -> Result[RecordId, MemoryFailure]: ...

    def supersede(
        self, record_id: RecordId, version: MemoryVersion
    ) -> Result[None, MemoryFailure]: ...

    def query(self, query: MemoryQuery) -> Result[list[MemoryHit], MemoryFailure]: ...

    def list_versions(
        self, record_id: RecordId
    ) -> Result[list[MemoryVersion], MemoryFailure]: ...

    def get_source(self, source_id: SourceId) -> Result[MemorySource, MemoryFailure]: ...

    def get_topic_state(self, topic_key: str) -> Result[TopicState | None, MemoryFailure]: ...

    def set_topic_state(
        self, topic_state: TopicState, source: MemorySource
    ) -> Result[TopicState, MemoryFailure]: ...

    def forget(self, selector: ForgetSelector) -> Result[None, MemoryFailure]: ...

    def export(self, destination: Path) -> Result[ExportManifest, MemoryFailure]: ...

    def reset(self, confirmation: ResetConfirmation) -> Result[None, MemoryFailure]: ...

    # Durable extraction-worker lifecycle.  These operations are implemented
    # by the canonical store so claiming, derived-record writes, hooks, and job
    # completion can share one SQLite transaction.
    def recover_expired_extraction_leases(
        self, now: datetime
    ) -> Result[int, MemoryFailure]: ...

    def claim_extraction(
        self, worker_id: str, now: datetime, lease_duration: timedelta
    ) -> Result[ExtractionJob | None, MemoryFailure]: ...

    def release_extraction(
        self, job_id: ExtractionJobId, worker_id: str, now: datetime
    ) -> Result[None, MemoryFailure]: ...

    def schedule_extraction_retry(
        self,
        job_id: ExtractionJobId,
        worker_id: str,
        now: datetime,
        next_attempt_at: datetime,
        failure_code,
        dead_letter: bool = False,
    ) -> Result[ExtractionJob, MemoryFailure]: ...

    def load_exchange(self, exchange_id: ExchangeId) -> Result[Exchange, MemoryFailure]: ...

    def commit_extraction(
        self,
        job_id: ExtractionJobId,
        worker_id: str,
        exchange: Exchange,
        records: list[MemoryRecord],
        sources: list[MemorySource],
        now: datetime,
        *,
        index_hook: Callable[[object, tuple[MemoryRecord, ...]], None] | None = None,
        profile_hook: Callable[[object, tuple[MemoryRecord, ...]], None] | None = None,
    ) -> Result[int, MemoryFailure]: ...


class MemoryExtractor(Protocol):
    """Local extractor used by the durable background extraction worker."""

    def extract(self, exchange: Exchange) -> list[MemoryRecord]: ...
