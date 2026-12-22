"""Provider error vocabulary and classification (the single shared table).

Every provider failure, from any adapter, is reduced to one ``ProviderErrorCode``.
Each code has a fixed ``retryable`` flag and a fixed ``safe_message``, both
defined once in ``_TABLE``. Adapters and the scripted fake import this module
so they cannot disagree.

Safety (requirement 4.5)
------------------------
No code path here can place a raw body, header, URL query or key into any
field. The only free-form inputs are:

* an HTTP status code (``int``), and
* the type names found on an exception's MRO (``type(exc).__mro__``).

Classification never reads ``str(exc)``, ``exc.args``, ``exc.request``,
``exc.response``, headers or bodies. ``safe_message`` always comes from the
fixed table; ``ProviderError`` rejects any other value at construction.
``provider`` and ``model`` are configuration identifiers (for example
``"groq"`` and a model id), never provider output.

``unknown`` policy
------------------
An unclassified failure is NOT retryable. Falling over silently on something
we do not understand could hide a misconfiguration, so it fails fast with a
typed error instead (design: no silent fallback that hides misconfiguration).

Exception matching
------------------
``domain`` must not import ``httpx`` or any SDK, so exceptions are matched by
class name along the MRO (for example ``httpx.ReadTimeout`` has
``TimeoutException`` in its MRO). Categories are checked in priority order:
timeout, malformed stream, connection, configuration. ``TimeoutError`` is an
``OSError`` subclass, so timeout must win over the generic ``OSError`` rule.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType

from mellow.ports.chat_model import ErrorEvent


class ProviderErrorCode(StrEnum):
    """Closed set of provider failure codes. Values are the wire/trace codes."""

    TIMEOUT = "timeout"
    CONNECTION = "connection"
    RATE_LIMITED = "rate_limited"
    SERVER_ERROR = "server_error"
    MALFORMED_STREAM = "malformed_stream"
    AUTH = "auth"
    FORBIDDEN = "forbidden"
    NOT_FOUND = "not_found"
    INVALID_REQUEST = "invalid_request"
    CONFIGURATION = "configuration"
    NO_PROVIDER = "provider_unavailable"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class _Entry:
    retryable: bool
    safe_message: str


_C = ProviderErrorCode

_TABLE: MappingProxyType[ProviderErrorCode, _Entry] = MappingProxyType(
    {
        # Retryable: the next provider in the chain may succeed.
        _C.TIMEOUT: _Entry(True, "The model provider timed out."),
        _C.CONNECTION: _Entry(True, "Could not connect to the model provider."),
        _C.RATE_LIMITED: _Entry(True, "The model provider is rate limiting requests."),
        _C.SERVER_ERROR: _Entry(True, "The model provider reported a server error."),
        _C.MALFORMED_STREAM: _Entry(True, "The model provider sent a malformed response stream."),
        # Fatal: fail fast, never hide a misconfiguration behind a fallback.
        _C.AUTH: _Entry(False, "The model provider rejected the credentials."),
        _C.FORBIDDEN: _Entry(False, "The model provider refused access to this resource."),
        _C.NOT_FOUND: _Entry(False, "The model provider could not find the model or endpoint."),
        _C.INVALID_REQUEST: _Entry(False, "The model provider rejected the request as invalid."),
        _C.CONFIGURATION: _Entry(False, "The model provider is not configured correctly."),
        # Fatal: routing found no candidate at all (nothing configured,
        # nothing reachable). Requirement 8: the reply fails safely and typed.
        _C.NO_PROVIDER: _Entry(False, "No model provider is available."),
        _C.UNKNOWN: _Entry(False, "The model provider call failed for an unrecognised reason."),
    }
)

SAFE_MESSAGES: frozenset[str] = frozenset(e.safe_message for e in _TABLE.values())
"""Every message a ``ProviderError`` may carry."""


def is_retryable(code: ProviderErrorCode) -> bool:
    """Fixed retryability for ``code``."""
    return _TABLE[code].retryable


def safe_message_for(code: ProviderErrorCode) -> str:
    """Fixed safe message for ``code``."""
    return _TABLE[code].safe_message


@dataclass(frozen=True, slots=True)
class ProviderError:
    """A normalised provider failure as a value.

    ``retryable`` is derived from the table and cannot be passed in.
    ``safe_message`` defaults to the table message and any other value is
    rejected. Build with ``ProviderError.of(code, provider, model)``.
    """

    code: ProviderErrorCode
    provider: str
    model: str
    retryable: bool = field(init=False)
    safe_message: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.code, ProviderErrorCode):
            raise TypeError("code must be a ProviderErrorCode")
        entry = _TABLE[self.code]
        object.__setattr__(self, "retryable", entry.retryable)
        object.__setattr__(self, "safe_message", entry.safe_message)
        # Defensive: the message must be one of the fixed table messages.
        if self.safe_message not in SAFE_MESSAGES:  # pragma: no cover - unreachable by design
            raise ValueError("safe_message is not from the fixed table")

    @classmethod
    def of(cls, code: ProviderErrorCode, provider: str, model: str) -> ProviderError:
        return cls(code=code, provider=provider, model=model)

    def to_error_event(self) -> ErrorEvent:
        """The port-level event for this error (code string, safe message, retryable)."""
        return ErrorEvent(
            code=self.code.value,
            safe_message=self.safe_message,
            retryable=self.retryable,
        )


def classify_http_status(status: int) -> ProviderErrorCode:
    """Map an HTTP status to a code. Pure; uses only the integer."""
    if status == 401:
        return _C.AUTH
    if status == 403:
        return _C.FORBIDDEN
    if status == 404:
        return _C.NOT_FOUND
    if status == 408:
        return _C.TIMEOUT
    if status == 429:
        return _C.RATE_LIMITED
    if 400 <= status <= 499:
        return _C.INVALID_REQUEST
    if 500 <= status <= 599:
        return _C.SERVER_ERROR
    return _C.UNKNOWN


# Class names matched along the exception MRO, by priority (see module docstring).
_TIMEOUT_NAMES = frozenset(
    {
        "TimeoutError",
        "TimeoutException",
        "ConnectTimeout",
        "ReadTimeout",
        "WriteTimeout",
        "PoolTimeout",
        "APITimeoutError",
    }
)
_MALFORMED_NAMES = frozenset(
    {"JSONDecodeError", "UnicodeDecodeError", "DecodingError", "MalformedStreamError"}
)
_CONNECTION_NAMES = frozenset(
    {
        "ConnectionError",
        "ConnectError",
        "NetworkError",
        "ReadError",
        "WriteError",
        "CloseError",
        "RemoteProtocolError",
        "APIConnectionError",
        "OSError",
    }
)
_CONFIGURATION_NAMES = frozenset({"ConfigurationError"})

_EXCEPTION_RULES: tuple[tuple[frozenset[str], ProviderErrorCode], ...] = (
    (_TIMEOUT_NAMES, _C.TIMEOUT),
    (_MALFORMED_NAMES, _C.MALFORMED_STREAM),
    (_CONNECTION_NAMES, _C.CONNECTION),
    (_CONFIGURATION_NAMES, _C.CONFIGURATION),
)


def classify_exception(exc: BaseException) -> ProviderErrorCode:
    """Map an exception to a code using only its class names on the MRO.

    Never reads the message, args, request, response, headers or body.
    """
    names = {cls.__name__ for cls in type(exc).__mro__}
    for rule_names, code in _EXCEPTION_RULES:
        if names & rule_names:
            return code
    return _C.UNKNOWN
