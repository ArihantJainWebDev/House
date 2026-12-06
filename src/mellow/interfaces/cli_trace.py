"""Thin, privacy-preserving terminal renderer for the live trace client.

The trace terminal is deliberately a client of the authenticated API.  It does
not import the trace bus, store, provider layer, or application service.  The
client supplied by bootstrap owns the WebSocket and exposes only wire-shaped
mappings to this module.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import inspect
import json
import os
import secrets
from collections.abc import AsyncIterator, Callable, Mapping
from datetime import datetime
from typing import Any, Protocol
from urllib.parse import urlsplit


async def _stdlib_websocket_live(url: str, token: str) -> AsyncIterator[Mapping[str, Any]]:
    """Minimal loopback WebSocket reader used when the optional client is absent."""
    parts = urlsplit(url)
    if parts.scheme not in {"ws", "wss"} or parts.hostname is None:
        raise ValueError("trace URL must be ws or wss")
    port = parts.port or (443 if parts.scheme == "wss" else 80)
    ssl_context = True if parts.scheme == "wss" else None
    reader, writer = await asyncio.open_connection(parts.hostname, port, ssl=ssl_context)
    key = base64.b64encode(secrets.token_bytes(16)).decode("ascii")
    target = parts.path or "/"
    if parts.query:
        target += "?" + parts.query
    writer.write((
        f"GET {target} HTTP/1.1\r\nHost: {parts.hostname}:{port}\r\n"
        "Upgrade: websocket\r\nConnection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
        f"Authorization: Bearer {token}\r\n\r\n"
    ).encode("ascii"))
    await writer.drain()
    headers = await reader.readuntil(b"\r\n\r\n")
    if not headers.startswith(b"HTTP/1.1 101"):
        writer.close()
        await writer.wait_closed()
        raise ConnectionError("trace WebSocket handshake failed")

    async def frame() -> tuple[int, bytes]:
        first, second = await reader.readexactly(2)
        opcode = first & 0x0F
        length = second & 0x7F
        if length == 126:
            length = int.from_bytes(await reader.readexactly(2), "big")
        elif length == 127:
            length = int.from_bytes(await reader.readexactly(8), "big")
        masked = bool(second & 0x80)
        mask = await reader.readexactly(4) if masked else b""
        payload = bytearray(await reader.readexactly(length))
        if masked:
            for index in range(length):
                payload[index] ^= mask[index % 4]
        return opcode, bytes(payload)

    try:
        while True:
            opcode, payload = await frame()
            if opcode == 0x1:
                value = json.loads(payload.decode("utf-8"))
                if isinstance(value, Mapping):
                    yield value
            elif opcode == 0x8:
                return
            elif opcode == 0x9:
                body = payload[:125]
                writer.write(bytes((0x8A, len(body))) + body)
                await writer.drain()
    finally:
        writer.close()
        await writer.wait_closed()


class HttpTraceClient:
    def __init__(self, base_url: str, token: str) -> None:
        self._url = base_url.replace("https://", "wss://", 1).replace("http://", "ws://", 1).rstrip("/") + "/traces/live"
        self._token = token

    async def live(self, trace_id: str | None = None) -> AsyncIterator[Mapping[str, Any]]:
        del trace_id
        try:
            import websockets
        except ModuleNotFoundError:
            async for event in _stdlib_websocket_live(self._url, self._token):
                yield event
            return
        async with websockets.connect(self._url, additional_headers={"Authorization": f"Bearer {self._token}"}) as socket:
            async for raw in socket:
                value = json.loads(raw)
                if isinstance(value, Mapping):
                    yield value

    async def replay(self, trace_id: str) -> Mapping[str, Any]:
        import httpx
        async with httpx.AsyncClient(base_url=self._url.rsplit("/traces", 1)[0], headers={"Authorization": f"Bearer {self._token}"}, trust_env=False) as client:
            response = await client.get(f"/traces/{trace_id}")
            response.raise_for_status()
            return response.json()

    async def close(self) -> None:
        return None




class TraceClient(Protocol):
    """The small API boundary needed by the trace terminal."""

    def live(self, trace_id: str | None = None) -> AsyncIterator[Mapping[str, Any]]: ...

    def replay(self, trace_id: str) -> Any: ...

    def close(self) -> Any: ...


def _write(output: Output, text: str = "", *, end: str = "\n") -> None:
    """Support both ``print``-like sinks and one-argument test buffers."""
    try:
        output(text, end=end, flush=True)
    except TypeError:
        output(text + end)


def _field(event: Mapping[str, Any], name: str, default: Any = "") -> Any:
    value = event.get(name, default)
    return value if isinstance(value, (str, int, float, bool)) or value is None else default


def _data(event: Mapping[str, Any]) -> Mapping[str, Any]:
    value = event.get("data", {})
    return value if isinstance(value, Mapping) else {}


def _timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _number(data: Mapping[str, Any], *names: str) -> str | None:
    for name in names:
        value = data.get(name)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return f"{name}={value:g}" if isinstance(value, float) else f"{name}={value}"
    return None


def _render_event(
    event: Mapping[str, Any], output: Output, first_at: datetime | None = None
) -> datetime | None:
    """Render one wire event using only known, non-text fields.

    The return value is the first valid timestamp, used for relative timing.
    Unknown event data is intentionally ignored rather than stringified.
    """
    if not isinstance(event, Mapping):
        return first_at
    kind = _field(event, "kind", "unknown")
    if not isinstance(kind, str):
        kind = "unknown"
    if kind == "gap":
        count = _field(event, "count", 0)
        if isinstance(count, int) and count >= 0:
            _write(output, f"[trace] GAP dropped={count}")
        return first_at

    trace_id = _field(event, "trace_id", "")
    seq = _field(event, "seq", "?")
    at = _timestamp(event.get("at"))
    if first_at is None and at is not None:
        first_at = at
    timing = ""
    if at is not None:
        absolute = at.astimezone().strftime("%H:%M:%S.%f")[:-3]
        relative = (at - first_at).total_seconds() if first_at is not None else 0.0
        timing = f"at={absolute} +{relative:.3f}s"
    else:
        timing = "at=?"

    data = _data(event)
    parts = [f"#{seq}", timing, f"{kind}"]
    if trace_id:
        parts.append(f"trace={trace_id}")

    # These are the only fields allowed to reach the terminal.  In particular,
    # prompt/reply text, headers, bodies and unknown hostile additions do not.
    if kind == "model.call":
        for name in ("task", "provider", "model", "outcome", "fallback", "error_code", "retryable", "finish_reason"):
            if name in data and isinstance(data[name], (str, int, float, bool)):
                parts.append(f"{name}={data[name]}")
        for names in (("prompt", "input", "prompt_tokens"), ("completion", "output", "completion_tokens"), ("total", "total_tokens")):
            token = _number(data, *names)
            if token:
                parts.append(token)
        for name in ("latency_ms", "first_event_ms"):
            token = _number(data, name)
            if token:
                parts.append(token)
    elif kind == "tool.invoked":
        for name in ("tool", "call_id"):
            if isinstance(data.get(name), str):
                parts.append(f"{name}={data[name]}")
        parts.append("arguments=<validated>") if "arguments" in data else None
    elif kind == "tool.result":
        for name in ("tool", "call_id", "status", "error_code"):
            if isinstance(data.get(name), (str, int, float, bool)):
                parts.append(f"{name}={data[name]}")
        token = _number(data, "duration_ms")
        if token:
            parts.append(token)
    elif kind in {"reply.completed", "reply.incomplete"}:
        for name in ("finish_reason", "reason", "error_code"):
            if isinstance(data.get(name), str):
                parts.append(f"{name}={data[name]}")
        for name in ("chars", "chunks"):
            token = _number(data, name)
            if token:
                parts.append(token)
    elif kind == "reply.delta":
        token = _number(data, "chars")
        if token:
            parts.append(token)
    elif kind == "input.received":
        for name in ("chars", "channel"):
            if isinstance(data.get(name), (str, int, float, bool)):
                parts.append(f"{name}={data[name]}")
    elif kind == "context.assembled":
        for name in ("messages", "approx_tokens", "budget_tokens", "manifest_included"):
            if isinstance(data.get(name), (str, int, float, bool)):
                parts.append(f"{name}={data[name]}")
        if isinstance(data.get("tools_offered"), (list, tuple)):
            parts.append(f"tools={len(data['tools_offered'])}")
    elif kind == "health.changed":
        for name in ("component", "kind", "from_status", "to_status", "reason"):
            if isinstance(data.get(name), str):
                parts.append(f"{name}={data[name]}")

    if "persisted" in data and isinstance(data["persisted"], bool):
        parts.append(f"persisted={data['persisted']}")
    if isinstance(data.get("store_error_code"), str):
        parts.append(f"store_error={data['store_error_code']}")
    _write(output, " ".join(parts))
    return first_at


async def _close(value: Any) -> None:
    close = getattr(value, "aclose", None)
    if close is not None:
        result = close()
        if inspect.isawaitable(result):
            await result


async def run_trace(
    client: TraceClient,
    output: Output = print,
    trace_filter: str | None = None,
    reconnect_delay: float = 0.5,
    reconnect_attempts: int = 3,
    *,
    replay: bool = False,
) -> None:
    """Render a live trace, reconnecting a bounded number of times.

    Sequence numbers already rendered are retained locally, so replayed frames
    after a dropped WebSocket cannot duplicate output or move the displayed
    trace backwards.  ``replay=True`` uses the optional stored-trace method and
    does not reconnect.
    """
    if reconnect_delay < 0 or reconnect_attempts < 0:
        raise ValueError("reconnect settings must be non-negative")
    last_seq: dict[str, int] = {}
    first_at: datetime | None = None
    stream: Any = None
    try:
        if replay:
            replay_method = getattr(client, "replay", None)
            if replay_method is None or trace_filter is None:
                _write(output, "[trace] replay requires a trace filter")
                return
            result = replay_method(trace_filter)
            if inspect.isawaitable(result):
                result = await result
            events = result.get("events", ()) if isinstance(result, Mapping) else result
            for event in events or ():
                if isinstance(event, Mapping):
                    trace_key = str(event.get("trace_id", ""))
                    seq = event.get("seq")
                    previous = last_seq.get(trace_key, 0)
                    if isinstance(seq, int) and seq <= previous:
                        continue
                    first_at = _render_event(event, output, first_at)
                    if isinstance(seq, int):
                        last_seq[trace_key] = seq
            return

        attempts = 0
        while True:
            try:
                stream = client.live(trace_filter)
                async for event in stream:
                    if not isinstance(event, Mapping):
                        continue
                    event_trace = event.get("trace_id")
                    if trace_filter is not None and event_trace not in {None, trace_filter}:
                        continue
                    seq = event.get("seq")
                    event_key = str(event_trace or "")
                    previous = last_seq.get(event_key, 0)
                    if isinstance(seq, int) and seq <= previous:
                        continue
                    first_at = _render_event(event, output, first_at)
                    if isinstance(seq, int):
                        last_seq[event_key] = seq
                await _close(stream)
                stream = None
            except KeyboardInterrupt:
                _write(output, "[trace] stopped")
                return
            except asyncio.CancelledError:
                raise
            except Exception:
                await _close(stream)
                stream = None
            attempts += 1
            if attempts > reconnect_attempts:
                return
            _write(output, f"[trace] reconnecting attempt={attempts} delay={reconnect_delay:g}s")
            if reconnect_delay:
                await asyncio.sleep(reconnect_delay)
    finally:
        await _close(stream)
        close = getattr(client, "close", None)
        if close is not None:
            result = close()
            if inspect.isawaitable(result):
                await result


class TraceCli:
    """Injectable wrapper used by launcher wiring and tests."""

    def __init__(self, client: TraceClient, output: Output = print, *, trace_filter: str | None = None, reconnect_delay: float = 0.5, reconnect_attempts: int = 3) -> None:
        self.client = client
        self.output = output
        self.trace_filter = trace_filter
        self.reconnect_delay = reconnect_delay
        self.reconnect_attempts = reconnect_attempts

    async def run(self, *, replay: bool = False) -> None:
        await run_trace(self.client, self.output, self.trace_filter, self.reconnect_delay, self.reconnect_attempts, replay=replay)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mellow-trace")
    parser.add_argument("--url", default=None)
    parser.add_argument("--token", default=None)
    parser.add_argument("--trace", default=None)
    args = parser.parse_args(argv)
    base_url = args.url or os.environ.get("MELLOW_API_URL")
    token = args.token or os.environ.get("MELLOW_LAUNCH_TOKEN")
    if not base_url or not token:
        _write(print, "Trace client is not configured; use the Mellow launcher.")
        return 1
    if os.environ.get("MELLOW_PROVIDER_MODE") == "scripted":
        _write(print, "Mellow Trace [scripted demo] — waiting for request events.")
    asyncio.run(TraceCli(HttpTraceClient(base_url, token), trace_filter=args.trace).run())
    return 0


__all__ = ["TraceClient", "TraceCli", "HttpTraceClient", "main", "run_trace"]


if __name__ == "__main__":
    raise SystemExit(main())
