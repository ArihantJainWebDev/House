"""Application-level AES-GCM content protection for the M02 memory store.

The adapter keeps searchable metadata outside the ciphertext while authenticating
all private content.  The associated data includes the record ID, version ID,
and schema version, so moving ciphertext between rows or schema versions fails
closed.  The AES-GCM implementation is dependency-free for offline M02 tests;
production keys are still protected by the platform provider in
:mod:`mellow.adapters.key_provider`.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import struct
import tempfile
from datetime import datetime, UTC
from pathlib import Path
from typing import Final, Generic, TypeVar

from mellow.memory.errors import FailureCode, MemoryFailure
from mellow.memory.types import (
    Exchange,
    ExchangeId,
    ExtractionJob,
    ExtractionJobId,
    MemoryHit,
    MemoryQuery,
    MemoryRecord,
    MemorySource,
    MemoryVersion,
    RecordId,
    SourceId,
)
from mellow.ports.encryption import KeyProvider
from mellow.ports.memory import ExportManifest, ForgetSelector, MemoryStore, ResetConfirmation
from mellow.shared.types import Err, Ok

MAGIC: Final[bytes] = b"M02-AESGCM\x01"
NONCE_BYTES: Final[int] = 12
TAG_BYTES: Final[int] = 16
MIN_KEY_BYTES: Final[frozenset[int]] = frozenset({16, 24, 32})

# AES S-box. Keeping this table local avoids a runtime crypto dependency in
# offline installations while using the standard AES primitive.
_SBOX: Final[tuple[int, ...]] = (
    0x63, 0x7C, 0x77, 0x7B, 0xF2, 0x6B, 0x6F, 0xC5, 0x30, 0x01, 0x67, 0x2B, 0xFE, 0xD7, 0xAB, 0x76,
    0xCA, 0x82, 0xC9, 0x7D, 0xFA, 0x59, 0x47, 0xF0, 0xAD, 0xD4, 0xA2, 0xAF, 0x9C, 0xA4, 0x72, 0xC0,
    0xB7, 0xFD, 0x93, 0x26, 0x36, 0x3F, 0xF7, 0xCC, 0x34, 0xA5, 0xE5, 0xF1, 0x71, 0xD8, 0x31, 0x15,
    0x04, 0xC7, 0x23, 0xC3, 0x18, 0x96, 0x05, 0x9A, 0x07, 0x12, 0x80, 0xE2, 0xEB, 0x27, 0xB2, 0x75,
    0x09, 0x83, 0x2C, 0x1A, 0x1B, 0x6E, 0x5A, 0xA0, 0x52, 0x3B, 0xD6, 0xB3, 0x29, 0xE3, 0x2F, 0x84,
    0x53, 0xD1, 0x00, 0xED, 0x20, 0xFC, 0xB1, 0x5B, 0x6A, 0xCB, 0xBE, 0x39, 0x4A, 0x4C, 0x58, 0xCF,
    0xD0, 0xEF, 0xAA, 0xFB, 0x43, 0x4D, 0x33, 0x85, 0x45, 0xF9, 0x02, 0x7F, 0x50, 0x3C, 0x9F, 0xA8,
    0x51, 0xA3, 0x40, 0x8F, 0x92, 0x9D, 0x38, 0xF5, 0xBC, 0xB6, 0xDA, 0x21, 0x10, 0xFF, 0xF3, 0xD2,
    0xCD, 0x0C, 0x13, 0xEC, 0x5F, 0x97, 0x44, 0x17, 0xC4, 0xA7, 0x7E, 0x3D, 0x64, 0x5D, 0x19, 0x73,
    0x60, 0x81, 0x4F, 0xDC, 0x22, 0x2A, 0x90, 0x88, 0x46, 0xEE, 0xB8, 0x14, 0xDE, 0x5E, 0x0B, 0xDB,
    0xE0, 0x32, 0x3A, 0x0A, 0x49, 0x06, 0x24, 0x5C, 0xC2, 0xD3, 0xAC, 0x62, 0x91, 0x95, 0xE4, 0x79,
    0xE7, 0xC8, 0x37, 0x6D, 0x8D, 0xD5, 0x4E, 0xA9, 0x6C, 0x56, 0xF4, 0xEA, 0x65, 0x7A, 0xAE, 0x08,
    0xBA, 0x78, 0x25, 0x2E, 0x1C, 0xA6, 0xB4, 0xC6, 0xE8, 0xDD, 0x74, 0x1F, 0x4B, 0xBD, 0x8B, 0x8A,
    0x70, 0x3E, 0xB5, 0x66, 0x48, 0x03, 0xF6, 0x0E, 0x61, 0x35, 0x57, 0xB9, 0x86, 0xC1, 0x1D, 0x9E,
    0xE1, 0xF8, 0x98, 0x11, 0x69, 0xD9, 0x8E, 0x94, 0x9B, 0x1E, 0x87, 0xE9, 0xCE, 0x55, 0x28, 0xDF,
    0x8C, 0xA1, 0x89, 0x0D, 0xBF, 0xE6, 0x42, 0x68, 0x41, 0x99, 0x2D, 0x0F, 0xB0, 0x54, 0xBB, 0x16,
)
_RCON: Final[tuple[int, ...]] = (0, 1, 2, 4, 8, 16, 32, 64, 128, 27, 54, 108, 216, 171, 77)


def _rot_word(word: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    return word[1], word[2], word[3], word[0]


def _sub_word(word: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    return tuple(_SBOX[value] for value in word)  # type: ignore[return-value]


def _round_keys(key: bytes) -> tuple[bytes, ...]:
    words = [tuple(key[index : index + 4]) for index in range(0, len(key), 4)]
    nk = len(words)
    rounds = nk + 6
    for index in range(nk, 4 * (rounds + 1)):
        word = words[index - 1]
        if index % nk == 0:
            word = _sub_word(_rot_word(word))
            word = (word[0] ^ _RCON[index // nk], word[1], word[2], word[3])
        elif nk > 6 and index % nk == 4:
            word = _sub_word(word)
        words.append(tuple(words[index - nk][part] ^ word[part] for part in range(4)))
    return tuple(bytes(sum((list(words[index]) for index in range(offset, offset + 4)), [])) for offset in range(0, len(words), 4))


def _xor(left: bytes, right: bytes) -> bytes:
    return bytes(a ^ b for a, b in zip(left, right))


def _gmul_byte(value: int, factor: int) -> int:
    result = 0
    for _ in range(8):
        if factor & 1:
            result ^= value
        high = value & 0x80
        value = (value << 1) & 0xFF
        if high:
            value ^= 0x1B
        factor >>= 1
    return result


def _aes_block(block: bytes, keys: tuple[bytes, ...]) -> bytes:
    state = bytearray(_xor(block, keys[0]))
    rounds = len(keys) - 1
    for round_number in range(1, rounds + 1):
        state = bytearray(_SBOX[value] for value in state)
        state = bytearray(state[index] for index in (0, 5, 10, 15, 4, 9, 14, 3, 8, 13, 2, 7, 12, 1, 6, 11))
        if round_number != rounds:
            mixed = bytearray(16)
            for column in range(4):
                offset = column * 4
                a, b, c, d = state[offset : offset + 4]
                mixed[offset] = _gmul_byte(a, 2) ^ _gmul_byte(b, 3) ^ c ^ d
                mixed[offset + 1] = a ^ _gmul_byte(b, 2) ^ _gmul_byte(c, 3) ^ d
                mixed[offset + 2] = a ^ b ^ _gmul_byte(c, 2) ^ _gmul_byte(d, 3)
                mixed[offset + 3] = _gmul_byte(a, 3) ^ b ^ c ^ _gmul_byte(d, 2)
            state = mixed
        state = bytearray(_xor(bytes(state), keys[round_number]))
    return bytes(state)


def _inc32(counter: bytes) -> bytes:
    return counter[:12] + ((int.from_bytes(counter[12:], "big") + 1) & 0xFFFFFFFF).to_bytes(4, "big")


def _gcm_multiply(left: bytes, right: bytes) -> bytes:
    x = int.from_bytes(left, "big")
    y = int.from_bytes(right, "big")
    result = 0
    reduction = 0xE1000000000000000000000000000000
    for _ in range(128):
        if x & (1 << 127):
            result ^= y
        y = (y >> 1) ^ (reduction if y & 1 else 0)
        x = (x << 1) & ((1 << 128) - 1)
    return result.to_bytes(16, "big")


def _pad16(value: bytes) -> bytes:
    return value + b"\0" * ((16 - len(value) % 16) % 16)


def _ghash(hash_subkey: bytes, associated_data: bytes, ciphertext: bytes) -> bytes:
    result = b"\0" * 16
    blocks = _pad16(associated_data) + _pad16(ciphertext)
    blocks += (len(associated_data) * 8).to_bytes(8, "big") + (len(ciphertext) * 8).to_bytes(8, "big")
    for offset in range(0, len(blocks), 16):
        result = _gcm_multiply(_xor(result, blocks[offset : offset + 16]), hash_subkey)
    return result


def _gctr(keys: tuple[bytes, ...], counter: bytes, data: bytes) -> bytes:
    result = bytearray()
    current = counter
    for offset in range(0, len(data), 16):
        block = data[offset : offset + 16]
        result.extend(_xor(block, _aes_block(current, keys)[: len(block)]))
        current = _inc32(current)
    return bytes(result)


def _encrypt_gcm(key: bytes, nonce: bytes, plaintext: bytes, associated_data: bytes) -> tuple[bytes, bytes]:
    keys = _round_keys(key)
    hash_subkey = _aes_block(b"\0" * 16, keys)
    initial_counter = nonce + b"\0\0\0\1"
    ciphertext = _gctr(keys, _inc32(initial_counter), plaintext)
    tag = _xor(_aes_block(initial_counter, keys), _ghash(hash_subkey, associated_data, ciphertext))
    return ciphertext, tag


def _decrypt_gcm(key: bytes, nonce: bytes, ciphertext: bytes, tag: bytes, associated_data: bytes) -> bytes:
    keys = _round_keys(key)
    hash_subkey = _aes_block(b"\0" * 16, keys)
    initial_counter = nonce + b"\0\0\0\1"
    expected = _xor(_aes_block(initial_counter, keys), _ghash(hash_subkey, associated_data, ciphertext))
    if not hmac.compare_digest(expected, tag):
        raise ValueError("authentication failed")
    return _gctr(keys, _inc32(initial_counter), ciphertext)


def associated_data(record_id: str, version_id: str, schema_version: int) -> bytes:
    """Return an unambiguous, stable binding for one encrypted content value."""
    if not isinstance(record_id, str) or not record_id or any(char in record_id for char in "\x00\r\n"):
        raise MemoryFailure(FailureCode.VALIDATION)
    if not isinstance(version_id, str) or not version_id or any(char in version_id for char in "\x00\r\n"):
        raise MemoryFailure(FailureCode.VALIDATION)
    if not isinstance(schema_version, int) or isinstance(schema_version, bool) or schema_version < 1:
        raise MemoryFailure(FailureCode.VALIDATION)
    fields = (record_id.encode("utf-8"), version_id.encode("utf-8"), str(schema_version).encode("ascii"))
    return b"M02-associated-data\0" + b"".join(struct.pack(">I", len(field)) + field for field in fields)


KeyProviderLike = TypeVar("KeyProviderLike", bound=KeyProvider)


class AesGcmEncryptedStore(Generic[KeyProviderLike]):
    """Authenticated content adapter implementing the encrypted-store boundary."""

    def __init__(
        self,
        key_provider: KeyProviderLike,
        *,
        schema_version: int,
        backing_store: MemoryStore | None = None,
        store_path: Path | str | None = None,
    ) -> None:
        if not isinstance(schema_version, int) or isinstance(schema_version, bool) or schema_version < 1:
            raise ValueError("schema version must be a positive integer")
        self._key_provider = key_provider
        self._schema_version = schema_version
        self._backing_store = backing_store
        self._store_path = None if store_path is None else Path(store_path)
        self._key: bytes | None = None

    @property
    def key_reference(self) -> str:
        reference = getattr(self._key_provider, "key_reference", None)
        if not isinstance(reference, str) or not reference:
            return "m02-key-provider"
        return reference

    @property
    def schema_version(self) -> int:
        return self._schema_version

    @property
    def store_reference(self) -> str:
        reference = getattr(self._backing_store, "store_reference", None)
        if isinstance(reference, str) and reference:
            return reference
        if self._store_path is not None:
            return f"encrypted:{self._store_path.absolute()}"
        return f"encrypted:{self.key_reference}"

    def _load_key(self) -> bytes:
        if self._key is None:
            try:
                if self._store_path is not None and self._store_path.exists() and self._store_path.stat().st_size > 0:
                    load_existing = getattr(self._key_provider, "load_existing", None)
                    if not callable(load_existing):
                        raise MemoryFailure(FailureCode.KEY_UNAVAILABLE)
                    key = bytes(load_existing())
                else:
                    key = bytes(self._key_provider.load_or_create())
            except MemoryFailure:
                raise
            except Exception as exc:  # noqa: BLE001 - provider details stay private
                raise MemoryFailure(FailureCode.KEY_UNAVAILABLE, detail=exc) from exc
            if len(key) not in MIN_KEY_BYTES:
                raise MemoryFailure(FailureCode.KEY_UNAVAILABLE)
            self._key = key
        return self._key

    def encrypt_content(self, plaintext: bytes, *, record_id: str, version_id: str) -> bytes:
        if not isinstance(plaintext, bytes):
            raise MemoryFailure(FailureCode.VALIDATION)
        aad = associated_data(record_id, version_id, self._schema_version)
        try:
            nonce = secrets.token_bytes(NONCE_BYTES)
            ciphertext, tag = _encrypt_gcm(self._load_key(), nonce, plaintext, aad)
            return MAGIC + nonce + ciphertext + tag
        except MemoryFailure:
            raise
        except Exception as exc:  # noqa: BLE001 - no crypto detail crosses the boundary
            raise MemoryFailure(FailureCode.ENCRYPTION, detail=exc) from exc

    def decrypt_content(self, payload: bytes, *, record_id: str, version_id: str) -> bytes:
        if not isinstance(payload, bytes):
            raise MemoryFailure(FailureCode.AUTHENTICATION)
        aad = associated_data(record_id, version_id, self._schema_version)
        try:
            key = self._load_key()
            if len(payload) < len(MAGIC) + NONCE_BYTES + TAG_BYTES or not payload.startswith(MAGIC):
                raise ValueError("invalid envelope")
            nonce_start = len(MAGIC)
            nonce = payload[nonce_start : nonce_start + NONCE_BYTES]
            ciphertext_and_tag = payload[nonce_start + NONCE_BYTES :]
            ciphertext = ciphertext_and_tag[:-TAG_BYTES]
            tag = ciphertext_and_tag[-TAG_BYTES:]
            return _decrypt_gcm(key, nonce, ciphertext, tag, aad)
        except MemoryFailure:
            raise
        except Exception as exc:  # noqa: BLE001 - authentication errors are intentionally uniform
            raise MemoryFailure(FailureCode.AUTHENTICATION, detail=exc) from exc

    # Short aliases keep the content adapter convenient for backup and store
    # adapters while the explicit names document that only content is handled.
    def encrypt(self, plaintext: bytes, *, record_id: str, version_id: str) -> bytes:
        return self.encrypt_content(plaintext, record_id=record_id, version_id=version_id)

    def decrypt(self, payload: bytes, *, record_id: str, version_id: str) -> bytes:
        return self.decrypt_content(payload, record_id=record_id, version_id=version_id)

    # These methods keep the adapter substitutable for the MemoryStore port.
    # The canonical append/query behavior remains in the task-2.2 store.
    def _delegate(self) -> MemoryStore:
        if self._backing_store is None:
            raise MemoryFailure(FailureCode.STORAGE)
        return self._backing_store

    def append_exchange(self, exchange: Exchange) -> ExchangeId:
        backing = self._delegate()
        encrypted_append = getattr(backing, "append_encrypted_exchange", None)
        if not callable(encrypted_append):
            return backing.append_exchange(exchange)
        return encrypted_append(
            exchange,
            lambda plaintext, role: self.encrypt_content(
                plaintext,
                record_id=str(exchange.exchange_id),
                version_id=f"exchange-{role}",
            ),
        )

    def load_exchange(self, exchange_id: ExchangeId):
        backing = self._delegate()
        loader = getattr(backing, "load_exchange", None)
        if not callable(loader):
            raise MemoryFailure(FailureCode.STORAGE)
        return loader(
            exchange_id,
            decryptor=lambda payload, role: self.decrypt_content(
                bytes(payload),
                record_id=str(exchange_id),
                version_id=f"exchange-{role}",
            ),
        )

    def recover_expired_extraction_leases(self, now):
        return self._delegate().recover_expired_extraction_leases(now)

    def claim_extraction(self, worker_id, now, lease_duration):
        return self._delegate().claim_extraction(worker_id, now, lease_duration)

    def release_extraction(self, job_id, worker_id, now):
        return self._delegate().release_extraction(job_id, worker_id, now)

    def schedule_extraction_retry(self, job_id, worker_id, now, next_attempt_at, failure_code, dead_letter=False):
        return self._delegate().schedule_extraction_retry(
            job_id, worker_id, now, next_attempt_at, failure_code, dead_letter
        )

    def commit_extraction(self, job_id, worker_id, exchange, records, sources, now, *, index_hook=None, profile_hook=None):
        return self._delegate().commit_extraction(
            job_id, worker_id, exchange, records, sources, now,
            index_hook=index_hook, profile_hook=profile_hook,
        )

    def set_profile_projector(self, projector) -> None:
        """Forward transactional profile hooks to the canonical store."""
        setter = getattr(self._delegate(), "set_profile_projector", None)
        if not callable(setter):
            raise MemoryFailure(FailureCode.STORAGE)
        setter(projector)

    def append_source(self, source: MemorySource) -> SourceId:
        return self._delegate().append_source(source)

    def enqueue_extraction(
        self, exchange_id: ExchangeId, job_id: ExtractionJobId, queued_at: datetime
    ) -> ExtractionJob:
        return self._delegate().enqueue_extraction(exchange_id, job_id, queued_at)

    def append_record(
        self,
        record: MemoryRecord,
        *,
        source: MemorySource | None = None,
        version: MemoryVersion | None = None,
    ) -> RecordId:
        return self._delegate().append_record(record, source=source, version=version)

    def supersede(self, record_id: RecordId, version: MemoryVersion) -> None:
        self._delegate().supersede(record_id, version)

    def list_versions(self, record_id: RecordId):
        return self._delegate().list_versions(record_id)

    def get_source(self, source_id: SourceId):
        return self._delegate().get_source(source_id)

    def query(self, query: MemoryQuery):
        return self._delegate().query(query)

    def forget(self, selector: ForgetSelector):
        return self._delegate().forget(selector)

    def export(self, destination: Path, backup_id: str | None = None):
        """Encrypt the canonical snapshot before publishing it at destination.

        If backup_id is provided, it will be included in the ExportManifest for
        correlation with the backup service's tracking.
        """
        if not isinstance(destination, Path):
            return Err(MemoryFailure(FailureCode.VALIDATION))
        destination = destination.absolute()
        if destination.exists():
            return Err(MemoryFailure(FailureCode.CONFLICT))
        parent = destination.parent
        if not parent.exists() or not parent.is_dir():
            return Err(MemoryFailure(FailureCode.VALIDATION))
        temporary: Path | None = None
        try:
            handle, temporary_name = tempfile.mkstemp(
                prefix=f".{destination.name}.", suffix=".canonical", dir=parent
            )
            os.close(handle)
            temporary = Path(temporary_name)
            temporary.unlink(missing_ok=True)
            result = self._delegate().export(temporary)
            if isinstance(result, Err):
                return result
            plaintext = temporary.read_bytes()
            plaintext_digest = result.value.content_digest
            envelope = self.encrypt_content(
                plaintext, record_id="export", version_id=plaintext_digest
            )
            if destination.exists():
                return Err(MemoryFailure(FailureCode.CONFLICT))
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
            if hasattr(os, "O_BINARY"):
                flags |= os.O_BINARY
            descriptor = os.open(destination, flags, 0o600)
            try:
                with os.fdopen(descriptor, "wb") as stream:
                    descriptor = -1
                    stream.write(envelope)
                    stream.flush()
                    os.fsync(stream.fileno())
            finally:
                if descriptor != -1:
                    os.close(descriptor)
            if backup_id is None:
                backup_id = f"bkp-{hashlib.sha256(f'{datetime.now(UTC).isoformat()}{destination}'.encode()).hexdigest()[:16]}"
            return Ok(
                ExportManifest(
                    destination,
                    result.value.record_count,
                    hashlib.sha256(envelope).hexdigest(),
                    plaintext_digest,
                    backup_id,
                )
            )
        except MemoryFailure as error:
            return Err(error)
        except FileExistsError as exc:
            return Err(MemoryFailure(FailureCode.CONFLICT, detail=exc))
        except (OSError, TypeError) as exc:
            return Err(MemoryFailure(FailureCode.BACKUP, detail=exc))
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def reset(self, confirmation: ResetConfirmation):
        return self._delegate().reset(confirmation)

    def close(self) -> None:
        return self._delegate().close()


EncryptedStoreAdapter = AesGcmEncryptedStore
ApplicationEncryptedStore = AesGcmEncryptedStore

__all__ = [
    "AESGCMEncryptedStore",
    "AesGcmEncryptedStore",
    "ApplicationEncryptedStore",
    "EncryptedStoreAdapter",
    "MAGIC",
    "NONCE_BYTES",
    "TAG_BYTES",
    "associated_data",
]

# A spelling alias keeps integrations that use the common AESGCM spelling stable.
AESGCMEncryptedStore = AesGcmEncryptedStore
