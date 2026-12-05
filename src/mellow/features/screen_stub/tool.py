"""Non-functional, registered screen-observation capability seam."""

from __future__ import annotations

from collections.abc import Mapping

from mellow.domain.tooling.registry import ToolRegistry
from mellow.ports.health import HealthStatus
from mellow.ports.tool import PermissionCategory, ToolContext, ToolResult

_NAME = "screen_observation"
_SCHEMA = {
    "type": "object",
    "properties": {},
    "required": [],
    "additionalProperties": False,
}
_DESCRIPTION = "Screen observation capability seam; unavailable in m01."


class _ScreenObservationStub:
    name = _NAME
    description = _DESCRIPTION
    permission = PermissionCategory.READ_LOCAL
    schema = _SCHEMA

    def health(self) -> HealthStatus:
        return HealthStatus.unavailable(self.name, "not_implemented")

    async def invoke(self, args: Mapping[str, object], context: ToolContext) -> ToolResult:
        del args, context
        return ToolResult.unavailable(error_code="screen_unavailable", duration_ms=0)


def register(registry: ToolRegistry) -> None:
    """Register screen observation as an explicit unavailable capability."""
    registry.register(_ScreenObservationStub())
    registry.register_feature(_NAME, {"kind": "tool", "status": "unavailable"})
