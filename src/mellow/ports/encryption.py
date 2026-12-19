"""Key-protection and encrypted-store ports.

The port does not select DPAPI, SQLCipher, AES-GCM, or any other concrete
mechanism. Those choices belong to adapters and the approved O1 benchmark.
"""

from __future__ import annotations

from typing import NewType, Protocol

from mellow.ports.memory import MemoryStore

ProtectedKey = NewType("ProtectedKey", bytes)


class KeyProvider(Protocol):
    """Load the existing protected key or create it for a fresh store."""

    def load_or_create(self) -> ProtectedKey: ...


class EncryptedStore(MemoryStore, Protocol):
    """Memory-store boundary whose private content is encrypted at rest."""

    @property
    def key_reference(self) -> str: ...
