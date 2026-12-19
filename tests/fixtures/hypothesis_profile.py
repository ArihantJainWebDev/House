"""Shared Hypothesis settings for Mellow's offline property suites."""

from __future__ import annotations

import os
from typing import Any

from hypothesis import HealthCheck, settings
from hypothesis.errors import InvalidArgument

MELLOW_HYPOTHESIS_PROFILE = "mellow"
MELLOW_HYPOTHESIS_CI_PROFILE = "ci"
MELLOW_HYPOTHESIS_MIN_EXAMPLES = 100

_PROFILE_OPTIONS: dict[str, Any] = {
    "max_examples": MELLOW_HYPOTHESIS_MIN_EXAMPLES,
    "deadline": None,
    "print_blob": True,
    "derandomize": False,
    "suppress_health_check": (HealthCheck.function_scoped_fixture,),
}


def register_mellow_profiles() -> None:
    """Register the shared local and CI profiles exactly once per process."""
    for name in (MELLOW_HYPOTHESIS_PROFILE, MELLOW_HYPOTHESIS_CI_PROFILE):
        try:
            settings.get_profile(name)
        except InvalidArgument:
            settings.register_profile(name, **_PROFILE_OPTIONS)


def load_mellow_profile() -> None:
    """Load the configured profile, defaulting to the local M02 profile."""
    register_mellow_profiles()
    settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", MELLOW_HYPOTHESIS_PROFILE))


__all__ = [
    "MELLOW_HYPOTHESIS_CI_PROFILE",
    "MELLOW_HYPOTHESIS_MIN_EXAMPLES",
    "MELLOW_HYPOTHESIS_PROFILE",
    "load_mellow_profile",
    "register_mellow_profiles",
]
