from __future__ import annotations

import asyncio
from dataclasses import FrozenInstanceError
from copy import deepcopy
from types import MappingProxyType

import pytest

from mellow.domain.tooling.registry import RegistryError, ToolRegistry
from mellow.ports.health import HealthStatus
from mellow.ports.tool import PermissionCategory, ToolContext, ToolResult, ToolStatus


class FakeTool:
    permission = PermissionCategory.NONE
    description = "A bounded test tool"
    schema = {
        "type": "object",
        "properties": {
            "text": {"type": "string", "minLength": 1, "maxLength": 12},
            "count": {"type": "integer", "minimum": 0, "maximum": 3},
            "enabled": {"type": "boolean"},
            "ratio": {"type": "number", "minimum": 0.5, "maximum": 1.5},
            "nothing": {"type": "null"},
            "tags": {"type": "array", "items": {"type": "string", "maxLength": 4}, "maxItems": 2},
            "kind": {"type": "string", "enum": ["a", "b"]},
            "note": {"type": ["string", "null"]},
        },
        "required": ["text"],
        "additionalProperties": False,
    }

    def __init__(self, name: str = "test/tool") -> None:
        self.name = name
        self.schema = deepcopy(type(self).schema)
        self.calls: list[object] = []

    def health(self) -> HealthStatus:
        return HealthStatus.available(self.name.replace("/", "-"))

    async def invoke(self, args, context) -> ToolResult:
        self.calls.append((args, context))
        return ToolResult.ok({"accepted": True})


class BadResultTool(FakeTool):
    async def invoke(self, args, context):
        return object()


class RaisingTool(FakeTool):
    async def invoke(self, args, context):
        raise RuntimeError("tool failure")


@pytest.fixture
def context() -> ToolContext:
    return ToolContext("request-1", "trace-1")


def test_registration_is_sorted_and_spec_is_immutable() -> None:
    registry = ToolRegistry()
    second = FakeTool("z-tool")
    first = FakeTool("a-tool")
    registry.register(second)
    registry.register(first)
    assert [spec.name for spec in registry.specifications()] == ["a-tool", "z-tool"]
    assert isinstance(registry.specifications(), tuple)
    assert isinstance(registry.specifications()[0].schema, MappingProxyType)
    with pytest.raises(TypeError):
        registry.specifications()[0].schema["properties"] = {}  # type: ignore[index]


def test_schema_is_copied_from_caller() -> None:
    tool = FakeTool()
    registry = ToolRegistry()
    registry.register(tool)
    tool.schema["properties"]["new"] = {"type": "string"}
    assert "new" not in registry.specifications()[0].schema["properties"]


def test_duplicate_and_invalid_registration_are_typed() -> None:
    registry = ToolRegistry()
    registry.register(FakeTool())
    with pytest.raises(RegistryError) as duplicate:
        registry.register(FakeTool())
    assert duplicate.value.code == "duplicate_tool"
    for bad in ("", "bad name", "A-name"):
        with pytest.raises(RegistryError):
            registry.register(FakeTool(bad))
    invalid = FakeTool()
    invalid.description = ""
    with pytest.raises(RegistryError):
        registry.register(invalid)
    invalid.description = "ok"
    invalid.permission = "none"
    with pytest.raises(RegistryError):
        registry.register(invalid)


@pytest.mark.parametrize(
    "schema",
    [
        {"type": "string"},
        {"type": "object", "properties": {"x": {"type": "string", "description": "free"}}},
        {"type": "object", "required": ["missing"]},
        {"type": "object", "properties": {"x": {"type": "array", "items": {"type": "bogus"}}}},
        {"type": "object", "properties": {"x": {"type": []}}},
        {"type": "object", "properties": {"x": {"type": ["string", "string"]}}},
        {"type": "object", "properties": {"x": {"type": ["string", "bogus"]}}},
        {"type": "object", "additionalProperties": "yes"},
    ],
)
def test_unsupported_schema_is_rejected(schema) -> None:
    tool = FakeTool()
    tool.schema = schema
    with pytest.raises(RegistryError):
        ToolRegistry().register(tool)


def test_all_validator_types_and_nested_values_dispatch(context: ToolContext) -> None:
    async def exercise():
        tool = FakeTool()
        registry = ToolRegistry()
        registry.register(tool)
        result = await registry.invoke(tool.name, {"text": "hello", "count": 2, "enabled": False, "ratio": 1.0, "nothing": None, "tags": ["one"], "kind": "a", "note": None}, context)
        return tool, result
    tool, result = asyncio.run(exercise())
    assert result.status is ToolStatus.OK
    assert len(tool.calls) == 1
    assert isinstance(tool.calls[0][0], MappingProxyType)
    with pytest.raises(FrozenInstanceError):
        context.request_id = "other"  # type: ignore[misc]


def test_nullable_union_type_accepts_either_member_and_rejects_others(context: ToolContext) -> None:
    async def exercise(value):
        tool = FakeTool()
        registry = ToolRegistry()
        registry.register(tool)
        return await registry.invoke(tool.name, {"text": "hello", "note": value}, context)

    assert asyncio.run(exercise("a note")).status is ToolStatus.OK
    assert asyncio.run(exercise(None)).status is ToolStatus.OK
    for rejected in (1, True, [], {}, ["nested"]):
        result = asyncio.run(exercise(rejected))
        assert result.status is ToolStatus.INVALID_ARGUMENTS
        assert result.error_code == "invalid_arguments"


@pytest.mark.parametrize(
    "args",
    [{}, {"text": ""}, {"text": "hello", "count": True}, {"text": "hello", "count": 4},
     {"text": "hello", "enabled": "yes"}, {"text": "hello", "tags": ["too-long"]},
     {"text": "hello", "tags": ["a", "b", "c"]}, {"text": "hello", "kind": "c"},
     {"text": "hello", "unknown": "secret-value"}],
)
def test_invalid_arguments_never_call_tool(args, context: ToolContext) -> None:
    async def exercise():
        tool = FakeTool()
        registry = ToolRegistry()
        registry.register(tool)
        return tool, await registry.invoke(tool.name, args, context)
    tool, result = asyncio.run(exercise())
    assert result.status is ToolStatus.INVALID_ARGUMENTS
    assert result.error_code == "invalid_arguments"
    assert not tool.calls
    assert "secret-value" not in repr(result)
    assert "secret-value" not in str(result)


def test_unknown_tool_and_contract_violation(context: ToolContext) -> None:
    async def exercise():
        registry = ToolRegistry()
        unknown = await registry.invoke("missing", {}, context)
        registry.register(BadResultTool())
        invalid = await registry.invoke("test/tool", {"text": "ok"}, context)
        return unknown, invalid
    unknown, invalid = asyncio.run(exercise())
    assert unknown.status is ToolStatus.UNAVAILABLE
    assert unknown.error_code == "tool_not_found"
    assert invalid.status is ToolStatus.ERROR
    assert invalid.error_code == "invalid_tool_result"


def test_tool_exception_propagates(context: ToolContext) -> None:
    async def exercise():
        registry = ToolRegistry()
        registry.register(RaisingTool())
        await registry.invoke("test/tool", {"text": "ok"}, context)
    with pytest.raises(RuntimeError, match="tool failure"):
        asyncio.run(exercise())


def test_features_and_registries_are_instance_owned() -> None:
    one = ToolRegistry()
    two = ToolRegistry()
    one.register(FakeTool())
    one.register_feature("capabilities", {"kind": "domain"})
    assert two.get("test/tool") is None
    assert one.features()[0].name == "capabilities"
    assert two.features() == ()
    with pytest.raises(RegistryError):
        one.register_feature("capabilities")
