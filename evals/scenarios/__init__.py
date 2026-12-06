"""Deterministic, fictional m01 offline scenario assets.

The registry contains descriptors only.  Provider event scripts are named plans,
not persisted prompts or replies; task 7.6 may materialize them with its
scripted-provider adapter at execution time.
"""

from .registry import all_baselines, all_scenarios, scenario_groups, validate_assets

__all__ = ["all_baselines", "all_scenarios", "scenario_groups", "validate_assets"]
