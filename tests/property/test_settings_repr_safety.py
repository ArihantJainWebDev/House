"""Property: Settings never renders secret material (task 1.4; requirement 10.2)."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from mellow.bootstrap.settings import load_settings
from mellow.shared.types import Ok

def _baseline() -> str:
    """Rendering of Settings with placeholder secrets: the fixed text a secret may coincide with."""
    result = load_settings(None, {"MELLOW_TIMEZONE": "UTC", "GROQ_API_KEY": "k", "NVIDIA_API_KEY": "k"})
    assert isinstance(result, Ok)
    return repr(result.value)


_FIXED_TEXT = _baseline()

# A secret that is itself a substring of the fixed rendering (for example the mask text)
# cannot be told apart from it, so such values are excluded.
_secret = st.text(
    alphabet=st.characters(codec="ascii", exclude_characters="\n\r\x00,'\""), min_size=8, max_size=60
).filter(lambda s: s.strip() == s and "=" not in s and not s.startswith("#") and s not in _FIXED_TEXT)


@given(groq=_secret, openrouter=_secret, nvidia=_secret)
def test_settings_rendering_never_contains_secret(groq: str, openrouter: str, nvidia: str) -> None:
    result = load_settings(
        None,
        {
            "MELLOW_TIMEZONE": "UTC",
            "GROQ_API_KEY": groq,
            "OPENROUTER_API_KEY": openrouter,
            "NVIDIA_API_KEY": nvidia,
        },
    )
    assert isinstance(result, Ok)
    settings = result.value
    for text in (repr(settings), str(settings), f"{settings}", format(settings, "")):
        for secret in (groq, openrouter, nvidia):
            assert secret not in text
