"""Owner profile projection derived from canonical current memory records."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from mellow.memory.errors import FailureCode, MemoryFailure
from mellow.memory.types import (
    MemoryHit,
    MemorySource,
    MemoryVersion,
    ProfileProjection,
    ProfileProjectionId,
    RecordId,
    SourceKind,
)
from mellow.ports.memory import MemoryStore
from mellow.ports.profile import ProfileProjectionStore
from mellow.shared.clock import Clock
from mellow.shared.types import Err, Ok, Result

PROFILE_FIELDS = ("identity", "activities", "likes", "dislikes")


@dataclass(frozen=True, slots=True)
class ProfileCandidate:
    """Safe metadata for one current record considered for projection."""

    hit: MemoryHit
    version: MemoryVersion
    source: MemorySource


@dataclass(frozen=True, slots=True)
class SafeProfileSummary:
    """Content-free profile context safe to place in a model request."""

    field_name: str
    supporting_record_ids: tuple[RecordId, ...]
    summary: str


class _CandidateStore(Protocol):
    def current_profile_candidates(self, transaction: object) -> Iterable[ProfileCandidate]: ...


def profile_field(record_kind: str) -> str | None:
    """Map a normalized record kind to one supported Owner profile field."""

    kind = record_kind.strip().casefold().replace("_", "-")
    if kind in {"identity", "name", "owner", "owner-identity"} or kind.startswith("identity-"):
        return "identity"
    if kind in {"activity", "activities", "habit", "hobby", "work", "occupation"} or kind.startswith("activity-"):
        return "activities"
    if kind in {"like", "likes", "liked", "favorite", "favourite", "preference", "preferences"}:
        return "likes"
    if kind in {"dislike", "dislikes", "disliked", "avoid", "aversion"}:
        return "dislikes"
    return None


def is_owner_record(candidate: ProfileCandidate) -> bool:
    """Accept records explicitly about the Owner, never unrelated subjects."""

    subject = candidate.hit.subject_key.casefold()
    return subject in {"owner", "self", "me", "owner-profile", "owner_profile"}


class ProfileProjector:
    """Derive a deterministic, source-cited projection from current Owner records.

    Projection payloads contain only safe metadata.  A caller that needs an
    encrypted value may inject ``value_encoder``; the default payload is still
    safe because it contains field names, record IDs, record kinds, and content
    digests, never memory content.
    """

    def __init__(
        self,
        memory_store: MemoryStore,
        projection_store: ProfileProjectionStore,
        clock: Clock,
        *,
        value_encoder: Callable[[bytes, str], bytes] | None = None,
        projection_id_factory: Callable[[str], ProfileProjectionId] | None = None,
    ) -> None:
        self._memory_store = memory_store
        self._projection_store = projection_store
        self._clock = clock
        self._value_encoder = value_encoder
        self._projection_id_factory = projection_id_factory or (
            lambda field: ProfileProjectionId(f"profile-{field}")
        )
        register = getattr(memory_store, "set_profile_projector", None)
        if callable(register):
            register(self.project_in_transaction)

    def _candidates_from_store(self) -> Result[list[ProfileCandidate], MemoryFailure]:
        try:
            from mellow.memory.types import MemoryQuery

            result = self._memory_store.query(
                MemoryQuery(limit=1_000_000, include_forgotten=False, direct_question=True)
            )
            if isinstance(result, Err):
                return result
            candidates: list[ProfileCandidate] = []
            for hit in result.value:
                versions = self._memory_store.list_versions(hit.record_id)
                if isinstance(versions, Err):
                    return versions
                current = next((item for item in versions.value if item.version_id == hit.version_id), None)
                if current is None:
                    return Err(MemoryFailure(FailureCode.STORAGE))
                source = self._memory_store.get_source(hit.source_id)
                if isinstance(source, Err):
                    return source
                candidates.append(ProfileCandidate(hit, current, source.value))
            return Ok(candidates)
        except MemoryFailure as error:
            return Err(error)
        except Exception as exc:  # pragma: no cover - defensive port boundary
            return Err(MemoryFailure(FailureCode.STORAGE, detail=exc))

    def _owner_candidates(self, candidates: Iterable[ProfileCandidate]) -> list[ProfileCandidate]:
        return [
            candidate
            for candidate in candidates
            if not candidate.hit.lifecycle.value == "forgotten"
            and is_owner_record(candidate)
            and profile_field(candidate.hit.record_kind) is not None
        ]

    def _payload(self, field_name: str, candidates: list[ProfileCandidate]) -> bytes:
        metadata = {
            "field": field_name,
            "records": [
                {
                    "record_id": str(candidate.hit.record_id),
                    "record_kind": candidate.hit.record_kind,
                    "content_digest": candidate.version.content_digest,
                }
                for candidate in candidates
            ],
        }
        plaintext = json.dumps(metadata, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if self._value_encoder is None:
            return plaintext
        return bytes(self._value_encoder(plaintext, field_name))

    def _derive(
        self,
        candidates: Iterable[ProfileCandidate],
        existing: Iterable[ProfileProjection] = (),
        *,
        now: datetime | None = None,
    ) -> tuple[ProfileProjection, ...]:
        grouped: dict[str, list[ProfileCandidate]] = {field: [] for field in PROFILE_FIELDS}
        for candidate in self._owner_candidates(candidates):
            field = profile_field(candidate.hit.record_kind)
            if field is not None:
                grouped[field].append(candidate)
        old = {item.field_name: item for item in existing}
        timestamp = (now or self._clock.now_utc()).astimezone(UTC)
        projections: list[ProfileProjection] = []
        for field in PROFILE_FIELDS:
            items = sorted(grouped[field], key=lambda item: (str(item.hit.record_id), str(item.hit.version_id)))
            ids = tuple(item.hit.record_id for item in items)
            payload = self._payload(field, items)
            previous = old.get(field)
            changed = previous is None or previous.encrypted_value != payload or previous.supporting_record_ids != ids
            version = (previous.projection_version + 1) if previous is not None and changed else (previous.projection_version if previous is not None else 1)
            if not items and previous is None:
                continue
            projections.append(
                ProfileProjection(
                    previous.projection_id if previous is not None else self._projection_id_factory(field),
                    field,
                    payload,
                    ids,
                    version,
                    timestamp if changed else previous.updated_at,
                )
            )
        return tuple(projections)

    def project(self) -> Result[tuple[ProfileProjection, ...], MemoryFailure]:
        """Rebuild projections from the store and publish them atomically."""

        candidates = self._candidates_from_store()
        if isinstance(candidates, Err):
            return candidates
        existing = self._projection_store.list_projections()
        if isinstance(existing, Err):
            return existing
        projections = self._derive(candidates.value, existing.value)
        try:
            stored = self._projection_store.replace_projections(projections)
        except MemoryFailure as error:
            return Err(error)
        except Exception as exc:
            return Err(MemoryFailure(FailureCode.STORAGE, detail=exc))
        if isinstance(stored, Err):
            return stored
        return Ok(projections)

    rebuild = project

    def project_in_transaction(self, transaction: object) -> None:
        """Rebuild inside the canonical store's active write transaction."""

        candidate_store = self._projection_store
        current = getattr(candidate_store, "current_profile_candidates", None)
        replace = getattr(candidate_store, "replace_projections_in_transaction", None)
        if not callable(current) or not callable(replace):
            raise MemoryFailure(FailureCode.STORAGE)
        candidates = list(current(transaction))
        existing_result = candidate_store.list_projections()
        if isinstance(existing_result, Err):
            raise existing_result.error
        projections = self._derive(candidates, existing_result.value)
        replace(transaction, projections)

    def safe_summaries(self) -> tuple[SafeProfileSummary, ...]:
        """Return count-and-citation summaries with no profile content."""

        projections = self._projection_store.list_projections()
        if isinstance(projections, Err):
            return ()
        return tuple(
            SafeProfileSummary(
                item.field_name,
                item.supporting_record_ids,
                f"{item.field_name}: supported by {len(item.supporting_record_ids)} Owner record(s)",
            )
            for item in projections.value
            if item.supporting_record_ids
        )

    profile_summary = safe_summaries


__all__ = [
    "PROFILE_FIELDS",
    "ProfileCandidate",
    "ProfileProjector",
    "SafeProfileSummary",
    "is_owner_record",
    "profile_field",
]
