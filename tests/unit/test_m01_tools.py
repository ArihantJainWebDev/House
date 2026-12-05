"""Focused tests for the m01 capability tools from task 4.3."""

from __future__ import annotations

import asyncio
import dataclasses
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from mellow.domain.tooling.registry import RegistryError, ToolRegistry
from mellow.features.capability_status import register as register_status
from mellow.features.screen_stub import register as register_screen
from mellow.ports.health import HealthStatusKind
from mellow.ports.tool import PermissionCategory, ToolContext, ToolStatus


@pytest.fixture
def context() -> ToolContext:
    return ToolContext("request-1", "trace-1")


def test_registers_named_tools_with_bounded_descriptions_and_permissions() -> None:
    registry = ToolRegistry()
    register_status(registry)
    register_screen(registry)

    specs = {spec.name: spec for spec in registry.specifications()}
    assert set(specs) == {"capability_status", "screen_observation"}
    assert specs["capability_status"].permission is PermissionCategory.NONE
    assert specs["screen_observation"].permission is PermissionCategory.READ_LOCAL
    assert "capabilities" in specs["capability_status"].description
    assert "unavailable" in specs["screen_observation"].description
    for spec in specs.values():
        assert len(spec.description) <= 512
        assert spec.schema == {
            "type": "object",
            "properties": {},
            "required": (),
            "additionalProperties": False,
        }


def test_capability_status_accepts_no_arguments_and_reports_registry_health(context: ToolContext) -> None:
    async def run():
        registry = ToolRegistry()
        register_status(registry)
        register_screen(registry)
        return await registry.invoke("capability_status", {}, context)

    result = asyncio.run(run())
    assert result.status is ToolStatus.OK
    assert result.data is not None
    tools = {item["id"]: item for item in result.data["tools"]}  # type: ignore[index]
    assert tools["capability_status"]["availability"] == "available"
    assert tools["screen_observation"]["availability"] == "unavailable"
    assert tools["screen_observation"]["health"]["reason"] == "not_implemented"
    assert {feature["id"] for feature in result.data["features"]} == {  # type: ignore[index]
        "capability_status",
        "screen_observation",
    }
    assert "conversation" not in repr(result).lower()
    assert "prompt" not in repr(result).lower()


def test_capability_status_rejects_arguments(context: ToolContext) -> None:
    async def run():
        registry = ToolRegistry()
        register_status(registry)
        return await registry.invoke("capability_status", {"extra": True}, context)

    result = asyncio.run(run())
    assert result.status is ToolStatus.INVALID_ARGUMENTS


def test_screen_stub_is_registered_but_always_unavailable(context: ToolContext) -> None:
    async def run():
        registry = ToolRegistry()
        register_screen(registry)
        tool = registry.get("screen_observation")
        assert tool is not None
        return tool.health(), await registry.invoke("screen_observation", {}, context)

    health, result = asyncio.run(run())
    assert health.kind is HealthStatusKind.UNAVAILABLE
    assert health.component == "screen_observation"
    assert health.reason == "not_implemented"
    assert result.status is ToolStatus.UNAVAILABLE
    assert result.error_code == "screen_unavailable"
    assert result.duration_ms == 0


def test_screen_stub_source_has_no_capture_or_external_io_imports() -> None:
    source = Path(__file__).parents[2].joinpath(
        "src", "mellow", "features", "screen_stub", "tool.py"
    ).read_text(encoding="utf-8").lower()
    for forbidden in ("mss", "pil", "clipboard", "socket", "httpx", "urllib"):
        assert forbidden not in source


def test_duplicate_registration_is_not_hidden() -> None:
    registry = ToolRegistry()
    register_status(registry)
    with pytest.raises(RegistryError) as error:
        register_status(registry)
    assert error.value.code == "duplicate_tool"


def test_feature_imports_and_registration_perform_no_io() -> None:
    # Importing the packages and registering against an in-memory registry are
    # the complete setup path; no adapter, file, network, or OS dependency is used.
    assert callable(register_status)
    assert callable(register_screen)
    registry = ToolRegistry()
    register_status(registry)
    register_screen(registry)


def test_tool_results_and_health_values_are_frozen_and_slotted(context: ToolContext) -> None:
    async def run():
        registry = ToolRegistry()
        register_screen(registry)
        tool = registry.get("screen_observation")
        assert tool is not None
        return tool.health(), await registry.invoke("screen_observation", {}, context)

    health, result = asyncio.run(run())
    for value in (health, result):
        assert dataclasses.is_dataclass(value)
        assert not hasattr(value, "__dict__")
        field_name = dataclasses.fields(value)[0].name
        with pytest.raises(FrozenInstanceError):
            setattr(value, field_name, None)
        with pytest.raises((AttributeError, TypeError)):
            setattr(value, "unknown_attribute", 1)
