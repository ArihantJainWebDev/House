"""Code-owned tool registration, schema validation, and dispatch.

The registry is deliberately independent of feature modules and adapters.  It
owns private immutable copies of tool schemas and never exposes invocation
arguments or schema contents through validation errors.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from mellow.ports.tool import (
    MAX_DESCRIPTION_LENGTH,
    MAX_IDENTIFIER_LENGTH,
    JsonValue,
    PermissionCategory,
    Tool,
    ToolContext,
    ToolResult,
    freeze_json_object,
)
from mellow.shared.errors import ValidationError

MAX_FEATURE_METADATA_KEYS = 32
MAX_SCHEMA_DEPTH = 8
_SCHEMA_KEYS = frozenset(
    {
        "type",
        "properties",
        "required",
        "additionalProperties",
        "items",
        "enum",
        "minLength",
        "maxLength",
        "minimum",
        "maximum",
        "minItems",
        "maxItems",
    }
)
_SCHEMA_TYPES = frozenset({"object", "string", "number", "integer", "boolean", "array", "null"})
_SAFE_NAME = re.compile(r"[a-z0-9][a-z0-9_.:/@+\-]*\Z")


class RegistryError(ValidationError):
    """A safe, typed error raised when registry state cannot be created."""

    default_code = "registry_error"


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """Immutable model-facing description of one registered Tool."""

    name: str
    description: str
    permission: PermissionCategory
    schema: Mapping[str, JsonValue]

    @property
    def parameters(self) -> Mapping[str, JsonValue]:
        """OpenAI-compatible name for the JSON argument schema."""
        return self.schema

    def as_dict(self) -> Mapping[str, JsonValue]:
        """Return a fresh JSON-compatible model specification."""
        return {
            "name": self.name,
            "description": self.description,
            "parameters": _thaw(self.schema),
        }


@dataclass(frozen=True, slots=True)
class FeatureSpec:
    """Immutable metadata registered by a feature bootstrap module."""

    name: str
    metadata: Mapping[str, JsonValue]


def _safe_text(value: object, *, field: str, maximum: int) -> str:
    if not isinstance(value, str) or not 0 < len(value) <= maximum:
        raise RegistryError(f"{field} must be a bounded non-empty string")
    if field in {"tool name", "feature name"} and _SAFE_NAME.fullmatch(value) is None:
        raise RegistryError(f"{field} must be a safe identifier")
    return value


def _thaw(value: object) -> object:
    if isinstance(value, Mapping):
        return {key: _thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw(item) for item in value]
    return value


def _is_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _valid_json(value: object, depth: int = 0) -> bool:
    if depth > MAX_SCHEMA_DEPTH:
        return False
    if value is None or isinstance(value, (str, bool, int)):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, Mapping):
        return all(isinstance(key, str) and _valid_json(item, depth + 1) for key, item in value.items())
    if isinstance(value, (list, tuple)):
        return all(_valid_json(item, depth + 1) for item in value)
    return False


def _schema_error(message: str) -> RegistryError:
    return RegistryError(f"schema is invalid: {message}")


def _schema_type_names(schema_type: object) -> tuple[str, ...] | None:
    if isinstance(schema_type, str):
        names = (schema_type,)
    elif (
        isinstance(schema_type, (list, tuple))
        and 1 <= len(schema_type) <= len(_SCHEMA_TYPES)
        and all(isinstance(item, str) for item in schema_type)
    ):
        names = tuple(schema_type)
    else:
        return None
    if len(set(names)) != len(names) or any(name not in _SCHEMA_TYPES for name in names):
        return None
    return names


def _validate_schema(schema: object, *, root: bool = False, depth: int = 0) -> None:
    if not isinstance(schema, Mapping):
        raise _schema_error("must be an object")
    if depth > MAX_SCHEMA_DEPTH:
        raise _schema_error("is nested too deeply")
    if not _valid_json(schema):
        raise _schema_error("must contain JSON-compatible values")
    if any(not isinstance(key, str) or key not in _SCHEMA_KEYS for key in schema):
        raise _schema_error("contains an unsupported keyword")

    type_names = _schema_type_names(schema.get("type"))
    if type_names is None:
        raise _schema_error("type must be one supported value or a non-empty list of supported values")
    if root and type_names != ("object",):
        raise _schema_error("root type must be object")

    if "enum" in schema:
        enum = schema["enum"]
        if not isinstance(enum, (list, tuple)) or not enum or not all(_valid_json(item) for item in enum):
            raise _schema_error("enum must be a non-empty JSON array")

    for keyword in ("minLength", "maxLength", "minItems", "maxItems"):
        if keyword in schema and (not _is_integer(schema[keyword]) or schema[keyword] < 0):
            raise _schema_error(f"{keyword} must be a non-negative integer")
    for keyword in ("minimum", "maximum"):
        value = schema.get(keyword)
        if keyword in schema and (
            isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
        ):
            raise _schema_error(f"{keyword} must be a finite number")
    for low, high in (("minLength", "maxLength"), ("minItems", "maxItems"), ("minimum", "maximum")):
        if low in schema and high in schema and schema[low] > schema[high]:
            raise _schema_error(f"{low} cannot exceed {high}")

    if "object" in type_names:
        properties = schema.get("properties", {})
        if not isinstance(properties, Mapping) or any(not isinstance(key, str) for key in properties):
            raise _schema_error("properties must be an object")
        for key, child in properties.items():
            if not 0 < len(key) <= MAX_IDENTIFIER_LENGTH:
                raise _schema_error("property names must be bounded")
            _validate_schema(child, depth=depth + 1)
        required = schema.get("required", ())
        if not isinstance(required, (list, tuple)) or any(
            not isinstance(item, str) or item not in properties for item in required
        ) or len(set(required)) != len(required):
            raise _schema_error("required must name distinct properties")
        additional = schema.get("additionalProperties", False)
        if not isinstance(additional, bool):
            raise _schema_error("additionalProperties must be boolean")
    elif "properties" in schema or "required" in schema or "additionalProperties" in schema:
        raise _schema_error("object keywords require type object")

    if "array" in type_names and "items" in schema:
        _validate_schema(schema["items"], depth=depth + 1)
    elif "items" in schema:
        raise _schema_error("items requires type array")


def _type_matches(value: object, type_names: object) -> bool:
    names = (type_names,) if isinstance(type_names, str) else type_names
    if not isinstance(names, (list, tuple)):
        return False
    return any(
        {
            "object": isinstance(value, Mapping),
            "string": isinstance(value, str),
            "number": isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value),
            "integer": _is_integer(value),
            "boolean": isinstance(value, bool),
            "array": isinstance(value, (list, tuple)),
            "null": value is None,
        }[type_name]
        for type_name in names
    )


def _matches(value: object, schema: Mapping[str, object]) -> bool:
    if not _type_matches(value, schema["type"]):
        return False
    if "enum" in schema and not any(value == item and type(value) is type(item) for item in schema["enum"]):
        return False
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            return False
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            return False
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            return False
        if "maximum" in schema and value > schema["maximum"]:
            return False
    if isinstance(value, (list, tuple)):
        if "minItems" in schema and len(value) < schema["minItems"]:
            return False
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            return False
        if "items" in schema and any(not _matches(item, schema["items"]) for item in value):
            return False
    if isinstance(value, Mapping):
        if any(not isinstance(key, str) for key in value):
            return False
        properties = schema.get("properties", {})
        if schema.get("additionalProperties", False) is False and any(key not in properties for key in value):
            return False
        required = schema.get("required", ())
        if any(key not in value for key in required):
            return False
        return all(key not in properties or _matches(item, properties[key]) for key, item in value.items())
    return True


class ToolRegistry:
    """Instance-owned collection of Tools and feature metadata."""

    def __init__(self) -> None:
        self._tools: dict[str, tuple[Tool, ToolSpec]] = {}
        self._features: dict[str, FeatureSpec] = {}

    def register(self, tool: Tool) -> ToolSpec:
        name = _safe_text(getattr(tool, "name", None), field="tool name", maximum=MAX_IDENTIFIER_LENGTH)
        description = _safe_text(
            getattr(tool, "description", None), field="tool description", maximum=MAX_DESCRIPTION_LENGTH
        )
        permission = getattr(tool, "permission", None)
        if not isinstance(permission, PermissionCategory):
            raise RegistryError("tool permission must be a PermissionCategory")
        schema = getattr(tool, "schema", None)
        _validate_schema(schema, root=True)
        frozen = freeze_json_object(schema, field="schema")
        spec = ToolSpec(name, description, permission, frozen)
        if name in self._tools:
            raise RegistryError("tool name is already registered", code="duplicate_tool")
        self._tools[name] = (tool, spec)
        return spec

    def register_feature(self, name: str, metadata: Mapping[str, object] | None = None) -> FeatureSpec:
        name = _safe_text(name, field="feature name", maximum=MAX_IDENTIFIER_LENGTH)
        if name in self._features:
            raise RegistryError("feature name is already registered", code="duplicate_feature")
        values = {} if metadata is None else dict(metadata)
        if len(values) > MAX_FEATURE_METADATA_KEYS or not _valid_json(values):
            raise RegistryError("feature metadata must be bounded JSON")
        frozen = freeze_json_object(values, field="feature metadata")
        feature = FeatureSpec(name, frozen)
        self._features[name] = feature
        return feature

    def get(self, name: str) -> Tool | None:
        entry = self._tools.get(name)
        return None if entry is None else entry[0]

    def specifications(self) -> tuple[ToolSpec, ...]:
        return tuple(self._tools[name][1] for name in sorted(self._tools))

    def features(self) -> tuple[FeatureSpec, ...]:
        return tuple(self._features[name] for name in sorted(self._features))

    async def invoke(self, name: str, args: Mapping[str, object], context: ToolContext) -> ToolResult:
        entry = self._tools.get(name)
        if entry is None:
            return ToolResult.unavailable(error_code="tool_not_found", duration_ms=0)
        tool, spec = entry
        if not isinstance(args, Mapping) or not _matches(args, spec.schema):
            return ToolResult.invalid_arguments(error_code="invalid_arguments", duration_ms=0)
        safe_args = freeze_json_object(args, field="arguments")
        result = await tool.invoke(safe_args, context)
        if not isinstance(result, ToolResult):
            return ToolResult.error(error_code="invalid_tool_result", duration_ms=0)
        return result
