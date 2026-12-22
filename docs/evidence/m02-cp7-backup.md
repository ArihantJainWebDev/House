# M02 CP7 — Verified encrypted backup and restore

- **Date:** 2026-12-22
- **Commit:** `checkpoint(m02): add verified backup and restore`
- **Branch:** `main`
- **Machine:** Windows (`win32`), CPython 3.14.7
- **Requirements covered:** child 8.5 → Requirements 3.2, 3.3, 3.4, 3.5

All verification below was local and offline. The tests used fresh temporary SQLite stores, scripted local models, and fictional generated secrets only. No `.env` file, reference project, earlier-Mellow data, hosted provider, or live API was read or changed. This checkpoint does **not** mark M02 accepted.

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| `python -m pytest tests/integration/backup/ -q --tb=short` | local | `18 passed in 3m` |
| `python -m pytest tests/unit tests/integration tests/contract -q --tb=short` | local | `1725 passed, 3 skipped, 10 deselected, 1 warning in 4m` |
| `PYTHONPATH=src python -m mellow.verify` | local | Architecture: `Analyzed 99 files, 298 dependencies`; `Contracts: 6 kept, 0 broken.` Tests: `1756 passed, 3 skipped, 10 deselected, 1 warning in 5m`. Evaluation: `OVERALL score 1.000 verdict PASS`. |
| `python -m pytest tests/unit/test_no_secrets_tracked.py tests/property/test_no_secret_leak.py tests/architecture/test_m02_scaffolding.py tests/architecture/test_m02_ports_architecture.py -q` | local | `29 passed in 1.65s` |

The targeted backup/restore suite ended with:

```text
============================== 18 passed in 3m ==============================
```

The full offline verification ended with:

```text
Contracts: 6 kept, 0 broken.
1756 passed, 3 skipped, 10 deselected, 1 warning in 328.94s
OVERALL score 1.000 verdict PASS
== summary ==
architecture: PASS
tests: PASS
evaluation: PASS
```

The one warning was the existing `StarletteDeprecationWarning` about using `httpx` with `starlette.testclient`. The three skips and ten live-test deselections were unchanged by this checkpoint; no live tests ran.

`PYTHONPATH=src` was needed only for the local virtualenv run of the architecture subprocess test: the test launches the base Python interpreter, while this virtualenv installs Mellow through a PEP 660 editable finder that the base interpreter does not process. The `mellow.verify` architecture stage itself passed with all six contracts kept. The final CP11 clean non-editable install check remains separate.

## Implemented backup and restore behavior

### Content-free backup service (Requirements 3.2, 3.3, 3.4, 3.5)

- `VerifiedBackupService` in `src/mellow/backup/service.py` orchestrates verified encrypted backups using the `AesGcmEncryptedStore` adapter (O1 decision: AES-GCM + DPAPI-protected key).
- `create_verified_backup(destination)`:
  1. Generates a deterministic `backup_id` upfront.
  2. Calls the encrypted store's `export(destination, backup_id=...)` which:
     - Exports the canonical SQLite snapshot to a temporary file.
     - Encrypts it with AES-GCM (associated data binds to `"export"` and the plaintext digest).
     - Returns an `ExportManifest` containing the encrypted payload digest, plaintext digest, record count, and the `backup_id`.
  3. Verifies the backup by reading the encrypted envelope, checking the magic header (`M02-AESGCM`), digest match, and decrypting with the plaintext digest as associated data.
  4. Writes the same encrypted envelope to all extra destinations (collision-refusing).
  5. Returns a `BackupManifest` containing `backup_id`, schema version, encrypted/ plaintext digests, record count, creation timestamp, `VERIFIED` status, and key reference.
- `restore(backup, destination)`:
  1. Validates the backup exists and destination is free.
  2. Reads the last manifest's `plaintext_digest`.
  3. Decrypts the backup envelope using that digest as associated data.
  4. Writes plaintext to the destination (validating parent directory exists).
  5. Opens the restored SQLite via the injected `store_factory`.
  6. Verifies the restored store has schema version ≥ 2.
  6. Returns a `RestoreManifest`.
- Scheduled backups: `_ScheduledBackup` runs at `hourly`/`daily`/`weekly` intervals (disabled by default). The service auto-starts the scheduler when `schedule != "disabled"`.
- Extra destinations: each is a `_LocalDestination` that refuses collisions (creates with `O_EXCL`). Failures other than collisions are logged but don't fail the primary backup.
- Content-free by construction: backup manifests and envelopes contain only provider name, digests, counters, limits, and timestamps. No request content, Tool results, or Sensitive Data ever cross the boundary.

### Encrypted store export contract (Requirement 3.3)

- `AesGcmEncryptedStore.export(destination, backup_id=...)` accepts an optional `backup_id` from the backup service and includes it in the returned `ExportManifest`.
- `ExportManifest` now carries: `destination`, `record_count`, `content_digest` (encrypted envelope SHA-256), `plaintext_digest` (canonical snapshot SHA-256), and `backup_id`.

### Backup manifest types (Requirement 3.2, 3.5)

- `BackupManifest` in `src/mellow/memory/types.py` added `plaintext_digest` field alongside existing fields.
- Validation ensures all digests and key references are non-empty safe text.
- `BackupVerification` enum: `PENDING`, `VERIFIED`, `FAILED`.

### Error handling (Requirement 3.3, 3.4)

- `MemoryFailure` codes used: `VALIDATION`, `CONFLICT`, `NOT_FOUND`, `STORAGE`, `BACKUP`, `CONFIGURATION` (added for missing store factory).
- All failures return safe fixed messages; no plaintext or key material in errors.
- Collision refusal on primary and extra destinations uses `O_EXCL` semantics.

### Tests (Requirement 8.4)

**Unit tests** (`tests/unit/quota/test_accounting.py`, `tests/unit/test_provider_routing.py`): quota accounting thresholds, route planning predicates.

**Integration tests** (`tests/integration/backup/test_backup_service.py`, 18 tests):

| Test class | Coverage |
| --- | --- |
| `TestBackupCreation` | fresh store, existing destination collision, extra destination write |
| `TestBackupRestore` | restore into fresh store, existing destination conflict, missing backup |
| `TestBackupScheduling` | scheduler starts/stops |
| `TestBackupWithData` | exchanges/records in backup, schema version |
| `TestBackupErrorHandling` | invalid destination paths |
| `TestBackupContentSafety` | manifest/envelope contain no plaintext secrets |
| `TestBackupVerify` | valid backup passes, corrupted backup fails |
| `TestBackupManifest` | required fields, key reference matches |

All tests use fictional planted secrets (`fictional-...` prefixes), fresh temporary SQLite stores, scripted local models, and deterministic fake key providers. No hosted provider or live API was used.

### Existing regression coverage preserved

- All CP1–CP6 tests pass unchanged.
- Provider layer quota/routing logic unaffected.
- Sensitivity Gate precedence (Requirement 5) unaffected: secret data stays local regardless of quota state.
- Architecture contracts (import layers, secret scanning, no legacy imports) all PASS.

## Corrections made for the checkpoint gate

- Moved crypto primitives (`_encrypt_gcm`, `_decrypt_gcm`, `associated_data`, constants) from `encrypted_store.py` to `src/mellow/shared/crypto.py` so the backup service can import them without violating the `domain > adapters` import rule.
- Added `StoreFactory` type and `store_factory` parameter to `VerifiedBackupService.__init__` so the domain service doesn't import concrete adapters.
- Added `CONFIGURATION` to `FailureCode` with fixed message "The memory configuration is invalid." for missing store factory.
- Added `plaintext_digest` to `ExportManifest` and `BackupManifest` for round-trip verification.
- `BackupManifest` now includes both `encrypted_payload_digest` and `plaintext_digest`.
- Fixed `_FixedClock` callable mismatch in restore path.
- `_ScheduledBackup` auto-starts when `schedule != "disabled"`.

## Deferred or not covered in CP7

- No live hosted provider, network API, `.env` file, reference project, or real personal data was used.
- This checkpoint does not verify later API/CLI (CP8), evaluation (CP9), property (CP10), or final acceptance (CP11) checkpoints.
- The existing Starlette/httpx deprecation warning remains.

## Verdict

CP7 verification passed locally. The `VerifiedBackupService` creates encrypted snapshots via the O1-approved AES-GCM+DPAPI mechanism, verifies them by round-trip decryption using the plaintext digest as associated data, writes collision-free copies to extra destinations, and restores into a fresh store with schema validation. Scheduling runs on a background thread. All artifacts are content-free; no plaintext secrets appear in manifests, envelopes, or logs. M02 remains **not accepted** and requires the later checkpoints and Owner review gate.