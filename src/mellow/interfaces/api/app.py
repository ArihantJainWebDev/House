"""Authenticated loopback API for the Mellow Core Service.

Routes are intentionally stable: ``GET /health``, ``GET /manifest``,
``GET /traces/{trace_id}``, ``POST /chat`` and ``WS /traces/live``.  This
module has no import-time I/O and does not create a global application.
"""
from __future__ import annotations

import asyncio
import ipaddress
import inspect
import json
import os
import secrets
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from mellow.application.session import ConversationState
from mellow.shared.errors import ConfigurationError, MellowError, ValidationError
from mellow.shared.types import Err, Ok, Result

MAX_BODY_BYTES = 64 * 1024


def validate_bind_host(host: str) -> Result[str, ConfigurationError]:
    """Accept only ``127.0.0.1``, ``::1`` or ``localhost``; never listen here."""
    if not isinstance(host, str) or not host.strip():
        return Err(ConfigurationError("bind host must be loopback only", code="bind_host_invalid"))
    candidate = host.strip().lower()
    if candidate == "localhost":
        return Ok(candidate)
    if candidate.startswith("[") and candidate.endswith("]"):
        candidate = candidate[1:-1]
    try:
        if ipaddress.ip_address(candidate).is_loopback:
            return Ok(candidate)
    except ValueError:
        pass
    return Err(ConfigurationError("bind host must be loopback only", code="bind_host_not_loopback"))


def create_launch_token(
    path: Path, token_factory: Callable[[], str] = secrets.token_urlsafe
) -> Result[str, ConfigurationError]:
    """Create a per-launch token file when explicitly called by bootstrap.

    The token is never returned by an HTTP route.  ``chmod`` is best effort on
    Windows, while POSIX systems receive user read/write permissions only.
    """
    if not isinstance(path, Path):
        return Err(ConfigurationError("token path is invalid", code="token_path_invalid"))
    try:
        token = token_factory()
        if not isinstance(token, str) or not token or len(token) > 4096:
            return Err(ConfigurationError("token factory returned an invalid token", code="token_invalid"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(token, encoding="utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return Ok(token)
    except (OSError, TypeError, ValueError):
        return Err(ConfigurationError("launch token could not be written", code="token_write_failed"))


@dataclass(frozen=True, slots=True)
class _ChatRequest:
    message: str
    recent_turns: tuple[Any, ...]
    session_id: str | None


def _safe_error(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse({"code": code, "message": message}, status_code=status)


def _result_value(result: object) -> object:
    return result.value if isinstance(result, Ok) else None


def _error_code(result: object, fallback: str) -> str:
    error = result.error if isinstance(result, Err) else None
    return getattr(error, "code", fallback)


def _json_safe(value: object) -> object:
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_safe(item) for item in value]
    if hasattr(value, "value") and not isinstance(value, (str, bytes)):
        enum_value = getattr(value, "value")
        if isinstance(enum_value, (str, int, float, bool)):
            return enum_value
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _manifest_json(manifest: object) -> dict[str, object]:
    if manifest is None:
        raise ValueError("manifest unavailable")
    capabilities = []
    for entry in getattr(manifest, "capabilities", ()):
        capabilities.append(
            {
                "id": getattr(entry, "id", getattr(entry, "name", "")),
                "description": getattr(entry, "description", ""),
                "permission": _json_safe(getattr(entry, "permission", "")),
                "availability": _json_safe(getattr(entry, "availability", "")),
                "reason": getattr(entry, "reason", None),
                "schema": _json_safe(getattr(entry, "schema", {})),
            }
        )
    generated_at = getattr(manifest, "generated_at", None)
    return {
        "schema_version": getattr(manifest, "schema_version", 1),
        "generated_at": generated_at.isoformat().replace("+00:00", "Z") if generated_at else None,
        "capabilities": capabilities,
    }


def _health_json(report: object) -> dict[str, object]:
    statuses = report if isinstance(report, (tuple, list)) else ()
    return {
        "components": [
            {
                "component": getattr(status, "component", ""),
                "status": _json_safe(getattr(status, "kind", "unknown")),
                "reason": getattr(status, "reason", "unknown"),
                "checked_at": (
                    getattr(status, "checked_at").isoformat().replace("+00:00", "Z")
                    if getattr(status, "checked_at", None)
                    else None
                ),
            }
            for status in statuses
        ]
    }


def _trace_json(event: object) -> dict[str, object]:
    """Serialize only the validated TraceEvent wire shape, never event text."""
    at = getattr(event, "at", None)
    kind = getattr(getattr(event, "kind", ""), "value", getattr(event, "kind", ""))
    return {
        "schema_version": 1,
        "trace_id": str(getattr(event, "trace_id", "")),
        "seq": getattr(event, "seq", 0),
        "at": at.isoformat().replace("+00:00", "Z") if at else None,
        "kind": kind,
        "data": _json_safe(getattr(event, "data", {})),
    }


def _chat_json(event: object) -> dict[str, object]:
    trace_id = getattr(event, "trace_id", None)
    base: dict[str, object] = {"kind": "unknown", "trace_id": trace_id}
    event_name = type(event).__name__
    if event_name == "TextDelta":
        base.update(kind="text.delta", text=getattr(event, "text", ""))
    elif event_name == "ToolStarted":
        base.update(kind="tool.started", name=getattr(event, "name", ""), call_id=getattr(event, "call_id", ""))
    elif event_name == "ToolFinished":
        base.update(kind="tool.finished", name=getattr(event, "name", ""), call_id=getattr(event, "call_id", ""), status=getattr(event, "status", ""), error_code=getattr(event, "error_code", None))
    elif event_name == "Completed":
        base.update(kind="completed", finish_reason=getattr(event, "finish_reason", ""), chars=getattr(event, "chars", 0), chunks=getattr(event, "chunks", 0))
    elif event_name == "Incomplete":
        base.update(kind="incomplete", reason=getattr(event, "reason", "truncated"), chars=getattr(event, "chars", 0), chunks=getattr(event, "chunks", 0))
    elif event_name == "Failed":
        base.update(kind="failed", code=getattr(event, "code", "internal_error"), message=getattr(event, "safe_message", "The request failed."))
    elif event_name == "Cancelled":
        base.update(kind="cancelled", reason=getattr(event, "reason", "cancelled"))
    return base


def _parse_chat(raw: object, size: int, limit: int = MAX_BODY_BYTES) -> _ChatRequest:
    if size > limit or not isinstance(raw, Mapping):
        raise ValidationError("request is invalid", code="chat_invalid_request")
    message = raw.get("message")
    if not isinstance(message, str) or not message.strip() or len(message) > MAX_BODY_BYTES:
        raise ValidationError("request is invalid", code="chat_invalid_request")
    turns_raw = raw.get("recent_turns", [])
    if not isinstance(turns_raw, list) or len(turns_raw) > 32:
        raise ValidationError("request is invalid", code="chat_invalid_request")
    session_id = raw.get("session_id")
    if session_id is not None and (not isinstance(session_id, str) or not session_id.strip() or len(session_id) > 128):
        raise ValidationError("request is invalid", code="chat_invalid_request")
    from mellow.ports.chat_model import Message

    turns: list[Message] = []
    for turn in turns_raw:
        if not isinstance(turn, Mapping) or turn.get("role") not in {"user", "assistant"} or not isinstance(turn.get("content"), str):
            raise ValidationError("request is invalid", code="chat_invalid_request")
        if len(turn["content"]) > MAX_BODY_BYTES:
            raise ValidationError("request is invalid", code="chat_invalid_request")
        turns.append(Message(turn["role"], turn["content"]))
    for field in ("manifest", "tool_inputs"):
        if field in raw and not isinstance(raw[field], (Mapping, list)):
            raise ValidationError("request is invalid", code="chat_invalid_request")
    return _ChatRequest(message=message, recent_turns=tuple(turns), session_id=session_id)


def _auth_value(headers: Mapping[str, str], expected: str) -> bool:
    value = headers.get("authorization", "")
    scheme, separator, token = value.partition(" ")
    return separator == " " and scheme.lower() == "bearer" and secrets.compare_digest(token, expected)


def _call_query(query: Callable[[], object]) -> object:
    value = query()
    return value


def create_app(
    reasoning_loop: Any,
    manifest_query: Callable[[], object],
    health_query: Callable[[], object],
    trace_store: Any,
    trace_bus: Any,
    expected_token: str,
    *,
    max_body_bytes: int = MAX_BODY_BYTES,
    session_states: dict[str, ConversationState] | None = None,
) -> Starlette:
    """Build an app from injected Core Service dependencies; performs no I/O."""
    if not isinstance(expected_token, str) or not expected_token:
        raise ValueError("expected_token is required")
    if not isinstance(max_body_bytes, int) or max_body_bytes < 1:
        raise ValueError("max_body_bytes must be positive")
    sessions = session_states if session_states is not None else {}

    async def authorized(request: Request) -> bool:
        return _auth_value(request.headers, expected_token)

    async def health(request: Request) -> JSONResponse:
        if not await authorized(request):
            return _safe_error("unauthorized", "Authentication required.", 401)
        try:
            result = _call_query(health_query)
            if inspect.isawaitable(result):
                result = await result
            if isinstance(result, Err):
                return _safe_error(_error_code(result, "health_unavailable"), "Health is unavailable.", 500)
            return JSONResponse(_health_json(_result_value(result)))
        except Exception:
            return _safe_error("internal_error", "The request could not be completed.", 500)

    async def manifest(request: Request) -> JSONResponse:
        if not await authorized(request):
            return _safe_error("unauthorized", "Authentication required.", 401)
        try:
            result = _call_query(manifest_query)
            if inspect.isawaitable(result):
                result = await result
            if isinstance(result, Err):
                return _safe_error(_error_code(result, "manifest_unavailable"), "The manifest is unavailable.", 500)
            return JSONResponse(_manifest_json(_result_value(result)))
        except Exception:
            return _safe_error("internal_error", "The request could not be completed.", 500)

    async def replay(request: Request) -> JSONResponse:
        if not await authorized(request):
            return _safe_error("unauthorized", "Authentication required.", 401)
        trace_id = request.path_params["trace_id"]
        try:
            result = trace_store.read_trace(trace_id)
            if inspect.isawaitable(result):
                result = await result
            if isinstance(result, Err):
                code = _error_code(result, "trace_not_found")
                return _safe_error("trace_not_found" if code == "trace_not_found" else code, "Trace unavailable.", 404 if code == "trace_not_found" else 500)
            events = tuple(_result_value(result) or ())
            if not events:
                return _safe_error("trace_not_found", "Trace unavailable.", 404)
            previous = 0
            for event in events:
                seq = getattr(event, "seq", 0)
                if seq <= previous:
                    return _safe_error("trace_replay_out_of_order", "Trace unavailable.", 500)
                previous = seq
            return JSONResponse({"trace_id": trace_id, "events": [_trace_json(event) for event in events]})
        except Exception:
            return _safe_error("internal_error", "The request could not be completed.", 500)

    async def chat(request: Request) -> JSONResponse | StreamingResponse:
        if not await authorized(request):
            return _safe_error("unauthorized", "Authentication required.", 401)
        try:
            content_length = request.headers.get("content-length")
            if content_length and int(content_length) > max_body_bytes:
                return _safe_error("chat_body_too_large", "Request is too large.", 400)
            body = await request.body()
            if len(body) > max_body_bytes:
                return _safe_error("chat_body_too_large", "Request is too large.", 400)
            parsed = _parse_chat(json.loads(body), len(body), max_body_bytes)
        except (ValueError, json.JSONDecodeError, ValidationError, UnicodeDecodeError):
            return _safe_error("chat_invalid_request", "Request is invalid.", 400)

        async def stream() -> AsyncIterator[bytes]:
            iterator = None
            try:
                manifest_result = _call_query(manifest_query)
                if inspect.isawaitable(manifest_result):
                    manifest_result = await manifest_result
                if isinstance(manifest_result, Err):
                    yield (json.dumps({"kind": "failed", "trace_id": None, "code": "manifest_unavailable", "message": "The manifest is unavailable."}) + "\n").encode()
                    return
                state = None
                recent_turns = parsed.recent_turns
                if parsed.session_id is not None:
                    # A Chat CLI owns one generated id for its lifetime.  The
                    # state stays in this Core process only and is never read
                    # from the trace store, so separate terminals cannot share
                    # conversation history and restarts start empty.
                    state = sessions.setdefault(parsed.session_id, ConversationState())
                    recent_turns = ()
                handle_kwargs: dict[str, object] = {
                    "manifest": _result_value(manifest_result),
                    "recent_turns": recent_turns,
                }
                if state is not None:
                    handle_kwargs["state"] = state
                iterator = reasoning_loop.handle(parsed.message, **handle_kwargs)
                async for event in iterator:
                    yield (json.dumps(_chat_json(event), separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")
            except asyncio.CancelledError:
                raise
            except Exception:
                yield (json.dumps({"kind": "failed", "trace_id": None, "code": "internal_error", "message": "The request could not be completed."}) + "\n").encode()
            finally:
                close = getattr(iterator, "aclose", None)
                if close is not None:
                    await close()

        return StreamingResponse(stream(), media_type="application/x-ndjson")

    async def live(websocket: WebSocket) -> None:
        if not _auth_value(websocket.headers, expected_token):
            await websocket.close(code=4401)
            return
        await websocket.accept()
        subscription = trace_bus.subscribe()
        try:
            while True:
                event_task = asyncio.create_task(subscription.__anext__())
                disconnect_task = asyncio.create_task(websocket.receive_text())
                done, pending = await asyncio.wait({event_task, disconnect_task}, return_when=asyncio.FIRST_COMPLETED)
                for task in pending:
                    task.cancel()
                if disconnect_task in done:
                    disconnect_task.result()
                    return
                event = event_task.result()
                dropped = subscription.dropped
                if dropped:
                    await websocket.send_json({"kind": "gap", "count": dropped})
                await websocket.send_json(_trace_json(event))
        except (WebSocketDisconnect, asyncio.CancelledError):
            return
        finally:
            subscription.close()

    return Starlette(
        routes=[
            Route("/health", health, methods=["GET"]),
            Route("/manifest", manifest, methods=["GET"]),
            Route("/traces/{trace_id}", replay, methods=["GET"]),
            Route("/chat", chat, methods=["POST"]),
            WebSocketRoute("/traces/live", live),
        ]
    )


__all__ = ["create_app", "create_launch_token", "validate_bind_host"]
