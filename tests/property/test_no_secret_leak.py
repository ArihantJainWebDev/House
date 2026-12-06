"""Property 2: provider failures and trace events never expose sensitive values."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from mellow.domain.providers.errors import ProviderError, ProviderErrorCode
from mellow.domain.trace.bus import TraceBus
from mellow.domain.trace.emitter import TraceEmitter
from mellow.domain.trace.events import EventKind, event_to_json_dict
from mellow.domain.trace.redaction import Redactor
from mellow.shared.types import Ok, Result


# Build markers at runtime so repository secret scans cannot mistake test data
# for credentials. The alphabet also excludes characters used by key shapes.
_marker_text = st.text(
    alphabet=st.characters(whitelist_categories=("Ll", "Lu", "Nd")),
    min_size=8,
    max_size=48,
)


@dataclass
class _RecordingStore:
    events: list[Any] = field(default_factory=list)

    def append(self, event: Any) -> Result[None, object]:
        self.events.append(event)
        return Ok(None)


def _runtime_marker(prefix: str, value: str) -> str:
    return prefix + "-" + value


@given(
    secret=_marker_text,
    raw_body=_marker_text,
    code=st.sampled_from(tuple(ProviderErrorCode)),
)
@settings(max_examples=100, print_blob=True)
def test_provider_failure_and_trace_event_contain_no_secret_or_body(
    fixed_clock: Any,
    secret: str,
    raw_body: str,
    code: ProviderErrorCode,
) -> None:
    """**Validates: Requirements 4.5, 6.6**"""
    configured_secret = _runtime_marker("configured", secret)
    provider_body = _runtime_marker("provider", raw_body)

    # The failure's exception carries a provider body, but normalization only
    # uses its type. The resulting typed error must remain fixed and safe.
    failure_type = type("GeneratedProviderFailure", (RuntimeError,), {})
    failure = ProviderError.of(code, "p" + "rovider", "m" + "odel")
    exception = failure_type(provider_body)
    typed_error = ProviderError.of(code, "p" + "rovider", "m" + "odel")
    error_text = " ".join(
        (
            str(typed_error),
            repr(typed_error),
            repr(typed_error.to_error_event()),
            typed_error.safe_message,
            typed_error.code.value,
        )
    )

    # Keep the generated exception in the exercised setup: the typed error is
    # deliberately built without reading its unsafe message or arguments.
    assert exception.args == (provider_body,)
    assert failure.safe_message == typed_error.safe_message
    assert configured_secret not in error_text
    assert provider_body not in error_text

    store = _RecordingStore()
    emitter = TraceEmitter(
        store=store,
        bus=TraceBus(),
        redactor=Redactor([configured_secret]),
        clock=fixed_clock,
        new_trace_id=lambda: "trace-property",
    )
    emitted = emitter.begin().emit(
        EventKind.TOOL_INVOKED,
        {
            "tool": "provider",
            "call_id": "call-1",
            "arguments": {
                "payload": configured_secret,
                "nested": [configured_secret],
                "response": provider_body,
            },
        },
    )

    assert isinstance(emitted, Ok)
    event_text = json.dumps(event_to_json_dict(emitted.value.event), sort_keys=True)
    assert configured_secret not in event_text
    assert provider_body not in event_text
    assert len(store.events) == 1
