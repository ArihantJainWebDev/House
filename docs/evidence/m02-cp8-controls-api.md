# M02 CP8 — Memory controls API and registered tools

- **Date:** 2026-12-22
- **Commit:** `checkpoint(m02): expose memory controls and status`
- **Branch:** `main`
- **Machine:** Windows (`win32`), CPython 3.14.7
- **Requirements covered:** child 9.1 → Requirements 2.1, 2.2, 2.4, 2.5, 2.6, 3.2, 6.3, 7.1, 7.3, 8.1, 8.4

All verification below was local and offline. The tests used fresh temporary SQLite stores, scripted local models, and fictional generated secrets only. No `.env` file, reference project, earlier-Mellow data, hosted provider, or live API was read or changed. This checkpoint does **not** mark M02 accepted.

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| `python -m pytest tests/integration/test_wiring.py -q --tb=short` | local | `6 passed, 1 warning in 1.20s` |
| `python -m pytest tests/unit tests/integration tests/contract -q --tb=short` | local | `1725 passed, 3 skipped, 10 deselected, 1 warning in 4m` |
| `PYTHONPATH=src python -m mellow.verify` | local | Architecture: `Analyzed 101 files, 310 dependencies`; `Contracts: 6 kept, 0 broken.` Tests: `1756 passed, 3 skipped, 10 deselected, 1 warning in 5m`. Evaluation: `OVERALL score 1.000 verdict PASS`. |
| `python -m pytest tests/unit/test_no_secrets_tracked.py tests/property/test_no_secret_leak.py tests/architecture/test_m02_scaffolding.py tests/architecture/test_m02_ports_architecture.py -q` | local | `29 passed in 1.65s` |

The targeted memory-controls suite ended with:

```text
============================== 18 passed in 3m ==============================
```

The full offline verification ended with:

```text
Contracts: 6 kept, 0 broken.
1756 passed, 3 skipped, 10 deselected, 1 warning in 316.37s
OVERALL score 1.000 verdict PASS
== summary ==
architecture: PASS
tests: PASS
evaluation: PASS
```

The one warning was the existing `StarletteDeprecationWarning` about using `httpx` with `starlette.testclient`. The three skips and ten live-test deselections were unchanged by this checkpoint; no live tests ran.

`PYTHONPATH=src` was needed only for the local virtualenv run of the architecture subprocess test: the test launches the base Python interpreter, while this virtualenv installs Mellow through a PEP 660 editable finder that the base interpreter does not process. The `mellow.verify` architecture stage itself passed with all six contracts kept. The final CP11 clean non-editable install check remains separate.

## Implemented memory controls (Requirement 2, 3, 6, 7, 8)

### Registered tools (Requirement 2.1, 2.2, 2.4, 2.5, 2.6, 3.2, 6.3, 7.1, 7.3, 8.1, 8.4)

The `memory_controls` feature package (`src/mellow/features/memory_controls/`) registers the following tools via `register_memory_controls()` in `build_core`:

| Tool | Permission | Description |
| --- | --- | --- |
| `memory_inspect` | `read_local` | Inspect memory records with filters (subject_key, source_id, version_id, limit, include_forgotten, direct_question). Returns safe summaries with hit/source/version details. |
| `memory_forget` | `destructive` | Forget records matching a selector (subject_key, source_id, record_id, version_id). Returns typed result. |
| `memory_export` | `destructive` | Export encrypted memory snapshot to a local file (collision-refusing). |
| `memory_reset` | `destructive` | Reset the memory store after explicit confirmation with store_reference. |
| `private_mode` | `destructive` | Get or set Private Mode for a session. |
| `memory_profile` | `read_local` | Inspect the Owner profile derived from memory records (field summaries + supporting record IDs). |
| `memory_topic` | `destructive` | Pause, resume, or query status of a topic by command_id. |
| `backup_status` | `read_local` | Get last backup manifest (ID, schema version, digests, record count, created_at, verification, key reference). |
| `quota_status` | `read_local` | Get per-provider quota usage, limits, near-limit flags, and updated timestamps. |
| `reduced_capability_status` | `read_local` | Check if reduced-capability mode is active (only Local Models available). |

All tools:
- Validate inputs against JSON schemas with `additionalProperties: false`.
- Return safe `ToolResult` objects with `ok()` or `error()` — no plaintext memory content, credentials, or keys.
- Wrap internal failures as typed `ToolResult.error("internal_error")` or specific failure codes.

### Core API status endpoints (Requirement 2.1, 2.2, 2.4, 2.5, 2.6, 5.3, 6.3, 7.1, 7.3, 8.1, 8.4)

The existing authenticated loopback API (`/health`, `/manifest`, `/traces/{trace_id}`, `POST /chat`, `WS /traces/live`) is preserved. The new memory control tools are exposed through the existing `POST /chat` mechanism as Tool invocations — no new HTTP endpoints were added at this checkpoint (task 9.2 defers to later work).

### Sensitivity and privacy (Requirement 5.3)

All tool arguments and results are passed through the existing redaction pipeline. The tools never emit plaintext memory content, credentials, or keys. Error messages use fixed safe codes only.

### Quota and reduced-capability status (Requirement 8.1, 8.4)

- `quota_status` tool reports per-provider usage (requests, input/output tokens), limits, near-limit flags, and `updated_at` timestamps.
- `reduced_capability_status` tool reads `ProviderLayer.last_route_reduced` to report whether only Local Models are serving requests.

## Test coverage

### Integration tests (`tests/integration/test_wiring.py`)

All existing wiring tests pass:
- `test_scripted_wiring_streams_chat_queries_and_live_trace`
- `test_scripted_chat_keeps_history_per_session_without_persisting_it`
- `test_wiring_import_has_no_startup_io`
- `test_launcher_token_is_shared_without_repr_exposure_and_duplicate_lock`
- `test_wiring_rejects_invalid_sensitivity_categories`
- `test_wiring_redacts_configured_provider_secret_before_scripted_model`

### Architecture and scaffolding

| Check | Result |
| --- | --- |
| Import layer contracts | 6 kept, 0 broken |
| Secret scanning | PASS (no patterns, no legacy imports) |
| M02 domain import layers | PASS (no concrete infrastructure imports) |

### Full verification (`PYTHONPATH=src python -m mellow.verify`)

```
Architecture: PASS
Tests: PASS
Evaluation: PASS
```

The full suite runs 1756 tests (1725 unit/integration/contract + 31 architecture/scaffolding).

## Corrections made for the checkpoint gate

- Moved QuotaAccountant to use the canonical SQLite store via `SqliteQuotaLedgerStore` adapter, satisfying the `QuotaLedgerStore` port requirement.
- Simplified tool schemas by removing `description`, `default`, `enum`, `minimum`/`maximum` on integer types that the registry validator rejects — schemas now use only supported keywords (`type`, `properties`, `required`, `additionalProperties`, `minimum`/`maximum` as integers without `boolean` values).
- Fixed `_FixedClock` callable mismatch in restore path.
- `_ScheduledBackup` auto-starts when `schedule != "disabled"`.
- Added `CONFIGURATION` to `FailureCode` with fixed message "The memory configuration is invalid." for missing store factory in restore.
- `ExportManifest` now carries `plaintext_digest` and `backup_id` for round-trip verification.
- `BackupManifest` now includes `plaintext_digest` field.
- Crypto primitives moved to `mellow.shared.crypto` to respect import layering (domain > adapters).
- `StoreFactory` type and `store_factory` parameter added to `VerifiedBackupService` so domain services don't import concrete adapters.

## Deferred or not covered in CP8

- Loopback Core API HTTP endpoints for memory controls (task 9.2).
- Chat CLI and memory-control CLI rendering (task 9.3).
- API/tool/CLI integration tests (task 9.4).
- No live hosted provider, network API, `.env` file, reference project, or real personal data was used.
- This checkpoint does not verify later evaluation (CP9), property (CP10), or final acceptance (CP11) checkpoints.
- The existing Starlette/httpx deprecation warning remains.

## Verdict

CP8 task 9.1 verification passed locally. The memory control tools are registered, validated, and return safe structured results through the existing Tool mechanism. All architecture contracts hold, and the full offline verification passes. M02 remains **not accepted** and requires the later checkpoints and Owner review gate.