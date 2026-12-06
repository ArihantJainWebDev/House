"""Unit tests for the scripted ChatModel fake (task 2.2)."""

from __future__ import annotations

import asyncio

import pytest

from mellow.adapters.provider_fake import (
    ScriptedChatModel,
    ScriptExhausted,
    error_script,
    text_reply,
    text_then_error,
    tool_call_reply,
    truncated_reply,
)
from mellow.domain.providers.errors import ProviderErrorCode, is_retryable
from mellow.ports.chat_model import (
    ChatModel,
    Completed,
    ErrorEvent,
    Message,
    ModelEvent,
    ModelRequest,
    ModelTask,
    TextDelta,
    ToolCallEvent,
    ToolSpec,
    UsageReport,
    is_terminal,
)


def _request(text: str = "hi") -> ModelRequest:
    return ModelRequest(task=ModelTask.CHAT, messages=(Message("user", text),))


async def _collect(model: ScriptedChatModel, request: ModelRequest | None = None) -> list[ModelEvent]:
    return [e async for e in model.stream(request or _request())]


def _run(model: ScriptedChatModel, request: ModelRequest | None = None) -> list[ModelEvent]:
    return asyncio.run(_collect(model, request))


def test_satisfies_port_and_identity() -> None:
    model: ChatModel = ScriptedChatModel()
    assert model.provider == "local"
    assert model.model == "scripted"
    other = ScriptedChatModel(provider="groq", model="m1")
    assert (other.provider, other.model) == ("groq", "m1")


def test_normal_stream_order_and_content() -> None:
    events = _run(ScriptedChatModel([text_reply("Hel", "lo")]))
    assert events == [TextDelta("Hel"), TextDelta("lo"), Completed("stop")]


def test_usage_comes_before_completed() -> None:
    usage = UsageReport(prompt_tokens=3, completion_tokens=2, total_tokens=5)
    events = _run(ScriptedChatModel([text_reply("a", usage=usage, finish_reason="length")]))
    assert events == [TextDelta("a"), usage, Completed("length")]
    assert is_terminal(events[-1]) and not any(is_terminal(e) for e in events[:-1])


def test_truncated_stream_has_no_terminal_event() -> None:
    events = _run(ScriptedChatModel([truncated_reply("par", "tial")]))
    assert events == [TextDelta("par"), TextDelta("tial")]
    assert not any(isinstance(e, Completed | ErrorEvent) for e in events)


def test_single_tool_call_round() -> None:
    events = _run(ScriptedChatModel([tool_call_reply("c1", "lookup", '{"q": 1}')]))
    assert events == [ToolCallEvent("c1", "lookup", '{"q": 1}'), Completed("tool_calls")]


def test_two_tool_rounds_consume_scripts_in_order() -> None:
    model = ScriptedChatModel(
        [
            tool_call_reply("c1", "a", "{}"),
            tool_call_reply("c2", "b", "{}"),
            text_reply("done"),
        ]
    )
    assert _run(model)[0] == ToolCallEvent("c1", "a", "{}")
    assert _run(model)[0] == ToolCallEvent("c2", "b", "{}")
    assert _run(model) == [TextDelta("done"), Completed("stop")]
    assert model.remaining_scripts == 0


@pytest.mark.parametrize(
    "code", [ProviderErrorCode.RATE_LIMITED, ProviderErrorCode.TIMEOUT, ProviderErrorCode.AUTH]
)
def test_error_script_retryable_comes_from_table(code: ProviderErrorCode) -> None:
    events = _run(ScriptedChatModel([error_script(code, "groq", "m")]))
    assert len(events) == 1
    event = events[0]
    assert isinstance(event, ErrorEvent)
    assert event.code == code.value
    assert event.retryable is is_retryable(code)


def test_retryable_and_fatal_examples() -> None:
    retry = error_script(ProviderErrorCode.SERVER_ERROR, "groq", "m")[0]
    fatal = error_script(ProviderErrorCode.INVALID_REQUEST, "groq", "m")[0]
    assert isinstance(retry, ErrorEvent) and retry.retryable is True
    assert isinstance(fatal, ErrorEvent) and fatal.retryable is False


def test_mid_stream_error_after_text() -> None:
    script = text_then_error(["a", "b"], ProviderErrorCode.CONNECTION, "nvidia", "m")
    events = _run(ScriptedChatModel([script]))
    assert events[:2] == [TextDelta("a"), TextDelta("b")]
    assert isinstance(events[2], ErrorEvent) and events[2].retryable is True
    assert len(events) == 3


def test_script_exhaustion_raises() -> None:
    model = ScriptedChatModel([text_reply("x")])
    _run(model)
    with pytest.raises(ScriptExhausted):
        model.stream(_request())


def test_queue_appends() -> None:
    model = ScriptedChatModel()
    model.queue(text_reply("q"))
    assert _run(model) == [TextDelta("q"), Completed("stop")]


def test_requests_are_recorded_as_snapshots() -> None:
    model = ScriptedChatModel([text_reply("1"), text_reply("2")])
    tool = ToolSpec("t", "desc", {"type": "object"})
    first = ModelRequest(
        task=ModelTask.EVALUATION, messages=(Message("user", "one"),), tools=(tool,)
    )
    _run(model, first)
    _run(model, _request("two"))
    assert [r.messages[0].content for r in model.requests] == ["one", "two"]
    assert model.requests[0].task is ModelTask.EVALUATION
    assert model.requests[0].tools[0].name == "t"
    tool.parameters["mutated"] = True  # type: ignore[index]
    assert "mutated" not in model.requests[0].tools[0].parameters


def test_early_close_is_recorded_and_releases() -> None:
    model = ScriptedChatModel([text_reply("a", "b", "c")])

    async def go() -> list[ModelEvent]:
        stream = model.stream(_request())
        got = [await anext(stream)]
        await stream.aclose()  # type: ignore[attr-defined]
        return got

    assert asyncio.run(go()) == [TextDelta("a")]
    assert model.cancelled_streams == 1
    assert model.completed_streams == 0


def test_full_consumption_is_not_counted_as_cancelled() -> None:
    model = ScriptedChatModel([text_reply("a")])
    _run(model)
    assert (model.cancelled_streams, model.completed_streams) == (0, 1)


def test_cancellation_propagates() -> None:
    model = ScriptedChatModel([text_reply(*("x" for _ in range(50)))])

    async def consume() -> None:
        stream = model.stream(_request())
        try:
            async for _ in stream:
                await asyncio.sleep(10)  # never reached on time; cancelled here
        finally:
            await stream.aclose()  # type: ignore[attr-defined]

    async def go() -> None:
        task = asyncio.create_task(consume())
        for _ in range(5):
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(go())
    assert model.cancelled_streams == 1


def test_cancellation_inside_generator_is_not_swallowed() -> None:
    model = ScriptedChatModel([text_reply("a", "b", "c")])

    async def consume() -> None:
        async for _ in model.stream(_request()):
            pass

    async def go() -> None:
        task = asyncio.create_task(consume())
        await asyncio.sleep(0)  # consumer now awaits the generator's sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(go())
    assert model.cancelled_streams == 1


def test_instances_do_not_share_state() -> None:
    a = ScriptedChatModel([text_reply("a")])
    b = ScriptedChatModel()
    _run(a)
    assert b.requests == () and b.remaining_scripts == 0
    with pytest.raises(ScriptExhausted):
        b.stream(_request())
    assert len(a.requests) == 1


def test_determinism_same_script_twice() -> None:
    script = text_reply("x", "y", usage=UsageReport(1, 2, 3))
    assert _run(ScriptedChatModel([script])) == _run(ScriptedChatModel([script]))
    twice = ScriptedChatModel([script, script])
    assert _run(twice) == _run(twice)


def test_repeat_last_replays_script_for_later_requests() -> None:
    model = ScriptedChatModel([text_reply("demo")], repeat_last=True)
    assert _run(model) == [TextDelta("demo"), Completed("stop")]
    assert _run(model) == [TextDelta("demo"), Completed("stop")]
    assert _run(model) == [TextDelta("demo"), Completed("stop")]
    assert len(model.requests) == 3
    assert model.remaining_scripts == 0
