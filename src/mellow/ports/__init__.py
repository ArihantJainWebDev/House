"""Injected ports implemented by adapters and wired by bootstrap.

Port modules contain protocols and boundary value shapes only. They do not
select SQLite, cryptography, model, filesystem, or network implementations.
"""

from mellow.ports.backup import BackupService, RestoreManifest
from mellow.ports.clock import Clock
from mellow.ports.context import ContextAssemblerPort, ContextPort
from mellow.ports.encryption import EncryptedStore, KeyProvider, ProtectedKey
from mellow.ports.memory import (
    ExportManifest,
    ForgetSelector,
    MemoryExtractor,
    MemoryStore,
    ResetConfirmation,
)
from mellow.ports.privacy import SensitivityDecision, SensitivityGate
from mellow.ports.profile import ProfileProjectionStore
from mellow.ports.provider import Provider
from mellow.ports.quota import QuotaLedgerStore
from mellow.ports.retrieval import (
    CandidateMetadata,
    Embedder,
    FullTextHit,
    FullTextIndex,
    FullTextItem,
    Hit,
    IndexFilter,
    RetrievalQuery,
    RetrievalService,
    Vector,
    VectorIndex,
    VectorItem,
)
from mellow.ports.trace import TraceEvent, TraceSink

__all__ = [
    "BackupService",
    "CandidateMetadata",
    "Clock",
    "ContextAssemblerPort",
    "ContextPort",
    "Embedder",
    "EncryptedStore",
    "ExportManifest",
    "ForgetSelector",
    "FullTextHit",
    "FullTextIndex",
    "FullTextItem",
    "Hit",
    "IndexFilter",
    "KeyProvider",
    "MemoryExtractor",
    "MemoryStore",
    "Provider",
    "ProfileProjectionStore",
    "ProtectedKey",
    "QuotaLedgerStore",
    "ResetConfirmation",
    "RestoreManifest",
    "RetrievalQuery",
    "RetrievalService",
    "SensitivityDecision",
    "SensitivityGate",
    "TraceEvent",
    "TraceSink",
    "Vector",
    "VectorIndex",
    "VectorItem",
]
