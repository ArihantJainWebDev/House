"""Integration contracts for persistent retrieval and bounded context selection."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from mellow.adapters.retrieval import SqliteNormalizedFullTextIndex
from mellow.application.context_assembler import ContextAssembler
from mellow.domain.self_model.manifest import CapabilityManifest
from mellow.domain.time_context import TimeContext
from mellow.memory.types import MemoryHit, MemoryQuery, MemoryVersionId, RecordId, SensitivityClass, SourceId
from mellow.ports.chat_model import Message
from mellow.ports.retrieval import CandidateMetadata, FullTextItem
from mellow.retrieval import MemoryRetrievalService
from mellow.shared.types import Ok


NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class CanonicalStore:
    def __init__(self, hits: list[MemoryHit]) -> None:
        self.hits = hits

    def query(self, _query):
        return Ok(self.hits)


def hit(record_id: str, relevance: float, created_at: datetime, summary: str) -> MemoryHit:
    return MemoryHit(
        RecordId(record_id),
        MemoryVersionId(f"version-{record_id}"),
        SourceId("source-persisted"),
        relevance,
        created_at,
        SensitivityClass.NORMAL,
        safe_summary=summary,
        subject_key="owner",
        record_kind="preference",
    )


def test_sqlite_retrieval_result_survives_close_and_reopen(tmp_path: Path) -> None:
    record = hit("persisted", 1.0, NOW, "tea preference")
    metadata = CandidateMetadata(
        record.record_id,
        record.version_id,
        record.source_id,
        record.subject_key,
        record.record_kind,
        None,
        record.sensitivity,
        record.lifecycle,
        False,
        record.created_at,
    )
    index_path = tmp_path / "retrieval.sqlite3"
    with SqliteNormalizedFullTextIndex(index_path) as index:
        index.upsert([FullTextItem(metadata, "tea preference")])

    with SqliteNormalizedFullTextIndex(index_path) as reopened:
        result = MemoryRetrievalService(CanonicalStore([record]), full_text=reopened).retrieve(
            MemoryQuery(query_text="tea", limit=1)
        )

    assert [item.record_id for item in result] == [record.record_id]


def test_context_budget_matches_reference_priority_and_stays_within_budget() -> None:
    high = hit("high", 10.0, NOW, "high relevance")
    low = hit("low", 1.0, NOW - timedelta(days=1), "low relevance")
    baseline = ContextAssembler("Mellow", 10_000).assemble(
        manifest=CapabilityManifest(1, NOW, ()),
        time_context=TimeContext(NOW, NOW, "UTC", None, True, "2026-01-01", "12:00:00", "afternoon"),
        recent_turns=(),
        current_message=Message("user", "question"),
        memories=(high,),
    )
    assert isinstance(baseline, Ok)

    bounded = ContextAssembler("Mellow", baseline.value.estimated_tokens).assemble(
        manifest=CapabilityManifest(1, NOW, ()),
        time_context=TimeContext(NOW, NOW, "UTC", None, True, "2026-01-01", "12:00:00", "afternoon"),
        recent_turns=(),
        current_message=Message("user", "question"),
        memories=(low, high),
    )

    assert isinstance(bounded, Ok)
    system = bounded.value.request.messages[0].content
    assert "high relevance" in system
    assert "low relevance" not in system
    assert bounded.value.estimated_tokens <= bounded.value.diagnostics.budget_tokens
    assert bounded.value.diagnostics.omitted_memories == 1
