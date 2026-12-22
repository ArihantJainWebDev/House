"""Unit tests for the M02 Sensitivity Gate (task 6.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import FrozenInstanceError

import pytest

from mellow.memory.types import SensitivityClass
from mellow.privacy import (
    SENSITIVITY_DECISION_EVENT,
    ConfiguredSensitivityGate,
    SensitivityCategoryError,
    SensitivityTraceEvent,
)
from mellow.privacy.sensitivity_gate import (
    UNCLASSIFIED_CATEGORY,
    UNREDACTABLE_PLACEHOLDER,
)


class RecordingSink:
    def __init__(self) -> None:
        self.events: list[object] = []

    def emit(self, event: object) -> None:
        self.events.append(event)


class FailingPattern:
    def search(self, _text: str):
        raise RuntimeError("detector failed on fictional input")

    def sub(self, _replacement, _text: str):
        raise RuntimeError("redactor failed on fictional input")


def test_normal_content_is_hosted_and_not_redacted() -> None:
    gate = ConfiguredSensitivityGate()
    decision = gate.assess("plain fictional conversation about music")

    assert decision.classification is SensitivityClass.NORMAL
    assert decision.route_local is False
    assert decision.redacted is False
    assert decision.category == ""
    assert gate.redact("plain fictional conversation about music") == (
        "plain fictional conversation about music"
    )


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("password=fictional-credential-0001", "[redacted:credentials]"),
        ("fictional-credential-0001", "[redacted:credentials]"),
        ("api_key=fictional-credential-0002", "[redacted:credentials]"),
        ("Authorization: Bearer fictional-token", "[redacted:credentials]"),
        (
            "-----BEGIN " + "PRIVATE KEY----- fictional-material -----END "
            + "PRIVATE KEY-----",
            "[redacted:credentials]",
        ),
    ],
)
def test_credential_detectors_produce_secret_local_typed_redaction(
    content: str, expected: str
) -> None:
    gate = ConfiguredSensitivityGate()
    decision = gate.assess(content)

    assert decision.classification is SensitivityClass.SECRET
    assert decision.route_local is True
    assert decision.redacted is True
    assert decision.category == "credentials"
    assert gate.redact(content) == expected


@pytest.mark.parametrize(
    "content",
    [
        "authentication_material=fictional-auth-material-0001",
        "fictional-auth-material-0001",
        "auth_material: fictional-auth-material-0002",
    ],
)
def test_authentication_detectors_are_secret_and_local(content: str) -> None:
    gate = ConfiguredSensitivityGate()
    decision = gate.assess(content)

    assert decision.classification is SensitivityClass.SECRET
    assert decision.route_local is True
    assert decision.redacted is True
    assert decision.category == "authentication"
    redacted = gate.redact(content)
    assert "[redacted:authentication]" in redacted
    assert "fictional-auth-material" not in redacted


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("fictional-owner-id-0001", "[redacted:private_identifiers]"),
        ("ssn: fictional-123-45-6789", "[redacted:private_identifiers]"),
        ("credit_card=fictional-0000-0000-0000-0000", "[redacted:private_identifiers]"),
    ],
)
def test_private_identifier_detectors_are_sensitive_and_local(
    content: str, expected: str
) -> None:
    gate = ConfiguredSensitivityGate()
    decision = gate.assess(content)

    assert decision.classification is SensitivityClass.SENSITIVE
    assert decision.route_local is True
    assert decision.redacted is True
    assert decision.category == "private_identifiers"
    assert gate.redact(content) == expected


def test_configured_secrets_are_detected_as_credentials() -> None:
    secret = "fictional-configured-secret-0001"
    gate = ConfiguredSensitivityGate(configured_secrets=(secret,))
    content = f"prefix {secret} suffix"

    decision = gate.assess(content)

    assert decision.classification is SensitivityClass.SECRET
    assert decision.route_local is True
    assert decision.redacted is True
    assert decision.category == "credentials"
    redacted = gate.redact(content)
    assert redacted == "prefix [redacted:credentials] suffix"
    assert secret not in redacted


def test_owner_defined_categories_get_the_same_protection() -> None:
    gate = ConfiguredSensitivityGate(
        ("financial",),
        designated_values=(("financial", "fictional-financial-0001"),),
    )

    assert gate.categories == (
        "credentials",
        "authentication",
        "private_identifiers",
        "financial",
    )

    label = gate.assess("financial: fictional-balance-0001")
    assert label.classification is SensitivityClass.SENSITIVE
    assert label.route_local is True
    assert label.redacted is True
    assert label.category == "financial"
    assert gate.redact("financial: fictional-balance-0001") == "[redacted:financial]"

    designated = gate.assess("my fictional-financial-0001 value")
    assert designated.classification is SensitivityClass.SENSITIVE
    assert designated.route_local is True
    assert designated.redacted is True
    assert designated.category == "financial"
    redacted = gate.redact("my fictional-financial-0001 value")
    assert redacted == "my [redacted:financial] value"
    assert "fictional-financial-0001" not in redacted

    # Default categories stay protected when Owner categories are added.
    default = gate.assess("fictional-credential-0001")
    assert default.category == "credentials"
    assert default.classification is SensitivityClass.SECRET


def test_redaction_is_typed_and_idempotent_across_placeholders() -> None:
    gate = ConfiguredSensitivityGate(
        configured_secrets=("redacted",),
        designated_values=(("private_identifiers", "redacted"),),
    )
    samples = [
        "password=fictional-credential-0001",
        "fictional-auth-material-0001",
        "fictional-owner-id-0001",
    ]
    for sample in samples:
        first = gate.redact(sample)
        assert sample not in first
        assert gate.assess(first).classification is SensitivityClass.NORMAL
        assert gate.redact(first) == first

    # A configured/designated value equal to the placeholder word must not
    # match inside a placeholder it produced.
    placeholder_word = gate.redact("redacted")
    assert placeholder_word in ("[redacted:credentials]", "[redacted:private_identifiers]")
    assert gate.assess(placeholder_word).classification is SensitivityClass.NORMAL
    assert gate.redact(placeholder_word) == placeholder_word

    combined = gate.redact(
        "password=fictional-credential-0001 and fictional-owner-id-0001"
    )
    assert combined == "[redacted:credentials] and [redacted:private_identifiers]"
    assert gate.redact(combined) == combined
    assert gate.assess(combined).classification is SensitivityClass.NORMAL


@pytest.mark.parametrize("content", [None, 123, b"fictional-bytes", "bad\x00value"])
def test_uncertain_content_fails_closed_without_redaction(content: object) -> None:
    gate = ConfiguredSensitivityGate()
    decision = gate.assess(content)  # type: ignore[arg-type]

    assert decision.classification is SensitivityClass.SENSITIVE
    assert decision.route_local is True
    assert decision.redacted is False
    assert decision.category == UNCLASSIFIED_CATEGORY
    assert gate.redact(content) == UNREDACTABLE_PLACEHOLDER  # type: ignore[arg-type]


def test_detector_failure_fails_closed_without_leaking_input() -> None:
    gate = ConfiguredSensitivityGate()
    gate._detectors = (("credentials", FailingPattern()),)  # type: ignore[assignment]

    decision = gate.assess("fictional input that cannot be classified")

    assert decision.classification is SensitivityClass.SENSITIVE
    assert decision.route_local is True
    assert decision.redacted is False
    assert decision.category == UNCLASSIFIED_CATEGORY
    assert gate.redact("fictional input that cannot be classified") == (
        UNREDACTABLE_PLACEHOLDER
    )


def test_trace_events_carry_only_category_route_and_redaction_state() -> None:
    sink = RecordingSink()
    gate = ConfiguredSensitivityGate(trace_sink=sink)
    secret = "fictional-credential-0001"

    assert gate.assess("plain text").classification is SensitivityClass.NORMAL
    assert sink.events == []

    decision = gate.assess(f"password={secret}")
    assert decision.category == "credentials"
    assert len(sink.events) == 1
    event = sink.events[0]
    assert isinstance(event, SensitivityTraceEvent)
    assert event.kind == SENSITIVITY_DECISION_EVENT
    assert event.event_type == SENSITIVITY_DECISION_EVENT
    assert dict(event.data) == {
        "category": "credentials",
        "route": "local",
        "redacted": True,
    }
    assert secret not in repr(event)
    assert secret not in repr(event.data)
    with pytest.raises(FrozenInstanceError):
        event.category = "other"  # type: ignore[misc]

    gate.assess("bad\x00value")
    assert dict(sink.events[-1].data) == {
        "category": UNCLASSIFIED_CATEGORY,
        "route": "local",
        "redacted": False,
    }


def test_trace_sink_failure_never_weakens_the_decision() -> None:
    class FailingSink:
        def emit(self, _event: object) -> None:
            raise RuntimeError("trace sink unavailable")

    gate = ConfiguredSensitivityGate(trace_sink=FailingSink())
    decision = gate.assess("fictional-credential-0001")

    assert decision.classification is SensitivityClass.SECRET
    assert decision.route_local is True
    assert decision.redacted is True
    assert gate.redact("fictional-credential-0001") == "[redacted:credentials]"


def test_redact_value_walks_mappings_and_sequences() -> None:
    gate = ConfiguredSensitivityGate()
    secret = "fictional-owner-id-0001"
    value = {
        f"key-{secret}": [f"nested password=fictional-credential-0001", 3],
        "tuple": (secret, None),
        "number": 7,
    }

    redacted = gate.redact_value(value)

    assert isinstance(redacted, dict)
    assert secret not in repr(redacted)
    assert "fictional-credential-0001" not in repr(redacted)
    assert "[redacted:private_identifiers]" in repr(redacted)
    assert redacted["number"] == 7
    assert isinstance(redacted["tuple"], list)


@pytest.mark.parametrize(
    "categories",
    [
        ("Upper",),
        ("",),
        ("bad space",),
        ("x" * 65,),
        (123,),
        (None,),
        "financial",
    ],
)
def test_invalid_category_configuration_is_rejected_at_startup(categories: object) -> None:
    with pytest.raises(SensitivityCategoryError):
        ConfiguredSensitivityGate(categories)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "designated",
    [
        "not-a-sequence",
        ["not-a-pair"],
        [("financial",)],
        [("financial", "one", "extra")],
        [("financial", "")],
        [("financial", "   ")],
        [("financial", None)],
        [("financial", "bad\x00value")],
        [("Bad", "value")],
    ],
)
def test_invalid_designated_values_are_rejected_at_startup(designated: object) -> None:
    with pytest.raises(SensitivityCategoryError):
        ConfiguredSensitivityGate(
            ("financial",),
            designated_values=designated,  # type: ignore[arg-type]
        )


@pytest.mark.parametrize(
    "secrets",
    [
        "not-a-sequence",
        [""],
        ["bad\x00value"],
        [None],
        [123],
    ],
)
def test_invalid_configured_secrets_are_rejected_at_startup(secrets: object) -> None:
    with pytest.raises(SensitivityCategoryError):
        ConfiguredSensitivityGate(configured_secrets=secrets)  # type: ignore[arg-type]


def test_gate_is_pure_and_returns_only_safe_metadata() -> None:
    gate = ConfiguredSensitivityGate()
    decision = gate.assess("fictional-auth-material-0001")
    assert isinstance(decision, Mapping) is False
    assert not hasattr(decision, "content")
    assert "fictional-auth-material-0001" not in repr(decision)
