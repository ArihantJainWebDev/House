"""Property coverage for registry-owned capability manifest completeness."""

from __future__ import annotations

from datetime import UTC, datetime
from dataclasses import dataclass

from hypothesis import given, strategies as st

from mellow.domain.self_model.manifest import build_manifest
from mellow.domain.tooling.registry import ToolRegistry
from mellow.ports.health import HealthStatus, HealthStatusKind
from mellow.ports.tool import PermissionCategory, ToolContext, ToolResult
from mellow.shared.types import Ok


_GENERATED_AT = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


@dataclass(frozen=True)
class FictionalTool:
    """Minimal fictional capability used only by this property test."""

    name: str
    description: str
    permission: PermissionCategory
    health_kind: HealthStatusKind
    health_reason: str

    @property
    def schema(self) -> dict[str, str]:
        return {"type": "object"}

    def health(self) -> HealthStatus:
        if self.health_kind is HealthStatusKind.AVAILABLE:
            return HealthStatus.available(self.name)
        if self.health_kind is HealthStatusKind.UNAVAILABLE:
            return HealthStatus.unavailable(self.name, self.health_reason)
        return HealthStatus.unknown(self.name, self.health_reason)

    async def invoke(self, args: dict[str, object], context: ToolContext) -> ToolResult:
        del args, context
        return ToolResult.ok()


_SAFE_NAMES = st.from_regex(r"[a-z][a-z0-9_]{0,11}", fullmatch=True)
_SAFE_DESCRIPTIONS = st.text(
    alphabet=st.characters(whitelist_categories=("Ll", "Lu", "Nd"), whitelist_characters=" _-"),
    min_size=1,
    max_size=40,
).filter(lambda value: value.strip() == value and value != "")
_SAFE_REASONS = st.from_regex(r"[a-z][a-z0-9_.-]{0,15}", fullmatch=True)
_PERMISSIONS = st.sampled_from(tuple(PermissionCategory))
_HEALTH = st.one_of(
    st.just(HealthStatusKind.AVAILABLE),
    st.just(HealthStatusKind.UNAVAILABLE),
    st.just(HealthStatusKind.UNKNOWN),
)


@st.composite
def fictional_tools(draw: st.DrawFn) -> list[FictionalTool]:
    names = draw(st.lists(_SAFE_NAMES, min_size=1, max_size=8, unique=True))
    tools: list[FictionalTool] = []
    for name in names:
        kind = draw(_HEALTH)
        reason = "ok" if kind is HealthStatusKind.AVAILABLE else draw(_SAFE_REASONS)
        tools.append(
            FictionalTool(
                name=name,
                description=draw(_SAFE_DESCRIPTIONS),
                permission=draw(_PERMISSIONS),
                health_kind=kind,
                health_reason=reason,
            )
        )
    return tools


@given(fictional_tools())
def test_every_registered_capability_is_present_with_truthful_health(
    tools: list[FictionalTool],
) -> None:
    """**Validates: Requirements 7.2, 7.4, 8.5, 9.2**"""
    registry = ToolRegistry()
    for tool in tools:
        registry.register(tool)

    health = {tool.name: tool.health() for tool in tools}
    result = build_manifest(registry, health, _GENERATED_AT)

    assert isinstance(result, Ok)
    manifest = result.value
    entries = {entry.id: entry for entry in manifest.capabilities}
    specifications = {spec.name: spec for spec in registry.specifications()}

    assert set(entries) == set(specifications)
    for name, spec in specifications.items():
        entry = entries[name]
        assert entry.id == spec.name
        assert entry.description == spec.description
        assert entry.permission is spec.permission
        assert entry.availability is health[name].kind
        if health[name].kind is HealthStatusKind.UNAVAILABLE:
            assert entry.reason == health[name].reason
            assert entry.reason is not None
        elif health[name].kind is HealthStatusKind.UNKNOWN:
            assert entry.reason == health[name].reason
            assert entry.reason is not None
        else:
            assert entry.reason is None
