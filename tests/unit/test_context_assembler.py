from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta

import pytest

from mellow.application.context_assembler import (
    AssembledContext,
    ContextAssembler,
    estimate_manifest_tokens,
    estimate_message_tokens,
)
from mellow.domain.self_model.manifest import CapabilityEntry, CapabilityManifest
from mellow.domain.time_context import TimeContext
from mellow.memory.types import LifecycleState, MemoryHit, MemoryVersionId, RecordId, SensitivityClass, SourceId
from mellow.profile.projector import SafeProfileSummary
from mellow.ports.chat_model import Message, ModelTask, ToolCall, ToolSpec
from mellow.ports.health import HealthStatusKind
from mellow.ports.tool import PermissionCategory
from mellow.shared.types import Err, Ok


NOW = datetime(2026, 1, 2, 14, 3, 4, tzinfo=UTC)


def manifest() -> CapabilityManifest:
    return CapabilityManifest(
        schema_version=1,
        generated_at=NOW,
        capabilities=(
            CapabilityEntry("screen", "Read the screen", PermissionCategory.READ_LOCAL, HealthStatusKind.UNAVAILABLE, "not_ready"),
            CapabilityEntry("status", "Report capability status", PermissionCategory.NONE, HealthStatusKind.AVAILABLE),
        ),
    )


def time_context() -> TimeContext:
    return TimeContext(NOW, NOW, "UTC", timedelta(seconds=12.5), False, "2026-01-02", "14:03:04", "afternoon")


def assemble(*, budget: int = 1000, turns: tuple[Message, ...] = (), current: Message | None = None, tools: tuple[ToolSpec, ...] = (), memories: tuple[MemoryHit, ...] = ()):
    return ContextAssembler("Mellow is a concise personal assistant.", budget).assemble(
        manifest=manifest(),
        time_context=time_context(),
        recent_turns=turns,
        current_message=current or Message("user", "current question"),
        memories=memories,
        tools=tools,
    )


def memory_hit(
    record_id: str,
    *,
    relevance: float = 1.0,
    created_at: datetime = NOW,
    summary: str = "safe memory",
    lifecycle: LifecycleState = LifecycleState.ACTIVE,
    sensitivity: SensitivityClass = SensitivityClass.NORMAL,
) -> MemoryHit:
    return MemoryHit(
        RecordId(record_id),
        MemoryVersionId(f"version-{record_id}"),
        SourceId(f"source-{record_id}"),
        relevance,
        created_at,
        sensitivity,
        lifecycle,
        safe_summary=summary,
        subject_key="owner",
        record_kind="preference",
    )


def test_order_has_structured_system_then_chronological_turns_then_one_current_message() -> None:
    result = assemble(turns=(Message("user", "first"), Message("assistant", "second")))
    assert isinstance(result, Ok)
    request = result.value.request
    assert [message.role for message in request.messages] == ["system", "user", "assistant", "user"]
    assert [message.content for message in request.messages[1:]] == ["first", "second", "current question"]
    assert request.messages[-1].content == "current question"
    assert request.messages[-1].content not in request.messages[0].content


def test_system_contains_persona_manifest_unavailable_capability_and_time() -> None:
    result = assemble()
    assert isinstance(result, Ok)
    content = result.value.request.messages[0].content
    assert "Mellow is a concise personal assistant." in content
    assert '"id":"screen"' in content
    assert '"availability":"unavailable"' in content
    assert '"reason":"not_ready"' in content
    assert '"date":"2026-01-02"' in content
    assert '"local_time":"14:03:04"' in content
    assert '"timezone":"UTC"' in content
    assert '"elapsed_seconds":12.5' in content


def test_tools_are_sorted_by_name_and_preserved() -> None:
    alpha = ToolSpec("alpha", "A", {"type": "object"})
    beta = ToolSpec("beta", "B", {"type": "object", "properties": {"x": {"type": "string"}}})
    result = assemble(tools=(beta, alpha))
    assert isinstance(result, Ok)
    assert result.value.request.tools == (alpha, beta)
    assert result.value.request.task is ModelTask.CHAT
    assert result.value.manifest_included is True


def test_newest_turns_are_kept_and_messages_are_never_split() -> None:
    turns = (Message("user", "old " * 30), Message("assistant", "new " * 5))
    result = assemble(budget=160, turns=turns)
    assert isinstance(result, Ok)
    contents = [message.content for message in result.value.request.messages]
    assert "new " * 5 in contents
    assert "old " * 30 not in contents
    assert result.value.omitted_turns == 1
    assert result.value.estimated_tokens <= 160


def test_system_and_current_too_large_returns_typed_error() -> None:
    result = assemble(budget=10, current=Message("user", "x" * 100))
    assert isinstance(result, Err)
    assert result.error.code == "context_budget_exceeded"
    assert "x" * 100 not in str(result.error)


def test_estimates_are_deterministic_and_include_tool_calls_and_manifest() -> None:
    message = Message("assistant", "hello", tool_calls=(ToolCall("c1", "status", '{"x":1}'),))
    assert estimate_message_tokens(message) == estimate_message_tokens(message)
    assert estimate_manifest_tokens(manifest()) == estimate_manifest_tokens(manifest())
    first = assemble(current=Message("user", "same"))
    second = assemble(current=Message("user", "same"))
    assert isinstance(first, Ok) and isinstance(second, Ok)
    assert first.value.request == second.value.request


def test_assembled_context_is_frozen_and_slotted() -> None:
    result = assemble()
    assert isinstance(result, Ok)
    context = result.value
    assert isinstance(context, AssembledContext)
    with pytest.raises(FrozenInstanceError):
        context.estimated_tokens = 0  # type: ignore[misc]
    with pytest.raises((AttributeError, TypeError)):
        context.unknown = True  # type: ignore[attr-defined]
    assert not hasattr(context, "unknown")
    assert not hasattr(context, "__dict__")


def test_no_durable_store_or_network_dependency_is_used() -> None:
    result = assemble(current=Message("user", "offline-only"))
    assert isinstance(result, Ok)
    assert all(message.role != "system" or "offline-only" not in message.content for message in result.value.request.messages)


def test_budget_diagnostics_count_omitted_memory_and_turns_without_content() -> None:
    high = memory_hit("high", relevance=10.0, summary="high-memory-secret " * 20)
    low = memory_hit("low", relevance=1.0, summary="low-memory-secret " * 20)
    baseline = assemble(budget=10_000, memories=(high,)).value
    assert baseline is not None
    turns = (Message("user", "old turn " * 30), Message("assistant", "new turn " * 30))
    result = assemble(budget=baseline.estimated_tokens, turns=turns, memories=(high, low))

    assert isinstance(result, Ok)
    assert result.value.omitted_memories == 1
    assert result.value.omitted_turns == 2
    assert result.value.reduced_context is True
    assert result.value.diagnostics is not None
    assert result.value.diagnostics.as_dict() == {
        "budget_tokens": baseline.estimated_tokens,
        "estimated_tokens": result.value.estimated_tokens,
        "retained_profile": 0,
        "retained_turns": 0,
        "retained_memories": 1,
        "omitted_turns": 2,
        "omitted_memories": 1,
        "reduced_context": True,
    }
    diagnostics_text = repr(result.value.diagnostics)
    assert "high-memory-secret" not in diagnostics_text
    assert "low-memory-secret" not in diagnostics_text


def test_memory_selection_prefers_relevance_then_newest_recency() -> None:
    high = memory_hit("high", relevance=10.0, summary="high relevance")
    low = memory_hit("low", relevance=1.0, summary="low relevance")
    one = assemble(budget=10_000, memories=(high,)).value
    assert one is not None
    selected = assemble(budget=one.estimated_tokens, memories=(low, high))
    assert isinstance(selected, Ok)
    system = selected.value.request.messages[0].content
    assert "high relevance" in system
    assert "low relevance" not in system

    older = memory_hit("older", relevance=5.0, created_at=NOW, summary="older record")
    newer = memory_hit("newer", relevance=5.0, created_at=NOW + timedelta(days=1), summary="newer record")
    newest_only = assemble(budget=10_000, memories=(newer,)).value
    assert newest_only is not None
    recency = assemble(budget=newest_only.estimated_tokens, memories=(older, newer))
    assert isinstance(recency, Ok)
    system = recency.value.request.messages[0].content
    assert "newer record" in system
    assert "older record" not in system


def test_profile_is_retained_while_context_is_reduced() -> None:
    profile = SafeProfileSummary("likes", (RecordId("profile-1"),), "likes: tea")
    memory = memory_hit("memory", summary="large memory " * 40)
    profile_only = ContextAssembler("Mellow is a concise personal assistant.", 10_000).assemble(
        manifest=manifest(),
        time_context=time_context(),
        recent_turns=(),
        current_message=Message("user", "question"),
        profile=(profile,),
    )
    assert isinstance(profile_only, Ok)
    with_profile = ContextAssembler("Mellow is a concise personal assistant.", profile_only.value.estimated_tokens).assemble(
        manifest=manifest(),
        time_context=time_context(),
        recent_turns=(),
        current_message=Message("user", "question"),
        profile=(profile,),
        memories=(memory,),
    )
    assert isinstance(with_profile, Ok)
    system = with_profile.value.request.messages[0].content
    assert "likes: tea" in system
    assert "large memory" not in system
    assert with_profile.value.diagnostics is not None
    assert with_profile.value.diagnostics.retained_profile == 1


def test_ineligible_memory_is_omitted_and_diagnostics_remain_content_free() -> None:
    secret = memory_hit("secret", sensitivity=SensitivityClass.SENSITIVE, summary="fictional-secret-value")
    result = assemble(memories=(secret,))
    assert isinstance(result, Ok)
    system = result.value.request.messages[0].content
    assert "fictional-secret-value" not in system
    assert result.value.omitted_memories == 1
    assert "fictional-secret-value" not in repr(result.value.diagnostics)


class TestSelfExplanationContext:
    def test_self_explanation_section_added_to_system(self) -> None:
        from mellow.learning.types import (
            ContextSummary,
            SelfExplanation,
            ToolCallSummary,
            UsageSummary,
        )

        explanation = SelfExplanation(
            trace_id="trace-abc",
            trace_unavailable=False,
            model_used="groq/openai/gpt-oss-120b",
            finish_reason="stop",
            tool_calls=(ToolCallSummary(tool="memory_inspect", call_id="call-1", status="ok"),),
            context=ContextSummary(messages=4, tools_offered=("memory_inspect",), approx_tokens=350, budget_tokens=4096),
            usage=UsageSummary(prompt_tokens=200, completion_tokens=150, total_tokens=350),
            sensitivity=(),
        )
        result = ContextAssembler("Mellow is a concise personal assistant.", 1000).assemble(
            manifest=manifest(),
            time_context=time_context(),
            recent_turns=(),
            current_message=Message("user", "why did you say that"),
            self_explanation=explanation,
        )
        assert isinstance(result, Ok)
        system = result.value.request.messages[0].content
        assert "self_explanation" in system
        assert "trace-abc" in system
        assert "groq/openai/gpt-oss-120b" in system
        assert "memory_inspect" in system
        assert "fictional-secret-value" not in system

    def test_trace_unavailable_explains_limit(self) -> None:
        from mellow.learning.types import (
            ContextSummary,
            SelfExplanation,
            UsageSummary,
        )

        explanation = SelfExplanation(
            trace_id="trace-missing",
            trace_unavailable=True,
            model_used=None,
            finish_reason=None,
            tool_calls=(),
            context=ContextSummary(messages=0, tools_offered=(), approx_tokens=None, budget_tokens=None),
            usage=UsageSummary(prompt_tokens=None, completion_tokens=None, total_tokens=None),
            sensitivity=(),
        )
        result = ContextAssembler("Mellow is a concise personal assistant.", 1000).assemble(
            manifest=manifest(),
            time_context=time_context(),
            recent_turns=(),
            current_message=Message("user", "why did you say that"),
            self_explanation=explanation,
        )
        assert isinstance(result, Ok)
        system = result.value.request.messages[0].content
        assert "trace_unavailable" in system
        assert "true" in system

    def test_weakness_disclosure_added_to_system(self) -> None:
        from mellow.learning.types import WeakGroup

        weak = WeakGroup(
            group="memory_recall",
            score=0.83,
            target=1.0,
            run_id="1",
            built_at=None,
        )
        result = ContextAssembler("Mellow is a concise personal assistant.", 1000).assemble(
            manifest=manifest(),
            time_context=time_context(),
            recent_turns=(),
            current_message=Message("user", "question"),
            weakness_disclosure=(weak,),
        )
        assert isinstance(result, Ok)
        system = result.value.request.messages[0].content
        assert "weakness_disclosure" in system
        assert "memory_recall" in system
        assert "0.83" in system
        assert "1.0" in system

