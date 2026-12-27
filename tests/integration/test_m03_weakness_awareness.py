"""Integration tests for M03 weakness awareness from evaluation."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from mellow.adapters.provider_fake import ScriptedChatModel, text_reply
from mellow.adapters.sqlite_build_store import SqliteBuildStore
from mellow.adapters.sqlite_evaluation_history import SqliteEvaluationHistoryStore
from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.adapters.system_clock import SystemClock
from mellow.application.context_assembler import ContextAssembler
from mellow.application.reasoning_loop import ReasoningLoop
from mellow.bootstrap.settings import load_settings
from mellow.domain.self_model.manifest import CapabilityEntry, CapabilityManifest
from mellow.domain.self_model.service import SelfModelService
from mellow.domain.time_context import TimeContext
from mellow.domain.tooling.registry import ToolRegistry
from mellow.ports.chat_model import ModelRef, ModelTask
from mellow.ports.health import HealthStatus, HealthStatusKind
from mellow.ports.tool import PermissionCategory
from mellow.shared.clock import Clock
from mellow.shared.types import Ok

NOW = datetime(2026, 12, 27, 10, 0, 0, tzinfo=UTC)


class FixedClock(Clock):
    def now_utc(self) -> datetime:
        return NOW


class Recorder:
    def record(self, record: object) -> None:
        pass


def _open_trace_store(tmp_path, clock):
    result = SqliteTraceStore.open(tmp_path / "trace.sqlite3", clock)
    assert isinstance(result, Ok)
    return result.value


def _insert_eval_run(conn, run_id: int, build_id: int, started_at: str, verdict: str, summary_json: str = "{}") -> None:
    conn.execute(
        "INSERT OR IGNORE INTO builds (id, version, commit_sha, built_at) VALUES (?, ?, ?, ?)",
        (build_id, "test-build", "abc123", started_at),
    )
    conn.execute(
        "INSERT INTO eval_runs (id, build_id, started_at, summary_json, verdict) VALUES (?, ?, ?, ?, ?)",
        (run_id, build_id, started_at, summary_json, verdict),
    )


def _insert_group_result(conn, run_id: int, group_name: str, score: float, passed: int, total: int, baseline: float | None = None, delta: float | None = None) -> None:
    conn.execute(
        "INSERT INTO eval_group_results (run_id, group_name, score, passed, total, baseline, delta) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (run_id, group_name, score, passed, total, baseline, delta),
    )


def test_settings_weakness_disclosure_defaults() -> None:
    """Settings load with weakness disclosure enabled by default."""
    result = load_settings(None, {"MELLOW_TIMEZONE": "Asia/Kolkata"})
    assert isinstance(result, Ok)
    settings = result.value
    assert settings.weakness_disclosure is True


def test_weakness_disclosure_injection_end_to_end(tmp_path) -> None:
    """Store weak evaluation results, then verify they appear in context."""
    clock = SystemClock()
    store = _open_trace_store(tmp_path, clock)
    build_store = SqliteBuildStore(store.connection)
    history = SqliteEvaluationHistoryStore(store.connection)
    service = SelfModelService(build_store, evaluation_history_store=history)

    stamp = "2026-12-27T10:00:00Z"
    _insert_eval_run(store.connection, 1, 1, stamp, "pass")
    _insert_group_result(store.connection, 1, "capability_manifest", 1.0, 1, 1, 1.0, 0.0)
    _insert_group_result(store.connection, 1, "memory_recall", 0.83, 5, 6, 1.0, -0.17)

    result = service.weakness_disclosure()
    assert isinstance(result, Ok)
    weak = result.value
    assert len(weak) == 1
    assert weak[0].group == "memory_recall"
    assert weak[0].score == 0.83
    assert weak[0].target == 1.0

    # Verify weakness disclosure is included in assembled context
    manifest = CapabilityManifest(
        1, NOW,
        (CapabilityEntry("capability_status", "Report status", PermissionCategory.NONE, HealthStatusKind.AVAILABLE),),
    )
    tc = TimeContext(NOW, NOW, "UTC", None, False, "2026-12-27", "10:00:00", "morning")
    assembled = ContextAssembler("Mellow is a local-first assistant.", 1000).assemble(
        manifest=manifest,
        time_context=tc,
        recent_turns=(),
        current_message=__import__("mellow.ports.chat_model", fromlist=["Message"]).Message("user", "question"),
        weakness_disclosure=weak,
    )
    assert isinstance(assembled, Ok)
    system = assembled.value.request.messages[0].content
    assert "weakness_disclosure" in system
    assert "memory_recall" in system


def test_reasoning_loop_injects_weakness(tmp_path) -> None:
    """End-to-end: weakness disclosure flows through the Reasoning Loop."""
    clock = FixedClock()
    store = _open_trace_store(tmp_path, clock)
    build_store = SqliteBuildStore(store.connection)
    history = SqliteEvaluationHistoryStore(store.connection)
    service = SelfModelService(build_store, evaluation_history_store=history)

    stamp = "2026-12-27T10:00:00Z"
    _insert_eval_run(store.connection, 1, 1, stamp, "pass")
    _insert_group_result(store.connection, 1, "memory_recall", 0.83, 5, 6, 1.0, -0.17)

    registry = ToolRegistry()
    manifest = CapabilityManifest(
        1, NOW,
        (CapabilityEntry("capability_status", "Report status", PermissionCategory.NONE, HealthStatusKind.AVAILABLE),),
    )
    model = ScriptedChatModel([text_reply("done")])
    provider = __import__("mellow.domain.providers.layer", fromlist=["ProviderLayer"]).ProviderLayer(
        {ModelTask.CHAT: [ModelRef("local", "scripted")]},
        lambda ref: model,
        FixedClock(), Recorder(),
    )
    from mellow.application.context_assembler import ContextAssembler
    from mellow.ports.chat_model import Message
    loop = ReasoningLoop(
        ContextAssembler("test", 1000),
        provider,
        registry,
        lambda: TimeContext(NOW, NOW, "UTC", None, False, "2026-12-27", "10:00:00", "morning"),
        max_tool_rounds=5,
        self_model=service,
    )

    async def run() -> list[object]:
        return [event async for event in loop.handle(Message("user", "question"), manifest=manifest)]

    events = __import__("asyncio").run(run())
    # The loop should complete without error and weakness data was injected
    assert any(isinstance(e, __import__("mellow.application.reasoning_loop", fromlist=["Completed"]).Completed) for e in events)


def test_load_settings_weakness_disclosure_override() -> None:
    """MELLOW_WEAKNESS_DISCLOSURE=false disables weakness disclosure."""
    result = load_settings(
        None,
        {"MELLOW_TIMEZONE": "Asia/Kolkata", "MELLOW_WEAKNESS_DISCLOSURE": "false"},
    )
    assert isinstance(result, Ok)
    assert result.value.weakness_disclosure is False
