"""CP3 integration coverage across the registry, tools, manifest, and queries."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from mellow.application.queries import QueryContext, get_capability_manifest, get_health_report
from mellow.domain.self_model.manifest import build_manifest
from mellow.domain.tooling.registry import RegistryError, ToolRegistry
from mellow.features.capability_status import register as register_status
from mellow.features.screen_stub import register as register_screen
from mellow.ports.health import HealthStatus, HealthStatusKind
from mellow.ports.tool import PermissionCategory, ToolContext, ToolResult, ToolStatus
from mellow.shared.types import Ok


GENERATED = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


def make_registry() -> ToolRegistry:
    registry = ToolRegistry()
    register_screen(registry)
    register_status(registry)
    return registry


def test_registry_registration_is_sorted_and_rejects_duplicates_and_bad_schemas() -> None:
    registry = make_registry()
    assert [spec.name for spec in registry.specifications()] == ["capability_status", "screen_observation"]
    assert [feature.name for feature in registry.features()] == ["capability_status", "screen_observation"]

    with pytest.raises(RegistryError) as duplicate:
        register_status(registry)
    assert duplicate.value.code == "duplicate_tool"

    class InvalidSchema:
        name = "invalid_schema"
        description = "Invalid schema test tool"
        permission = PermissionCategory.NONE
        schema = {"type": "string"}

        def health(self) -> HealthStatus:
            return HealthStatus.available(self.name)

        async def invoke(self, args, context) -> ToolResult:
            del args, context
            return ToolResult.ok()

    with pytest.raises(RegistryError, match="schema is invalid"):
        registry.register(InvalidSchema())


def test_capability_status_reports_shape_and_screen_stub_does_not_capture() -> None:
    async def run() -> tuple[ToolResult, ToolResult, HealthStatus]:
        registry = make_registry()
        context = ToolContext("request-1", "trace-1")
        status_result = await registry.invoke("capability_status", {}, context)
        screen = registry.get("screen_observation")
        assert screen is not None
        return status_result, await registry.invoke("screen_observation", {}, context), screen.health()

    status_result, screen_result, screen_health = asyncio.run(run())
    assert status_result.status is ToolStatus.OK
    assert status_result.data is not None
    assert set(status_result.data) == {"tools", "features"}
    tools = {item["id"]: item for item in status_result.data["tools"]}  # type: ignore[index]
    assert set(tools) == {"capability_status", "screen_observation"}
    assert tools["capability_status"]["availability"] == "available"
    assert tools["screen_observation"]["availability"] == "unavailable"
    assert tools["screen_observation"]["health"]["reason"] == "not_implemented"
    assert screen_health.kind is HealthStatusKind.UNAVAILABLE
    assert screen_health.reason == "not_implemented"
    assert screen_result.status is ToolStatus.UNAVAILABLE
    assert screen_result.error_code == "screen_unavailable"
    assert screen_result.duration_ms == 0


def test_manifest_is_registry_owned_deterministic_and_retains_health_states() -> None:
    registry = make_registry()
    health = {
        "capability_status": HealthStatus.available("capability_status"),
        "screen_observation": HealthStatus.unavailable("screen_observation", "not_implemented"),
    }
    first = build_manifest(registry, health, GENERATED)
    second = build_manifest(registry, health, GENERATED)
    assert isinstance(first, Ok)
    assert first == second
    manifest = first.value
    assert [entry.id for entry in manifest.capabilities] == [
        spec.name for spec in registry.specifications()
    ]
    assert manifest.get("capability_status").availability is HealthStatusKind.AVAILABLE  # type: ignore[union-attr]
    screen = manifest.get("screen_observation")
    assert screen is not None
    assert screen.availability is HealthStatusKind.UNAVAILABLE
    assert screen.reason == "not_implemented"

    missing = build_manifest(registry, {"capability_status": health["capability_status"]}, GENERATED)
    assert isinstance(missing, Ok)
    assert missing.value.get("screen_observation").availability is HealthStatusKind.UNKNOWN  # type: ignore[union-attr]
    assert missing.value.get("screen_observation").reason == "health_not_checked"  # type: ignore[union-attr]
    assert set(entry.name for entry in missing.value.capabilities) == {
        spec.name for spec in registry.specifications()
    }


def test_queries_passthrough_existing_manifest_and_build_health_report() -> None:
    registry = make_registry()
    built = build_manifest(
        registry,
        {name: HealthStatus.available(name) for name in ("capability_status", "screen_observation")},
        GENERATED,
    )
    assert isinstance(built, Ok)

    passthrough = get_capability_manifest(QueryContext(registry, manifest=built.value))
    assert isinstance(passthrough, Ok)
    assert passthrough.value is built.value

    context = QueryContext(
        registry,
        health_snapshot={
            "screen_observation": HealthStatus.unavailable("screen_observation", "not_implemented"),
            "capability_status": HealthStatus.available("capability_status"),
        },
    )
    rebuilt = get_capability_manifest(context, generated_at=GENERATED)
    report = get_health_report(context)
    assert isinstance(rebuilt, Ok)
    assert isinstance(report, Ok)
    assert [status.component for status in report.value] == ["capability_status", "screen_observation"]
    assert rebuilt.value.get("screen_observation").reason == "not_implemented"  # type: ignore[union-attr]


def test_manifest_has_no_capabilities_outside_registry() -> None:
    registry = make_registry()
    result = build_manifest(registry, None, GENERATED)
    assert isinstance(result, Ok)
    assert {entry.name for entry in result.value.capabilities} == {
        spec.name for spec in registry.specifications()
    }
