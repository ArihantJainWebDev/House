"""Integration tests for M03 self-explanation end-to-end."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from mellow.adapters.provider_fake import ScriptedChatModel, text_reply
from mellow.adapters.sqlite_build_store import SqliteBuildStore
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


def test_settings_load_with_m03_defaults() -> None:
    result = load_settings(None, {"MELLOW_TIMEZONE": "Asia/Kolkata"})
    assert isinstance(result, Ok)
    settings = result.value
    assert settings.self_awareness_announcements is True
    assert settings.self_context_budget == 512
    assert settings.weakness_disclosure is True
    assert settings.feedback_payload_limit == 500
    assert settings.derivation_rules == ("preference_value", "retrieval_rank_weight", "tool_selection_rule")
    assert settings.learned_change_gate_policy == "reject_on_any_group_below_baseline"


def test_self_explanation_end_to_end(tmp_path) -> None:
    """Store a trace with a tool call, then explain it through the reasoning loop."""
    clock = FixedClock()
    store = _open_trace_store(tmp_path, clock)
    build_store = SqliteBuildStore(store.connection)
    service = SelfModelService(build_store, trace_store=store)

    trace_id = "deadbeef000000000000000000000010"

    from mellow.domain.trace.events import EventKind, make_event

    events = [
        make_event(trace_id, 1, clock.now_utc(), EventKind.INPUT_RECEIVED, {"chars": 12, "channel": "chat"}),
        make_event(
            trace_id, 2, clock.now_utc(), EventKind.CONTEXT_ASSEMBLED,
            {"messages": 2, "tools_offered": ["capability_status", "memory_inspect"], "approx_tokens": 280, "budget_tokens": 4096, "manifest_included": True},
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

    # Explain the trace
    result = service.explain(trace_id)
    assert isinstance(result, Ok)
    explanation = result.value
    assert explanation.trace_unavailable is False
    assert explanation.model_used == "groq/openai/gpt-oss-120b"
    assert explanation.finish_reason == "stop"
    assert explanation.context.messages == 2
    assert len(explanation.tool_calls) == 1
    assert explanation.tool_calls[0].tool == "memory_inspect"
    assert explanation.tool_calls[0].status == "ok"
    assert explanation.usage.total_tokens == 279

    # Explain an unknown trace -> trace_unavailable
    result = service.explain("00000000000000000000000000000099")
    assert isinstance(result, Ok)
    assert result.value.trace_unavailable is True


def test_load_settings_m03_environment_overrides() -> None:
    result = load_settings(
        None,
        {
            "MELLOW_TIMEZONE": "Asia/Kolkata",
            "MELLOW_ANNOUNCEMENTS": "false",
            "MELLOW_SELF_CONTEXT_BUDGET": "256",
            "MELLOW_WEAKNESS_DISCLOSURE": "false",
            "MELLOW_FEEDBACK_PAYLOAD_LIMIT": "1000",
            "MELLOW_DERIVATION_RULES": "preference_value",
            "MELLOW_LEARNED_CHANGE_GATE_POLICY": "warn_only",
        },
    )
    assert isinstance(result, Ok)
    settings = result.value
    assert settings.self_awareness_announcements is False
    assert settings.self_context_budget == 256
    assert settings.weakness_disclosure is False
    assert settings.feedback_payload_limit == 1000
    assert settings.derivation_rules == ("preference_value",)
    assert settings.learned_change_gate_policy == "warn_only"
