"""Injected ports for durable M02 memory operations.

Only domain values and standard-library boundary types appear here. Concrete
stores, encryption libraries, model SDKs, filesystems, and network clients are
adapters selected by bootstrap.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from mellow.memory.types import (
    Exchange,
    ExchangeId,
    MemoryHit,
    MemoryQuery,
    MemoryRecord,
    MemoryVersion,
    RecordId,
)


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


class MemoryStore(Protocol):
    """Canonical source-of-truth boundary for exchanges and memory records."""

    def append_exchange(self, exchange: Exchange) -> ExchangeId: ...

    def append_record(self, record: MemoryRecord) -> RecordId: ...

    def supersede(self, record_id: RecordId, version: MemoryVersion) -> None: ...

    def query(self, query: MemoryQuery) -> list[MemoryHit]: ...

    def forget(self, selector: ForgetSelector) -> None: ...

    def export(self, destination: Path) -> ExportManifest: ...

    def reset(self, confirmation: ResetConfirmation) -> None: ...


class MemoryExtractor(Protocol):
    """Local extractor used by the durable background extraction worker."""

    def extract(self, exchange: Exchange) -> list[MemoryRecord]: ...
