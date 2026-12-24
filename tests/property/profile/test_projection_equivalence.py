"""Property 8: Profile projection equivalence (M02 task 11.8).

For every set of current, non-forgotten Owner Memory Records, the Profile
projection equals the supported reference projection, and correcting or
forgetting an informing record produces the corresponding projection change.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from mellow.adapters.sqlite_memory_store import SqliteMemoryStore
from mellow.adapters.sqlite_profile_store import SqliteProfileProjectionStore
from mellow.memory.types import (
    MemoryRecord,
    MemorySource,
    MemoryVersion,
    MemoryVersionId,
    RecordId,
    SensitivityClass,
    SourceId,
    SourceKind,
    TopicState,
    VersionAuthor,
)
from mellow.ports.memory import ForgetSelector
from mellow.profile import ProfileProjector
from mellow.shared.types import Ok

AT = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)

_OWNER_SUBJECTS = ("owner", "self", "me", "owner-profile")
_OTHER_SUBJECTS = ("friend", "someone-else")
_SUPPORTED_KINDS = ("identity", "activity", "preference", "dislike")
_OTHER_KINDS = ("note", "unrelated")
_PROFILE_FIELDS = ("identity", "activities", "likes", "dislikes")
_KIND_TO_FIELD = {
    "identity": "identity",
    "activity": "activities",
    "preference": "likes",
    "dislike": "dislikes",
}


@st.composite
def owner_record_sets(draw):
    count = draw(st.integers(min_value=1, max_value=5))
    records = []
    for index in range(count):
        if index == 0:
            subject = draw(st.sampled_from(_OWNER_SUBJECTS))
            kind = draw(st.sampled_from(_SUPPORTED_KINDS))
        else:
            subject = draw(
                st.sampled_from([*_OWNER_SUBJECTS, *_OTHER_SUBJECTS])
            )
            kind = draw(st.sampled_from([*_SUPPORTED_KINDS, *_OTHER_KINDS]))
        records.append(
            (
                subject,
                kind,
                draw(st.from_regex(r"[a-z]{5,14}", fullmatch=True)),
                draw(st.sampled_from([0, 0, 1])),
            )
        )
    forget_index = draw(st.integers(min_value=0, max_value=count - 1))
    return records, forget_index


def _reference_projections(
    states: list[dict[str, object]],
    previous: dict[str, tuple],
    now: datetime,
) -> dict[str, tuple]:
    grouped: dict[str, list[dict[str, object]]] = {
        field: [] for field in _PROFILE_FIELDS
    }
    for state in states:
        if state["forgotten"]:
            continue
        if str(state["subject"]) not in _OWNER_SUBJECTS:
            continue
        field = _KIND_TO_FIELD.get(str(state["kind"]))
        if field is None:
            continue
        grouped[field].append(state)

    reference: dict[str, tuple] = {}
    for field in _PROFILE_FIELDS:
        items = sorted(
            grouped[field],
            key=lambda item: (str(item["record_id"]), str(item["version_id"])),
        )
        ids = tuple(RecordId(str(item["record_id"])) for item in items)
        metadata = {
            "field": field,
            "records": [
                {
                    "record_id": str(item["record_id"]),
                    "record_kind": str(item["kind"]),
                    "content_digest": str(item["digest"]),
                }
                for item in items
            ],
        }
        payload = json.dumps(
            metadata, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        old = previous.get(field)
        changed = (
            old is None
            or old[2] != payload
            or old[3] != ids
        )
        if not items and old is None:
            continue
        if old is None:
            projection_id = f"profile-{field}"
            version = 1
            updated_at = now
        else:
            projection_id = old[0]
            version = old[4] + 1 if changed else old[4]
            updated_at = now if changed else old[5]
        reference[field] = (
            projection_id,
            field,
            payload,
            ids,
            version,
            updated_at,
        )
    return reference


def _projection_map(projections) -> dict[str, tuple]:
    return {
        projection.field_name: (
            str(projection.projection_id),
            projection.field_name,
            projection.encrypted_value,
            tuple(projection.supporting_record_ids),
            projection.projection_version,
            projection.updated_at,
        )
        for projection in projections
    }


@given(scenario=owner_record_sets())
def test_profile_projection_equivalence(
    scenario, tmp_path: Path, fixed_clock
) -> None:
    """**Validates: Requirements 6.1, 6.4**"""
    records, forget_index = scenario
    path = tmp_path / f"profile-{uuid.uuid4().hex}.sqlite3"
    opened = SqliteMemoryStore.open(path, fixed_clock)
    assert isinstance(opened, Ok), opened
    store = opened.value
    try:
        states: list[dict[str, object]] = []
        plaintexts: list[str] = []
        for index, (subject, kind, content, initial_corrections) in enumerate(records):
            timestamp = AT + timedelta(seconds=index)
            record_id = RecordId(f"record-{index}")
            source_id = SourceId(f"source-{index}")
            version_id = MemoryVersionId(f"version-{index}-0")
            digest = f"digest-{index}-0-{content}"
            source = MemorySource(
                source_id,
                SourceKind.SYSTEM,
                timestamp,
                provenance_label="profile fixture",
            )
            plaintext = f"fictional profile plaintext {index}-0-{content}"
            plaintexts.append(plaintext)
            version = MemoryVersion(
                version_id,
                record_id,
                source_id,
                digest,
                timestamp,
                plaintext.encode("utf-8"),
                author=VersionAuthor.OWNER,
            )
            record = MemoryRecord(
                record_id,
                subject,
                kind,
                version_id,
                source_id,
                SensitivityClass.NORMAL,
                TopicState("profile", False, source_id, timestamp),
                timestamp,
                timestamp,
            )
            assert store.append_record(
                record, source=source, version=version
            ) == Ok(record_id)
            current = version
            for step in range(1, initial_corrections + 1):
                correction_version_id = MemoryVersionId(
                    f"version-{index}-{step}"
                )
                correction_digest = f"digest-{index}-{step}-{content}"
                correction_plaintext = (
                    f"fictional profile plaintext {index}-{step}-{content}"
                )
                plaintexts.append(correction_plaintext)
                correction = MemoryVersion(
                    correction_version_id,
                    record_id,
                    source_id,
                    correction_digest,
                    timestamp + timedelta(seconds=step),
                    correction_plaintext.encode("utf-8"),
                    supersedes_id=current.version_id,
                    author=VersionAuthor.OWNER,
                )
                assert store.supersede(record_id, correction) == Ok(None)
                current = correction
            states.append(
                {
                    "record_id": str(record_id),
                    "subject": subject,
                    "kind": kind,
                    "version_id": str(current.version_id),
                    "digest": current.content_digest,
                    "forgotten": False,
                }
            )

        projection_store = SqliteProfileProjectionStore(store)
        projector = ProfileProjector(store, projection_store, fixed_clock)
        projected = projector.project()
        assert isinstance(projected, Ok), projected
        listed = projection_store.list_projections()
        assert isinstance(listed, Ok), listed
        actual = _projection_map(listed.value)
        expected = _reference_projections(states, {}, fixed_clock.now_utc())
        assert actual == expected
        for projection in listed.value:
            for plaintext in plaintexts:
                assert plaintext.encode("utf-8") not in projection.encrypted_value

        # Correcting an informing record changes its citation digest and bumps
        # only that field's projection version.
        target_index = 0
        target_state = states[target_index]
        previous = actual
        timestamp = AT + timedelta(days=1)
        corrected_version_id = MemoryVersionId("version-corrected-0")
        corrected_digest = "digest-corrected-0-fictional"
        corrected = MemoryVersion(
            corrected_version_id,
            RecordId(str(target_state["record_id"])),
            SourceId(f"source-{target_index}"),
            corrected_digest,
            timestamp,
            b"fictional corrected profile plaintext",
            supersedes_id=MemoryVersionId(str(target_state["version_id"])),
            author=VersionAuthor.OWNER,
        )
        assert store.supersede(
            RecordId(str(target_state["record_id"])), corrected
        ) == Ok(None)
        target_state["version_id"] = str(corrected_version_id)
        target_state["digest"] = corrected_digest

        listed = projection_store.list_projections()
        assert isinstance(listed, Ok), listed
        actual = _projection_map(listed.value)
        expected = _reference_projections(
            states, previous, fixed_clock.now_utc()
        )
        assert actual == expected
        expected_target_field = _KIND_TO_FIELD[str(target_state["kind"])]
        assert actual[expected_target_field][4] == previous[expected_target_field][4] + 1
        for field in _PROFILE_FIELDS:
            if field in actual and field != expected_target_field:
                assert actual[field][4] == previous[field][4]
                assert actual[field][5] == previous[field][5]
                assert actual[field][2] == previous[field][2]

        # Re-projecting an unchanged store is idempotent.
        idempotent = projector.project()
        assert isinstance(idempotent, Ok), idempotent
        listed = projection_store.list_projections()
        assert isinstance(listed, Ok), listed
        assert _projection_map(listed.value) == actual

        # Forgetting an informing record removes it from its field's citations
        # and changes the projection payload while leaving history inspectable.
        previous = actual
        forgotten_index = forget_index
        forgotten_state = states[forgotten_index]
        assert store.forget(
            ForgetSelector(record_id=str(forgotten_state["record_id"]))
        ) == Ok(None)
        forgotten_state["forgotten"] = True

        listed = projection_store.list_projections()
        assert isinstance(listed, Ok), listed
        actual = _projection_map(listed.value)
        expected = _reference_projections(
            states, previous, fixed_clock.now_utc()
        )
        assert actual == expected
        forgotten_id = RecordId(str(forgotten_state["record_id"]))
        for projection in listed.value:
            assert forgotten_id not in projection.supporting_record_ids
        projected_field = _KIND_TO_FIELD.get(str(forgotten_state["kind"]))
        if str(forgotten_state["subject"]) in _OWNER_SUBJECTS and projected_field in previous:
            if projected_field in actual:
                assert actual[projected_field][2] != previous[projected_field][2]
                assert actual[projected_field][4] == previous[projected_field][4] + 1

        summaries = projector.safe_summaries()
        for summary in summaries:
            assert forgotten_id not in summary.supporting_record_ids
            for plaintext in plaintexts:
                assert plaintext not in summary.summary
    finally:
        store.close()
