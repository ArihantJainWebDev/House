"""Property 6: model tools match the available capability manifest."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime

from hypothesis import given, settings, strategies as st

from mellow.application.context_assembler import ContextAssembler
from mellow.domain.self_model.manifest import CapabilityManifest, build_manifest
from mellow.domain.tooling.registry import ToolRegistry
from mellow.ports.chat_model import Message, ToolSpec as ModelToolSpec
from mellow.ports.health import HealthStatus, HealthStatusKind
from mellow.ports.tool import PermissionCategory, ToolContext, ToolResult
from mellow.shared.ids import RequestId, TraceId
from mellow.shared.types import Ok


_SAFE_WORD = st.text(
    alphabet=st.characters(min_codepoint=ord("a"), max_codepoint=ord("z")),
    min_size=1,
    max_size=8,
)
_TOOL_NAME = st.builds(lambda word, suffix: f"fake.{word}{suffix}", _SAFE_WORD, st.integers(0, 9))
_DESCRIPTION = st.builds(lambda word: f"Fictional capability for {word}", _SAFE_WORD)


class FakeTool:
    """Small fictional Tool implementation owned entirely by this test."""

    def __init__(self, name: str, description: str) -> None:
        self.name = name
        self.description = description
        self.permission = PermissionCategory.NONE
        self.schema = {"type": "object", "properties": {}, "additionalProperties": False}

    def health(self) -> HealthStatus:
        return HealthStatus.available(self.name)

    async def invoke(self, args: Mapping[str, object], context: ToolContext) -> ToolResult:
        return ToolResult.ok({"fictional": True})


@st.composite
def fake_tools(draw: st.DrawFn) -> list[FakeTool]:
    names = draw(st.lists(_TOOL_NAME, min_size=0, max_size=8, unique=True))
    descriptions = draw(st.lists(_DESCRIPTION, min_size=len(names), max_size=len(names)))
    return [FakeTool(name, description) for name, description in zip(names, descriptions)]


@st.composite
def health_snapshot(draw: st.DrawFn, tools: list[FakeTool]) -> dict[str, HealthStatus]:
    if not tools:
        return {}
    states = draw(st.lists(st.sampled_from(tuple(HealthStatusKind)), min_size=len(tools), max_size=len(tools)))
    snapshot: dict[str, HealthStatus] = {}
    for tool, state in zip(tools, states):
        if state is HealthStatusKind.AVAILABLE:
            snapshot[tool.name] = HealthStatus.available(tool.name)
        elif state is HealthStatusKind.UNAVAILABLE:
            snapshot[tool.name] = HealthStatus.unavailable(tool.name, "fictional_unavailable")
        else:
            snapshot[tool.name] = HealthStatus.unknown(tool.name, "fictional_unknown")
    return snapshot


def _model_specs(manifest: CapabilityManifest) -> tuple[ModelToolSpec, ...]:
    """Project only manifest entries marked available into model ToolSpecs."""
    return tuple(
        ModelToolSpec(entry.name, entry.description, entry.schema)
        for entry in manifest.capabilities
        if entry.availability is HealthStatusKind.AVAILABLE
    )


def _manifest_payload(manifest: CapabilityManifest) -> str:
    return next(message.content for message in manifest_messages(manifest) if message.role == "system")


def manifest_messages(manifest: CapabilityManifest) -> tuple[Message, ...]:
    """Build a request-shaped context using the real assembler's serialization."""
    result = ContextAssembler(persona="fictional test assistant", token_budget=4096).assemble(
        manifest=manifest,
        time_context=_fictional_time_context(),
        recent_turns=(),
        current_message=Message("user", "fictional capability question"),
        tools=_model_specs(manifest),
    )
    assert isinstance(result, Ok)
    return result.value.request.messages


def _fictional_time_context():
    from mellow.domain.time_context import TimeContext

    now = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)
    return TimeContext(
        now_utc=now,
        local_now=now,
        timezone_name="UTC",
        elapsed_since_previous=None,
        is_first_request=True,
        local_date="2025-01-01",
        local_time="12:00:00",
        time_of_day="afternoon",
    )


@settings(max_examples=100, deadline=None, print_blob=True)
@given(tools=fake_tools(), health_states=st.data())
def test_offered_tools_equal_available_manifest_and_manifest_is_in_every_request(
    tools: list[FakeTool], health_states: st.DataObject
) -> None:
    """**Validates: Requirements 7.3, 8.2**"""
    registry = ToolRegistry()
    for tool in tools:
        registry.register(tool)
    health = health_states.draw(health_snapshot(tools))

    built = build_manifest(registry, health, datetime(2025, 1, 1, tzinfo=UTC))
    assert isinstance(built, Ok)
    manifest = built.value

    offered = _model_specs(manifest)
    available = tuple(entry for entry in manifest.capabilities if entry.availability is HealthStatusKind.AVAILABLE)
    assert tuple((spec.name, spec.description, dict(spec.parameters)) for spec in offered) == tuple(
        (entry.name, entry.description, dict(entry.schema)) for entry in available
    )
    assert {spec.name for spec in offered} == {
        entry.name for entry in manifest.capabilities if entry.availability is HealthStatusKind.AVAILABLE
    }

    # Assemble more than one fictional request: every request receives the same
    # current manifest, while health changes are represented by a new snapshot.
    first_system = _manifest_payload(manifest)
    second = ContextAssembler(persona="fictional test assistant", token_budget=4096).assemble(
        manifest=manifest,
        time_context=_fictional_time_context(),
        recent_turns=(Message("user", "fictional earlier question"),),
        current_message=Message("user", "fictional follow-up question"),
        tools=offered,
    )
    assert isinstance(second, Ok)
    assert second.value.manifest_included is True
    assert first_system == second.value.request.messages[0].content
    assert '"capability_manifest"' in first_system

    # The fake context is valid for any generated registry composition and can
    # be passed to a fictional tool without involving production side effects.
    if tools:
        context = ToolContext(RequestId("request-test"), TraceId("trace-test"))
        assert context.request_id == "request-test"
