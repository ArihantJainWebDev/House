"""Generated, immutable view of the capabilities registered in Mellow.

The manifest has no capability catalogue of its own.  Every entry is projected
from the registry's validated ToolSpec values and an injected health snapshot.
Health polling and tool invocation belong to other layers.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from types import MappingProxyType

from mellow.domain.tooling.registry import ToolRegistry
from mellow.ports.health import HealthStatus, HealthStatusKind
from mellow.ports.tool import (
    MAX_DESCRIPTION_LENGTH,
    MAX_IDENTIFIER_LENGTH,
    JsonValue,
    PermissionCategory,
    freeze_json_object,
)
from mellow.shared.errors import ValidationError
from mellow.shared.types import Err, Ok, Result

_SAFE_NAME = re.compile(r"[a-z0-9][a-z0-9_.:/@+\-]*\Z")
MAX_REASON_LENGTH = 64
_SAFE_REASON = re.compile(r"[a-z0-9][a-z0-9_.\-]*\Z")


def _safe_text(value: object, *, field: str, maximum: int, pattern: re.Pattern[str] | None = None) -> str:
    if not isinstance(value, str) or not 0 < len(value) <= maximum:
        raise ValidationError(f"{field} must be a bounded non-empty string")
    if pattern is not None and pattern.fullmatch(value) is None:
        raise ValidationError(f"{field} must be a safe identifier")
    return value


def _utc(value: object) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValidationError("generated_at must be timezone-aware")
    return value.astimezone(UTC)


def _availability(value: object) -> HealthStatusKind:
    try:
        return HealthStatusKind(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError("availability must be a known health status") from exc


@dataclass(frozen=True, slots=True)
class CapabilityEntry:
    """One code-registered capability and its latest known availability."""

    name: str
    description: str
    permission: PermissionCategory
    availability: HealthStatusKind
    reason: str | None = None
    schema: Mapping[str, JsonValue] = MappingProxyType({})

    def __post_init__(self) -> None:
        _safe_text(self.name, field="capability name", maximum=MAX_IDENTIFIER_LENGTH, pattern=_SAFE_NAME)
        _safe_text(self.description, field="capability description", maximum=MAX_DESCRIPTION_LENGTH)
        try:
            permission = PermissionCategory(self.permission)
        except (TypeError, ValueError) as exc:
            raise ValidationError("permission must be a known permission category") from exc
        availability = _availability(self.availability)
        if self.reason is not None:
            _safe_text(self.reason, field="capability reason", maximum=MAX_REASON_LENGTH, pattern=_SAFE_REASON)
        if availability is HealthStatusKind.AVAILABLE and self.reason is not None:
            raise ValidationError("available capability cannot carry a reason")
        if availability is not HealthStatusKind.AVAILABLE and self.reason is None:
            raise ValidationError("unavailable or unknown capability requires a reason")
        if not isinstance(self.schema, Mapping):
            raise ValidationError("capability schema must be an object")
        object.__setattr__(self, "permission", permission)
        object.__setattr__(self, "availability", availability)
        object.__setattr__(self, "schema", freeze_json_object(self.schema, field="capability schema"))

    @property
    def id(self) -> str:
        """Stable manifest spelling for consumers that use capability IDs."""
        return self.name


@dataclass(frozen=True, slots=True)
class CapabilityManifest:
    """Versioned, deterministic snapshot of the registered capability set."""

    schema_version: int
    generated_at: datetime
    capabilities: tuple[CapabilityEntry, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.schema_version, int) or isinstance(self.schema_version, bool) or self.schema_version < 1:
            raise ValidationError("schema_version must be a positive integer")
        generated_at = _utc(self.generated_at)
        if not isinstance(self.capabilities, tuple):
            raise ValidationError("capabilities must be an immutable tuple")
        if any(not isinstance(entry, CapabilityEntry) for entry in self.capabilities):
            raise ValidationError("capabilities must contain CapabilityEntry values")
        ordered = tuple(sorted(self.capabilities, key=lambda entry: entry.name))
        if ordered != self.capabilities:
            raise ValidationError("capabilities must be sorted by name")
        if len({entry.name for entry in self.capabilities}) != len(self.capabilities):
            raise ValidationError("capability names must be unique")
        object.__setattr__(self, "generated_at", generated_at)

    def get(self, name: str) -> CapabilityEntry | None:
        """Return a capability by name, or ``None`` when it is not registered."""
        return next((entry for entry in self.capabilities if entry.name == name), None)


def _entry(spec: object, status: HealthStatus | None) -> CapabilityEntry:
    if status is None:
        availability = HealthStatusKind.UNKNOWN
        reason: str | None = "health_not_checked"
    else:
        if not isinstance(status, HealthStatus):
            raise ValidationError("health values must be HealthStatus instances")
        availability = status.kind
        reason = None if availability is HealthStatusKind.AVAILABLE else status.reason
    return CapabilityEntry(
        name=spec.name,
        description=spec.description,
        permission=spec.permission,
        availability=availability,
        reason=reason,
        schema=spec.schema,
    )


def build_manifest(
    registry: ToolRegistry,
    health: Mapping[str, HealthStatus] | None,
    generated_at: datetime,
) -> Result[CapabilityManifest, ValidationError]:
    """Build a manifest from registry specifications and an injected snapshot.

    This function does not inspect or invoke registered tools.  A missing health
    observation is retained as ``unknown`` so the registry remains the source of
    truth for the known capability set.
    """

    try:
        if not isinstance(registry, ToolRegistry):
            raise ValidationError("registry must be a ToolRegistry")
        if health is not None and not isinstance(health, Mapping):
            raise ValidationError("health must be a mapping or None")
        normalized_at = _utc(generated_at)
        statuses: Mapping[str, HealthStatus] = {} if health is None else health
        entries = tuple(_entry(spec, statuses.get(spec.name)) for spec in registry.specifications())
        return Ok(CapabilityManifest(schema_version=1, generated_at=normalized_at, capabilities=entries))
    except ValidationError as error:
        return Err(error)
