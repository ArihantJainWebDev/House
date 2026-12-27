"""Reusable M03 fixtures: fictional builds, manifests, feedback, and changes."""

from __future__ import annotations

import random
from dataclasses import dataclass

from mellow.learning.types import (
    Build,
    BuildId,
    CapabilityDelta,
    CapabilityEntry,
    ChangeState,
    Feedback,
    FeedbackId,
    FeedbackKind,
    LearnedChange,
    ChangeId,
    SettingKey,
    SettingValue,
    manifest_json_for,
    new_build_id,
    new_change_id,
    new_feedback_id,
)

FICTIONAL_BUILD_VERSIONS = ("m03-fictional-1", "m03-fictional-2", "m03-fictional-3")
FICTIONAL_TOOLS = (
    "capability_status",
    "memory_inspect",
    "memory_profile",
    "screen_observation",
)
FICTIONAL_SETTING_KEYS = ("reply_detail", "tool_detail", "memory_recency_weight")
MAX_VERSION_LABEL_LENGTH = 64
_SAFE_VERSION = "m03-fictional-"


@dataclass(frozen=True, slots=True)
class BuildFactory:
    """Deterministic fictional ``Build`` generator."""

    rng: random.Random

    def build(self, index: int) -> Build:
        version = f"{_SAFE_VERSION}{index % len(FICTIONAL_BUILD_VERSIONS)}-{index}"
        if len(version) > MAX_VERSION_LABEL_LENGTH:
            version = version[:MAX_VERSION_LABEL_LENGTH]
        return Build(
            build_id=new_build_id(self.rng),
            version_label=version,
            commit=f"{self.rng.getrandbits(128):032x}"[:12],
            built_at=None,
        )


@dataclass(frozen=True, slots=True)
class ManifestFactory:
    """Deterministic fictional capability-entry generator."""

    rng: random.Random

    def entry(self, name: str, *, available: bool = True, description: str = "fictional tool") -> CapabilityEntry:
        return CapabilityEntry(name=name, available=available, description=description)

    def manifest(self, names: tuple[str, ...]) -> dict[str, CapabilityEntry]:
        return {name: self.entry(name) for name in names}


@dataclass(frozen=True, slots=True)
class FeedbackFactory:
    """Deterministic fictional ``Feedback`` generator."""

    rng: random.Random

    def feedback(self, kind: FeedbackKind, *, turn_ref: str = "session=fictional;turn=1") -> Feedback:
        return Feedback(
            feedback_id=new_feedback_id(self.rng),
            turn_ref=turn_ref,
            kind=FeedbackKind(kind),
            payload="fictional feedback payload",
            created_at=None,
        )


@dataclass(frozen=True, slots=True)
class ChangeFactory:
    """Deterministic fictional ``LearnedChange`` generator."""

    rng: random.Random

    def change(self, key: str, *, before: str = "0.5", after: str = "0.6", state: str = "active") -> LearnedChange:
        setting_key = SettingKey(key)
        return LearnedChange(
            change_id=new_change_id(self.rng),
            target=setting_key,
            before=SettingValue(setting_key, before),
            after=SettingValue(setting_key, after),
            reason="fictional feedback derivation",
            feedback_ids=(new_feedback_id(self.rng),),
            state=ChangeState(state),
            created_at=None,
            reverted_at=None,
        )


def make_fictional_manifest_json(names: tuple[str, ...], seed: int = 20261227) -> str:
    """Return a deterministic fictional manifest JSON string."""
    factory = ManifestFactory(rng=random.Random(seed))
    return manifest_json_for(factory.manifest(names))


__all__ = [
    "BuildFactory",
    "BuildId",
    "ChangeFactory",
    "CapabilityDelta",
    "FeedbackFactory",
    "FeedbackId",
    "FeedbackKind",
    "LearnedChange",
    "ManifestFactory",
    "make_fictional_manifest_json",
]
