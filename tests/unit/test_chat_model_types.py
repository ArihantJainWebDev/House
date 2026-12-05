import asyncio
import dataclasses
from collections.abc import AsyncIterator

import pytest

from mellow.ports.chat_model import (
    CallOptions,
    ChatModel,
    Completed,
    ErrorEvent,
    Message,
    ModelEvent,
    ModelRequest,
    ModelTask,
    ProviderName,
    TextDelta,
    ToolCall,
    ToolCallEvent,
    ToolSpec,
    UsageReport,
    is_terminal,
)


class FakeModel:
    """Structurally satisfies ChatModel with an async generator ``stream``."""

    provider: ProviderName = "local"
    model: str = "fake-1"

    async def stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]:
        yield TextDelta("hi")
        yield Completed("stop")


async def _collect(model: ChatModel, request: ModelRequest) -> list[ModelEvent]:
    return [event async for event in model.stream(request)]


def test_fake_satisfies_protocol_and_streams_events() -> None:
    request = ModelRequest(ModelTask.CHAT, (Message("user", "hello"),))
    events = asyncio.run(_collect(FakeModel(), request))
    assert events == [TextDelta("hi"), Completed("stop")]


def test_model_task_members() -> None:
    assert {task.value for task in ModelTask} == {"chat", "evaluation"}
    assert ModelTask("chat") is ModelTask.CHAT


def test_call_options_defaults() -> None:
    options = CallOptions()
    assert options.temperature is None
    assert options.max_tokens is None
    assert options.timeout_seconds == 60.0


def test_request_defaults() -> None:
    request = ModelRequest(ModelTask.EVALUATION, ())
    assert request.tools == ()
    assert request.options == CallOptions()


@pytest.mark.parametrize(
    "value",
    [
        ToolCall("c1", "t", "{}"),
        Message("user", "x"),
        ToolSpec("t", "d", {}),
        CallOptions(),
        ModelRequest(ModelTask.CHAT, ()),
        TextDelta("x"),
        ToolCallEvent("c1", "t", "{}"),
        UsageReport(),
        Completed("stop"),
        ErrorEvent("timeout", "timed out", True),
    ],
)
def test_types_are_frozen(value: object) -> None:
    field_name = dataclasses.fields(value)[0].name  # type: ignore[arg-type]
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(value, field_name, None)


def test_event_variants_are_distinguishable() -> None:
    events: list[ModelEvent] = [
        TextDelta("a"),
        ToolCallEvent("c1", "t", '{"x": 1}'),
        UsageReport(1, 2, 3),
        Completed("stop"),
        ErrorEvent("rate_limited", "slow down", True),
    ]
    assert len({type(e) for e in events}) == 5
    assert [is_terminal(e) for e in events] == [False, False, False, True, True]
    assert ToolCallEvent("c", "t", "{}") != TextDelta("{}")


def test_usage_report_unknown_values_are_none() -> None:
    usage = UsageReport(prompt_tokens=5)
    assert usage.completion_tokens is None
    assert usage.total_tokens is None


def test_error_event_has_only_safe_fields() -> None:
    assert [f.name for f in dataclasses.fields(ErrorEvent)] == ["code", "safe_message", "retryable"]
    error = ErrorEvent("auth", "provider rejected credentials", False)
    # Assigning a name that is not a field is rejected, but the exception type
    # depends on the Python version: CPython <= 3.12 raises TypeError from the
    # generated __setattr__ of a frozen+slots dataclass, 3.13+ raises
    # AttributeError. The invariant is that the attribute is never set.
    with pytest.raises((AttributeError, TypeError)):
        error.body = "raw"  # type: ignore[attr-defined]
    assert not hasattr(error, "body")
    assert not hasattr(error, "__dict__")


def test_assistant_message_carries_tool_calls() -> None:
    call = ToolCall("c1", "get_time", "{}")
    message = Message("assistant", "", tool_calls=(call,))
    assert message.tool_calls == (call,)
    assert Message("user", "x").tool_calls == ()
