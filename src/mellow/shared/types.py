"""Minimal shared value types."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import NewType

from mellow.shared.errors import ValidationError

UtcTimestamp = NewType("UtcTimestamp", datetime)


@dataclass(frozen=True)
class Ok[T]:
    """Successful result carrying ``value``."""

    value: T


@dataclass(frozen=True)
class Err[E]:
    """Expected failure carrying ``error``."""

    error: E


type Result[T, E] = Ok[T] | Err[E]


def utc_timestamp(value: datetime) -> Result[UtcTimestamp, ValidationError]:
    """Normalise a timezone-aware datetime to UTC; a naive datetime is an expected failure."""
    if value.tzinfo is None or value.utcoffset() is None:
        return Err(ValidationError("timestamp must be timezone-aware"))
    return Ok(UtcTimestamp(value.astimezone(UTC)))
