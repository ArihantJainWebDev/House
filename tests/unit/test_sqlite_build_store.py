"""Unit tests for the M03 SqliteBuildStore adapter."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from mellow.adapters.sqlite_build_store import SqliteBuildStore
from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.domain.trace.events import format_timestamp
from mellow.learning.errors import FailureCode
from mellow.learning.types import Build, BuildId, CapabilityEntry, manifest_json_for
from mellow.adapters.system_clock import SystemClock
from mellow.shared.types import Err, Ok


def _open_trace_store(tmp_path, clock):
    result = SqliteTraceStore.open(tmp_path / "trace.sqlite3", clock)
    assert isinstance(result, Ok)
    return result.value


def _make_build(index: int = 1) -> Build:
    return Build(
        build_id=BuildId(f"{index:032x}"),
        version_label=f"m03-fictional-{index}",
        commit=f"{index:012x}",
        built_at=None,
    )


class TestAppendBuild:
    def test_append_and_latest_build_round_trip(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)

        build = _make_build(1)
        build = Build(
            build_id=build.build_id,
            version_label=build.version_label,
            commit=build.commit,
            built_at=clock.now_utc(),
        )
        document = manifest_json_for({"capability_status": CapabilityEntry("capability_status", True, "fictional")})
        result = build_store.append_build(build, document)
        assert isinstance(result, Ok)
        assert result.value == build.build_id

        latest = build_store.latest_build()
        assert isinstance(latest, Ok)
        assert latest.value is not None
        assert latest.value.build_id == build.build_id
        assert latest.value.version_label == "m03-fictional-1"

    def test_manifest_for_returns_stored_document(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)

        build = _make_build(1)
        build = Build(
            build_id=build.build_id,
            version_label=build.version_label,
            commit=build.commit,
            built_at=clock.now_utc(),
        )
        document = manifest_json_for({"memory_inspect": CapabilityEntry("memory_inspect", False, "fictional")})
        stored = build_store.append_build(build, document)
        assert isinstance(stored, Ok)

        manifest = build_store.manifest_for(build.build_id)
        assert isinstance(manifest, Ok)
        assert manifest.value == document

    def test_manifest_for_unknown_build_returns_none(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)

        manifest = build_store.manifest_for(BuildId("000000000000"))
        assert isinstance(manifest, Ok)
        assert manifest.value is None

    def test_latest_build_empty_store_returns_none(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)

        latest = build_store.latest_build()
        assert isinstance(latest, Ok)
        assert latest.value is None


class TestBuildsSince:
    def test_builds_since_returns_builds_after_timestamp(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)

        t1 = clock.now_utc()
        build1 = Build(
            build_id=BuildId("aaaaaaaaaaaa"),
            version_label="m03-fictional-1",
            commit="aaaaaa",
            built_at=t1,
        )
        build_store.append_build(build1, manifest_json_for({}))

        t2 = clock.now_utc()
        build2 = Build(
            build_id=BuildId("bbbbbbbbbbbb"),
            version_label="m03-fictional-2",
            commit="bbbbbb",
            built_at=t2,
        )
        build_store.append_build(build2, manifest_json_for({}))

        since = datetime(t2.year, t2.month, t2.day, t2.hour, t2.minute, t2.second - 1, tzinfo=UTC)
        result = build_store.builds_since(since)
        assert isinstance(result, Ok)
        ids = [str(b.build_id) for b in result.value]
        assert "bbbbbbbbbbbb" in ids

    def test_builds_since_requires_aware_timestamp(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)

        result = build_store.builds_since(datetime(2026, 12, 27))
        assert isinstance(result, Err)
        assert result.error.failure_code is FailureCode.VALIDATION


class TestValidation:
    def test_append_build_rejects_invalid_build(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)

        result = build_store.append_build("not a build", "{}")  # type: ignore[arg-type]
        assert isinstance(result, Err)
        assert result.error.failure_code is FailureCode.VALIDATION

    def test_append_build_rejects_empty_document(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)

        build = _make_build(1)
        build = Build(
            build_id=build.build_id,
            version_label=build.version_label,
            commit=build.commit,
            built_at=clock.now_utc(),
        )
        result = build_store.append_build(build, "")
        assert isinstance(result, Err)
        assert result.error.failure_code is FailureCode.VALIDATION

    def test_manifest_for_rejects_invalid_id(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)

        result = build_store.manifest_for(12345)  # type: ignore[arg-type]
        assert isinstance(result, Err)
        assert result.error.failure_code is FailureCode.VALIDATION


