"""Unit tests for the M03 Self Model service (life story view)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from mellow.adapters.sqlite_build_store import SqliteBuildStore
from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.adapters.system_clock import SystemClock
from mellow.domain.self_model.service import SelfModelService
from mellow.learning.types import Build, BuildId, CapabilityEntry, manifest_json_for
from mellow.adapters.system_clock import SystemClock
from mellow.shared.types import Ok


def _open_trace_store(tmp_path, clock):
    result = SqliteTraceStore.open(tmp_path / "trace.sqlite3", clock)
    assert isinstance(result, Ok)
    return result.value


def _make_build(build_id: str, version: str, commit: str, when: datetime) -> Build:
    return Build(
        build_id=BuildId(build_id),
        version_label=version,
        commit=commit,
        built_at=when,
    )


def _store_build(build_store, build: Build, entries: dict[str, CapabilityEntry]) -> None:
    document = manifest_json_for(entries)
    result = build_store.append_build(build, document)
    assert isinstance(result, Ok)


class TestLifeStory:
    def test_empty_store_returns_empty_view(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)
        service = SelfModelService(build_store)

        result = service.life_story()
        assert isinstance(result, Ok)
        view = result.value
        assert view.builds == ()
        assert view.deltas == ()
        assert view.weak_groups == ()

    def test_single_build_no_delta(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)
        service = SelfModelService(build_store)

        when = clock.now_utc()
        build = _make_build("aaaaaaaaaaaa", "m03-fictional-1", "aaaaaa", when)
        _store_build(
            build_store,
            build,
            {"capability_status": CapabilityEntry("capability_status", True, "fictional")},
        )

        result = service.life_story()
        assert isinstance(result, Ok)
        view = result.value
        assert len(view.builds) == 1
        assert view.builds[0].version_label == "m03-fictional-1"
        assert view.deltas == ()
        assert view.weak_groups == ()

    def test_two_builds_produce_delta(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)
        service = SelfModelService(build_store)

        when1 = clock.now_utc()
        build1 = _make_build("aaaaaaaaaaaa", "m03-fictional-1", "aaaaaa", when1)
        _store_build(
            build_store,
            build1,
            {"capability_status": CapabilityEntry("capability_status", True, "fictional")},
        )

        when2 = datetime(when1.year, when1.month, when1.day, when1.hour, when1.minute, when1.second + 1, tzinfo=UTC)
        build2 = _make_build("bbbbbbbbbbbb", "m03-fictional-2", "bbbbbb", when2)
        _store_build(
            build_store,
            build2,
            {
                "capability_status": CapabilityEntry("capability_status", True, "fictional"),
                "memory_inspect": CapabilityEntry("memory_inspect", True, "fictional tool"),
            },
        )

        result = service.life_story()
        assert isinstance(result, Ok)
        view = result.value
        assert len(view.builds) == 2
        assert len(view.deltas) == 1
        delta = view.deltas[0]
        assert delta.name == "memory_inspect"
        assert delta.direction.value == "added"

    def test_removed_capability_produces_removed_delta(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)
        service = SelfModelService(build_store)

        when1 = clock.now_utc()
        build1 = _make_build("aaaaaaaaaaaa", "m03-fictional-1", "aaaaaa", when1)
        _store_build(
            build_store,
            build1,
            {
                "capability_status": CapabilityEntry("capability_status", True, "fictional"),
                "screen_observation": CapabilityEntry("screen_observation", False, "fictional stub"),
            },
        )

        when2 = datetime(when1.year, when1.month, when1.day, when1.hour, when1.minute, when1.second + 1, tzinfo=UTC)
        build2 = _make_build("bbbbbbbbbbbb", "m03-fictional-2", "bbbbbb", when2)
        _store_build(
            build_store,
            build2,
            {"capability_status": CapabilityEntry("capability_status", True, "fictional")},
        )

        result = service.life_story()
        assert isinstance(result, Ok)
        view = result.value
        assert len(view.deltas) == 1
        delta = view.deltas[0]
        assert delta.name == "screen_observation"
        assert delta.direction.value == "removed"

    def test_life_story_degrades_on_store_error(self, tmp_path, monkeypatch) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)
        service = SelfModelService(build_store)

        # Force builds_since to raise
        monkeypatch.setattr(build_store, "builds_since", lambda _: (_ for _ in ()).throw(RuntimeError("boom")))

        result = service.life_story()
        assert isinstance(result, Ok)
        view = result.value
        assert view.builds == ()
        assert view.deltas == ()

    def test_weak_groups_empty_without_eval_history(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)
        service = SelfModelService(build_store)

        result = service.weak_groups()
        assert isinstance(result, Ok)
        assert result.value == ()


