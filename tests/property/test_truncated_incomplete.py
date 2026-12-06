"""Property 12: truncated model streams never become completed responses."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from hypothesis import given, strategies as st

from mellow.adapters.provider_fake import ScriptedChatModel, truncated_reply
from mellow.application.context_assembler import ContextAssembler
from mellow.application.reasoning_loop import Completed, Incomplete, ReasoningLoop
from mellow.domain.providers.layer import ProviderLayer
from mellow.domain.self_model.manifest import build_manifest
from mellow.domain.time_context import TimeContextProvider
from mellow.domain.tooling.registry import ToolRegistry
from mellow.ports.chat_model import ModelRef, ModelTask
from mellow.shared.types import Ok


NOW = datetime(2026, 1, 2, 14, 3, 4, tzinfo=UTC)


class FixedClock:
    def now_utc(self) -> datetime:
        return NOW


def _collect_truncated_response(chunks: list[str]) -> list[object]:
    """Run one fictional request through the real reasoning loop."""
    registry = ToolRegistry()
    model = ScriptedChatModel([truncated_reply(*chunks)])
    provider = ProviderLayer(
        {ModelTask.CHAT: [ModelRef("local", "scripted")]},
        lambda _ref: model,
        FixedClock(),
        recorder=_NoopRecorder(),
    )
    manifest_result = build_manifest(registry, {}, NOW)
    assert isinstance(manifest_result, Ok)
    loop = ReasoningLoop(
        ContextAssembler("fictional test persona", 4000),
        provider,
        registry,
        TimeContextProvider(FixedClock(), ZoneInfo("UTC")),
    )

    async def run() -> list[object]:
        return [
            event
            async for event in loop.handle(
                "fictional owner asks for a partial reply",
                manifest=manifest_result.value,
            )
        ]

    return asyncio.run(run())


class _NoopRecorder:
    def record(self, _record: object) -> None:
        pass


@given(
    st.lists(
        st.text(
            alphabet=st.characters(
                blacklist_categories=("Cs",),
                blacklist_characters="\x00\r\n",
            ),
            min_size=0,
            max_size=80,
        ),
        min_size=0,
        max_size=12,
    )
)
def test_stream_without_completed_marker_is_incomplete(chunks: list[str]) -> None:
    """**Validates: Requirements 5.4**

    A provider stream made only of text deltas has no normal completion marker,
    regardless of its generated chunk count or fictional text content.
    """
    events = _collect_truncated_response(chunks)

    assert isinstance(events[-1], Incomplete)
    assert not any(isinstance(event, Completed) for event in events)
    assert events[-1].reason == "truncated"
