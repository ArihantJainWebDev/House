"""Unit tests for M03 self-explanation: trace replay and explanation assembly."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from mellow.adapters.sqlite_build_store import SqliteBuildStore
from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.adapters.system_clock import SystemClock
from mellow.domain.self_model.service import SelfModelService, _build_explanation
from mellow.domain.trace.events import (
    EventKind,
    make_event,
)
from mellow.domain.trace.replay import Replay
from mellow.domain.trace.store import TraceId
from mellow.learning.types import (
    ContextSummary,
    SelfExplanation,
    SensitivitySummary,
    ToolCallSummary,
    UsageSummary,
)
from mellow.shared.types import Err, Ok


def _open_trace_store(tmp_path, clock):
    result = SqliteTraceStore.open(tmp_path / "trace.sqlite3", clock)
    assert isinstance(result, Ok)
    return result.value


def _make_event(store, trace_id, seq, kind, data, clock):
    event = make_event(trace_id, seq, clock.now_utc(), kind, data)
    assert isinstance(event, Ok)
    result = store.append(event.value)
    assert isinstance(result, Ok)


class TestSelfExplanationTypes:
    def test_self_explanation_requires_trace_id(self) -> None:
        # Empty trace_id is only valid when trace is unavailable.
        with pytest.raises(ValueError):
            SelfExplanation(
                trace_id="",
                trace_unavailable=False,
                model_used=None,
                finish_reason=None,
                tool_calls=(),
                context=ContextSummary(messages=0, tools_offered=(), approx_tokens=None, budget_tokens=None),
                usage=UsageSummary(prompt_tokens=None, completion_tokens=None, total_tokens=None),
                sensitivity=(),
            )

    def test_trace_unavailable_explanation(self) -> None:
        explanation = SelfExplanation(
            trace_id="abc123",
            trace_unavailable=True,
            model_used=None,
            finish_reason=None,
            tool_calls=(),
            context=ContextSummary(messages=0, tools_offered=(), approx_tokens=None, budget_tokens=None),
            usage=UsageSummary(prompt_tokens=None, completion_tokens=None, total_tokens=None),
            sensitivity=(),
        )
        assert explanation.trace_unavailable is True
        assert explanation.model_used is None

    def test_tool_call_summary(self) -> None:
        call = ToolCallSummary(tool="memory_inspect", call_id="call-1", status="ok")
        assert call.tool == "memory_inspect"
        assert call.status == "ok"
        assert call.error_code is None

    def test_context_summary_defaults(self) -> None:
        context = ContextSummary(messages=4, tools_offered=("tool_a",), approx_tokens=300, budget_tokens=4096)
        assert context.messages == 4
        assert context.tools_offered == ("tool_a",)


class TestBuildExplanation:
    def test_empty_trace_is_unavailable(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        trace_id = TraceId("deadbeef000000000000000000000001")
        replay = Replay(
            trace_id=trace_id, events=(), first_seq=0, last_seq=0,
            is_contiguous=True, gaps=(), has_terminal=False, kinds=(),
        )
        result = _build_explanation(str(trace_id), replay)
        assert isinstance(result, SelfExplanation)
        assert result.trace_unavailable is True

    def test_model_call_and_tool_results_extracted(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        trace_id = TraceId("deadbeef000000000000000000000002")

        events = [
            make_event(trace_id, 1, clock.now_utc(), EventKind.INPUT_RECEIVED, {"chars": 10, "channel": "chat"}),
            make_event(
                trace_id, 2, clock.now_utc(), EventKind.CONTEXT_ASSEMBLED,
                {"messages": 4, "tools_offered": ["capability_status", "memory_inspect"], "approx_tokens": 350, "budget_tokens": 4096, "manifest_included": True},
            ),
            make_event(
                trace_id, 3, clock.now_utc(), EventKind.MODEL_CALL,
                {"task": "chat", "provider": "groq", "model": "openai/gpt-oss-120b", "fallback": False,
                 "outcome": "completed", "error_code": None, "retryable": False,
                 "latency_ms": 42.0, "first_event_ms": None,
                 "prompt_tokens": 200, "completion_tokens": 150, "total_tokens": 350,
                 "finish_reason": "stop"},
            ),
            make_event(
                trace_id, 4, clock.now_utc(), EventKind.TOOL_INVOKED,
                {"tool": "memory_inspect", "arguments": {}, "call_id": "call-abc"},
            ),
            make_event(
                trace_id, 5, clock.now_utc(), EventKind.TOOL_RESULT,
                {"tool": "memory_inspect", "call_id": "call-abc", "status": "ok", "duration_ms": 12.5, "error_code": None},
            ),
            make_event(
                trace_id, 6, clock.now_utc(), EventKind.REPLY_COMPLETED,
                {"finish_reason": "stop", "chars": 127, "chunks": 31},
            ),
        ]
        for event in events:
            assert isinstance(event, Ok)
            store.append(event.value)

        replay = _replay(store, trace_id)
        result = _build_explanation(str(trace_id), replay)
        assert result.trace_unavailable is False
        assert result.model_used == "groq/openai/gpt-oss-120b"
        assert result.finish_reason == "stop"
        assert result.context.messages == 4
        assert result.context.tools_offered == ("capability_status", "memory_inspect")
        assert result.context.approx_tokens == 350
        assert result.usage.prompt_tokens == 200
        assert result.usage.completion_tokens == 150
        assert result.usage.total_tokens == 350
        assert len(result.tool_calls) == 1
        assert result.tool_calls[0].tool == "memory_inspect"
        assert result.tool_calls[0].status == "ok"

    def test_tool_call_without_result_reported_unknown(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        trace_id = TraceId("deadbeef000000000000000000000003")

        events = [
            make_event(trace_id, 1, clock.now_utc(), EventKind.TOOL_INVOKED, {"tool": "memory_forget", "arguments": {}, "call_id": "call-xyz"}),
        ]
        for event in events:
            assert isinstance(event, Ok)
            store.append(event.value)

        replay = _replay(store, trace_id)
        result = _build_explanation(str(trace_id), replay)
        assert result.trace_unavailable is False
        assert len(result.tool_calls) == 1
        assert result.tool_calls[0].status == "unknown"

    def test_sensitivity_decisions_recorded(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        trace_id = TraceId("deadbeef000000000000000000000004")

        events = [
            make_event(
                trace_id, 1, clock.now_utc(), EventKind.MEMORY_SENSITIVITY,
                {"category": "credentials", "route": "local", "redacted": True},
            ),
        ]
        for event in events:
            assert isinstance(event, Ok)
            store.append(event.value)

        replay = _replay(store, trace_id)
        result = _build_explanation(str(trace_id), replay)
        assert result.trace_unavailable is False
        assert len(result.sensitivity) == 1
        assert result.sensitivity[0].category == "credentials"
        assert result.sensitivity[0].route == "local"
        assert result.sensitivity[0].redacted is True


def _replay(store, trace_id: TraceId):
    from mellow.domain.trace.replay import replay_trace

    result = replay_trace(store, trace_id)
    assert isinstance(result, Ok)
    return result.value


def _replay_with_events(store, trace_id: TraceId, events):
    from mellow.domain.trace.replay import Replay, replay_trace

    for event in events:
        store.append(event)
    result = replay_trace(store, trace_id)
    if isinstance(result, Err):
        # Empty trace store returns Err(TraceNotFound); synthesize an empty replay.
        return Replay(
            trace_id=trace_id, events=(), first_seq=0, last_seq=0,
            is_contiguous=True, gaps=(), has_terminal=False, kinds=(),
        )
    return result.value


class TestServiceExplain:
    def test_explain_latest_trace_unavailable_when_empty(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)
        service = SelfModelService(build_store, trace_store=store)

        result = service.explain()
        assert isinstance(result, Ok)
        explanation = result.value
        assert explanation.trace_unavailable is True
        assert explanation.model_used is None

    def test_explain_specific_trace_id(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)
        service = SelfModelService(build_store, trace_store=store)

        trace_id = TraceId("deadbeef000000000000000000000005")
        event = make_event(trace_id, 1, clock.now_utc(), EventKind.INPUT_RECEIVED, {"chars": 5, "channel": "chat"})
        assert isinstance(event, Ok)
        append_result = store.append(event.value)
        assert isinstance(append_result, Ok)

        result = service.explain(str(trace_id))
        assert isinstance(result, Ok)
        explanation = result.value
        assert explanation.trace_unavailable is False
        assert explanation.trace_id == str(trace_id)

    def test_explain_unknown_trace_is_unavailable(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)
        service = SelfModelService(build_store, trace_store=store)

        result = service.explain("00000000000000000000000000000099")
        assert isinstance(result, Ok)
        explanation = result.value
        assert explanation.trace_unavailable is True

    def test_explain_degrades_without_trace_store(self, tmp_path) -> None:
        clock = SystemClock()
        store = _open_trace_store(tmp_path, clock)
        build_store = SqliteBuildStore(store.connection)
        service = SelfModelService(build_store, trace_store=None)

        result = service.explain()
        assert isinstance(result, Ok)
        explanation = result.value
        assert explanation.trace_unavailable is True
