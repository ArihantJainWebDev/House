"""Focused contracts for the task 4.1 tool and health ports."""

from __future__ import annotations

import asyncio
import dataclasses
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta

import pytest

from mellow.ports.health import HealthCheck, HealthStatus, HealthStatusKind
from mellow.ports.tool import (
    PermissionCategory,
    Tool,
    ToolContext,
    ToolResult,
    ToolStatus,
    freeze_json_object,
    make_tool_result,
)
from mellow.shared.errors import ValidationError


class FakeHealthCheck:
    name = "fake-tool"

    async def check(self) -> HealthStatus:
        return HealthStatus.available(self.name)


class FakeTool:
    name = "fake-tool"
    description = "returns a fixed safe value"
    permission = PermissionCategory.NONE
    schema = freeze_json_object({"type": "object", "properties": {"limit": {"type": "integer"}}})

    def health(self) -> HealthStatus:
        return HealthStatus.available(self.name)

    async def invoke(self, args: dict[str, object], context: ToolContext) -> ToolResult:
        return ToolResult.ok({"accepted": True})


def test_health_factories_have_closed_states_and_safe_reasons() -> None:
    checked = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)
    assert HealthStatus.available("provider", checked).kind is HealthStatusKind.AVAILABLE
    unavailable = HealthStatus.unavailable("screen", "not_supported", checked)
    unknown = HealthStatus.unknown("provider", "check_failed", checked)
    assert unavailable.reason == "not_supported"
    assert unknown.reason == "check_failed"
    assert unavailable.checked_at == checked


def test_health_rejects_free_form_or_unaware_values() -> None:
    with pytest.raises(ValidationError):
        HealthStatus.unavailable("screen", "provider said try again")
    with pytest.raises(ValidationError):
        HealthStatus.available("screen", datetime(2026, 1, 1))
    with pytest.raises(ValidationError):
        HealthStatus.unavailable("bad component", "failed")
    with pytest.raises(ValidationError):
        HealthStatus(HealthStatusKind.AVAILABLE, "screen", "not_ok")


def test_tool_context_and_result_are_immutable_and_json_safe() -> None:
    metadata = {"source": {"count": 1}}
    context = ToolContext("request-1", "trace-1", metadata)
    metadata["source"]["count"] = 99  # type: ignore[index]
    assert context.metadata["source"]["count"] == 1  # type: ignore[index]
    with pytest.raises(TypeError):
        context.metadata["new"] = "value"  # type: ignore[index]

    result = ToolResult.ok({"nested": [1, {"safe": True}]}, duration_ms=2)
    with pytest.raises(TypeError):
        result.data["new"] = 1  # type: ignore[index]
    assert result.data["nested"][1]["safe"] is True  # type: ignore[index]


def test_tool_result_status_combinations_and_duration_validation() -> None:
    assert ToolResult.ok().status is ToolStatus.OK
    assert ToolResult.unavailable().status is ToolStatus.UNAVAILABLE
    assert ToolResult.invalid_arguments().status is ToolStatus.INVALID_ARGUMENTS
    with pytest.raises(ValidationError):
        ToolResult(ToolStatus.OK, error_code="unexpected")
    with pytest.raises(ValidationError):
        ToolResult(ToolStatus.ERROR)
    with pytest.raises(ValidationError):
        ToolResult.ok(duration_ms=-1)
    with pytest.raises(ValidationError):
        ToolResult.ok(duration_ms=float("inf"))


def test_expected_result_validation_is_returned() -> None:
    result = make_tool_result(ToolStatus.ERROR)
    assert hasattr(result, "error")
    assert isinstance(result.error, ValidationError)  # type: ignore[attr-defined]


def test_fake_objects_structurally_match_protocols_and_run_async() -> None:
    tool: Tool = FakeTool()
    check: HealthCheck = FakeHealthCheck()
    context = ToolContext("request-1", "trace-1")

    async def run() -> tuple[HealthStatus, ToolResult]:
        return await check.check(), await tool.invoke({}, context)

    health, result = asyncio.run(run())
    assert health.kind is HealthStatusKind.AVAILABLE
    assert result.status is ToolStatus.OK


def test_frozen_slotted_contract_matches_supported_python_versions() -> None:
    objects: list[object] = [
        HealthStatus.available("screen"),
        ToolContext("request-1", "trace-1"),
        ToolResult.ok(),
    ]
    for obj in objects:
        assert not hasattr(obj, "__dict__")
        field_name = dataclasses.fields(obj)[0].name
        with pytest.raises(FrozenInstanceError):
            setattr(obj, field_name, None)
        with pytest.raises((AttributeError, TypeError)):
            setattr(obj, "unknown_attribute", 1)
        assert not hasattr(obj, "unknown_attribute")


def test_public_contract_has_no_raw_text_or_secret_fields() -> None:
    for cls in (ToolContext, ToolResult, HealthStatus):
        names = {field.name.lower() for field in dataclasses.fields(cls)}
        assert not names.intersection({"text", "conversation", "prompt", "secret", "token", "password"})


def test_schema_mapping_is_immutable_from_outside() -> None:
    schema = {"type": "object", "properties": {"enabled": {"type": "boolean"}}}
    frozen = freeze_json_object(schema)
    schema["type"] = "array"
    assert frozen["type"] == "object"
    with pytest.raises(TypeError):
        frozen["type"] = "array"  # type: ignore[index]
