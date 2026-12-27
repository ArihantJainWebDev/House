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
import re
import shutil
import textwrap
import uuid
from collections.abc import AsyncIterator, Callable, Mapping
from io import StringIO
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
    def __init__(self, base_url: str, token: str, *, session_id: str | None = None) -> None:
        self._base_url = base_url.rstrip("/") + "/"
        self._session_id = session_id or uuid.uuid4().hex
        self._client = httpx.AsyncClient(base_url=self._base_url, headers={"Authorization": f"Bearer {token}"}, trust_env=False)

    @property
    def session_id(self) -> str:
        """Return the chat session id this client sends with every message."""
        return self._session_id

    async def stream(self, message: str, trace_filter: str | None = None) -> AsyncIterator[Mapping[str, Any]]:
        del trace_filter
        async with self._client.stream("POST", "chat", json={"message": message, "session_id": self._session_id}) as response:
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

    # Memory control API methods
    async def memory_inspect(self, payload: Mapping[str, Any]) -> Mapping[str, Any]:
        response = await self._client.post("memory/inspect", json=payload)
        response.raise_for_status()
        return response.json()

    async def memory_forget(self, payload: Mapping[str, Any]) -> Mapping[str, Any]:
        response = await self._client.post("memory/forget", json=payload)
        response.raise_for_status()
        return response.json()

    async def memory_export(self, destination: str) -> Mapping[str, Any]:
        response = await self._client.post("memory/export", json={"destination": destination})
        response.raise_for_status()
        return response.json()

    async def memory_reset(self, confirmed: bool, store_reference: str) -> Mapping[str, Any]:
        response = await self._client.post("memory/reset", json={"confirmed": confirmed, "store_reference": store_reference})
        response.raise_for_status()
        return response.json()

    async def private_mode(self, session_id: str, active: bool | None) -> Mapping[str, Any]:
        payload: Mapping[str, Any] = {"session_id": session_id}
        if active is not None:
            payload["active"] = active
        response = await self._client.post("memory/private-mode", json=payload)
        response.raise_for_status()
        return response.json()

    async def memory_profile(self) -> Mapping[str, Any]:
        response = await self._client.get("memory/profile")
        response.raise_for_status()
        return response.json()

    async def memory_topic(self, topic_key: str, command_id: str, action: str, provenance_label: str = "owner topic action") -> Mapping[str, Any]:
        response = await self._client.post("memory/topic", json={
            "topic_key": topic_key,
            "command_id": command_id,
            "action": action,
            "provenance_label": provenance_label,
        })
        response.raise_for_status()
        return response.json()

    async def backup_status(self) -> Mapping[str, Any]:
        response = await self._client.get("backup/status")
        response.raise_for_status()
        return response.json()

    async def quota_status(self) -> Mapping[str, Any]:
        response = await self._client.get("quota/status")
        response.raise_for_status()
        return response.json()

    async def reduced_capability_status(self) -> Mapping[str, Any]:
        response = await self._client.get("capability/reduced")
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


async def _handle_memory_command(client: HttpChatClient, output: Output, message: str) -> None:
    """Handle /memory subcommands."""
    parts = message.split()
    if len(parts) < 2:
        _write(output, "Usage: /memory <inspect|forget|export|reset|private-mode|profile|topic|backup|quota|reduced> [args...]")
        return

    subcommand = parts[1]

    try:
        if subcommand == "inspect":
            payload = {}
            # Parse optional arguments
            for part in parts[2:]:
                if "=" in part:
                    key, value = part.split("=", 1)
                    if key in {"subject_key", "source_id", "version_id", "limit", "include_forgotten", "direct_question"}:
                        if key in {"limit"}:
                            value = int(value)
                        elif key in {"include_forgotten", "direct_question"}:
                            value = value.lower() == "true"
                        payload[key] = value
            result = await client.memory_inspect(payload)
            _write(output, json.dumps(result, indent=2))

        elif subcommand == "forget":
            payload = {}
            free_text = []
            for part in parts[2:]:
                if "=" in part:
                    key, value = part.split("=", 1)
                    if key in {"subject_key", "source_id", "record_id", "version_id"}:
                        payload[key] = value
                    elif key == "query":
                        payload["query"] = value
                        free_text.clear()
                else:
                    free_text.append(part)
            if free_text and not payload:
                payload["query"] = " ".join(free_text)
            if not payload:
                _write(output, "Usage: /memory forget <text> | subject_key=... [source_id=...] [record_id=...] [version_id=...]")
                return
            result = await client.memory_forget(payload)
            _write(output, json.dumps(result, indent=2))

        elif subcommand == "export":
            if len(parts) < 3:
                _write(output, "Usage: /memory export <destination_path>")
                return
            destination = parts[2]
            result = await client.memory_export(destination)
            _write(output, json.dumps(result, indent=2))

        elif subcommand == "reset":
            confirmed = False
            store_reference = ""
            for part in parts[2:]:
                if "=" in part:
                    key, value = part.split("=", 1)
                    if key == "confirmed":
                        confirmed = value.lower() == "true"
                    elif key == "store_reference":
                        store_reference = value
            if not confirmed or not store_reference:
                _write(output, "Usage: /memory reset confirmed=true store_reference=<ref>")
                return
            result = await client.memory_reset(confirmed, store_reference)
            _write(output, json.dumps(result, indent=2))

        elif subcommand == "private-mode":
            client_session = getattr(client, "session_id", None)
            tokens = parts[2:]
            active = None
            if len(tokens) == 1 and tokens[0].lower() in {"on", "off", "status", "enable", "disable"}:
                if not isinstance(client_session, str) or not client_session:
                    _write(output, "Usage: /memory private-mode <session_id> [active=true|false]")
                    return
                state = tokens[0].lower()
                session_id = client_session
                active = True if state in {"on", "enable"} else False if state in {"off", "disable"} else None
            elif not tokens:
                if not isinstance(client_session, str) or not client_session:
                    _write(output, "Usage: /memory private-mode on|off|status | <session_id> [active=true|false]")
                    return
                session_id = client_session
            else:
                session_id = tokens[0]
                for part in tokens[1:]:
                    if "=" in part:
                        key, value = part.split("=", 1)
                        if key == "active":
                            active = value.lower() == "true"
            result = await client.private_mode(session_id, active)
            _write(output, json.dumps(result, indent=2))

        elif subcommand == "profile":
            result = await client.memory_profile()
            _write(output, json.dumps(result, indent=2))

        elif subcommand == "topic":
            if len(parts) < 4:
                _write(output, "Usage: /memory topic <topic_key> <command_id> <pause|resume|status> [provenance_label=...]")
                return
            topic_key = parts[2]
            command_id = parts[3]
            action = parts[4]
            provenance = "owner topic action"
            for part in parts[5:]:
                if "=" in part:
                    key, value = part.split("=", 1)
                    if key == "provenance_label":
                        provenance = value
            result = await client.memory_topic(parts[2], parts[3], parts[4], provenance)
            _write(output, json.dumps(result, indent=2))

        elif subcommand == "backup":
            result = await client.backup_status()
            _write(output, json.dumps(result, indent=2))

        elif subcommand == "quota":
            result = await client.quota_status()
            _write(output, json.dumps(result, indent=2))

        elif subcommand == "reduced":
            result = await client.reduced_capability_status()
            _write(output, json.dumps(result, indent=2))

        else:
            _write(output, f"Unknown memory subcommand: {subcommand}. Available: inspect, forget, export, reset, private-mode, profile, topic, backup, quota, reduced")

    except httpx.HTTPStatusError as e:
        _write(output, f"[failed: {e.response.status_code}] {e.response.text}")
    except Exception as e:
        _write(output, f"[failed: {type(e).__name__}] {e}")


def _terminal_width() -> int:
    """Return a usable width without requiring a real terminal in tests."""
    return max(40, shutil.get_terminal_size((100, 24)).columns)


def _split_table_row(line: str) -> list[str]:
    """Split a Markdown table row while preserving escaped pipe characters."""
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|") and not body.endswith("\\|"):
        body = body[:-1]
    cells: list[str] = []
    current: list[str] = []
    escaped = False
    for character in body:
        if character == "|" and not escaped:
            cells.append("".join(current).replace("\\|", "|").strip())
            current = []
            continue
        current.append(character)
        escaped = character == "\\" and not escaped
        if character != "\\":
            escaped = False
    cells.append("".join(current).replace("\\|", "|").strip())
    return cells


def _is_table_separator(line: str) -> bool:
    cells = _split_table_row(line)
    return len(cells) > 0 and all(bool(re.fullmatch(r":?-{3,}:?", cell.replace(" ", ""))) for cell in cells)


def _strip_inline_markdown(text: str) -> str:
    """Keep readable content while removing common inline Markdown markers."""
    text = re.sub(r"!\[([^]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^]]+)\]\(([^)]+)\)", r"\1 (\2)", text)
    text = re.sub(r"(\*\*|__)(.+?)\1", r"\2", text)
    text = re.sub(r"~~(.+?)~~", r"\1", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"(?<!\w)([*_])([^*_\n]+)\1(?!\w)", r"\2", text)
    return text


def _render_table(lines: list[str], width: int) -> list[str]:
    """Render a Markdown table as wrapped labelled text for narrow terminals."""
    headers = [_strip_inline_markdown(cell) for cell in _split_table_row(lines[0])]
    rows = [[_strip_inline_markdown(cell) for cell in _split_table_row(line)] for line in lines[2:]]
    rendered: list[str] = []
    value_width = max(12, width - 4)
    for row_index, row in enumerate(rows):
        if row_index:
            rendered.append("")
        for column, header in enumerate(headers):
            value = row[column] if column < len(row) else ""
            label = header or f"Column {column + 1}"
            prefix = f"{label}: "
            wrapped = textwrap.wrap(
                value or "-",
                width=max(1, value_width - len(prefix)),
                break_long_words=True,
                break_on_hyphens=False,
            ) or ["-"]
            rendered.append(prefix + wrapped[0])
            rendered.extend(" " * len(prefix) + part for part in wrapped[1:])
    return rendered


def _fallback_markdown(text: str, width: int) -> str:
    """Render the small Markdown subset needed by the terminal without Rich."""
    lines = text.splitlines()
    output: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if index + 1 < len(lines) and "|" in line and _is_table_separator(lines[index + 1]):
            table = [line, lines[index + 1]]
            index += 2
            while index < len(lines) and "|" in lines[index] and lines[index].strip():
                table.append(lines[index])
                index += 1
            output.extend(_render_table(table, width))
            continue
        stripped = line.strip()
        if re.match(r"^#{1,6}\s+", stripped):
            line = re.sub(r"^#{1,6}\s+", "", stripped)
        elif re.match(r"^[-+*]\s+", line):
            line = re.sub(r"^([ \t]*)[-+*]\s+", r"\1- ", line)
        elif stripped.startswith(">"):
            line = stripped[1:].lstrip()
        elif re.fullmatch(r"\s*(```|~~~).*", line):
            index += 1
            continue
        cleaned = _strip_inline_markdown(line)
        if cleaned.strip():
            if cleaned.lstrip().startswith("- "):
                indent = len(cleaned) - len(cleaned.lstrip())
                prefix = cleaned[:indent + 2]
                value = cleaned[indent + 2:]
                wrapped = textwrap.wrap(value, width=max(1, width - len(prefix)), break_long_words=True, break_on_hyphens=False)
                output.append(prefix + (wrapped[0] if wrapped else ""))
                output.extend(" " * len(prefix) + part for part in wrapped[1:])
            else:
                output.extend(textwrap.wrap(cleaned, width=width, break_long_words=True, break_on_hyphens=False) or [""])
        else:
            output.append("")
        index += 1
    return "\n".join(output).rstrip() + "\n" if output else ""


def _render_markdown(text: str, output: Output, *, width: int | None = None) -> None:
    """Render a complete response without exposing Markdown syntax.

    Rich is the normal renderer.  The standard-library fallback keeps the CLI
    usable in a minimal environment and handles headings, lists, inline styles,
    links, fenced code and tables without raw Markdown markers.
    """
    if not text:
        return
    render_width = width or _terminal_width()
    try:
        from rich.console import Console
        from rich.markdown import Markdown
    except ModuleNotFoundError:
        rendered = _fallback_markdown(text, render_width)
    else:
        buffer = StringIO()
        Console(file=buffer, force_terminal=False, color_system=None, width=render_width).print(Markdown(text))
        rendered = buffer.getvalue()
    _write(output, rendered, end="")


def _flush_response(response_parts: list[str], output: Output) -> None:
    if response_parts:
        _render_markdown("".join(response_parts), output)
        response_parts.clear()


def _render_event(
    event: Mapping[str, Any], output: Output, response_parts: list[str] | None = None
) -> str | None:
    """Render one safe wire event and return its terminal kind, if any."""
    kind = str(event.get("kind", "unknown"))
    if kind in {"text.delta", "text_delta"}:
        if response_parts is None:
            _render_markdown(str(event.get("text", "")), output)
        else:
            response_parts.append(str(event.get("text", "")))
        return None
    if kind in {"tool.started", "tool_started"}:
        _write(output, f"[tool] {event.get('name', 'unknown')} started")
        return None
    if kind in {"tool.finished", "tool_finished"}:
        status = event.get("status", "unknown")
        _write(output, f"[tool] {event.get('name', 'unknown')} {status}")
        return None
    if kind == "completed":
        if response_parts is not None:
            _flush_response(response_parts, output)
        return kind
    if kind in {"incomplete", "reply.incomplete"}:
        if response_parts is not None:
            _flush_response(response_parts, output)
        _write(output, f"[incomplete: {event.get('reason', 'truncated')}]")
        return kind
    if kind in {"failed", "error"}:
        if response_parts is not None:
            _flush_response(response_parts, output)
        code = str(event.get("code", "provider_unavailable"))
        message = event.get("message", event.get("safe_message", "The request failed."))
        _write(output, f"[failed: {code}] {message}")
        return kind
    if kind in {"cancelled", "canceled"}:
        if response_parts is not None:
            _flush_response(response_parts, output)
        _write(output, f"[cancelled: {event.get('reason', 'cancelled')}]")
        return kind
    return None


async def _cancel(client: ChatClient) -> None:
    cancel = getattr(client, "cancel", None)
    if cancel is not None:
        result = cancel()
        if inspect.isawaitable(result):
            await result


async def _consume(client: ChatClient, message: str, output: Output, trace_filter: str | None) -> None:
    """Consume one response, buffering text for atomic Markdown rendering.

    Buffering trades token-by-token display for correct tables and inline syntax
    when a Markdown construct is split across streamed deltas. Tool and terminal
    status events remain immediate.
    """
    stream = client.stream(message, trace_filter=trace_filter)
    response_parts: list[str] = []
    try:
        async for event in stream:
            _render_event(event, output, response_parts)
    except (asyncio.CancelledError, KeyboardInterrupt):
        _flush_response(response_parts, output)
        await _cancel(client)
        _write(output, "[cancelled]")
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
                # Memory control commands
                if message.startswith("/memory "):
                    runner.run(_handle_memory_command(self.client, self.output, message))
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
