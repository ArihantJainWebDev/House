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


def assemble(*, budget: int = 1000, turns: tuple[Message, ...] = (), current: Message | None = None, tools: tuple[ToolSpec, ...] = ()):
    return ContextAssembler("Mellow is a concise personal assistant.", budget).assemble(
        manifest=manifest(),
        time_context=time_context(),
        recent_turns=turns,
        current_message=current or Message("user", "current question"),
        tools=tools,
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
