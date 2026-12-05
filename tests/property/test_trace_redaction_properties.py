"""Property test for the redaction guard (task 3.2; requirements 4.5, 6.6)."""

from __future__ import annotations

import copy
import json
from typing import Any

from hypothesis import given
from hypothesis import strategies as st

from mellow.domain.trace.redaction import Redactor

SECRET = "fake-" + "k" * 24

_text = st.text(max_size=12)
_scalar = st.none() | st.booleans() | st.integers(-1000, 1000) | st.floats(allow_nan=False)


def _embed(draw_text: st.SearchStrategy[str]) -> st.SearchStrategy[str]:
    return st.tuples(draw_text, draw_text).map(lambda p: p[0] + SECRET + p[1])


_strings = st.one_of(_text, _embed(_text))
_json = st.recursive(
    _scalar | _strings,
    lambda children: (
        st.lists(children, max_size=4)
        | st.dictionaries(_strings, children, max_size=4)
    ),
    max_leaves=25,
)


def _contains(value: Any) -> bool:
    return SECRET in json.dumps(value, ensure_ascii=False)


@given(st.dictionaries(_strings, _json, max_size=5))
def test_redacted_output_has_no_secret_input_untouched_and_idempotent(
    data: dict[str, Any],
) -> None:
    """**Validates: Requirements 4.5, 6.6**"""
    redactor = Redactor([SECRET])
    snapshot = copy.deepcopy(data)
    result = redactor.redact(data)
    assert data == snapshot
    assert not _contains(result.data)
    assert SECRET not in repr(result)
    again = redactor.redact(result.data)
    assert again.data == result.data
