"""Focused tests for state-backed Owner memory controls."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from mellow.adapters.encrypted_store import MAGIC, AesGcmEncryptedStore
from mellow.adapters.key_provider import DeterministicFakeKeyProvider
from mellow.adapters.sqlite_memory_store import SqliteMemoryStore
from mellow.memory.errors import FailureCode
from mellow.memory.service import MemoryService
from mellow.memory.types import (
    MemoryQuery,
    MemoryRecord,
    MemorySource,
    MemoryVersion,
    MemoryVersionId,
    RecordId,
    SensitivityClass,
    SourceId,
    SourceKind,
    TopicState,
    VersionAuthor,
)
from mellow.domain.tooling.registry import ToolRegistry
from mellow.features.memory_controls.tool import register as register_memory_controls
from mellow.profile.projector import SafeProfileSummary
from mellow.ports.memory import ForgetSelector, ResetConfirmation
from mellow.ports.tool import ToolContext, ToolStatus
from mellow.shared.types import Err, Ok

AT = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)


class FixedClock:
    def now_utc(self):
        return AT


def open_store(path: Path):
    result = SqliteMemoryStore.open(path, FixedClock())
    assert isinstance(result, Ok), result
    return result.value


def seed_record(store, record_id: str = "record-1", source_id: str = "source-1") -> None:
    source = MemorySource(SourceId(source_id), SourceKind.SYSTEM, AT, provenance_label="owner correction")
    record = MemoryRecord(
        RecordId(record_id),
        "owner",
        "preference",
        MemoryVersionId("version-1"),
        SourceId(source_id),
        SensitivityClass.NORMAL,
        TopicState("music", False, SourceId(source_id), AT),
        AT,
        AT,
    )
    version = MemoryVersion(
        MemoryVersionId("version-1"),
        RecordId(record_id),
        SourceId(source_id),
        "digest-version-1",
        AT,
        b"encrypted-fictional-memory",
        author=VersionAuthor.OWNER,
    )
    assert store.append_record(record, source=source, version=version) == Ok(record.record_id)


def test_inspection_selects_by_subject_source_and_historical_version(store_path: Path) -> None:
    store = open_store(store_path)
    try:
        seed_record(store)
        service = MemoryService(store, FixedClock())

        by_subject = service.inspect(subject_key="OWNER")
        by_source = service.inspect(source_id="source-1")
        by_version = service.inspect(version_id="version-1")

        for result in (by_subject, by_source, by_version):
            assert isinstance(result, Ok)
            assert len(result.value) == 1
            assert result.value[0].source.source_id == SourceId("source-1")
            assert [item.version_id for item in result.value[0].versions] == [MemoryVersionId("version-1")]
    finally:
        store.close()


def test_memory_control_tools_invoke_real_service_paths(store_path: Path) -> None:
    import asyncio

    store = open_store(store_path)
    try:
        seed_record(store)
        service = MemoryService(store, FixedClock())
        registry = ToolRegistry()
        register_memory_controls(registry, service)
        context = ToolContext("request-1", "trace-1")

        inspected = asyncio.run(
            registry.invoke("memory_inspect", {"limit": 10}, context)
        )
        assert inspected.status is ToolStatus.OK
        assert inspected.data is not None
        assert inspected.data["count"] == 1
        assert inspected.data["inspections"][0]["safe_summary"] == "encrypted-fictional-memory"
        # The model-facing payload stays compact: no version history, source
        # metadata, digests or full record identifiers are needed to answer.
        encoded_inspection = json.dumps(inspected.data, default=dict)
        assert "content_digest" not in encoded_inspection
        assert "versions" not in encoded_inspection
        assert len(encoded_inspection) < 500

        # A model may spell omitted optional arguments as explicit nulls; the
        # tool schema accepts them and the defaults stay active-only/bounded.
        explicit_nulls = asyncio.run(
            registry.invoke(
                "memory_inspect",
                {
                    "subject_key": None,
                    "source_id": None,
                    "version_id": None,
                    "limit": None,
                    "include_forgotten": None,
                    "direct_question": None,
                },
                context,
            )
        )
        assert explicit_nulls.status is ToolStatus.OK
        assert explicit_nulls.data["count"] == 1

        forgotten = asyncio.run(
            registry.invoke("memory_forget", {"query": "fictional-memory"}, context)
        )
        assert forgotten.status is ToolStatus.OK
        assert forgotten.data == {"forgotten": True, "count": 1}
        assert isinstance(service.inspect(limit=10), Ok)
        assert service.inspect(limit=10).value[0].hit.lifecycle.value == "forgotten"

        active_only = asyncio.run(
            registry.invoke("memory_inspect", {"limit": 10}, context)
        )
        assert active_only.status is ToolStatus.OK
        assert active_only.data["count"] == 0
        assert active_only.data["inspections"] == ()
        historical = asyncio.run(
            registry.invoke(
                "memory_inspect", {"limit": 10, "include_forgotten": True}, context
            )
        )
        assert historical.status is ToolStatus.OK
        assert historical.data["count"] == 1
        assert historical.data["inspections"][0]["lifecycle"] == "forgotten"
        assert historical.data["inspections"][0]["safe_summary"] == ""
        assert len(json.dumps(historical.data, default=dict)) < 500

        reset = asyncio.run(
            registry.invoke(
                "memory_reset",
                {"confirmed": True, "store_reference": "sqlite:other-store"},
                context,
            )
        )
        assert reset.status is ToolStatus.ERROR
        assert reset.error_code == "memory_conflict"
    finally:
        store.close()


def test_memory_profile_tool_schema_and_payload_stay_compact(store_path: Path) -> None:
    import asyncio

    class _ProfileStub:
        def safe_summaries(self):
            return (
                SafeProfileSummary(
                    "likes",
                    (RecordId("record-1"),),
                    "likes: supported by 1 Owner record(s)",
                ),
            )

    store = open_store(store_path)
    try:
        service = MemoryService(store, FixedClock())
        registry = ToolRegistry()
        register_memory_controls(registry, service, profile_projector=_ProfileStub())
        spec = next(item for item in registry.specifications() if item.name == "memory_profile")
        assert dict(spec.parameters["properties"]) == {}
        context = ToolContext("request-1", "trace-1")
        result = asyncio.run(registry.invoke("memory_profile", {}, context))
        assert result.status is ToolStatus.OK
        assert result.data["count"] == 1
        assert result.data["profile"] == (
            {
                "field_name": "likes",
                "summary": "likes: supported by 1 Owner record(s)",
            },
        )
        encoded = json.dumps(result.data, default=dict)
        assert "supporting_record_ids" not in encoded
        assert len(encoded) < 200
        # The model used to send {"field": null} and trip provider-side
        # schema validation; the schema no longer accepts or needs `field`.
        null_field = asyncio.run(registry.invoke("memory_profile", {"field": None}, context))
        assert null_field.status is ToolStatus.INVALID_ARGUMENTS
    finally:
        store.close()


def test_memory_inspect_tool_bounds_record_count_and_summary_length(store_path: Path) -> None:
    import asyncio

    store = open_store(store_path)
    try:
        long_text = ("fictional long preference " * 20).encode("utf-8")
        for index in range(15):
            source_id = f"source-{index}"
            record_id = f"record-{index}"
            version_id = f"version-{index}"
            source = MemorySource(
                SourceId(source_id), SourceKind.SYSTEM, AT, provenance_label="bulk"
            )
            record = MemoryRecord(
                RecordId(record_id),
                "owner",
                "preference",
                MemoryVersionId(version_id),
                SourceId(source_id),
                SensitivityClass.NORMAL,
                TopicState("music", False, SourceId(source_id), AT),
                AT,
                AT,
            )
            version = MemoryVersion(
                MemoryVersionId(version_id),
                RecordId(record_id),
                SourceId(source_id),
                f"digest-{index}",
                AT,
                long_text,
                author=VersionAuthor.OWNER,
            )
            assert store.append_record(record, source=source, version=version) == Ok(record.record_id)
        service = MemoryService(store, FixedClock())
        registry = ToolRegistry()
        register_memory_controls(registry, service)
        result = asyncio.run(
            registry.invoke("memory_inspect", {}, ToolContext("request-1", "trace-1"))
        )
        assert result.status is ToolStatus.OK
        assert result.data["count"] == 10
        for item in result.data["inspections"]:
            assert len(item["safe_summary"]) <= 160
        encoded = json.dumps(result.data, default=dict)
        assert len(encoded) < 3200
    finally:
        store.close()


def test_forget_updates_store_state_and_removes_retrieval_eligibility(store_path: Path) -> None:
    store = open_store(store_path)
    try:
        seed_record(store)
        store.connection.execute(
            "INSERT INTO profile_projections "
            "(projection_id, field_name, encrypted_value, supporting_record_ids_json, "
            "projection_version, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                "projection-1",
                "likes",
                b"encrypted-profile",
                json.dumps(["record-1"]),
                1,
                "2025-01-01T12:00:00Z",
            ),
        )
        service = MemoryService(store, FixedClock())

        assert service.forget(ForgetSelector(subject_key="owner")) == Ok(None)
        current = store.query(MemoryQuery())
        historical = store.query(MemoryQuery(include_forgotten=True))
        projection = store.connection.execute(
            "SELECT supporting_record_ids_json FROM profile_projections WHERE projection_id = ?",
            ("projection-1",),
        ).fetchone()

        assert isinstance(current, Ok) and current.value == []
        assert isinstance(historical, Ok)
        assert historical.value[0].lifecycle.value == "forgotten"
        assert projection == ("[]",)
    finally:
        store.close()


def test_export_is_encrypted_and_refuses_collision(store_path: Path, tmp_path: Path) -> None:
    backing = open_store(store_path)
    try:
        seed_record(backing)
        encrypted = AesGcmEncryptedStore(
            DeterministicFakeKeyProvider("owner-controls"),
            schema_version=2,
            backing_store=backing,
            store_path=store_path,
        )
        service = MemoryService(encrypted, FixedClock())
        destination = tmp_path / "owner-memory.export"

        first = service.export(destination)
        assert isinstance(first, Ok)
        payload = destination.read_bytes()
        assert payload.startswith(MAGIC)
        assert b"encrypted-fictional-memory" not in payload
        before = payload

        second = service.export(destination)
        assert isinstance(second, Err)
        assert second.error.failure_code is FailureCode.CONFLICT
        assert destination.read_bytes() == before
    finally:
        backing.close()


def test_reset_requires_confirmation_bound_to_active_store(store_path: Path) -> None:
    store = open_store(store_path)
    try:
        seed_record(store)
        service = MemoryService(store, FixedClock())

        unconfirmed = service.reset(ResetConfirmation(service.store_reference, False))
        assert isinstance(unconfirmed, Err)
        assert unconfirmed.error.failure_code is FailureCode.CONFLICT
        wrong = service.reset(ResetConfirmation("sqlite:other-store", True))
        assert isinstance(wrong, Err)
        assert wrong.error.failure_code is FailureCode.CONFLICT
        assert store.query(MemoryQuery()).value

        confirmed = service.reset(ResetConfirmation(service.store_reference, True))
        assert confirmed == Ok(None)
        assert store.query(MemoryQuery()).value == []
        assert store.connection.execute("SELECT COUNT(*) FROM memory_records").fetchone() == (0,)
    finally:
        store.close()


def test_controls_return_safe_errors_and_never_need_model_instructions(store_path: Path) -> None:
    store = open_store(store_path)
    try:
        service = MemoryService(store, FixedClock())
        invalid_inspection = service.inspect(subject_key="bad\nselector")
        invalid_forget = service.forget(ForgetSelector())
        invalid_reset = service.reset(ResetConfirmation(service.store_reference, False))

        for result in (invalid_inspection, invalid_forget, invalid_reset):
            assert isinstance(result, Err)
            assert result.error.failure_code in {FailureCode.VALIDATION, FailureCode.CONFLICT}
            assert "bad" not in str(result.error)
            assert "prompt" not in str(result.error).casefold()
    finally:
        store.close()
