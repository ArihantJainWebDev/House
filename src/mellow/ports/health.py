"""Health-check port types.

Health values contain only bounded identifiers and safe short codes.  They do
not carry provider messages, exception text, or other untrusted response data.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Protocol

from mellow.shared.errors import ValidationError
from mellow.shared.types import Err, Ok, Result

MAX_COMPONENT_LENGTH = 64
MAX_REASON_LENGTH = 64
_SAFE_CODE = re.compile(r"[a-z0-9][a-z0-9_.-]*\Z")


class HealthStatusKind(StrEnum):
    """The closed set of health states exposed by a component."""

    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    UNKNOWN = "unknown"


# A shorter alias is convenient for callers and keeps the public vocabulary
# aligned with the design document.
HealthKind = HealthStatusKind


def _safe_code(value: str, *, field: str, maximum: int) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= maximum or _SAFE_CODE.fullmatch(value) is None:
        raise ValidationError(f"{field} must be a short safe code")
    return value


def _checked_at(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValidationError("checked_at must be timezone-aware")
    return value.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class HealthStatus:
    """A safe health observation for one named component.

    ``component`` and ``reason`` are identifier-like codes, not free-form
    provider text.  ``checked_at`` is normalized to timezone-aware UTC when
    supplied.  Prefer the named factories when constructing observations.
    """

    kind: HealthStatusKind
    component: str
    reason: str
    checked_at: datetime | None = None

    def __post_init__(self) -> None:
        try:
            kind = HealthStatusKind(self.kind)
        except (TypeError, ValueError) as exc:
            raise ValidationError("kind must be a known health status") from exc
        _safe_code(self.component, field="component", maximum=MAX_COMPONENT_LENGTH)
        _safe_code(self.reason, field="reason", maximum=MAX_REASON_LENGTH)
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "checked_at", _checked_at(self.checked_at))
        if kind is HealthStatusKind.AVAILABLE and self.reason != "ok":
            raise ValidationError("available health status must use reason ok")

    @classmethod
    def available(cls, component: str, checked_at: datetime | None = None) -> HealthStatus:
        return cls(HealthStatusKind.AVAILABLE, component, "ok", checked_at)

    @classmethod
    def unavailable(cls, component: str, reason: str, checked_at: datetime | None = None) -> HealthStatus:
        return cls(HealthStatusKind.UNAVAILABLE, component, reason, checked_at)

    @classmethod
    def unknown(cls, component: str, reason: str, checked_at: datetime | None = None) -> HealthStatus:
        return cls(HealthStatusKind.UNKNOWN, component, reason, checked_at)


class HealthCheck(Protocol):
    """A bounded-by-the-caller asynchronous health check."""

    @property
    def name(self) -> str: ...

    async def check(self) -> HealthStatus: ...


def make_health_status(
    kind: HealthStatusKind | str,
    component: str,
    reason: str,
    checked_at: datetime | None = None,
) -> Result[HealthStatus, ValidationError]:
    """Construct a status as a Result for expected validation failures."""
    try:
        return Ok(HealthStatus(kind, component, reason, checked_at))
    except ValidationError as error:
        return Err(error)
