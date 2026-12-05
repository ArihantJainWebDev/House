"""Tool port contracts and immutable tool value types.

Tool names and schemas are code-owned. Screen, web, and document text is data
and cannot grant permission. Arguments are validated before invocation. An
unavailable tool reports ``unavailable`` rather than being treated as absent.
This module defines contracts only; registry, validation dispatch, and
permission enforcement belong to later layers.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Protocol, TypeAlias

from mellow.ports.health import HealthStatus
from mellow.shared.errors import ValidationError
from mellow.shared.ids import RequestId, TraceId
from mellow.shared.types import Err, Ok, Result

MAX_IDENTIFIER_LENGTH = 64
MAX_DESCRIPTION_LENGTH = 512
MAX_ERROR_CODE_LENGTH = 64
_SAFE_IDENTIFIER = re.compile(r"[a-z0-9][a-z0-9_.:/@+\-]*\Z")

JsonScalar: TypeAlias = None | bool | int | float | str
JsonValue: TypeAlias = JsonScalar | tuple["JsonValue", ...] | Mapping[str, "JsonValue"]
JsonObject: TypeAlias = Mapping[str, JsonValue]


class PermissionCategory(StrEnum):
    """Closed permission vocabulary; enforcement is outside this port."""

    NONE = "none"
    READ_LOCAL = "read_local"
    EXTERNAL_ACTION = "external_action"
    PUBLISH = "publish"
    DESTRUCTIVE = "destructive"


class ToolStatus(StrEnum):
    """Closed result status vocabulary."""

    OK = "ok"
    ERROR = "error"
    UNAVAILABLE = "unavailable"
    INVALID_ARGUMENTS = "invalid_arguments"


def _safe_identifier(value: str, *, field: str, maximum: int = MAX_IDENTIFIER_LENGTH) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= maximum or _SAFE_IDENTIFIER.fullmatch(value) is None:
        raise ValidationError(f"{field} must be a short safe identifier")
    return value


def _freeze_json(value: object, *, field: str = "value") -> JsonValue:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValidationError(f"{field} must contain JSON-compatible values")
        return value
    if isinstance(value, Mapping):
        frozen: dict[str, JsonValue] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValidationError(f"{field} must contain string keys")
            frozen[key] = _freeze_json(item, field=field)
        return MappingProxyType(frozen)
    if isinstance(value, (list, tuple)):
        return tuple(_freeze_json(item, field=field) for item in value)
    raise ValidationError(f"{field} must contain JSON-compatible values")


def freeze_json_object(value: Mapping[str, object], *, field: str = "mapping") -> Mapping[str, JsonValue]:
    """Return a recursively immutable copy of a JSON object mapping."""
    frozen = _freeze_json(value, field=field)
    if not isinstance(frozen, Mapping):
        raise ValidationError(f"{field} must be a JSON object")
    return frozen


@dataclass(frozen=True, slots=True)
class ToolContext:
    """Minimal request context safe to pass to a Tool.

    Raw conversation text and secrets are intentionally absent.  Validation
    and sensitivity checks happen in the application and registry layers.
    """

    request_id: RequestId | str
    trace_id: TraceId | str
    metadata: Mapping[str, JsonValue] = MappingProxyType({})

    def __post_init__(self) -> None:
        _safe_identifier(str(self.request_id), field="request_id", maximum=MAX_IDENTIFIER_LENGTH)
        _safe_identifier(str(self.trace_id), field="trace_id", maximum=MAX_IDENTIFIER_LENGTH)
        object.__setattr__(self, "metadata", freeze_json_object(self.metadata, field="metadata"))


@dataclass(frozen=True, slots=True)
class ToolResult:
    """Safe value returned by a Tool invocation."""

    status: ToolStatus | str
    data: Mapping[str, JsonValue] | None = None
    error_code: str | None = None
    duration_ms: float = 0.0

    def __post_init__(self) -> None:
        try:
            status = ToolStatus(self.status)
        except (TypeError, ValueError) as exc:
            raise ValidationError("status must be a known tool result status") from exc
        if not isinstance(self.duration_ms, (int, float)) or isinstance(self.duration_ms, bool):
            raise ValidationError("duration_ms must be non-negative")
        if not math.isfinite(self.duration_ms) or self.duration_ms < 0:
            raise ValidationError("duration_ms must be non-negative")
        if self.data is not None:
            object.__setattr__(self, "data", freeze_json_object(self.data, field="data"))
        if self.error_code is not None:
            _safe_identifier(self.error_code, field="error_code", maximum=MAX_ERROR_CODE_LENGTH)
        if status is ToolStatus.OK and self.error_code is not None:
            raise ValidationError("ok result cannot carry an error code")
        if status is not ToolStatus.OK and self.error_code is None:
            raise ValidationError("non-ok result requires an error code")
        object.__setattr__(self, "status", status)

    @classmethod
    def ok(cls, data: Mapping[str, object] | None = None, duration_ms: float = 0.0) -> ToolResult:
        return cls(ToolStatus.OK, data, None, duration_ms)

    @classmethod
    def error(cls, error_code: str, data: Mapping[str, object] | None = None, duration_ms: float = 0.0) -> ToolResult:
        return cls(ToolStatus.ERROR, data, error_code, duration_ms)

    @classmethod
    def unavailable(cls, error_code: str = "unavailable", duration_ms: float = 0.0) -> ToolResult:
        return cls(ToolStatus.UNAVAILABLE, None, error_code, duration_ms)

    @classmethod
    def invalid_arguments(cls, error_code: str = "invalid_arguments", duration_ms: float = 0.0) -> ToolResult:
        return cls(ToolStatus.INVALID_ARGUMENTS, None, error_code, duration_ms)


def make_tool_result(
    status: ToolStatus | str,
    data: Mapping[str, object] | None = None,
    error_code: str | None = None,
    duration_ms: float = 0.0,
) -> Result[ToolResult, ValidationError]:
    """Construct a ToolResult as a Result for expected validation failures."""
    try:
        return Ok(ToolResult(status, data, error_code, duration_ms))
    except ValidationError as error:
        return Err(error)


class Tool(Protocol):
    """A code-registered capability offered to the reasoning loop.

    ``schema`` is a JSON Schema object owned by code. The registry validates
    arguments before calling ``invoke``; this protocol does not enforce
    permissions or dispatch policy.
    """

    @property
    def name(self) -> str: ...

    @property
    def description(self) -> str: ...

    @property
    def permission(self) -> PermissionCategory: ...

    @property
    def schema(self) -> Mapping[str, JsonValue]: ...

    def health(self) -> HealthStatus: ...

    async def invoke(self, args: Mapping[str, object], context: ToolContext) -> ToolResult: ...
