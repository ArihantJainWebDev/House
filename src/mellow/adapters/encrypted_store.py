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
import os
import secrets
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

from mellow.shared.crypto import (
    MAGIC,
    MIN_KEY_BYTES,
    NONCE_BYTES,
    TAG_BYTES,
    _decrypt_gcm,
    _encrypt_gcm,
    associated_data as _shared_associated_data,
)


def associated_data(record_id: str, version_id: str, schema_version: int) -> bytes:
    """Return an unambiguous, stable binding for one encrypted content value."""
    try:
        return _shared_associated_data(record_id, version_id, schema_version)
    except ValueError as exc:
        raise MemoryFailure(FailureCode.VALIDATION) from exc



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
