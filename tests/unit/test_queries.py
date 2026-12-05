"""Focused tests for application capability and health queries."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from types import MappingProxyType

import pytest

from mellow.application.queries import QueryContext, get_capability_manifest, get_health_report
from mellow.domain.self_model.manifest import build_manifest
from mellow.domain.tooling.registry import ToolRegistry
from mellow.features.capability_status import register as register_status
from mellow.features.screen_stub import register as register_screen
from mellow.ports.health import HealthStatus
from mellow.shared.errors import ValidationError
from mellow.shared.types import Err, Ok

FIXED = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


def registry() -> ToolRegistry:
    value = ToolRegistry()
    register_status(value)
    register_screen(value)
    return value


def test_current_manifest_is_returned_without_rebuilding() -> None:
    value = registry()
    built = build_manifest(value, None, FIXED)
    assert isinstance(built, Ok)
    context = QueryContext(value, built.value)

    result = get_capability_manifest(context)

    assert isinstance(result, Ok)
    assert result.value is built.value


def test_absent_manifest_uses_injected_timestamp_and_retains_unavailable_capability() -> None:
    value = registry()
    context = QueryContext(
        value,
        health_snapshot={
            "screen_observation": HealthStatus.unavailable("screen_observation", "not_implemented"),
            "capability_status": HealthStatus.available("capability_status"),
        },
    )

    result = get_capability_manifest(context, generated_at=FIXED)

    assert isinstance(result, Ok)
    assert result.value.generated_at == FIXED
    screen = result.value.get("screen_observation")
    assert screen is not None
    assert screen.availability.value == "unavailable"
    assert screen.reason == "not_implemented"


def test_absent_manifest_requires_timestamp_without_reading_clock() -> None:
    result = get_capability_manifest(QueryContext(registry()))

    assert isinstance(result, Err)
    assert result.error.code == "generated_at_required"
    assert result.error.safe_message == "manifest timestamp is required"


def test_health_report_is_sorted_and_returns_immutable_status_tuple() -> None:
    context = QueryContext(
        registry(),
        health_snapshot={
            "z-component": HealthStatus.unknown("z-component", "warming"),
            "a-component": HealthStatus.available("a-component"),
        },
    )

    result = get_health_report(context)

    assert isinstance(result, Ok)
    assert isinstance(result.value, tuple)
    assert [status.component for status in result.value] == ["a-component", "z-component"]
    assert not hasattr(result.value, "__dict__")


def test_missing_or_empty_health_snapshot_is_typed_not_checked_error() -> None:
    for snapshot in (None, {}):
        result = get_health_report(QueryContext(registry(), health_snapshot=snapshot))
        assert isinstance(result, Err)
        assert result.error.code == "health_not_checked"
        assert result.error.safe_message == "health has not been checked"


def test_context_copies_snapshot_and_prevents_query_state_mutation() -> None:
    source = {"component-a": HealthStatus.available("component-a")}
    context = QueryContext(registry(), health_snapshot=source)
    source["component-b"] = HealthStatus.available("component-b")
    result = get_health_report(context)

    assert isinstance(result, Ok)
    assert [status.component for status in result.value] == ["component-a"]
    assert isinstance(context.health_snapshot, MappingProxyType)
    with pytest.raises(TypeError):
        context.health_snapshot["component-c"] = HealthStatus.available("component-c")  # type: ignore[index]


def test_context_and_queries_use_frozen_slotted_values() -> None:
    context = QueryContext(registry())
    assert dataclasses.is_dataclass(context)
    assert not hasattr(context, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        context.registry = ToolRegistry()  # type: ignore[misc]
    with pytest.raises((AttributeError, TypeError)):
        context.unknown = True  # type: ignore[attr-defined]


def test_invalid_context_and_invalid_registry_are_safe_typed_errors() -> None:
    manifest_result = get_capability_manifest(None, generated_at=FIXED)  # type: ignore[arg-type]
    health_result = get_health_report(None)  # type: ignore[arg-type]

    assert isinstance(manifest_result, Err)
    assert isinstance(manifest_result.error, ValidationError)
    assert manifest_result.error.code == "validation_error"
    assert isinstance(health_result, Err)
    assert isinstance(health_result.error, ValidationError)
    assert health_result.error.code == "validation_error"
    assert "None" not in repr(manifest_result.error)

    with pytest.raises(ValidationError):
        QueryContext(None)  # type: ignore[arg-type]


def test_queries_never_invoke_tool_health_or_tool_operations() -> None:
    value = ToolRegistry()
    calls = 0

    class NoIoTool:
        name = "no_io"
        description = "A deterministic test capability."
        permission = "none"
        schema = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}

        def health(self):
            nonlocal calls
            calls += 1
            raise AssertionError("query must use the supplied snapshot")

        async def invoke(self, args, context):
            raise AssertionError("query must not invoke tools")

    # Use the real enum through registration validation while keeping health observable.
    from mellow.ports.tool import PermissionCategory

    NoIoTool.permission = PermissionCategory.NONE
    value.register(NoIoTool())
    context = QueryContext(value, health_snapshot={"no_io": HealthStatus.available("no_io")})

    manifest = get_capability_manifest(context, generated_at=FIXED)
    report = get_health_report(context)

    assert isinstance(manifest, Ok)
    assert isinstance(report, Ok)
    assert calls == 0
