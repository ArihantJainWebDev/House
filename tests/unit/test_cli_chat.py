from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Mapping
from pathlib import Path

from mellow.interfaces.cli_chat import run_chat


class FakeClient:
    def __init__(self, events_by_message: dict[str, list[Mapping[str, object]]]) -> None:
        self.events_by_message = events_by_message
        self.messages: list[str] = []
        self.cancelled = 0
        self.closed = 0
        self.manifest = {"capabilities": [{"id": "screen", "availability": "unavailable", "reason": "not_ready"}]}
        self.health = {"components": [{"component": "local", "status": "available", "reason": None}]}

    def stream(self, message: str, trace_filter: str | None = None) -> AsyncIterator[Mapping[str, object]]:
        self.messages.append(message)

        async def events() -> AsyncIterator[Mapping[str, object]]:
            for event in self.events_by_message.get(message, []):
                await asyncio.sleep(0)
                yield event

        return events()

    def get_manifest(self) -> Mapping[str, object]:
        return self.manifest

    def get_health(self) -> Mapping[str, object]:
        return self.health

    async def cancel(self) -> None:
        self.cancelled += 1

    def close(self) -> None:
        self.closed += 1


class Output:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def __call__(self, text: str = "", *, end: str = "\n", flush: bool = False) -> None:
        self.calls.append((text, end))

    @property
    def text(self) -> str:
        return "".join(text + end for text, end in self.calls)


def run(client: FakeClient, inputs: list[str | BaseException]) -> Output:
    output = Output()
    values = iter(inputs)

    def input_fn(prompt: str) -> str:
        value = next(values)
        if isinstance(value, BaseException):
            raise value
        return value

    run_chat(client, input_fn=input_fn, output=output)
    return output


def test_incremental_text_preserves_order_and_newline_only_at_completion() -> None:
    client = FakeClient({"hi": [{"kind": "text.delta", "text": "hel"}, {"kind": "text.delta", "text": "lo"}, {"kind": "completed", "finish_reason": "stop"}]})
    output = run(client, ["hi", EOFError()])
    assert output.text.index("hel") < output.text.index("lo")
    assert output.calls[0:2] == [("hel", ""), ("lo", "")]
    assert "\n[completed: stop]" in output.text


def test_failure_and_incomplete_leave_loop_ready_for_second_input() -> None:
    client = FakeClient({
        "bad": [{"kind": "failed", "code": "provider_unavailable", "message": "No provider is available."}],
        "partial": [{"kind": "text.delta", "text": "part"}, {"kind": "incomplete", "reason": "truncated"}],
        "ok": [{"kind": "text.delta", "text": "ok"}, {"kind": "completed", "finish_reason": "stop"}],
    })
    output = run(client, ["bad", "partial", "ok", EOFError()])
    assert client.messages == ["bad", "partial", "ok"]
    assert "[failed: provider_unavailable]" in output.text
    assert "[incomplete: truncated]" in output.text
    assert "ok" in output.text


def test_eof_and_ctrl_c_exit_cleanly() -> None:
    client = FakeClient({})
    assert run(client, [EOFError()]).text == "\n"
    assert run(client, [KeyboardInterrupt()]).text == "\n"


def test_capabilities_health_and_unknown_commands() -> None:
    client = FakeClient({})
    output = run(client, ["/capabilities", "/health", "/nope", EOFError()])
    assert "screen: unavailable (not_ready)" in output.text
    assert "local: available" in output.text
    assert "Unknown command." in output.text


def test_tool_rendering_does_not_print_arguments_or_body() -> None:
    client = FakeClient({"tools": [
        {"kind": "tool.started", "name": "status", "call_id": "x", "arguments": "SECRET_ARG"},
        {"kind": "tool.finished", "name": "status", "status": "ok", "body": "SECRET_BODY"},
        {"kind": "completed", "finish_reason": "stop"},
    ]})
    output = run(client, ["tools", EOFError()])
    assert "[tool] status started" in output.text
    assert "status ok" in output.text
    assert "SECRET_ARG" not in output.text and "SECRET_BODY" not in output.text


def test_cancellation_calls_client_and_returns_to_input() -> None:
    class CancellingClient(FakeClient):
        def stream(self, message: str, trace_filter: str | None = None) -> AsyncIterator[Mapping[str, object]]:
            if message != "cancel":
                return super().stream(message, trace_filter)
            self.messages.append(message)

            async def events() -> AsyncIterator[Mapping[str, object]]:
                yield {"kind": "text.delta", "text": "before"}
                raise asyncio.CancelledError

            return events()

    client = CancellingClient({})
    output = run(client, ["cancel", "next", EOFError()])
    assert client.cancelled == 1
    assert client.messages == ["cancel", "next"]
    assert "[cancelled]" in output.text


def test_plain_output_and_source_are_interface_only() -> None:
    client = FakeClient({"x": [{"kind": "completed", "finish_reason": "stop"}]})
    output = run(client, ["x", EOFError()])
    source = Path(__file__).parents[2].joinpath("src/mellow/interfaces/cli_chat.py").read_text(encoding="utf-8")
    assert "rich" not in source.lower()
    assert all(token not in source for token in ("ReasoningLoop", "ProviderLayer", "ToolRegistry", "Settings"))
    assert "[completed: stop]" in output.text


def test_unexpected_client_failure_is_rendered_as_internal_error() -> None:
    class BrokenClient(FakeClient):
        def stream(self, message: str, trace_filter: str | None = None) -> AsyncIterator[Mapping[str, object]]:
            raise RuntimeError("unexpected test failure")

    output = run(BrokenClient({}), ["broken", EOFError()])
    assert "[failed: internal_error] The request could not be completed." in output.text
    assert "provider_unavailable" not in output.text
