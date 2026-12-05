"""Tool for reporting the registry's current capabilities and health."""

from __future__ import annotations

from collections.abc import Mapping

from mellow.domain.tooling.registry import ToolRegistry
from mellow.ports.health import HealthStatus
from mellow.ports.tool import PermissionCategory, ToolContext, ToolResult

_NAME = "capability_status"
_SCHEMA = {
    "type": "object",
    "properties": {},
    "required": [],
    "additionalProperties": False,
}
_DESCRIPTION = "Reports registered Mellow capabilities and their current health."


def _health_data(status: HealthStatus) -> dict[str, str]:
    return {
        "component": status.component,
        "kind": status.kind.value,
        "reason": status.reason,
    }


class _CapabilityStatusTool:
    name = _NAME
    description = _DESCRIPTION
    permission = PermissionCategory.NONE
    schema = _SCHEMA

    def __init__(self, registry: ToolRegistry) -> None:
        self._registry = registry

    def health(self) -> HealthStatus:
        return HealthStatus.available(self.name)

    async def invoke(self, args: Mapping[str, object], context: ToolContext) -> ToolResult:
        del args, context
        tools = []
        for spec in self._registry.specifications():
            tool = self._registry.get(spec.name)
            if tool is None:
                continue
            status = tool.health()
            tools.append(
                {
                    "id": spec.name,
                    "description": spec.description,
                    "permission": spec.permission.value,
                    "availability": status.kind.value,
                    "health": _health_data(status),
                }
            )

        features = [
            {"id": feature.name, "metadata": dict(feature.metadata)}
            for feature in self._registry.features()
        ]
        return ToolResult.ok({"tools": tools, "features": features})


def register(registry: ToolRegistry) -> None:
    """Register the capability-status tool and its minimal feature metadata."""
    registry.register(_CapabilityStatusTool(registry))
    registry.register_feature(_NAME, {"kind": "tool", "status": "functional"})
