"""Unit tests for the trace redaction guard (task 3.2; requirements 4.5, 6.6)."""

from __future__ import annotations

import copy
import json
import pickle
from collections.abc import Mapping
from typing import Any
from urllib.parse import quote

import pytest

from mellow.domain.trace.redaction import (
    BODY_KEYS,
    HEADER_KEYS,
    MAX_DEPTH,
    MIN_SECRET_LENGTH,
    RedactionResult,
    Redactor,
    contains_secret_shape,
    placeholder,
)

SECRET = "fake-" + "k" * 24
CS = placeholder("configured_secret")
CP = placeholder("credential_pattern")
AH = placeholder("authorization_header")
PB = placeholder("provider_body")
NJ = placeholder("non_json")


def redact(data: Mapping[str, Any], *secrets: str) -> RedactionResult:
    return Redactor(secrets).redact(data)


# -- configured secrets ----------------------------------------------------


def test_plain_secret_replaced_in_value() -> None:
    result = redact({"note": f"a {SECRET} b"}, SECRET)
    assert result.data == {"note": f"a {CS} b"}
    assert result.redactions == 1
    assert result.categories == ("configured_secret",)


def test_url_quoted_secret_replaced() -> None:
    secret = "pa ss/word+" + "x" * 8
    quoted = quote(secret, safe="")
    assert quoted != secret
    assert redact({"u": f"?k={quoted}&z=1"}, secret).data == {"u": f"?k={CS}&z=1"}


def test_json_escaped_secret_replaced() -> None:
    secret = 'q"uote\\back' + "\u00e9" + "x" * 6
    for escaped in (json.dumps(secret)[1:-1], json.dumps(secret, ensure_ascii=False)[1:-1]):
        assert escaped != secret
        assert redact({"j": f"{{\"v\": \"{escaped}\"}}"}, secret).data == {
            "j": f'{{"v": "{CS}"}}'
        }


def test_secret_in_key_is_replaced() -> None:
    result = redact({f"k-{SECRET}": 1, "other": 2}, SECRET)
    assert result.data == {f"k-{CS}": 1, "other": 2}
    assert result.redactions == 1


def test_keys_that_collide_after_redaction_keep_both_entries() -> None:
    result = redact({SECRET: 1, f"{SECRET}{SECRET}": 2}, SECRET)
    assert sorted(result.data.values()) == [1, 2]
    assert len(result.data) == 2


def test_secret_in_nested_lists_dicts_and_tuples() -> None:
    data = {"a": [{"b": (SECRET, {"c": [f"x{SECRET}"]})}], "d": {"e": {"f": SECRET}}}
    result = redact(data, SECRET)
    assert SECRET not in repr(result.data)
    assert result.redactions == 3
    assert result.data["a"][0]["b"][1]["c"] == [f"x{CS}"]  # type: ignore[index]


def test_empty_none_and_no_secrets_work() -> None:
    for secrets in (None, [], [""]):
        redactor = Redactor(secrets)
        assert redactor.redact({"a": "plain"}).data == {"a": "plain"}
    assert Redactor(None).rejected_short_secrets == 0
    assert Redactor([""]).rejected_short_secrets == 1


def test_non_string_secret_is_a_type_error_without_the_value() -> None:
    with pytest.raises(TypeError) as info:
        Redactor([123456789])  # type: ignore[list-item]
    assert "123456789" not in str(info.value)


def test_short_secret_is_counted_and_redacted_as_whole_token_only() -> None:
    secret = "abc12"
    assert len(secret) < MIN_SECRET_LENGTH
    redactor = Redactor([secret, SECRET])
    assert redactor.rejected_short_secrets == 1
    result = redactor.redact({"a": "key=abc12;", "b": "abc123", "c": "xabc12", "d": "abc12"})
    assert result.data == {"a": f"key={CS};", "b": "abc123", "c": "xabc12", "d": CS}
    assert result.redactions == 2


def test_secret_at_minimum_length_is_a_plain_substring_match() -> None:
    secret = "ab12cd34"
    assert len(secret) == MIN_SECRET_LENGTH
    redactor = Redactor([secret])
    assert redactor.rejected_short_secrets == 0
    assert redactor.redact({"a": "xxab12cd34yy"}).data == {"a": f"xx{CS}yy"}


def test_secret_equal_to_placeholder_text_does_not_break_idempotence() -> None:
    redactor = Redactor(["redacted", SECRET])
    first = redactor.redact({"a": f"{SECRET} redacted"}).data
    assert redactor.redact(first).data == first


# -- credential patterns ---------------------------------------------------


def _samples() -> dict[str, str]:
    return {
        "groq": "gsk_" + "a1B2" * 6,
        "openrouter": "sk-or-v1-" + "a1B2" * 6,
        "openai": "sk-" + "a1B2" * 9,
        "nvidia": "nvapi-" + "a1_B-" * 5,
        "aws": "AKIA" + "ABCD1234" * 2,
        "github": "ghp_" + "a1B2" * 6,
        "huggingface": "hf_" + "a1B2" * 6,
        "pem": "-----BEGIN " + "RSA PRIVATE KEY-----\nMIIB\n-----END " + "RSA PRIVATE KEY-----",
    }


@pytest.mark.parametrize("name", sorted(_samples()))
def test_each_credential_pattern_is_replaced(name: str) -> None:
    sample = _samples()[name]
    result = redact({"v": f"before {sample} after"})
    assert result.data == {"v": f"before {CP} after"}
    assert result.redactions == 1
    assert result.categories == ("credential_pattern",)
    assert contains_secret_shape(sample)


def test_pem_without_end_line_is_cut_to_end_of_text() -> None:
    text = "x -----BEGIN " + "PRIVATE KEY-----\nMIIB..."
    assert redact({"v": text}).data == {"v": f"x {CP}"}


def test_bearer_and_basic_values() -> None:
    result = redact({"a": "Bearer abc.DEF-123_456", "b": "see Basic dXNlcjpwYXNz now"})
    assert result.data == {"a": AH, "b": f"see {AH} now"}
    assert result.categories == ("authorization_header",)


@pytest.mark.parametrize(
    "line",
    [
        "Authorization: Token xyz",
        "proxy-authorization: Basic abc",
        "X-API-Key: 12345",
        "api-key:12345",
    ],
)
def test_header_lines_are_replaced(line: str) -> None:
    assert redact({"v": f"GET /\n{line}\nHost: x"}).data == {"v": f"GET /\n{AH}\nHost: x"}


def test_ordinary_text_and_numbers_pass_through() -> None:
    data = {
        "words": "task sky-high skip ghost hf basic requirements Basic understanding",
        "ids": "task-" + "a" * 40 + " ask-" + "b" * 40,
        "n": [1, 2.5, True, False, None, 0],
    }
    result = redact(data, SECRET)
    assert result.data == data
    assert result.redactions == 0
    assert result.categories == ()


def test_openai_style_length_boundary() -> None:
    assert redact({"v": "sk-" + "a" * 31}).data == {"v": "sk-" + "a" * 31}
    assert redact({"v": "sk-" + "a" * 32}).data == {"v": CP}


# -- key tables --------------------------------------------------------------


@pytest.mark.parametrize("key", sorted(HEADER_KEYS))
def test_header_keys_replace_whole_value_case_insensitively(key: str) -> None:
    for spelled in (key, key.upper(), key.title()):
        result = redact({spelled: {"nested": ["x", 1]}, "ok": 1})
        assert result.data == {spelled: AH, "ok": 1}
        assert result.categories == ("authorization_header",)


@pytest.mark.parametrize("key", sorted(BODY_KEYS))
def test_body_keys_replace_whole_value_case_insensitively(key: str) -> None:
    for spelled in (key, key.upper()):
        result = redact({"outer": {spelled: {"choices": [1, 2]}}})
        assert result.data == {"outer": {spelled: PB}}
        assert result.categories == ("provider_body",)


def test_key_tables_are_exact_matches() -> None:
    data = {"tokens_in": 5, "bodyguard": "x", "password_length": 8}
    assert redact(data).data == data


# -- non-JSON, bounds --------------------------------------------------------


def test_non_json_values_are_replaced_and_counted() -> None:
    class Thing:
        def __repr__(self) -> str:
            return SECRET

    result = redact({"s": {1, 2}, "b": b"raw", "o": Thing(), "ok": "fine"}, SECRET)
    assert result.data == {"s": NJ, "b": NJ, "o": NJ, "ok": "fine"}
    assert result.redactions == 3
    assert result.categories == ("non_json",)


def test_non_string_key_is_replaced() -> None:
    result = redact({1: "v"})  # type: ignore[dict-item]
    assert result.data == {NJ: "v"}


def test_cyclic_dict_terminates_with_placeholder() -> None:
    cyclic: dict[str, Any] = {"a": 1}
    cyclic["self"] = cyclic
    result = redact(cyclic)
    node: Any = result.data
    depth = 0
    while isinstance(node, dict):
        node = node["self"]
        depth += 1
    assert node == placeholder("too_deep")
    assert depth == MAX_DEPTH + 1  # containers at depths 0..MAX_DEPTH are kept
    assert "too_deep" in result.categories


def test_node_bound_limits_wide_cyclic_structure() -> None:
    wide: dict[str, Any] = {}
    wide["x"] = wide
    wide["y"] = wide
    result = redact(wide)
    assert "too_large" in result.categories or "too_deep" in result.categories


def test_scalar_subclasses_become_plain_values() -> None:
    import enum

    class Color(enum.StrEnum):
        RED = "red"

    class Num(enum.IntEnum):
        ONE = 1

    result = redact({"c": Color.RED, "n": Num.ONE})
    assert type(result.data["c"]) is str
    assert type(result.data["n"]) is int


def test_root_must_be_a_mapping() -> None:
    with pytest.raises(TypeError):
        Redactor().redact([1])  # type: ignore[arg-type]


# -- purity ------------------------------------------------------------------


class _Map(dict[str, Any]):
    pass


def test_input_is_never_mutated_and_output_is_new() -> None:
    inner = [f"x{SECRET}", {"token": "t", "k": ("a", SECRET)}]
    data = _Map({"a": inner, "body": {"x": 1}, "n": {"m": [1, 2]}})
    snapshot = copy.deepcopy(data)
    result = redact(data, SECRET)
    assert data == snapshot
    assert type(data) is _Map
    assert result.data is not data
    assert result.data["n"] is not data["n"]
    assert type(result.data) is dict
    assert result.data["n"] == {"m": [1, 2]}


def test_result_carries_only_placeholders() -> None:
    result = redact({"a": SECRET, "b": "Bearer abcdefgh12", "c": "gsk_" + "z" * 24}, SECRET)
    text = repr(result)
    for leaked in (SECRET, "abcdefgh12", "z" * 24):
        assert leaked not in text
    assert result.categories == ("authorization_header", "configured_secret", "credential_pattern")
    assert result.redactions == 3


def test_configured_secret_wins_over_pattern() -> None:
    secret = "sk-" + "q9" * 20
    result = redact({"a": f"Bearer {secret}", "b": secret}, secret)
    assert result.data == {"a": f"Bearer {CS}", "b": CS}
    assert result.categories == ("configured_secret",)


def test_redaction_is_idempotent() -> None:
    data = {
        "a": [SECRET, "Bearer abcdefgh12", {"token": 1, "x": "gsk_" + "z" * 24}],
        "body": 1,
        SECRET: {"s": {1}},
    }
    redactor = Redactor([SECRET])
    first = redactor.redact(data).data
    second = redactor.redact(first)
    assert second.data == first
    assert second.redactions == 0 or second.categories  # counts are about the second pass


# -- the redactor does not leak what it holds ---------------------------------


def test_repr_and_str_never_contain_a_secret() -> None:
    redactor = Redactor([SECRET, "short"])
    for text in (repr(redactor), str(redactor), f"{redactor}", "%s" % redactor):
        assert SECRET not in text
        assert "short" not in text
    assert repr(redactor) == "Redactor(secrets=2)"
    assert not hasattr(redactor, "__dict__")


def test_redactor_is_immutable() -> None:
    redactor = Redactor([SECRET])
    with pytest.raises((AttributeError, TypeError)):
        redactor.other = 1  # type: ignore[attr-defined]
    with pytest.raises((AttributeError, TypeError)):
        redactor._matcher = None  # type: ignore[misc]
    assert redactor.redact({"a": SECRET}).data == {"a": CS}


def test_pickle_and_copy_are_refused() -> None:
    redactor = Redactor([SECRET])
    with pytest.raises(TypeError):
        pickle.dumps(redactor)
    with pytest.raises(TypeError):
        copy.copy(redactor)
    with pytest.raises(TypeError):
        copy.deepcopy(redactor)


def test_result_is_frozen_and_pickles_without_secrets() -> None:
    result = redact({"a": SECRET}, SECRET)
    with pytest.raises((AttributeError, TypeError)):
        result.redactions = 9  # type: ignore[misc]
    assert result.redactions == 1
    assert SECRET.encode() not in pickle.dumps(result)
