"""Thin terminal renderer for the authenticated chat client.

The chat interface deliberately knows nothing about Mellow's application or
provider layers.  A launcher supplies a client implementing :class:`ChatClient`.
"""
from __future__ import annotations

import argparse
import asyncio
import inspect
import json
import os
from collections.abc import AsyncIterator, Callable, Mapping
from typing import Any, Protocol

import httpx


class ChatClient(Protocol):
    """Small client boundary consumed by the chat terminal."""

    def stream(self, message: str, trace_filter: str | None = None) -> AsyncIterator[Mapping[str, Any]]: ...

    def get_manifest(self) -> Any: ...

    def get_health(self) -> Any: ...

    def cancel(self) -> Any: ...

    def close(self) -> Any: ...


class HttpChatClient:
    def __init__(self, base_url: str, token: str) -> None:
        self._base_url = base_url.rstrip("/") + "/"
        self._client = httpx.AsyncClient(base_url=self._base_url, headers={"Authorization": f"Bearer {token}"}, trust_env=False)

    async def stream(self, message: str, trace_filter: str | None = None) -> AsyncIterator[Mapping[str, Any]]:
        del trace_filter
        async with self._client.stream("POST", "chat", json={"message": message}) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if line:
                    yield json.loads(line)

    async def get_manifest(self) -> Mapping[str, Any]:
        response = await self._client.get("manifest")
        response.raise_for_status()
        return response.json()

    async def get_health(self) -> Mapping[str, Any]:
        response = await self._client.get("health")
        response.raise_for_status()
        return response.json()

    async def cancel(self) -> None:
        return None

    async def close(self) -> None:
        await self._client.aclose()


Output = Callable[..., Any]
Input = Callable[[str], str]


def _write(output: Output, text: str = "", *, end: str = "\n") -> None:
    """Call print-like outputs while allowing simple one-argument test sinks."""
    try:
        output(text, end=end, flush=True)
    except TypeError:
        output(text + end)


def _value(value: Any, *names: str, default: Any = "") -> Any:
    if isinstance(value, Mapping):
        for name in names:
            if name in value:
                return value[name]
        return default
    for name in names:
        if hasattr(value, name):
            return getattr(value, name)
    return default


def _items(value: Any, *names: str) -> tuple[Any, ...]:
    found = _value(value, *names, default=())
    if isinstance(found, Mapping):
        return tuple(found.items())
    if isinstance(found, (str, bytes)):
        return ()
    try:
        return tuple(found)
    except TypeError:
        return ()


def _run_result(value: Any) -> Any:
    """Resolve either a synchronous query result or an awaitable query."""
    if inspect.isawaitable(value):
        return asyncio.run(value)
    return value


async def _render_capabilities(client: ChatClient, output: Output) -> None:
    try:
        manifest = client.get_manifest()
        if inspect.isawaitable(manifest):
            manifest = await manifest
    except Exception:
        _write(output, "Capabilities unavailable.")
        return
    capabilities = _items(manifest, "capabilities", "entries", "items")
    _write(output, "Capabilities:")
    for item in capabilities:
        if isinstance(item, tuple) and len(item) == 2:
            item = item[1]
        name = _value(item, "id", "name", default="unknown")
        status = _value(item, "availability", "status", "kind", default="unknown")
        reason = _value(item, "reason", default=None)
        status_text = getattr(status, "value", status)
        line = f"- {name}: {status_text}"
        if reason:
            line += f" ({reason})"
        _write(output, line)


async def _render_health(client: ChatClient, output: Output) -> None:
    try:
        report = client.get_health()
        if inspect.isawaitable(report):
            report = await report
    except Exception:
        _write(output, "Health unavailable.")
        return
    components = _items(report, "components", "statuses", "health")
    _write(output, "Health:")
    for item in components:
        if isinstance(item, tuple) and len(item) == 2:
            item = item[1]
        name = _value(item, "component", "name", "id", default="unknown")
        status = _value(item, "status", "kind", "availability", default="unknown")
        reason = _value(item, "reason", default=None)
        status_text = getattr(status, "value", status)
        line = f"- {name}: {status_text}"
        if reason:
            line += f" ({reason})"
        _write(output, line)


def _render_event(event: Mapping[str, Any], output: Output) -> str | None:
    """Render one safe wire event and return its terminal kind, if any."""
    kind = str(event.get("kind", "unknown"))
    if kind in {"text.delta", "text_delta"}:
        _write(output, str(event.get("text", "")), end="")
        return None
    if kind in {"tool.started", "tool_started"}:
        _write(output, f"[tool] {event.get('name', 'unknown')} started")
        return None
    if kind in {"tool.finished", "tool_finished"}:
        status = event.get("status", "unknown")
        _write(output, f"[tool] {event.get('name', 'unknown')} {status}")
        return None
    if kind == "completed":
        _write(output, f"\n[completed: {event.get('finish_reason', 'stop')}]" )
        return kind
    if kind in {"incomplete", "reply.incomplete"}:
        _write(output, f"\n[incomplete: {event.get('reason', 'truncated')}]" )
        return kind
    if kind in {"failed", "error"}:
        code = str(event.get("code", "provider_unavailable"))
        message = event.get("message", event.get("safe_message", "The request failed."))
        _write(output, f"\n[failed: {code}] {message}")
        return kind
    if kind in {"cancelled", "canceled"}:
        _write(output, f"\n[cancelled: {event.get('reason', 'cancelled')}]" )
        return kind
    return None


async def _cancel(client: ChatClient) -> None:
    cancel = getattr(client, "cancel", None)
    if cancel is not None:
        result = cancel()
        if inspect.isawaitable(result):
            await result


async def _consume(client: ChatClient, message: str, output: Output, trace_filter: str | None) -> None:
    stream = client.stream(message, trace_filter=trace_filter)
    try:
        async for event in stream:
            _render_event(event, output)
    except (asyncio.CancelledError, KeyboardInterrupt):
        await _cancel(client)
        _write(output, "\n[cancelled]")
    finally:
        close = getattr(stream, "aclose", None)
        if close is not None:
            await close()


class ChatCli:
    """State-free renderer wrapper that keeps client wiring injectable."""

    def __init__(
        self,
        client: ChatClient,
        input_fn: Input = input,
        output: Output = print,
        *,
        prompt: str = "> ",
        trace_filter: str | None = None,
    ) -> None:
        self.client = client
        self.input_fn = input_fn
        self.output = output
        self.prompt = prompt
        self.trace_filter = trace_filter

    def run(self) -> None:
        """Run all requests on one event loop so async clients stay reusable."""
        runner = asyncio.Runner()
        try:
            while True:
                try:
                    message = self.input_fn(self.prompt)
                except (EOFError, KeyboardInterrupt):
                    _write(self.output, "")
                    return
                message = message.strip()
                if not message:
                    continue
                if message == "/capabilities":
                    runner.run(_render_capabilities(self.client, self.output))
                    continue
                if message == "/health":
                    runner.run(_render_health(self.client, self.output))
                    continue
                if message.startswith("/"):
                    _write(self.output, "Unknown command.")
                    continue
                try:
                    runner.run(_consume(self.client, message, self.output, self.trace_filter))
                except (KeyboardInterrupt, asyncio.CancelledError):
                    try:
                        runner.run(_cancel(self.client))
                    except Exception:
                        pass
                    _write(self.output, "\n[cancelled]")
                except Exception:
                    # Unexpected client/API failures are bugs or transport
                    # failures, not evidence that the provider is unavailable.
                    # Keep the terminal usable while exposing the safe
                    # internal-error classification to the demo user.
                    _write(self.output, "\n[failed: internal_error] The request could not be completed.")
        finally:
            close = getattr(self.client, "close", None)
            if close is not None:
                try:
                    result = close()
                    if inspect.isawaitable(result):
                        runner.run(result)
                except Exception:
                    pass
            runner.close()


def run_chat(
    client: ChatClient,
    input_fn: Input = input,
    output: Output = print,
    *,
    prompt: str = "> ",
    trace_filter: str | None = None,
) -> None:
    ChatCli(client, input_fn, output, prompt=prompt, trace_filter=trace_filter).run()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mellow-chat")
    parser.add_argument("--url", default=None)
    parser.add_argument("--token", default=None)
    args = parser.parse_args(argv)
    base_url = args.url or os.environ.get("MELLOW_API_URL")
    token = args.token or os.environ.get("MELLOW_LAUNCH_TOKEN")
    if not base_url or not token:
        _write(print, "Chat client is not configured; use the Mellow launcher.")
        return 1
    _write(print, "Mellow Chat [scripted demo] — type a message (Ctrl+C or EOF to exit).") if os.environ.get("MELLOW_PROVIDER_MODE") == "scripted" else None
    run_chat(HttpChatClient(base_url, token))
    return 0


__all__ = ["ChatClient", "ChatCli", "HttpChatClient", "main", "run_chat"]



if __name__ == "__main__":
    raise SystemExit(main())
