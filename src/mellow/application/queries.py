"""Read-only application queries for capabilities and component health.

The query layer only projects already-registered domain state.  Health polling
belongs to :mod:`mellow.domain.health.monitor`; this module never invokes a
Tool or reads a clock, filesystem, network, or settings.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType

from mellow.domain.self_model.manifest import CapabilityManifest, build_manifest
from mellow.domain.tooling.registry import ToolRegistry
from mellow.ports.health import HealthStatus
from mellow.shared.errors import InternalError, MellowError, ValidationError
from mellow.shared.types import Err, Ok, Result


@dataclass(frozen=True, slots=True)
class QueryContext:
    """Immutable dependencies and latest snapshots needed by application queries."""

    registry: ToolRegistry
    manifest: CapabilityManifest | None = None
    health_snapshot: Mapping[str, HealthStatus] | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.registry, ToolRegistry):
            raise ValidationError("registry is required")
        if self.manifest is not None and not isinstance(self.manifest, CapabilityManifest):
            raise ValidationError("manifest must be a CapabilityManifest or None")
        if self.health_snapshot is not None:
            if not isinstance(self.health_snapshot, Mapping):
                raise ValidationError("health snapshot must be a mapping or None")
            snapshot = {}
            for component, status in self.health_snapshot.items():
                if not isinstance(component, str) or not isinstance(status, HealthStatus):
                    raise ValidationError("health snapshot contains invalid data")
                if component != status.component:
                    raise ValidationError("health snapshot component does not match its key")
                snapshot[component] = status
            object.__setattr__(self, "health_snapshot", MappingProxyType(snapshot))


def _safe_unexpected(code: str) -> Err[MellowError]:
    return Err(InternalError(code=code))


def get_capability_manifest(
    context: QueryContext,
    generated_at: datetime | None = None,
) -> Result[CapabilityManifest, MellowError]:
    """Return the current manifest, rebuilding it when no snapshot is supplied.

    ``generated_at`` is required only when a fresh manifest must be built.  The
    query does not read the clock and never creates capabilities beyond those
    currently present in the registry.
    """

    try:
        if not isinstance(context, QueryContext):
            return Err(ValidationError("query context is invalid"))
        if context.manifest is not None:
            return Ok(context.manifest)
        if generated_at is None:
            return Err(ValidationError("manifest timestamp is required", code="generated_at_required"))
        result = build_manifest(context.registry, context.health_snapshot, generated_at)
        if isinstance(result, Err):
            return Err(result.error)
        return Ok(result.value)
    except MellowError as error:
        return Err(error)
    except Exception:
        return _safe_unexpected("manifest_query_failed")


def get_health_report(context: QueryContext) -> Result[tuple[HealthStatus, ...], MellowError]:
    """Return checked health statuses in deterministic component-name order."""

    try:
        if not isinstance(context, QueryContext):
            return Err(ValidationError("query context is invalid"))
        if context.health_snapshot is None or not context.health_snapshot:
            return Err(ValidationError("health has not been checked", code="health_not_checked"))
        statuses = tuple(context.health_snapshot[name] for name in sorted(context.health_snapshot))
        return Ok(statuses)
    except MellowError as error:
        return Err(error)
    except Exception:
        return _safe_unexpected("health_query_failed")


__all__ = ["QueryContext", "get_capability_manifest", "get_health_report"]
