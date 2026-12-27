"""Integration tests for M03 build history, manifest diff, and life story."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from mellow.adapters.sqlite_build_store import SqliteBuildStore
from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.bootstrap.settings import load_settings
from mellow.domain.self_model.service import SelfModelService
from mellow.domain.trace.events import format_timestamp
from mellow.learning.types import Build, BuildId, CapabilityEntry, manifest_json_for
from mellow.adapters.system_clock import SystemClock
from mellow.shared.types import Err, Ok


def _open_trace_store(tmp_path, clock):
    result = SqliteTraceStore.open(tmp_path / "trace.sqlite3", clock)
    assert isinstance(result, Ok)
    return result.value


def test_migration_adds_manifests_table(tmp_path) -> None:
    """Creating a Build Store on a trace store adds the manifests table."""
    clock = SystemClock()
    store = _open_trace_store(tmp_path, clock)
    conn = store.connection
    # Before the build store, manifests does not exist yet
    tables_before = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    assert "manifests" not in tables_before
    # Creating the build store ensures the schema
    build_store = SqliteBuildStore(store.connection)
    tables_after = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    assert "manifests" in tables_after
    assert "builds" in tables_after
    columns = {row[1] for row in conn.execute("PRAGMA table_info(builds)")}
    assert "build_ref" in columns


def test_build_history_across_reopen(tmp_path) -> None:
    """Builds and manifests survive store reopen (migration preserves data)."""
    clock = SystemClock()

    store1 = _open_trace_store(tmp_path, clock)
    build_store1 = SqliteBuildStore(store1.connection)

    when = clock.now_utc()
    build = Build(
        build_id=BuildId("deadbeef1234"),
        version_label="m03-fictional-1",
        commit="aaaaaa",
        built_at=when,
    )
    document = manifest_json_for({"capability_status": CapabilityEntry("capability_status", True, "fictional")})
    stored = build_store1.append_build(build, document)
    assert isinstance(stored, Ok)

    # Reopen on the same file - migration v2 is already applied, data persists
    store2 = _open_trace_store(tmp_path, clock)
    build_store2 = SqliteBuildStore(store2.connection)
    latest = build_store2.latest_build()
    assert isinstance(latest, Ok)
    assert latest.value is not None
    assert latest.value.build_id == build.build_id
    assert latest.value.version_label == "m03-fictional-1"

    manifest = build_store2.manifest_for(build.build_id)
    assert isinstance(manifest, Ok)
    assert manifest.value == document
    store2.close()
    store1.close()


def test_life_story_integration(tmp_path) -> None:
    """End-to-end: store two builds, compute life story with delta."""
    clock = SystemClock()
    store = _open_trace_store(tmp_path, clock)
    build_store = SqliteBuildStore(store.connection)
    service = SelfModelService(build_store)

    when1 = clock.now_utc()
    build1 = Build(
        build_id=BuildId("cafebabecafe"),
        version_label="m03-fictional-1",
        commit="aaaaaa",
        built_at=when1,
    )
    _store = build_store.append_build(
        build1,
        manifest_json_for(
            {
                "capability_status": CapabilityEntry("capability_status", True, "fictional"),
                "memory_inspect": CapabilityEntry("memory_inspect", True, "fictional"),
            },
        ),
    )
    assert isinstance(_store, Ok)

    when2 = datetime(when1.year, when1.month, when1.day, when1.hour, when1.minute, when1.second + 1, tzinfo=UTC)
    build2 = Build(
        build_id=BuildId("fedcba987654"),
        version_label="m03-fictional-2",
        commit="bbbbbb",
        built_at=when2,
    )
    _store = build_store.append_build(
        build2,
        manifest_json_for(
            {
                "capability_status": CapabilityEntry("capability_status", True, "fictional"),
                "memory_profile": CapabilityEntry("memory_profile", True, "fictional"),
            },
        ),
    )
    assert isinstance(_store, Ok)

    result = service.life_story()
    assert isinstance(result, Ok)
    view = result.value
    assert len(view.builds) == 2
    # memory_inspect removed, memory_profile added
    delta_names = sorted(d.name for d in view.deltas)
    assert delta_names == ["memory_inspect", "memory_profile"]
    directions = {d.name: d.direction.value for d in view.deltas}
    assert directions["memory_inspect"] == "removed"
    assert directions["memory_profile"] == "added"


def test_load_settings_includes_m03_defaults() -> None:
    """Settings load with M03 defaults and no .env."""
    result = load_settings(None, {"MELLOW_TIMEZONE": "Asia/Kolkata"})
    assert isinstance(result, Ok)
    settings = result.value
    assert settings.self_awareness_announcements is True
    assert settings.self_context_budget == 512
    assert settings.weakness_disclosure is True
    assert settings.feedback_payload_limit == 500
    assert settings.derivation_rules == ("preference_value", "retrieval_rank_weight", "tool_selection_rule")
    assert settings.learned_change_gate_policy == "reject_on_any_group_below_baseline"


def test_store_build_rejects_on_closed_connection(tmp_path) -> None:
    """Append on a closed store degrades to Err rather than crashing."""
    clock = SystemClock()
    store = _open_trace_store(tmp_path, clock)
    store.close()
    build_store = SqliteBuildStore(store.connection)

    build = Build(
        build_id=BuildId("000000000001"),
        version_label="m03-fictional-1",
        commit="aaaaaa",
        built_at=clock.now_utc(),
    )
    result = build_store.append_build(build, manifest_json_for({}))
    assert isinstance(result, Err)


def _store_build(build_store, build: Build, entries: dict[str, CapabilityEntry]) -> None:
    document = manifest_json_for(entries)
    result = build_store.append_build(build, document)
    assert isinstance(result, Ok)




