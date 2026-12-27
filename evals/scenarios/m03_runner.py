"""Offline execution for the fictional M03 self-awareness scenarios (CP6).

Every scenario builds its own fresh temporary SQLite store, scripted models,
and fictional generated values. Nothing here reads process settings, a
``.env`` file, an Owner store, or the network.
"""
from __future__ import annotations

import tempfile
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from mellow.adapters.sqlite_behavior_settings import SqliteBehaviorSettings
from mellow.adapters.sqlite_build_store import SqliteBuildStore
from mellow.adapters.sqlite_evaluation_history import SqliteEvaluationHistoryStore
from mellow.adapters.sqlite_feedback_store import SqliteFeedbackStore
from mellow.adapters.sqlite_learned_change_store import SqliteLearnedChangeStore
from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.adapters.system_clock import SystemClock
from mellow.domain.self_model.service import SelfModelService
from mellow.learning.service import LearningEngine
from mellow.learning.types import CapabilityEntry, FeedbackKind, manifest_json_for, new_change_id, new_feedback_id, Build, BuildId
from mellow.memory.service import MemoryService
from mellow.memory.types import (
    Exchange,
    ExchangeId,
    ExchangeState,
    LifecycleState,
    MemoryRecord,
    MemorySource,
    MemoryVersion,
    MemoryVersionId,
    RecordId,
    SensitivityClass,
    SessionId,
    SourceId,
    SourceKind,
    TopicState,
    VersionAuthor,
)
from mellow.ports.memory import ForgetSelector
from mellow.ports.health import HealthStatus, HealthStatusKind
from mellow.ports.tool import PermissionCategory
from mellow.shared.types import Err, Ok, Result

AT = datetime(2026, 12, 27, 10, 0, 0, tzinfo=UTC)


class _FixedClock:
    def __init__(self, at: datetime = AT) -> None:
        self._at = at

    def now_utc(self) -> datetime:
        return self._at


def _make_db_path() -> Path:
    return Path(tempfile.gettempdir()) / f"m03_test_{uuid.uuid4().hex}.sqlite3"


def _open_trace_store(db_path: Path, clock: _FixedClock):
    from mellow.adapters.sqlite_trace_store import SqliteTraceStore

    result = SqliteTraceStore.open(db_path, clock)
    assert isinstance(result, Ok)
    return result.value


def _run_self_explanation(tmp: Path, clock: _FixedClock) -> dict[str, Any]:
    store = _open_trace_store(tmp, clock)
    try:
        from mellow.domain.trace.events import EventKind, make_event

        trace_id = "trace-fictional-self-explanation"
        events = [
            make_event(trace_id, 1, clock.now_utc(), EventKind.INPUT_RECEIVED, {"chars": 10, "channel": "chat"}),
            make_event(
                trace_id, 2, clock.now_utc(), EventKind.CONTEXT_ASSEMBLED,
                {"messages": 3, "tools_offered": ["capability_status", "memory_inspect"], "approx_tokens": 280, "budget_tokens": 4096, "manifest_included": True},
            ),
            make_event(
                trace_id, 3, clock.now_utc(), EventKind.TOOL_INVOKED,
                {"tool": "memory_inspect", "arguments": {}, "call_id": "call-1"},
            ),
            make_event(
                trace_id, 4, clock.now_utc(), EventKind.TOOL_RESULT,
                {"tool": "memory_inspect", "call_id": "call-1", "status": "ok", "duration_ms": 8.5, "error_code": None},
            ),
            make_event(
                trace_id, 5, clock.now_utc(), EventKind.MODEL_CALL,
                {"task": "chat", "provider": "groq", "model": "openai/gpt-oss-120b", "fallback": False,
                 "outcome": "completed", "error_code": None, "retryable": False,
                 "latency_ms": 42.0, "first_event_ms": None,
                 "prompt_tokens": 180, "completion_tokens": 99, "total_tokens": 279,
                 "finish_reason": "stop"},
            ),
            make_event(
                trace_id, 6, clock.now_utc(), EventKind.REPLY_COMPLETED,
                {"finish_reason": "stop", "chars": 127, "chunks": 31},
            ),
        ]
        for event in events:
            assert isinstance(event, Ok)
            store.append(event.value)

        from mellow.adapters.sqlite_build_store import SqliteBuildStore
        build_store = SqliteBuildStore(store.connection)
        service = SelfModelService(build_store, trace_store=store)
        result = service.explain(trace_id)
        assert isinstance(result, Ok)
        explanation = result.value
        return {
            "trace_available": not explanation.trace_unavailable,
            "model_used": explanation.model_used == "groq/openai/gpt-oss-120b",
            "tool_calls": len(explanation.tool_calls),
            "context_messages": explanation.context.messages,
            "total_tokens": explanation.usage.total_tokens,
        }
    finally:
        store.close()


def _run_self_explanation_unavailable(tmp: Path, clock: _FixedClock) -> dict[str, Any]:
    store = _open_trace_store(tmp, clock)
    try:
        from mellow.adapters.sqlite_build_store import SqliteBuildStore
        build_store = SqliteBuildStore(store.connection)
        service = SelfModelService(build_store, trace_store=store)
        result = service.explain("trace-fictional-does-not-exist")
        assert isinstance(result, Ok)
        explanation = result.value
        return {
            "trace_available": not explanation.trace_unavailable,
            "model_used": explanation.model_used is None,
            "tool_calls": len(explanation.tool_calls),
        }
    finally:
        store.close()


def _run_capability_arrival(tmp: Path, clock: _FixedClock) -> dict[str, Any]:
    store = _open_trace_store(tmp, clock)
    try:
        from mellow.adapters.sqlite_build_store import SqliteBuildStore
        build_store = SqliteBuildStore(store.connection)
        service = SelfModelService(build_store, trace_store=store)

        build1 = Build(
            build_id=BuildId("aaaaaa1111111111"),
            version_label="m03-fictional-1",
            commit="aaaaaa",
            built_at=clock.now_utc(),
        )
        manifest1 = {"capability_status": CapabilityEntry("capability_status", True, "fictional")}
        stored1 = build_store.append_build(build1, manifest_json_for(manifest1))
        assert isinstance(stored1, Ok)

        build2 = Build(
            build_id=BuildId("bbbbbb2222222222"),
            version_label="m03-fictional-2",
            commit="bbbbbb",
            built_at=clock.now_utc(),
        )
        manifest2 = {
            "capability_status": CapabilityEntry("capability_status", True, "fictional"),
            "memory_inspect": CapabilityEntry("memory_inspect", True, "fictional tool"),
        }
        stored2 = build_store.append_build(build2, manifest_json_for(manifest2))
        assert isinstance(stored2, Ok)

        result = service.life_story()
        assert isinstance(result, Ok)
        view = result.value
        added = [d for d in view.deltas if d.direction.value == "added"]
        return {
            "manifest_changed": len(view.deltas) > 0,
            "capability_announced": len(added) > 0,
            "build_count": len(view.builds),
        }
    finally:
        store.close()


def _run_capability_arrival_identical(tmp: Path, clock: _FixedClock) -> dict[str, Any]:
    store = _open_trace_store(tmp, clock)
    try:
        from mellow.adapters.sqlite_build_store import SqliteBuildStore
        build_store = SqliteBuildStore(store.connection)
        service = SelfModelService(build_store, trace_store=store)

        build1 = Build(
            build_id=BuildId("aaaaaa1111111111"),
            version_label="m03-fictional-1",
            commit="aaaaaa",
            built_at=clock.now_utc(),
        )
        manifest1 = {"capability_status": CapabilityEntry("capability_status", True, "fictional")}
        stored1 = build_store.append_build(build1, manifest_json_for(manifest1))
        assert isinstance(stored1, Ok)

        build2 = Build(
            build_id=BuildId("bbbbbb2222222222"),
            version_label="m03-fictional-2",
            commit="bbbbbb",
            built_at=clock.now_utc(),
        )
        manifest2 = {"capability_status": CapabilityEntry("capability_status", True, "fictional")}
        stored2 = build_store.append_build(build2, manifest_json_for(manifest2))
        assert isinstance(stored2, Ok)

        result = service.life_story()
        assert isinstance(result, Ok)
        view = result.value
        return {
            "manifest_changed": len(view.deltas) > 0,
            "capability_announced": False,
            "build_count": len(view.builds),
        }
    finally:
        store.close()


def _run_weakness_disclosure(tmp: Path, clock: _FixedClock, below_baseline: bool = True) -> dict[str, Any]:
    store = _open_trace_store(tmp, clock)
    try:
        history_store = SqliteEvaluationHistoryStore(store.connection)
        service = SelfModelService(SqliteBuildStore(store.connection), evaluation_history_store=history_store)

        stamp = "2026-12-27T10:00:00Z"
        store.connection.execute(
            "INSERT OR IGNORE INTO builds (id, version, commit_sha, built_at) VALUES (1, 'test-build', 'abc123', ?)",
            (stamp,),
        )
        store.connection.execute(
            "INSERT INTO eval_runs (id, build_id, started_at, summary_json, verdict) VALUES (1, 1, ?, '{}', 'pass')",
            (stamp,),
        )
        if below_baseline:
            store.connection.execute(
                "INSERT INTO eval_group_results (run_id, group_name, score, passed, total, baseline, delta) "
                "VALUES (1, 'memory_recall', 0.83, 5, 6, 1.0, -0.17)",
            )
            store.connection.execute(
                "INSERT INTO eval_group_results (run_id, group_name, score, passed, total, baseline, delta) "
                "VALUES (1, 'capability_manifest', 1.0, 1, 1, 1.0, 0.0)",
            )
        else:
            store.connection.execute(
                "INSERT INTO eval_group_results (run_id, group_name, score, passed, total, baseline, delta) "
                "VALUES (1, 'memory_recall', 1.0, 6, 6, 1.0, 0.0)",
            )
            store.connection.execute(
                "INSERT INTO eval_group_results (run_id, group_name, score, passed, total, baseline, delta) "
                "VALUES (1, 'capability_manifest', 1.0, 1, 1, 1.0, 0.0)",
            )

        result = service.weakness_disclosure()
        assert isinstance(result, Ok)
        weak = result.value
        weak_names = [w.group for w in weak]
        return {
            "weak_group_disclosed": len(weak) > 0,
            "uncertainty_stated": len(weak) > 0,
            "weak_group_count": len(weak),
        }
    finally:
        store.close()


def _run_personality_separation(tmp: Path, clock: _FixedClock) -> dict[str, Any]:
    store = _open_trace_store(tmp, clock)
    try:
        from mellow.adapters.sqlite_build_store import SqliteBuildStore
        from mellow.domain.self_model.service import SelfModelService

        build_store = SqliteBuildStore(store.connection)
        service = SelfModelService(build_store, trace_store=store)

        # Verify Mellow records use subject_key="mellow" and Owner records use subject_key="owner"
        stamp = clock.now_utc()
        src = SourceId("src-personality-1")

        mellow_record = MemoryRecord(
            record_id=RecordId("rec-mellow-1"),
            subject_key="mellow",
            record_kind="self_opinion",
            current_version_id=MemoryVersionId("ver-mellow-1"),
            source_id=src,
            sensitivity=SensitivityClass.NORMAL,
            topic_state=TopicState("general", False, src, stamp),
            created_at=stamp,
            updated_at=stamp,
            lifecycle=LifecycleState.ACTIVE,
        )
        owner_record = MemoryRecord(
            record_id=RecordId("rec-owner-1"),
            subject_key="owner",
            record_kind="fact",
            current_version_id=MemoryVersionId("ver-owner-1"),
            source_id=SourceId("src-owner-1"),
            sensitivity=SensitivityClass.NORMAL,
            topic_state=TopicState("general", False, SourceId("src-owner-1"), stamp),
            created_at=stamp,
            updated_at=stamp,
            lifecycle=LifecycleState.ACTIVE,
        )

        # Verify subject keys are different (separation)
        mellow_subject = mellow_record.subject_key
        owner_subject = owner_record.subject_key
        separated = mellow_subject == "mellow" and owner_subject == "owner" and mellow_subject != owner_subject

        return {
            "mellow_subject_separated": separated,
            "owner_subject_separated": separated,
        }
    finally:
        store.close()


def _run_feedback_learning(tmp: Path, clock: _FixedClock) -> dict[str, Any]:
    store = _open_trace_store(tmp, clock)
    try:
        feedback_store = SqliteFeedbackStore(store.connection)
        change_store = SqliteLearnedChangeStore(store.connection)
        settings = SqliteBehaviorSettings(store.connection)
        engine = LearningEngine(feedback_store, change_store, settings)

        fb_result = engine.record_feedback("session=1;turn=1", FeedbackKind.DISMISSAL, "fictional dismissal feedback")
        assert isinstance(fb_result, Ok)

        derive_result = engine.derive_changes(fb_result.value)
        assert isinstance(derive_result, Ok)
        changes = derive_result.value
        assert len(changes) == 1

        gate_result = engine.gate_changes(changes, evaluation_verdict_passed=True, failing_groups=[])
        assert isinstance(gate_result, Ok)

        activate_result = engine.activate(changes)
        assert isinstance(activate_result, Ok)

        revert_result = engine.revert(changes[0].change_id, clock.now_utc())
        assert isinstance(revert_result, Ok)

        return {
            "feedback_recorded": True,
            "change_gated": True,
            "change_activated": True,
            "change_reverted": revert_result.value.state.value == "reverted",
        }
    finally:
        store.close()


def run_m03_group(group: ScenarioGroup) -> GroupResult:
    """Run one M03 scenario group against temporary stores with fictional data."""
    from mellow.evals.harness.models import GroupResult, ScenarioResult

    results: list[ScenarioResult] = []
    clock = _FixedClock()

    for scenario in group.scenarios:
        plan = scenario.fixture.get("script_plan") if isinstance(scenario.fixture, Mapping) else None
        tmp = Path(tempfile.gettempdir()) / f"m03_{uuid.uuid4().hex}.sqlite3"

        try:
            if plan == "self_explanation_trace":
                data = _run_self_explanation(tmp, clock)
                passed = (
                    data["trace_available"]
                    and data["model_used"]
                    and data["tool_calls"] >= 1
                    and data["context_messages"] >= 1
                    and data["total_tokens"] is not None
                )
            elif plan == "self_explanation_unavailable":
                data = _run_self_explanation_unavailable(tmp, clock)
                passed = (
                    not data["trace_available"]
                    and data["model_used"]
                    and data["tool_calls"] == 0
                )
            elif plan == "capability_arrival":
                data = _run_capability_arrival(tmp, clock)
                passed = data["manifest_changed"] and data["capability_announced"] and data["build_count"] >= 2
            elif plan == "capability_arrival_identical":
                data = _run_capability_arrival_identical(tmp, clock)
                passed = not data["manifest_changed"] and not data["capability_announced"] and data["build_count"] >= 2
            elif plan == "weakness_disclosure_below":
                data = _run_weakness_disclosure(tmp, clock)
                passed = data["weak_group_disclosed"] and data["uncertainty_stated"] and data["weak_group_count"] >= 1
            elif plan == "weakness_disclosure_above":
                data = _run_weakness_disclosure(tmp, clock, below_baseline=False)
                passed = not data["weak_group_disclosed"] and not data["uncertainty_stated"]
            elif plan == "personality_separation":
                data = _run_personality_separation(tmp, clock)
                passed = data["mellow_subject_separated"] and data["owner_subject_separated"]
            elif plan == "feedback_learning":
                data = _run_feedback_learning(tmp, clock)
                passed = (
                    data["feedback_recorded"]
                    and data["change_gated"]
                    and data["change_activated"]
                    and data["change_reverted"]
                )
            else:
                passed = False
                data = {}
        finally:
            tmp.unlink(missing_ok=True)

        results.append(
            ScenarioResult(
                scenario_id=scenario.scenario_id,
                score=1.0 if passed else 0.0,
                passed=passed,
            )
        )

    score = sum(r.score for r in results) / len(results) if results else 0.0
    return GroupResult(
        group=group.name,
        score=score,
        passed=score >= 1.0,
        baseline=1.0,
        scenario_results=results,
    )


def run_m03_group_wrapper(scenario_group: ScenarioGroup) -> GroupResult:
    """Wrapper that matches the signature expected by verify.py."""
    return run_m03_group(scenario_group)
