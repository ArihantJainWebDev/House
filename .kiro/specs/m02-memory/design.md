# Design Document

## Overview

M02 adds fresh, local, durable memory to the existing Mellow Core Service. It does not import data from earlier Mellow versions. A completed non-private exchange is stored locally, background extraction creates versioned Memory Records, and the Retrieval Service selects only relevant records for later requests. The Memory Store, encryption key, backups, retrieval index, and profile projection remain on the Owner's machine.

The design preserves m01 boundaries:

- Interfaces remain thin clients of the Core Service.
- The Reasoning Loop remains the only request path.
- The Trace Stream records shapes and decisions, not conversation text or secrets.
- The Memory Store is the source of truth; model prompts never implement deletion or privacy.
- Hosted models receive only content approved by the Sensitivity Gate.
- Previous Mellow projects are not read or modified.

## Key decisions

| Decision | Choice | Reason |
| --- | --- | --- |
| System of record | SQLite WAL with versioned append-oriented tables | One-user local deployment, durable migrations, and existing m01 adapter support |
| Memory extraction | Durable background worker with leases and retries | Reply latency does not depend on extraction or embeddings |
| Retrieval | `RetrievalService` port with hybrid full-text and vector implementations | The 1M-record requirement must be measured rather than assumed |
| Encryption | `EncryptedStore` port; benchmark SQLCipher against application-level AES-GCM with a DPAPI-protected key | Windows compatibility, searchable metadata, backup round-trip, and failure behavior decide O1 |
| Embeddings | Local `Embedder` port | Hosted embeddings would leak private content |
| Vector index | `VectorIndex` port; benchmark sqlite-vec, hnswlib, and LanceDB | Recall, p95 latency, RAM, durability, and crash recovery decide O2 |
| Embedding model | Local model behind `Embedder`; benchmark nomic-embed-text, bge-small, and MiniLM | Relevance and memory footprint decide O3 |
| Import | Explicitly out of scope | M02 starts with a fresh Memory Store and does not read old Mellow databases |

## Architecture

```mermaid
flowchart LR
    CHAT[Chat Interface] --> API[Core Interface API]
    API --> LOOP[Single Reasoning Loop]
    LOOP --> CTX[Context Assembler]
    CTX --> RET[Retrieval Service]
    RET --> STORE[(Encrypted Memory Store)]
    RET --> INDEX[(Vector Index + FTS)]
    LOOP --> SENSE[Sensitivity Gate]
    SENSE --> HOSTED[Hosted Model]
    SENSE --> LOCAL[Local Model]
    LOOP --> TRACE[Trace Stream]
    LOOP --> WORK[Extraction Worker]
    WORK --> STORE
    WORK --> EMBED[Local Embedder]
    EMBED --> INDEX
    BACKUP[Backup Service] --> STORE
    BACKUP --> SNAP[Encrypted Backup]
    PROFILE[Profile Projector] --> STORE
    PROFILE --> CTX
```

### Request flow

1. The Interface API authenticates the request and gives it to the existing Reasoning Loop.
2. The Context Assembler loads the current Profile, recent session turns, time context, and relevant Memory Records.
3. The Sensitivity Gate classifies request context, retrieved records, and Tool results before provider selection.
4. The Provider Layer selects a Hosted Model, Local Model, or redacted payload according to sensitivity, quota, and availability.
5. The reply streams normally. Trace events contain only safe shapes, counts, decisions, and diagnostics.
6. After a non-private exchange completes, the Extraction Worker receives a durable job and derives Memory Records without blocking the reply.
7. New or changed records update the Profile projection and retrieval indexes transactionally.

## Components and interfaces

### Memory domain

- `MemoryService`: coordinates record creation, versioning, forgetting, pausing, inspection, export, reset, and profile updates.
- `MemoryRecord`: domain object containing stable ID, subject, kind, current version, lifecycle state, sensitivity classification, and source reference.
- `MemoryVersion`: immutable content metadata, supersession link, creation time, and source.
- `TopicState`: active or paused state with explicit Owner provenance.
- `ProfileProjector`: derives an Owner Profile from current, non-forgotten records.

### Ports

```python
class MemoryStore(Protocol):
    def append_exchange(self, exchange: Exchange) -> ExchangeId: ...
    def append_record(self, record: MemoryRecord) -> RecordId: ...
    def supersede(self, record_id: RecordId, version: MemoryVersion) -> None: ...
    def query(self, query: MemoryQuery) -> list[MemoryHit]: ...
    def forget(self, selector: ForgetSelector) -> None: ...
    def export(self, destination: Path) -> ExportManifest: ...
    def reset(self, confirmation: ResetConfirmation) -> None: ...

class RetrievalService(Protocol):
    def retrieve(self, query: RetrievalQuery) -> list[MemoryHit]: ...

class Embedder(Protocol):
    def embed(self, texts: list[str], purpose: Literal["query", "document"]) -> list[Vector]: ...

class VectorIndex(Protocol):
    def upsert(self, items: list[VectorItem]) -> None: ...
    def delete(self, ids: list[RecordId]) -> None: ...
    def search(self, query: Vector, k: int, filter: IndexFilter) -> list[Hit]: ...

class KeyProvider(Protocol):
    def load_or_create(self) -> ProtectedKey: ...

class BackupService(Protocol):
    def create_verified_backup(self, destination: Path) -> BackupManifest: ...
    def restore(self, backup: Path, destination: Path) -> RestoreManifest: ...
```

The existing TraceSink, Clock, Provider Layer, and Capability Manifest ports remain injected. Memory components never import concrete adapters.

### Background extraction

The worker uses a SQLite job table with a lease owner, attempt count, next-attempt time, and terminal status. A job contains only a local exchange identifier. It loads content through the encrypted store, applies the Sensitivity Gate, derives candidate records with a local extractor, validates records, appends versions, and updates the index. Failed jobs retry with bounded backoff and become inspectable dead letters after the retry limit.

## Data models

All timestamps are timezone-aware UTC. All IDs are opaque UUID-like identifiers.

- `Exchange`: exchange ID, session ID, user/assistant turn metadata, private-mode flag, completion state, timestamps, and retention state.
- `MemoryRecord`: record ID, subject key, record kind, current version ID, source ID, sensitivity class, topic state, forgotten flag, and created/updated timestamps.
- `MemoryVersion`: version ID, record ID, encrypted content, content digest, supersedes ID, source ID, author (`owner`, `extractor`, or `system`), and created timestamp.
- `MemorySource`: source ID, source kind, exchange ID or explicit command ID, provenance label, and created timestamp.
- `ProfileProjection`: projection ID, profile field, encrypted value, supporting record IDs, projection version, and updated timestamp.
- `TopicState`: normalized topic key, paused flag, owner command source, and updated timestamp.
- `ExtractionJob`: job ID, exchange ID, status, lease, attempt count, next-attempt timestamp, and safe error code.
- `QuotaLedger`: provider, period, request count, input tokens, output tokens, known limits, and updated timestamp.
- `BackupManifest`: backup ID, schema version, encrypted payload digest, record count, created timestamp, verification result, and key reference.

Content columns are encrypted. Searchable metadata is limited to stable IDs, normalized non-sensitive keys, timestamps, lifecycle state, and index references. Plaintext secrets are rejected before persistence.

## Encryption and key handling

The `KeyProvider` obtains a local key protected by the Windows user profile through DPAPI or the selected platform equivalent. The encryption adapter uses authenticated encryption with unique nonces per content value. Associated data binds ciphertext to record ID, version ID, and schema version. Key loss fails closed with a typed recovery error; it never creates a replacement key that would make old data appear empty.

M02 first benchmarks SQLCipher and application-level AES-GCM with protected keys. The selected mechanism must pass:

- authorized read/write round-trip;
- inability to recover plaintext from a copied database without the key;
- migration and backup/restore round-trip;
- crash/interruption recovery;
- acceptable local latency.

## Retrieval and ranking

The Retrieval Service combines full-text and vector candidates, removes forgotten or paused records from proactive retrieval, applies sensitivity and topic filters, then ranks by relevance, recency, source confidence, and version state. Direct Owner questions may explicitly retrieve paused records. The final selector enforces the token budget using a deterministic reference model.

The benchmark records relevance-at-k, p50/p95 latency, RAM use, index build time, update time, crash recovery, and persistence at 1,000, 100,000, and 1,000,000 records. The selected index and embedder are recorded in a decision record before production wiring.

## Data control behavior

- Inspection returns records, sources, versions, lifecycle state, and safe summaries.
- Forgetting changes retrieval eligibility and profile projections through store state. It does not depend on prompts.
- Export writes a new encrypted local snapshot and refuses an existing destination.
- Reset requires an explicit confirmation object tied to the current store and deletes active records in one transaction.
- Private Mode is checked at the request boundary and in the extraction worker. Private exchanges are not persisted or queued.
- Pausing changes proactive retrieval eligibility without deleting records. Direct questions can override the pause.

## Sensitivity and provider behavior

The Sensitivity Gate runs before Hosted Model calls and before memory persistence. It detects configured credential patterns and Owner-defined categories. Sensitive content is either sent to a Local Model or replaced with a typed redaction. The decision is traced with category and route only; the value itself never enters the trace, Memory Store, export, or logs.

The Provider Layer records request and token usage in `QuotaLedger`. Near-quota requests select the next configured provider. If no Hosted Model is reachable, it selects a Local Model and includes a reduced-capability status in the reply context. If no provider is available, the Core Service returns a safe typed failure and keeps the Memory Store consistent.

## Error handling

- Storage failures return typed errors and do not partially append a version chain.
- Migration failures stop startup before accepting requests and preserve the original database.
- Encryption/key failures fail closed without deleting or recreating data.
- Extraction failures retry with bounded backoff and never fail the user reply.
- Index failures mark retrieval degraded, preserve canonical Memory Records, and expose a health event.
- Backup verification failures prevent a backup from being reported as valid.
- Export collisions refuse the operation rather than overwrite the Owner's file.
- Sensitivity uncertainty routes locally or redacts; it never sends content optimistically to a Hosted Model.

## Testing strategy

- **Unit tests:** record versioning, selectors, topic state, token budgeting, quota thresholds, profile projection, redaction, and safe errors.
- **Property tests:** append-only behavior, version chains, privacy invariants, retrieval filtering, budget enforcement, sensitivity non-leakage, profile projection, topic round trips, backup round trips, and quota counters. Hypothesis uses at least 100 examples per property.
- **Integration tests:** SQLite migrations, encrypted storage, worker leases, backup verification, restore, provider routing, and Profile/context integration.
- **Benchmark tests:** encryption candidates, vector indexes, embedders, and retrieval at 1k/100k/1M records on the Owner's laptop.
- **Security tests:** planted secrets across hosted requests, stores, traces, exports, backups, and logs.
- **Evaluation Harness:** fictional memory scenarios measure recall relevance, latency, privacy, correction, forgetting, pause/resume, backup, and offline behavior.

## Correctness Properties

### Property 1: Append-only preservation

**For every valid sequence of exchange and Memory Record append operations, every previously appended record and version remains addressable with its original source and content digest after all later operations.**

**Validates: Requirements 1.1, 1.2, 1.5**

### Property 2: Version-chain preservation

**For every valid supersession sequence for a record, the current version is the last version in the chain and every superseded version remains available as immutable history.**

**Validates: Requirements 1.4**

### Property 3: Private-mode non-persistence

**For every exchange handled while Private Mode is active, the Memory Store contains no exchange or derived Memory Record for that exchange and the extraction queue contains no job for it.**

**Validates: Requirements 1.7, 2.6**

### Property 4: Forgetting removes retrieval eligibility

**For every Memory Store and forget selector, after forgetting completes, no future proactive Retrieval Service result contains a matching record, while unrelated records and the canonical audit state remain unchanged.**

**Validates: Requirements 2.2, 2.3**

### Property 5: Backup round trip

**For every valid encrypted Memory Store state, creating a verified backup and restoring it with the correct key produces an equivalent set of exchanges, records, versions, sources, profile inputs, and topic states.**

**Validates: Requirements 3.3, 3.4**

### Property 6: Retrieval reference-model equivalence

**For every generated query, record set, relevance score, recency value, pause state, and token budget, the Retrieval Service returns the same retained record order and omission decisions as the deterministic reference selector.**

**Validates: Requirements 4.1, 4.4, 4.5, 7.1**

### Property 7: Sensitive-data non-leakage

**For every generated request containing a configured Sensitive Data value, no Hosted Model request, Memory Store content, Trace event, export, or log output contains that value in plaintext.**

**Validates: Requirements 5.1, 5.3, 5.5**

### Property 8: Profile projection equivalence

**For every set of current, non-forgotten Owner Memory Records, the Profile projection equals the supported reference projection, and correcting or forgetting an informing record produces the corresponding projection change.**

**Validates: Requirements 6.1, 6.4**

### Property 9: Topic pause/resume round trip

**For every topic and Memory Store, pausing the topic removes it from proactive retrieval without deleting it, and resuming the topic restores the prior proactive eligibility set.**

**Validates: Requirements 7.1, 7.3**

### Property 10: Quota accounting

**For every sequence of provider outcomes with reported token usage, the Quota Ledger totals equal the sum of accepted requests and reported tokens, and no request content is stored in the ledger.**

**Validates: Requirements 8.1**

### Property 11: Schema migration preservation

**For every supported schema version and valid store state, migrating to the next schema version preserves all non-corrupt exchanges, records, versions, sources, and lifecycle states.**

**Validates: Requirements 1.6**

### Property 12: Context budget enforcement

**For every generated Profile, retrieved-memory set, recent-turn set, and configured budget, the assembled model context never exceeds the budget and retains the reference selector's higher-priority content.**

**Validates: Requirements 4.4, 4.5, 6.2**

## Observability

Memory events expose only safe metadata:

- `memory.exchange_stored`: IDs, private flag, and record count
- `memory.extraction_queued`: job ID and safe status
- `memory.record_versioned`: record ID, version number, and source kind
- `memory.retrieval`: count, candidate count, latency, and budget usage
- `memory.sensitivity_decision`: category, route, and redaction state
- `memory.forget`, `memory.export`, `memory.reset`, and `memory.topic_changed`: action and outcome
- `memory.backup`: backup ID, count, verification state, and safe error code

No event contains plaintext memory content, credentials, raw provider bodies, or full prompts.

## Acceptance demonstration

M02 is ready for Owner review when the following can be demonstrated locally:

1. Start with an empty Memory Store, tell Mellow a personal fact, restart, and ask for it again.
2. Correct the fact, inspect its versions, forget it, and confirm it no longer appears in retrieval.
3. Enable Private Mode, exchange sensitive fictional content, and confirm no record or hosted request contains it.
4. Create and verify an encrypted backup, restore it into a temporary store, and compare the records.
5. Run retrieval benchmarks at 1k, 100k, and 1M records and record relevance and latency.
6. Disable hosted access, confirm Local Model routing and reduced-capability status.
