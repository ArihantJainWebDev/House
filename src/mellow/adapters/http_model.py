"""One async OpenAI-compatible ``ChatModel`` over httpx (no vendor SDK).

Serves Groq, OpenRouter, NVIDIA and the local server (``LOCAL_BASE_URL``).
All four speak ``POST {base_url}/chat/completions`` with server-sent events.

Contract (see ``mellow.ports.chat_model``)
------------------------------------------
* Provider failures are yielded as exactly one ``ErrorEvent`` and never
  raised. The body, headers and URL of a failed response are never read or
  included anywhere; the code comes from the status integer or the exception
  class names only (``mellow.domain.providers.errors``).
* The narrow ``except`` in ``stream`` is the permitted catch of an expected
  third-party failure (httpx transport errors). ``asyncio.CancelledError``
  and unexpected programmer errors propagate.
* ``Completed`` needs a non-null ``finish_reason`` AND ``[DONE]``; a clean
  EOF without both yields neither ``Completed`` nor ``ErrorEvent``. A
  ``finish_reason`` of ``length`` is reported as ``Completed("length")``; the
  reasoning loop decides whether to treat it as incomplete.
* Cancellation: the response is opened with ``async with client.stream``, so
  closing the iterator or cancelling the consuming task closes the connection.
* No logging, no printing.

The API key is a plain string here (``adapters`` must not import
``bootstrap``; wiring reveals the secret). It lives in a private attribute and
is excluded from ``repr``.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx

from mellow.adapters.sse import LineSplitter, MalformedStreamError, StreamTranslator
from mellow.domain.providers.errors import (
    ProviderError,
    ProviderErrorCode,
    classify_exception,
    classify_http_status,
)
from mellow.ports.chat_model import (
    ErrorEvent,
    Message,
    ModelEvent,
    ModelRequest,
    ProviderName,
    ToolSpec,
)

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"
# Not yet verified against a live call (live verification is task 9.x).

DEFAULT_TIMEOUT_SECONDS = 60.0
"""Used when ``CallOptions.timeout_seconds`` is ``None``."""

_WELL_KNOWN: dict[str, str] = {
    "groq": GROQ_BASE_URL,
    "openrouter": OPENROUTER_BASE_URL,
    "nvidia": NVIDIA_BASE_URL,
}


def default_base_url(provider: ProviderName) -> str | None:
    """Well-known base URL for a hosted provider; ``None`` for ``local``
    (its URL comes from ``LOCAL_BASE_URL``)."""
    return _WELL_KNOWN.get(provider)


def _tool_to_wire(tool: ToolSpec) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": dict(tool.parameters),
        },
    }


def _message_to_wire(message: Message) -> dict[str, Any]:
    if message.role == "tool":
        if not message.tool_call_id:
            raise ValueError("tool message requires tool_call_id")
        return {
            "role": "tool",
            "tool_call_id": message.tool_call_id,
            "content": message.content,
        }
    wire: dict[str, Any] = {"role": message.role, "content": message.content}
    if message.role == "assistant" and message.tool_calls:
        wire["content"] = message.content or None
        wire["tool_calls"] = [
            {
                "id": call.call_id,
                "type": "function",
                "function": {"name": call.name, "arguments": call.arguments},
            }
            for call in message.tool_calls
        ]
    return wire


class HttpChatModel:
    """``ChatModel`` for one OpenAI-compatible endpoint and model id.

    If no ``client`` is injected, an ``httpx.AsyncClient`` is created with
    ``trust_env=False`` (environment proxies and netrc are ignored so a stray
    ``HTTP_PROXY`` cannot divert traffic or credentials) and redirects off.
    The adapter closes only a client it created (see ``aclose``).
    """

    def __init__(
        self,
        provider: ProviderName,
        model: str,
        base_url: str,
        api_key: str | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        base = base_url.strip().rstrip("/")
        if not base:
            raise ValueError("base_url must not be empty")
        self._provider: ProviderName = provider
        self._model = model
        self._url = f"{base}/chat/completions"
        self._api_key = api_key or None
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(trust_env=False, follow_redirects=False)

    @property
    def provider(self) -> ProviderName:
        return self._provider

    @property
    def model(self) -> str:
        return self._model

    def __repr__(self) -> str:
        return f"HttpChatModel(provider={self._provider!r}, model={self._model!r})"

    __str__ = __repr__

    async def aclose(self) -> None:
        """Close the HTTP client if this adapter created it."""
        if self._owns_client:
            await self._client.aclose()

    # -- request -----------------------------------------------------------

    def _body(self, request: ModelRequest) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self._model,
            "messages": [_message_to_wire(m) for m in request.messages],
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if request.tools:
            body["tools"] = [_tool_to_wire(t) for t in request.tools]
        if request.options.temperature is not None:
            body["temperature"] = request.options.temperature
        if request.options.max_tokens is not None:
            body["max_tokens"] = request.options.max_tokens
        return body

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        }
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def _error(self, code: ProviderErrorCode) -> ErrorEvent:
        return ProviderError.of(code, self._provider, self._model).to_error_event()

    # -- stream ------------------------------------------------------------

    async def stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]:
        body = self._body(request)  # programmer errors (bad messages) raise here
        headers = self._headers()
        seconds = request.options.timeout_seconds
        if seconds is None:
            seconds = DEFAULT_TIMEOUT_SECONDS
        # connect/read/write/pool are each bounded; read applies per chunk, so
        # a stalled stream times out.
        timeout = httpx.Timeout(seconds)
        splitter = LineSplitter()
        translator = StreamTranslator()
        try:
            async with self._client.stream(
                "POST", self._url, json=body, headers=headers, timeout=timeout
            ) as response:
                if not response.is_success:
                    # Status only. The body, headers and URL are never read.
                    yield self._error(classify_http_status(response.status_code))
                    return
                async for chunk in response.aiter_bytes():
                    for line in splitter.feed(chunk):
                        for event in translator.feed_line(line):
                            yield event
                        if translator.finished:
                            return
                for line in splitter.finish():
                    for event in translator.feed_line(line):
                        yield event
                    if translator.finished:
                        return
                for event in translator.end_of_stream():
                    yield event
        except MalformedStreamError:
            yield self._error(ProviderErrorCode.MALFORMED_STREAM)
        except (httpx.HTTPError, httpx.StreamError, OSError, UnicodeDecodeError) as exc:
            yield self._error(classify_exception(exc))


__all__ = [
    "DEFAULT_TIMEOUT_SECONDS",
    "GROQ_BASE_URL",
    "NVIDIA_BASE_URL",
    "OPENROUTER_BASE_URL",
    "HttpChatModel",
    "default_base_url",
]

