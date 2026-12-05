from datetime import UTC, datetime, timedelta, timezone
from types import MappingProxyType

import pytest

from mellow.domain.self_model.manifest import CapabilityEntry, CapabilityManifest, build_manifest
from mellow.domain.tooling.registry import ToolRegistry
from mellow.features.capability_status.tool import register as register_status
from mellow.features.screen_stub.tool import register as register_screen
from mellow.ports.health import HealthStatus
from mellow.ports.tool import PermissionCategory
from mellow.shared.errors import ValidationError
from mellow.shared.types import Err, Ok


GENERATED = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone(timedelta(hours=2)))


def make_registry() -> ToolRegistry:
    registry = ToolRegistry()
    register_status(registry)
    register_screen(registry)
    return registry


def test_manifest_projects_registered_tools_and_preserves_unavailable() -> None:
    registry = make_registry()
    result = build_manifest(
        registry,
        {
            "capability_status": HealthStatus.available("capability_status"),
            "screen_observation": HealthStatus.unavailable("screen_observation", "not_implemented"),
        },
        GENERATED,
    )

    assert isinstance(result, Ok)
    manifest = result.value
    assert [entry.name for entry in manifest.capabilities] == ["capability_status", "screen_observation"]
    status = manifest.get("capability_status")
    screen = manifest.get("screen_observation")
    assert status is not None and status.availability.value == "available" and status.reason is None
    assert screen is not None and screen.availability.value == "unavailable"
    assert screen.reason == "not_implemented"
    assert manifest.generated_at == datetime(2026, 1, 2, 1, 4, 5, tzinfo=UTC)


def test_missing_health_is_unknown_and_no_extra_capability_is_created() -> None:
    registry = make_registry()
    result = build_manifest(registry, {"not_registered": HealthStatus.available("not_registered")}, GENERATED)

    assert isinstance(result, Ok)
    assert [(entry.name, entry.availability.value, entry.reason) for entry in result.value.capabilities] == [
        ("capability_status", "unknown", "health_not_checked"),
        ("screen_observation", "unknown", "health_not_checked"),
    ]
    assert result.value.get("not_registered") is None


def test_manifest_uses_registry_permission_and_schema() -> None:
    registry = make_registry()
    result = build_manifest(registry, None, GENERATED)

    assert isinstance(result, Ok)
    status = result.value.get("capability_status")
    screen = result.value.get("screen_observation")
    assert status is not None and status.permission is PermissionCategory.NONE
    assert screen is not None and screen.permission is PermissionCategory.READ_LOCAL
    assert status.schema == {"type": "object", "properties": {}, "required": (), "additionalProperties": False}


def test_manifest_and_entries_are_immutable() -> None:
    registry = make_registry()
    result = build_manifest(registry, None, GENERATED)
    assert isinstance(result, Ok)
    manifest = result.value
    entry = manifest.capabilities[0]

    with pytest.raises((AttributeError, TypeError)):
        manifest.schema_version = 2  # type: ignore[misc]
    with pytest.raises((AttributeError, TypeError)):
        entry.name = "changed"  # type: ignore[misc]
    with pytest.raises(TypeError):
        entry.schema["type"] = "string"  # type: ignore[index]
    assert isinstance(entry.schema, MappingProxyType)


def test_invalid_timestamps_and_unsafe_values_are_rejected() -> None:
    registry = make_registry()
    result = build_manifest(registry, None, datetime(2026, 1, 2))
    assert isinstance(result, Err)
    assert isinstance(result.error, ValidationError)

    with pytest.raises(ValidationError):
        CapabilityEntry("Bad Name", "description", PermissionCategory.NONE, "available", None, {})
    with pytest.raises(ValidationError):
        CapabilityEntry("safe_name", "description", PermissionCategory.NONE, "unavailable", "not safe", {})


def test_manifest_generation_is_deterministic_and_does_not_invoke_tools() -> None:
    registry = ToolRegistry()
    calls = 0

    class Tool:
        name = "z_tool"
        description = "z"
        permission = PermissionCategory.NONE
        schema = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}

        def health(self):
            nonlocal calls
            calls += 1
            return HealthStatus.available(self.name)

        async def invoke(self, args, context):
            raise AssertionError("manifest generation must not invoke tools")

    registry.register(Tool())
    first = build_manifest(registry, None, GENERATED)
    second = build_manifest(registry, None, GENERATED)
    assert first == second
    assert calls == 0


def test_manifest_rejects_invalid_health_values_as_typed_error() -> None:
    registry = make_registry()
    result = build_manifest(registry, {"capability_status": object()}, GENERATED)  # type: ignore[dict-item]
    assert isinstance(result, Err)
    assert isinstance(result.error, ValidationError)
