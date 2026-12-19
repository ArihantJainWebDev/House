"""Focused tests for the M02 key and authenticated-content adapters."""

from __future__ import annotations

from pathlib import Path

import pytest

from mellow.adapters.encrypted_store import MAGIC, NONCE_BYTES, TAG_BYTES, AesGcmEncryptedStore
from mellow.adapters.key_provider import DeterministicFakeKeyProvider
from mellow.memory.errors import FailureCode, MemoryFailure


class MissingKeyProvider:
    key_reference = "missing-key"

    def load_or_create(self) -> bytes:
        raise MemoryFailure(FailureCode.KEY_UNAVAILABLE, detail="fictional key failure")


class ReplacementOnlyProvider:
    key_reference = "replacement-only"

    def load_or_create(self) -> bytes:
        return b"0123456789abcdef0123456789abcdef"


def make_store(*, provider: object | None = None, store_path: Path | None = None) -> AesGcmEncryptedStore:
    return AesGcmEncryptedStore(
        provider or DeterministicFakeKeyProvider("offline-test-seed"),
        schema_version=2,
        store_path=store_path,
    )


def test_authorized_round_trip_uses_the_bound_record_and_version() -> None:
    store = make_store()
    payload = store.encrypt_content(b"fictional-private-memory", record_id="record-1", version_id="version-1")

    assert payload.startswith(MAGIC)
    assert store.decrypt_content(payload, record_id="record-1", version_id="version-1") == b"fictional-private-memory"


def test_each_encryption_uses_a_fresh_nonce() -> None:
    store = make_store()
    payloads = [store.encrypt_content(b"same content", record_id="record-1", version_id=f"version-{i}") for i in range(32)]
    nonces = {payload[len(MAGIC) : len(MAGIC) + NONCE_BYTES] for payload in payloads}

    assert len(nonces) == len(payloads)
    assert all(len(payload) >= len(MAGIC) + NONCE_BYTES + TAG_BYTES for payload in payloads)


def test_associated_data_tampering_fails_for_each_bound_field() -> None:
    store = make_store()
    payload = store.encrypt_content(b"fictional-private-memory", record_id="record-1", version_id="version-1")

    for record_id, version_id in (("record-2", "version-1"), ("record-1", "version-2")):
        with pytest.raises(MemoryFailure) as failure:
            store.decrypt_content(payload, record_id=record_id, version_id=version_id)
        assert failure.value.failure_code is FailureCode.AUTHENTICATION

    other_schema = AesGcmEncryptedStore(DeterministicFakeKeyProvider("offline-test-seed"), schema_version=3)
    with pytest.raises(MemoryFailure) as failure:
        other_schema.decrypt_content(payload, record_id="record-1", version_id="version-1")
    assert failure.value.failure_code is FailureCode.AUTHENTICATION


def test_corrupted_ciphertext_fails_closed() -> None:
    store = make_store()
    payload = bytearray(store.encrypt_content(b"fictional-private-memory", record_id="record-1", version_id="version-1"))
    payload[-1] ^= 0x01

    with pytest.raises(MemoryFailure) as failure:
        store.decrypt_content(bytes(payload), record_id="record-1", version_id="version-1")
    assert failure.value.failure_code is FailureCode.AUTHENTICATION


def test_missing_key_is_typed_and_does_not_return_plaintext() -> None:
    secret = b"fictional-key-loss-content"
    store = make_store(provider=MissingKeyProvider())

    with pytest.raises(MemoryFailure) as failure:
        store.encrypt_content(secret, record_id="record-1", version_id="version-1")
    assert failure.value.failure_code is FailureCode.KEY_UNAVAILABLE
    assert secret not in str(failure.value).encode()
    assert secret.decode() not in repr(failure.value)


def test_existing_store_never_creates_a_replacement_key(tmp_path: Path) -> None:
    existing_store = tmp_path / "existing.sqlite3"
    existing_store.write_bytes(b"encrypted-store-marker")
    provider = ReplacementOnlyProvider()
    store = make_store(provider=provider, store_path=existing_store)

    with pytest.raises(MemoryFailure) as failure:
        store.decrypt_content(b"not-a-valid-envelope", record_id="record-1", version_id="version-1")
    assert failure.value.failure_code is FailureCode.KEY_UNAVAILABLE
    assert existing_store.read_bytes() == b"encrypted-store-marker"


def test_malformed_ciphertext_and_errors_are_secret_safe() -> None:
    secret = "fictional-secret-value"
    store = make_store()
    payload = bytearray(store.encrypt_content(secret.encode(), record_id="record-1", version_id="version-1"))
    payload[: len(MAGIC)] = b"bad-envelope"

    with pytest.raises(MemoryFailure) as failure:
        store.decrypt_content(bytes(payload), record_id="record-1", version_id="version-1")
    assert failure.value.failure_code is FailureCode.AUTHENTICATION
    assert secret not in str(failure.value)
    assert secret not in repr(failure.value)
    assert all(secret not in str(argument) for argument in failure.value.args)


def test_deterministic_fake_provider_is_stable_without_exposing_key_material() -> None:
    first = DeterministicFakeKeyProvider("same-seed")
    second = DeterministicFakeKeyProvider("same-seed")
    first_store = AesGcmEncryptedStore(first, schema_version=2)
    second_store = AesGcmEncryptedStore(second, schema_version=2)
    payload = first_store.encrypt_content(b"fictional-value", record_id="record-1", version_id="version-1")

    assert second_store.decrypt_content(payload, record_id="record-1", version_id="version-1") == b"fictional-value"
    assert "same-seed" not in repr(first)
    assert "0123456789" not in repr(first)
