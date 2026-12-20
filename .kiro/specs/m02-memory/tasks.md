# Implementation Plan

## Overview

Implementation plan for `m02-memory`, the local durable-memory milestone. The plan extends the existing Python Mellow Core Service without changing the single Reasoning Loop boundary. It adds encrypted append-only memory, Owner controls, private mode, background extraction, profile and topic state, retrieval at 1k/100k/1M records, sensitivity enforcement, provider quota and offline routing, backup and restore, memory controls, evaluation scenarios, and property-based verification.

Implementation remains inside `House/house`. New runtime code belongs under `src/mellow/`, tests under `tests/`, benchmark and evaluation code under `evals/` and `tools/`, and evidence under `docs/evidence/`. M02 starts with a fresh Memory Store. No task imports, reads, converts, or migrates data from an earlier Mellow project or database.

The design uses Python, SQLite, injected ports, and the existing M01 Core Service, Trace Stream, Provider Layer, interface API, CLI, and Evaluation Harness. The Memory Store remains the source of truth. Model prompts never implement forgetting, reset, privacy, or deletion.

### Rules that apply to every task

- **Dependencies are binding.** A task starts only after every task named in `_Depends on:_` is complete, including its tests and validation.
- **No legacy import.** Do not add import-from-earlier-Mellow code, commands, adapters, migrations, fixtures, or documentation. M02 uses a fresh store only.
- **Layer direction.** Interfaces call application services; application services use domain objects and ports; domain logic does not import concrete adapters. Only bootstrap names concrete adapters.
- **Port-first design.** Storage, encryption, key protection, extraction, embedding, indexing, clock, tracing, provider routing, and backup implementations are injected behind protocols.
- **Private by default.** Plaintext Sensitive Data must not enter Hosted Model requests, the Memory Store, traces, exports, backups, or logs. Tests use fictional planted secrets only.
- **Deterministic domain logic.** Domain code receives clocks, identifiers, scores, budgets, and outcomes as inputs. It does not read the wall clock, environment, filesystem, network, or unseeded randomness directly.
- **Expected failures are typed results.** Storage, key, migration, extraction, index, backup, routing, and validation failures use safe typed errors. Unexpected exceptions are isolated at the existing request boundary.
- **Property tests.** Each design property has one dedicated Hypothesis test task. The shared profile runs at least 100 examples per property and prints the failing seed or example.
- **Benchmarks are evidence.** O1, O2, and O3 decisions use repeatable fictional fixtures, recorded sample sizes, machine/configuration details, and explicit decision records. A benchmark result is not inferred from a single timing.
- **Checkpoints are gates.** A checkpoint is complete only when its command list passes, evidence is written from real output, and the checkpoint commit is pushed. The final checkpoint reports readiness for Owner review and does not mark the milestone accepted.
- **No task is complete before integration.** Every new component must be wired into the existing Core Service or evaluation path before its checkpoint.

## Checkpoint Map

| Checkpoint | Tasks | Result |
| --- | --- | --- |
| CP0 | 1.1–1.6 | M02 package foundation, ports, settings, test scaffolding, and architecture checks |
| CP1 | 2.1–2.5 | Fresh SQLite schema, migrations, append-only encrypted storage, and O1 encryption decision |
| CP2 | 3.1–3.6 | Memory service, Owner controls, private mode, extraction worker, leases, retries |
| CP3 | 4.1–4.4 | Profile projection and pause/resume topic state |
| CP4 | 5.1–5.6 | Retrieval, token budgeting, 1k/100k/1M benchmark harness, O2/O3 decisions |
| CP5 | 6.1–6.4 | Sensitivity Gate, non-leakage enforcement, and secret-locality evidence |
| CP6 | 7.1–7.4 | Quota ledger, near-limit provider fallback, local/offline routing |
| CP7 | 8.1–8.4 | Encrypted backup creation, verification, restore, and extra destination |
| CP8 | 9.1–9.4 | Memory controls through Core API and CLI with integration coverage |
| CP9 | 10.1–10.3 | M02 evaluation scenarios, report card, and acceptance evidence integration |
| CP10 | 11.1–11.13 | All design correctness properties execute and pass |
| CP11 | 12.1 | Clean install, benchmark evidence, acceptance evidence, commit/push, Owner review pending |

## Tasks

### 1. Foundation ports, types, and settings (CP0)

- [x] 1.1 Create the M02 package and test layout under the existing project: `src/mellow/memory/`, `src/mellow/retrieval/`, `src/mellow/privacy/`, `src/mellow/backup/`, `src/mellow/profile/`, `src/mellow/quota/`, plus matching unit, property, integration, benchmark, and fixture directories. Preserve the existing M01 package boundaries and add no legacy-import package.
  - _Depends on:_ none
  - _Requirements:_ 1.1, 2.1, 3.1, 4.1, 5.1, 6.1, 7.1, 8.1

- [x] 1.2 Define shared M02 domain types and safe errors: `Exchange`, `ExchangeId`, `MemoryRecord`, `MemoryVersion`, `MemorySource`, `MemoryQuery`, `MemoryHit`, `TopicState`, `ProfileProjection`, `ExtractionJob`, `QuotaLedger`, `BackupManifest`, lifecycle states, sensitivity classes, and typed failure codes. Make IDs opaque, timestamps timezone-aware UTC, and error strings safe by construction.
  - _Depends on:_ 1.1
  - _Requirements:_ 1.1, 1.2, 1.4, 1.5, 2.1, 3.4, 4.1, 5.3, 6.1, 7.1, 8.1

- [x] 1.3 Define the injected ports in `src/mellow/ports/`: `MemoryStore`, `RetrievalService`, `Embedder`, `VectorIndex`, `KeyProvider`, `EncryptedStore`, `BackupService`, `MemoryExtractor`, `SensitivityGate`, `QuotaLedgerStore`, and the existing Trace, Clock, Provider, and context ports needed by M02. Keep interfaces free of concrete SQLite, cryptography, model, filesystem, and network imports.
  - _Depends on:_ 1.2
  - _Requirements:_ 1.1, 1.4, 2.1, 3.1, 3.3, 4.1, 5.1, 8.1

- [x] 1.4 Extend `bootstrap/settings.py` with typed M02 settings: store path, key reference, backup schedule and destinations, extraction retry limits and lease duration, retrieval budget, benchmark sizes, sensitivity categories, provider quota thresholds, and local-model fallback. Validate loopback-only operation, reject unsafe paths and invalid budgets, and exclude secret values from `repr` and diagnostics.
  - _Depends on:_ 1.2, 1.3
  - _Requirements:_ 3.2, 4.2, 4.3, 4.4, 5.5, 8.1, 8.2, 8.3

- [x] 1.5 Add M02 test scaffolding and architecture checks: shared Hypothesis profile with at least 100 examples, temporary encrypted-store fixtures, fictional secret fixtures, SQLite migration fixtures, benchmark dataset factories, import-layer rules, and a tracked-file scan that rejects plaintext secret fixtures and legacy-import references.
  - _Depends on:_ 1.2, 1.4
  - _Requirements:_ 1.6, 2.6, 3.1, 5.3, 5.4, 5.5

- [x] 1.6 **CP0 checkpoint.** Run the offline architecture and test suite, confirm a deliberate forbidden adapter import fails and is then removed, confirm no task or source references earlier-Mellow import functionality, write `docs/evidence/m02-cp0-foundation.md` from real output, commit `checkpoint(m02): establish memory foundation`, and push.
  - _Depends on:_ 1.5
  - _Requirements:_ 1.6, 2.6, 5.3, 5.4

### 2. SQLite schema, migrations, append-only records, and encryption (CP1)

- [x] 2.1 Implement the SQLite migration runner and fresh M02 schema with WAL, foreign keys, immediate transactions, schema-version tracking, and tables for exchanges, memory records, immutable memory versions, sources, profile projections, topic state, extraction jobs, quota ledger, and backup metadata. Add indexes for lifecycle, subject, source, topic, recency, and retrieval metadata.
  - _Depends on:_ 1.3, 1.4
  - _Requirements:_ 1.1, 1.2, 1.5, 1.6, 2.1, 3.2, 4.1, 6.1, 7.1, 8.1

- [x] 2.2 Implement the canonical append-only SQLite store: append completed exchanges, append records and sources, create immutable versions, supersede without overwriting history, query safe metadata, and transactionally update lifecycle state. Reject plaintext Sensitive Data before persistence and preserve canonical records when secondary indexes fail.
  - _Depends on:_ 2.1, 1.3
  - _Requirements:_ 1.1, 1.2, 1.4, 1.5, 2.3, 5.3, 6.4, 7.1

- [x] 2.3 Implement `KeyProvider` and `EncryptedStore` adapters using an operating-system-protected key and authenticated encryption with unique nonces and associated data bound to record ID, version ID, and schema version. Fail closed on key loss, authentication failure, or corrupted ciphertext without creating an empty replacement store.
  - _Depends on:_ 1.3, 1.4, 2.1
  - _Requirements:_ 3.1, 3.4, 5.3

- [x] 2.4 Build the repeatable O1 encryption candidate benchmark comparing SQLCipher and application-level AES-GCM with protected keys. Measure authorized round-trip, copied-database plaintext resistance, migration, backup/restore compatibility, interruption recovery, and local latency; record machine details, sample sizes, failures, and a decision record selecting the production mechanism.
  - _Depends on:_ 2.2, 2.3
  - _Requirements:_ 3.1, 3.4

- [x] 2.5 Write storage integration and migration tests covering schema upgrades without row loss, append-only version chains, source attachment, transaction rollback, key loss, copied-store unreadability, ciphertext tampering, and the selected O1 encryption adapter. Store the benchmark report and decision record under `docs/evidence/m02/`.
  - _Depends on:_ 2.4
  - _Requirements:_ 1.2, 1.4, 1.5, 1.6, 3.1, 3.4

- [x] 2.6 **CP1 checkpoint.** Run the full offline suite and O1 benchmark, verify the selected encrypted store against the migration and corruption tests, write `docs/evidence/m02-cp1-storage.md`, commit `checkpoint(m02): add encrypted append-only storage`, and push.
  - _Depends on:_ 2.5
  - _Requirements:_ 1.2, 1.4, 1.6, 3.1, 3.4

### 3. Memory service, Owner controls, private mode, and extraction (CP2)

- [x] 3.1 Implement `MemoryService` for exchange completion, background extraction enqueueing, record append, supersession, source linkage, and immutable version inspection. Ensure non-private exchange persistence returns before extraction completes and extraction failures cannot fail the user reply.
  - _Depends on:_ 2.2, 2.3
  - _Requirements:_ 1.1, 1.2, 1.4, 1.5, 1.7

- [x] 3.2 Implement Owner memory controls: inspection by subject/source/version, state-backed forget selectors, collision-safe encrypted export, explicit reset confirmation tied to the active store, and safe result/error objects. Forgetting and reset must update retrieval/profile eligibility through store state rather than model instructions.
  - _Depends on:_ 3.1, 2.2
  - _Requirements:_ 2.1, 2.2, 2.3, 2.4, 2.5

- [x] 3.3 Implement Private Mode at the request boundary and extraction boundary. While active, skip exchange persistence, skip extraction queue creation, prevent derived records, and emit only safe mode metadata through the Trace Stream.
  - _Depends on:_ 3.1, 2.2
  - _Requirements:_ 2.6, 1.7, 5.4

- [x] 3.4 Implement the durable extraction worker with SQLite leases, lease expiry recovery, bounded retries, next-attempt scheduling, dead-letter status, safe error codes, local extraction, record validation, encrypted content loading, and transactional index/profile update hooks. The worker must re-check Private Mode before deriving records.
  - _Depends on:_ 3.1, 3.3, 2.2, 1.3
  - _Requirements:_ 1.1, 1.4, 1.5, 1.6, 1.7, 2.6

- [x] 3.5 Write unit and integration tests for versioning, inspection, forget, export collision, confirmed reset, private-mode non-persistence, worker leases, retry backoff, dead letters, restart recovery, and reply completion before extraction.
  - _Depends on:_ 3.2, 3.3, 3.4
  - _Requirements:_ 1.1, 1.4, 1.6, 1.7, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6

- [x] 3.6 **CP2 checkpoint.** Run memory-service tests against a fresh store, demonstrate correction and forgetting through store state, confirm Private Mode creates no exchange or extraction job, write `docs/evidence/m02-cp2-memory-controls.md`, commit `checkpoint(m02): add memory service and extraction worker`, and push.
  - _Depends on:_ 3.5
  - _Requirements:_ 1.1, 1.4, 1.7, 2.2, 2.3, 2.5, 2.6

### 4. Profile projection and topic pause/resume (CP3)

- [x] 4.1 Implement `ProfileProjector` and the profile projection store. Derive identity, activities, likes, and dislikes only from current, non-forgotten Owner records; retain supporting record IDs; update projections transactionally after correction or forgetting; expose safe profile summaries for context.
  - _Depends on:_ 3.1, 2.2
  - _Requirements:_ 6.1, 6.4

- [x] 4.2 Implement topic state commands for pause and resume with normalized topic keys, Owner command sources, and explicit state transitions. Pausing changes proactive retrieval eligibility without deleting records; direct Owner questions may override the pause.
  - _Depends on:_ 3.2, 2.2
  - _Requirements:_ 7.1, 7.2, 7.3

- [x] 4.3 Integrate Profile and Topic State into context assembly and retrieval filters. Include the current Profile in every reply context, exclude paused topics from proactive mentions, and allow a direct-topic retrieval mode without bypassing forget or sensitivity rules.
  - _Depends on:_ 4.1, 4.2, 5.1, 1.3
  - _Requirements:_ 6.2, 6.3, 6.4, 7.1, 7.2, 7.3

- [x] 4.4 Write profile and topic tests covering projection equivalence, supporting-source citations, correction/forget updates, pause retention, direct-question override, resume restoration, and profile inclusion in every assembled reply context.
  - _Depends on:_ 4.3
  - _Requirements:_ 6.1, 6.2, 6.3, 6.4, 7.1, 7.2, 7.3

- [x] 4.5 **CP3 checkpoint.** Run profile and topic tests, inspect a corrected and forgotten profile projection, verify pause/resume does not delete records, write `docs/evidence/m02-cp3-profile-topics.md`, commit `checkpoint(m02): add profile and topic controls`, and push.
  - _Depends on:_ 4.4
  - _Requirements:_ 6.1, 6.2, 6.3, 6.4, 7.1, 7.2, 7.3

### 5. Retrieval, full-text/vector ports, token budgeting, and scale benchmarks (CP4)

- [x] 5.1 Implement retrieval ports and adapters for normalized full-text and vector candidates. Add local embedding calls through `Embedder`, vector persistence through `VectorIndex`, delete/update hooks for forgotten and superseded records, and deterministic candidate metadata without Hosted Model embeddings.
  - _Depends on:_ 2.2, 1.3, 4.2
  - _Requirements:_ 4.1, 4.2, 4.3, 4.5, 5.1

- [x] 5.2 Implement `RetrievalService` ranking and filtering: combine full-text and vector candidates, remove forgotten records, filter paused topics for proactive requests, support direct-topic retrieval, rank by relevance/recency/source confidence/version state, and retain safe hit metadata.
  - _Depends on:_ 5.1, 4.3, 2.2
  - _Requirements:_ 4.1, 4.5, 7.1, 7.2

- [x] 5.3 Implement deterministic token budgeting in the Context Assembler. Combine Profile, recent turns, retrieved memory, and request context within the configured model budget; keep higher-relevance and more-recent records when omission is required; include reduced-context diagnostics without content leakage.
  - _Depends on:_ 5.2, 4.1, 1.3
  - _Requirements:_ 4.1, 4.4, 4.5, 6.2

- [x] 5.4 Implement the scale benchmark harness for 1,000, 100,000, and 1,000,000 fictional Memory Records. Generate repeatable stores, measure relevance-at-k, p50/p95 latency, RAM, index build/update time, crash recovery, persistence, and token-budget behavior without personal data or network calls.
  - _Depends on:_ 5.2, 5.3, 1.5
  - _Requirements:_ 4.2, 4.3, 4.4, 4.5

- [x] 5.5 Benchmark sqlite-vec, hnswlib, and LanceDB through the `VectorIndex` port, and benchmark nomic-embed-text, bge-small, and MiniLM through the `Embedder` port at all required scales where technically supported. Record reproducible results, limitations, and decision records resolving O2 and O3 before production wiring.
  - _Depends on:_ 5.4
  - _Requirements:_ 4.2, 4.3

- [x] 5.6 Write retrieval unit, integration, and benchmark-report tests: relevance/filter behavior, direct-topic override, forgotten exclusion, token-budget reference behavior, 1k/100k/1M dataset generation, result persistence, and explicit rejection of missing or incomparable benchmark evidence.
  - _Depends on:_ 5.5
  - _Requirements:_ 4.1, 4.2, 4.3, 4.4, 4.5, 7.1, 7.2

- [-] 5.7 **CP4 checkpoint.** Run retrieval tests and the recorded 1k/100k/1M benchmark suite, confirm O2 and O3 decision records name the selected index and embedder, write `docs/evidence/m02-cp4-retrieval-scale.md`, commit `checkpoint(m02): qualify retrieval at scale`, and push.
  - _Depends on:_ 5.6
  - _Requirements:_ 4.1, 4.2, 4.3, 4.4, 4.5

### 6. Sensitivity Gate and secret locality (CP5)

- [ ] 6.1 Implement the `SensitivityGate` with configured credential and private-identifier detectors, Owner-defined categories, typed redactions, local-route decisions, and uncertainty-safe behavior. Run it before Hosted Model calls and before memory persistence for requests, context, Tool results, and Screen Observations.
  - _Depends on:_ 1.3, 1.4, 2.3, 5.1
  - _Requirements:_ 5.1, 5.2, 5.5

- [ ] 6.2 Integrate sensitivity decisions with the Provider Layer, Memory Store, Trace Stream, exports, backups, and logs. Ensure traces contain category, route, and redaction state only; ensure local processing or redaction is selected instead of optimistic Hosted Model delivery.
  - _Depends on:_ 6.1, 3.3, 2.2
  - _Requirements:_ 5.1, 5.2, 5.3, 5.4, 5.5

- [ ] 6.3 Write secret-locality unit, integration, and security tests using planted fictional secrets across hosted requests, local routes, persistence, traces, exports, backups, logs, Tool results, and Screen Observations. Confirm owner-added categories receive the same protection and that uncertainty fails closed.
  - _Depends on:_ 6.2
  - _Requirements:_ 5.1, 5.2, 5.3, 5.4, 5.5

- [ ] 6.4 **CP5 checkpoint.** Run the secret-locality suite and inspect safe trace events and typed errors, write `docs/evidence/m02-cp5-sensitivity.md`, commit `checkpoint(m02): enforce secret locality`, and push.
  - _Depends on:_ 6.3
  - _Requirements:_ 5.1, 5.2, 5.3, 5.4, 5.5

### 7. Provider quota tracking and local/offline routing (CP6)

- [ ] 7.1 Implement `QuotaLedger` persistence and accounting for provider, period, request count, input tokens, output tokens, known limits, and update time. Record accepted requests and reported usage only; never store request content or Sensitive Data.
  - _Depends on:_ 1.3, 2.1, 6.2
  - _Requirements:_ 8.1

- [ ] 7.2 Extend Provider Layer selection with quota thresholds, next-provider routing, Hosted Model availability checks, Local Model fallback, and reduced-capability status. Preserve Sensitivity Gate decisions so Sensitive Data remains local even when Hosted Models are under quota.
  - _Depends on:_ 7.1, 6.1, 1.4
  - _Requirements:_ 5.2, 8.1, 8.2, 8.3, 8.4

- [ ] 7.3 Write quota and offline-routing tests for cumulative requests/tokens, near-limit fallback, unreachable Hosted Models, Local Model selection, reduced-capability messaging, no-provider typed failure, and content-free quota records.
  - _Depends on:_ 7.2
  - _Requirements:_ 8.1, 8.2, 8.3, 8.4

- [ ] 7.4 **CP6 checkpoint.** Run quota, provider, and offline tests with Hosted Models disabled, verify Local Model routing and reduced-capability status, write `docs/evidence/m02-cp6-offline-routing.md`, commit `checkpoint(m02): add quota and offline routing`, and push.
  - _Depends on:_ 7.3
  - _Requirements:_ 8.1, 8.2, 8.3, 8.4

### 8. Backup creation, verification, restore, and extra destination (CP7)

- [ ] 8.1 Implement `BackupService.create_verified_backup`: create encrypted snapshots using the selected O1 storage mechanism, record schema/key/digest/record-count metadata, restore into an isolated temporary location, compare canonical contents, and report success only after verification passes.
  - _Depends on:_ 2.6, 2.3
  - _Requirements:_ 3.2, 3.3

- [ ] 8.2 Implement `BackupService.restore` with correct-key validation, schema migration into a fresh destination, integrity comparison, safe failure on wrong keys or corruption, and no mutation of the active store before validation completes.
  - _Depends on:_ 8.1, 2.1
  - _Requirements:_ 3.3, 3.4

- [ ] 8.3 Implement configured backup scheduling and an additional destination adapter. Write encrypted backups to the extra destination without exposing plaintext, overwriting existing files, or bypassing verification.
  - _Depends on:_ 8.1, 1.4
  - _Requirements:_ 3.2, 3.5

- [ ] 8.4 Write backup tests for creation, temporary verification, restore equivalence, wrong-key failure, corrupted-backup failure, extra destination, collision refusal, schedule configuration, and no plaintext in backup manifests or logs.
  - _Depends on:_ 8.2, 8.3
  - _Requirements:_ 3.2, 3.3, 3.4, 3.5, 5.3

- [ ] 8.5 **CP7 checkpoint.** Create and verify an encrypted backup, restore it to a temporary store, compare records/versions/sources/profile/topic state, verify the extra destination, write `docs/evidence/m02-cp7-backup.md`, commit `checkpoint(m02): add verified backup and restore`, and push.
  - _Depends on:_ 8.4
  - _Requirements:_ 3.2, 3.3, 3.4, 3.5

### 9. Memory API and CLI controls (CP8)

- [ ] 9.1 Add Core Service application commands and registered tools for memory inspection, correction/supersession, forget, export, reset confirmation, Private Mode, profile inspection, topic pause/resume, backup status, provider quota, and reduced-capability status. Validate Owner controls at the application boundary and return safe structured results.
  - _Depends on:_ 3.5, 4.4, 7.3, 8.4
  - _Requirements:_ 2.1, 2.2, 2.4, 2.5, 2.6, 3.2, 6.3, 7.1, 7.3, 8.1, 8.4

- [ ] 9.2 Extend the loopback Core API with authenticated memory-control endpoints and status endpoints for records, sources, versions, profile, topic state, privacy, backup, quota, and provider routing. Preserve the single Reasoning Loop for conversational requests and redact response payloads according to sensitivity rules.
  - _Depends on:_ 9.1, 6.2, 8.1
  - _Requirements:_ 2.1, 2.2, 2.4, 2.5, 2.6, 5.3, 6.3, 7.1, 7.3, 8.1, 8.4

- [ ] 9.3 Extend the Chat CLI and add a memory-control CLI rendering commands for inspect, forget, export, reset, private mode, profile, pause/resume, backup, quota, and offline status. Keep rendering and confirmation prompts in the interface layer; do not duplicate business logic.
  - _Depends on:_ 9.2
  - _Requirements:_ 2.1, 2.2, 2.4, 2.5, 2.6, 3.2, 6.3, 7.1, 7.3, 8.4

- [ ] 9.4 Write API, tool, and CLI integration tests for authentication, confirmation-required reset, export collision, safe inspection, forget behavior, private-mode transitions, topic controls, profile citations, backup status, quota status, and reduced-capability output.
  - _Depends on:_ 9.3
  - _Requirements:_ 2.1, 2.2, 2.4, 2.5, 2.6, 3.2, 6.3, 7.1, 7.3, 8.1, 8.4

- [ ] 9.5 **CP8 checkpoint.** Run the API and CLI integration suite against a fresh local store, verify every memory control has a state-backed result, write `docs/evidence/m02-cp8-controls-api.md`, commit `checkpoint(m02): expose memory controls and status`, and push.
  - _Depends on:_ 9.4
  - _Requirements:_ 2.1, 2.2, 2.4, 2.5, 2.6, 6.3, 7.1, 7.3, 8.4

### 10. Evaluation scenarios and report card integration (CP9)

- [ ] 10.1 Add fictional M02 evaluation scenarios for restart recall, correction/version history, inspection, forgetting, Private Mode, profile citations, pause/resume, retrieval filtering, token budgeting, secret locality, quota fallback, offline Local Model routing, backup/restore, and extra-destination verification. Keep the harness unable to access Owner data.
  - _Depends on:_ 3.6, 4.5, 5.7, 6.4, 7.4, 8.5, 9.5
  - _Requirements:_ 1.1, 1.4, 2.1, 2.2, 2.6, 3.3, 3.4, 4.1, 4.3, 4.4, 4.5, 5.1, 5.3, 6.2, 6.3, 6.4, 7.1, 7.2, 7.3, 8.1, 8.3, 8.4

- [ ] 10.2 Extend the existing Evaluation Harness report card with M02 groups, relevance-at-k, latency at 1k/100k/1M, privacy verdicts, migration/backup verdicts, provider/offline verdicts, benchmark decision references, and baseline regression gating. Persist reports without plaintext memory content.
  - _Depends on:_ 10.1, 5.5, 8.4
  - _Requirements:_ 1.6, 3.3, 3.4, 4.2, 4.3, 4.4, 5.3, 8.1, 8.3

- [ ] 10.3 Write evaluation integration tests and acceptance evidence generation for the M02 scenarios, including report-card persistence, baseline failures, no-secret assertions, benchmark artifacts, and safe diagnostics.
  - _Depends on:_ 10.2
  - _Requirements:_ 1.6, 3.3, 3.4, 4.2, 4.3, 4.4, 5.3, 8.1, 8.3

- [ ] 10.4 **CP9 checkpoint.** Run the full M02 evaluation harness and forced-regression checks, write `docs/evidence/m02-cp9-evaluation.md` with the report card and benchmark references, commit `checkpoint(m02): integrate memory evaluation scenarios`, and push.
  - _Depends on:_ 10.3
  - _Requirements:_ 1.6, 3.3, 3.4, 4.2, 4.3, 4.4, 5.3, 8.1, 8.3

### 11. Property-based correctness verification (CP10)

- [ ] 11.1 Write the Hypothesis test for **Design Property 1: Append-only preservation**. Generate valid append sequences and assert every earlier record/version remains addressable with its original source and content digest.
  - _Depends on:_ 2.5, 3.5
  - _Requirements:_ 1.1, 1.2, 1.5

- [ ] 11.2 Write the Hypothesis test for **Design Property 2: Version-chain preservation**. Generate valid supersession sequences and assert the current version is last while all superseded versions remain immutable history.
  - _Depends on:_ 3.5
  - _Requirements:_ 1.4

- [ ] 11.3 Write the Hypothesis test for **Design Property 3: Private-mode non-persistence**. Generate exchanges handled in Private Mode and assert no exchange, derived record, or extraction job exists for the exchange.
  - _Depends on:_ 3.5
  - _Requirements:_ 1.7, 2.6

- [ ] 11.4 Write the Hypothesis test for **Design Property 4: Forgetting removes retrieval eligibility**. Generate stores and selectors, forget matching records, and assert no future proactive result contains a match while unrelated canonical state remains unchanged.
  - _Depends on:_ 5.6, 3.5
  - _Requirements:_ 2.2, 2.3

- [ ] 11.5 Write the Hypothesis test for **Design Property 5: Backup round trip**. Generate valid encrypted stores, create verified backups, restore with the correct key, and compare exchanges, records, versions, sources, profile inputs, and topic states.
  - _Depends on:_ 8.4
  - _Requirements:_ 3.3, 3.4

- [ ] 11.6 Write the Hypothesis test for **Design Property 6: Retrieval reference-model equivalence**. Generate queries, records, relevance/recency values, pause states, and budgets, then compare service ordering and omission decisions with the deterministic selector.
  - _Depends on:_ 5.6
  - _Requirements:_ 4.1, 4.4, 4.5, 7.1

- [ ] 11.7 Write the Hypothesis test for **Design Property 7: Sensitive-data non-leakage**. Generate requests containing configured Sensitive Data and assert the value never appears in Hosted Model requests, store content, traces, exports, or logs.
  - _Depends on:_ 6.3
  - _Requirements:_ 5.1, 5.3, 5.5

- [ ] 11.8 Write the Hypothesis test for **Design Property 8: Profile projection equivalence**. Generate current non-forgotten Owner records and assert the projection equals the reference projection, including correction and forgetting changes.
  - _Depends on:_ 4.4
  - _Requirements:_ 6.1, 6.4

- [ ] 11.9 Write the Hypothesis test for **Design Property 9: Topic pause/resume round trip**. Generate topic/store states and assert pausing removes proactive eligibility without deletion and resuming restores the prior eligibility set.
  - _Depends on:_ 4.4
  - _Requirements:_ 7.1, 7.3

- [ ] 11.10 Write the Hypothesis test for **Design Property 10: Quota accounting**. Generate provider outcomes and token usage, then assert ledger totals equal accepted requests and reported tokens without request content.
  - _Depends on:_ 7.3
  - _Requirements:_ 8.1

- [ ] 11.11 Write the Hypothesis test for **Design Property 11: Schema migration preservation**. Generate supported schema-version states and assert migration preserves non-corrupt exchanges, records, versions, sources, and lifecycle states.
  - _Depends on:_ 2.5
  - _Requirements:_ 1.6

- [ ] 11.12 Write the Hypothesis test for **Design Property 12: Context budget enforcement**. Generate Profile, retrieved-memory, recent-turn, and budget inputs and assert the assembled context never exceeds budget and retains the reference selector’s higher-priority content.
  - _Depends on:_ 5.6, 4.4
  - _Requirements:_ 4.4, 4.5, 6.2

- [ ] 11.13 **CP10 checkpoint.** Run all 12 M02 correctness properties with at least 100 examples each, record any discovered seed and repair evidence, write `docs/evidence/m02-cp10-properties.md`, commit `checkpoint(m02): verify memory correctness properties`, and push.
  - _Depends on:_ 11.1, 11.2, 11.3, 11.4, 11.5, 11.6, 11.7, 11.8, 11.9, 11.10, 11.11, 11.12
  - _Requirements:_ 1.1, 1.2, 1.4, 1.6, 1.7, 2.2, 2.3, 2.6, 3.3, 3.4, 4.1, 4.4, 4.5, 5.1, 5.3, 5.5, 6.1, 6.2, 6.4, 7.1, 7.3, 8.1

### 12. Final M02 verification and Owner review gate (CP11)

- [ ] 12.1 **CP11 final M02 checkpoint.** Run a clean non-editable install from a clean checkout with no credentials or network dependency; run architecture checks, the full offline suite, all 12 properties, the Evaluation Harness, the O1 encryption benchmark evidence, and the O2/O3 1k/100k/1M benchmark evidence. Execute the acceptance demonstrations for restart recall, correction/version inspection, forgetting, Private Mode secret locality, encrypted backup/restore, scale measurements, and Hosted-to-Local offline routing. Write `docs/evidence/m02-acceptance.md` with commands, outputs, benchmark decision references, skipped checks, and known limitations; confirm no import-from-earlier-Mellow behavior exists; update verified capability documentation; commit `checkpoint(m02): verify memory milestone`; push; and report **Owner review pending** without marking M02 accepted.
  - _Depends on:_ 10.4, 11.13, 9.5, 8.5
  - _Requirements:_ 1.1, 1.2, 1.4, 1.6, 1.7, 2.1, 2.2, 2.3, 2.5, 2.6, 3.1, 3.2, 3.3, 3.4, 3.5, 4.1, 4.2, 4.3, 4.4, 4.5, 5.1, 5.2, 5.3, 5.4, 5.5, 6.1, 6.2, 6.3, 6.4, 7.1, 7.2, 7.3, 8.1, 8.2, 8.3, 8.4

## Requirement-to-Task Map

| Requirement | Covered by tasks |
| --- | --- |
| 1. Permanent versioned memory | 1.2–1.5, 2.1–2.6, 3.1–3.6, 11.1–11.3, 11.11, 12.1 |
| 2. Data control and Private Mode | 1.2–1.5, 3.1–3.6, 4.1–4.5, 9.1–9.5, 11.3–11.4, 12.1 |
| 3. Encryption and backup | 1.3–1.5, 2.1–2.6, 8.1–8.5, 11.5, 12.1 |
| 4. Recall at scale | 1.3–1.5, 5.1–5.7, 10.1–10.4, 11.6, 11.12, 12.1 |
| 5. Sensitive Data stays local | 1.2–1.5, 2.2–2.3, 6.1–6.4, 7.2, 9.1–9.4, 11.7, 12.1 |
| 6. Owner Profile | 1.2, 2.1–2.2, 4.1–4.5, 9.1–9.5, 11.8, 11.12, 12.1 |
| 7. Pause and resume a topic | 1.2–1.3, 4.2–4.5, 5.2–5.3, 9.1–9.5, 11.4, 11.6, 11.9, 12.1 |
| 8. Quota tracking and offline mode | 1.2–1.4, 2.1, 7.1–7.4, 9.1–9.5, 10.1–10.4, 11.10, 12.1 |

## Notes

- All checkboxes are intentionally unchecked. Tasks marked as checkpoints are implementation gates, not Owner acceptance.
- This plan contains no import-from-earlier-Mellow task because that functionality was explicitly removed from the approved feature.
- Benchmark tasks are required to resolve O1, O2, and O3 with evidence from the Owner’s laptop rather than assumptions.
- Property tests are complementary to unit, integration, security, benchmark, and evaluation tests. Each property task maps to one design property and uses the shared 100-example Hypothesis profile.
- The final checkpoint reports **Owner review pending**. Owner acceptance is outside this implementation task list.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2"] },
    { "id": 2, "tasks": ["1.3", "1.4"] },
    { "id": 3, "tasks": ["1.5"] },
    { "id": 4, "tasks": ["1.6"] },
    { "id": 5, "tasks": ["2.1"] },
    { "id": 6, "tasks": ["2.2", "2.3"] },
    { "id": 7, "tasks": ["2.4"] },
    { "id": 8, "tasks": ["2.5"] },
    { "id": 9, "tasks": ["2.6"] },
    { "id": 10, "tasks": ["3.1"] },
    { "id": 11, "tasks": ["3.2", "3.3"] },
    { "id": 12, "tasks": ["3.4"] },
    { "id": 13, "tasks": ["3.5"] },
    { "id": 14, "tasks": ["3.6"] },
    { "id": 15, "tasks": ["4.1", "4.2"] },
    { "id": 16, "tasks": ["4.3"] },
    { "id": 17, "tasks": ["4.4"] },
    { "id": 18, "tasks": ["4.5"] },
    { "id": 19, "tasks": ["5.1"] },
    { "id": 20, "tasks": ["5.2"] },
    { "id": 21, "tasks": ["5.3"] },
    { "id": 22, "tasks": ["5.4"] },
    { "id": 23, "tasks": ["5.5"] },
    { "id": 24, "tasks": ["5.6"] },
    { "id": 25, "tasks": ["5.7"] },
    { "id": 26, "tasks": ["6.1"] },
    { "id": 27, "tasks": ["6.2"] },
    { "id": 28, "tasks": ["6.3"] },
    { "id": 29, "tasks": ["6.4"] },
    { "id": 30, "tasks": ["7.1"] },
    { "id": 31, "tasks": ["7.2"] },
    { "id": 32, "tasks": ["7.3"] },
    { "id": 33, "tasks": ["7.4"] },
    { "id": 34, "tasks": ["8.1"] },
    { "id": 35, "tasks": ["8.2", "8.3"] },
    { "id": 36, "tasks": ["8.4"] },
    { "id": 37, "tasks": ["8.5"] },
    { "id": 38, "tasks": ["9.1"] },
    { "id": 39, "tasks": ["9.2"] },
    { "id": 40, "tasks": ["9.3"] },
    { "id": 41, "tasks": ["9.4"] },
    { "id": 42, "tasks": ["9.5"] },
    { "id": 43, "tasks": ["10.1"] },
    { "id": 44, "tasks": ["10.2"] },
    { "id": 45, "tasks": ["10.3"] },
    { "id": 46, "tasks": ["10.4"] },
    { "id": 47, "tasks": ["11.1", "11.2", "11.3"] },
    { "id": 48, "tasks": ["11.4", "11.5", "11.6", "11.7", "11.8", "11.9", "11.10", "11.11", "11.12"] },
    { "id": 49, "tasks": ["11.13"] },
    { "id": 50, "tasks": ["12.1"] }
  ]
}
```
