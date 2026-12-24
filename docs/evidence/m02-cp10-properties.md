# M02 CP10 - Property-based correctness verification

- **Date:** 2026-12-24
- **Commit:** created with `checkpoint(m02): verify memory correctness properties`
- **Branch:** `main`
- **Machine:** Windows (`win32`), CPython 3.14.7
- **Requirements covered:** child 11.1-11.13 -> Requirements 1.1, 1.2, 1.4, 1.6, 1.7, 2.2, 2.3, 2.6, 3.3, 3.4, 4.1, 4.4, 4.5, 5.1, 5.3, 5.5, 6.1, 6.2, 6.4, 7.1, 7.3, 8.1

All twelve M02 correctness properties were implemented as Hypothesis tests under `tests/property/` and run offline against fresh temporary SQLite stores with fictional generated data. The shared `mellow` Hypothesis profile in `tests/fixtures/hypothesis_profile.py` is loaded by `tests/conftest.py` for every suite: `max_examples=100`, `deadline=None`, `print_blob=True`, `derandomize=False`.

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| `python -m pytest tests/property/backup/test_backup_round_trip.py tests/property/memory tests/property/privacy tests/property/profile tests/property/quota tests/property/retrieval -q --tb=short` with `HYPOTHESIS_PROFILE=mellow` | local | `12 passed in 82.72s (0:01:22)` |
| `python -m pytest tests/architecture -q --tb=short` | local | `14 passed in 3.69s` |
| `python -m pytest tests/unit/test_encrypted_store.py -q --tb=short` | local | `8 passed in 0.36s` |

Full property run output:

```text
............                                                             [100%]
12 passed in 82.72s (0:01:22)
```

## Property coverage

| # | Design property | Test file | Status |
| --- | --- | --- | --- |
| 1 | Append-only preservation | `tests/property/memory/test_append_only_preservation.py` | passed |
| 2 | Version-chain preservation | `tests/property/memory/test_version_chain_preservation.py` | passed |
| 3 | Private-mode non-persistence | `tests/property/memory/test_private_mode_non_persistence.py` | passed |
| 4 | Forgetting removes retrieval eligibility | `tests/property/memory/test_forgetting.py` | passed |
| 5 | Backup round trip | `tests/property/backup/test_backup_round_trip.py` | passed |
| 6 | Retrieval reference-model equivalence | `tests/property/retrieval/test_reference_model.py` | passed |
| 7 | Sensitive-data non-leakage | `tests/property/privacy/test_sensitive_non_leakage.py` | passed |
| 8 | Profile projection equivalence | `tests/property/profile/test_projection_equivalence.py` | passed |
| 9 | Topic pause/resume round trip | `tests/property/retrieval/test_topic_round_trip.py` | passed |
| 10 | Quota accounting | `tests/property/quota/test_quota_accounting.py` | passed |
| 11 | Schema migration preservation | `tests/property/memory/test_schema_migration.py` | passed |
| 12 | Context budget enforcement | `tests/property/retrieval/test_context_budget.py` | passed |

Property summaries:

1. Generates append sequences and verifies every earlier record and version keeps its original source and content digest.
2. Generates supersession chains and verifies the current version is last while superseded history stays immutable and addressable.
3. Generates Private Mode exchanges and verifies no exchange row, derived record, or extraction job is persisted.
4. Generates stores and forget selectors and verifies forgotten matches leave proactive retrieval while unrelated state is unchanged.
5. Generates populated encrypted stores, creates verified backups, restores with the correct key, and compares exchanges, records, versions, sources, profile inputs, and topic states.
6. Generates queries, relevance/recency inputs, pause states, and budgets and compares the retrieval service against the deterministic reference selector.
7. Generates requests containing configured Sensitive Data (fictional credential, authentication material, and private identifier values) and verifies the values never appear in hosted model requests, memory store bytes, traces, exports, sink events, or captured logs.
8. Generates current non-forgotten Owner records and compares Profile projections with the reference projection, including Owner correction and forgetting updates.
9. Generates topic/store states and verifies pausing removes proactive eligibility without deletion and resuming restores the prior eligibility set.
10. Generates provider outcomes and reported token usage and verifies ledger totals equal accepted requests and tokens, with no request content stored in the quota ledger.
11. Generates M01 schema-version-1 and populated M02 schema-version-2 states and verifies migration/reopen preserves exchanges, records, versions, sources, and lifecycle states (including the pre-v2 migration backup).
12. Generates Profile summaries, retrieved memories, recent turns, and token budgets and verifies assembled context never exceeds budget and matches the deterministic higher-priority selector diagnostics.

## Exploratory failures, seeds, and repairs

Failures found while running the new property suites during development were repaired in tests or supporting implementation code; the final full run above is green.

| Property | Observed reproduction seed / case | Repair |
| --- | --- | --- |
| 3 - Private-mode non-persistence | `b'AEEBgUEAgUEAQQAAgUEAgUEA'` | The generated single-character message text collided with trace metadata characters; generate distinctive longer message tokens (`private message <12-20 letters>`) so absence checks are meaningful. |
| 4 - Forgetting | `b'AEEBQQBBAEEAQQFBBEEAQQA='` | Assertion compared `MemoryHit.created_at` to the original record timestamp; store queries return the current version timestamp after supersession, so compare with `current.created_at`. |
| 9 - Topic pause/resume | `b'AEEBQQBBAEEDQQABQQEAAA=='` | Assertion compared service retrieval order to raw store query order; compare raw store query against the expected visible record set while service ordering is checked against the baseline reference. |
| 12 - Context budget | `scenario=([], [(0.0, 0, NORMAL, 'active', 'a')], [], 'a', 20)` | Absence assertion used a one-character summary that trivially occurs inside the fixed error sentence; assert the error code and token-budget message instead. |

Supporting repair during CP10: the pure-Python AES implementation in `src/mellow/shared/crypto.py` was optimized with equivalent T-table round transforms (precomputed tables and cached round-key words), and `src/mellow/adapters/encrypted_store.py` now imports the shared primitives while translating `ValueError` to `MemoryFailure(FailureCode.VALIDATION)`. This kept encrypted-store property and unit runs fast with unchanged GCM wire format and authentication behavior; `tests/unit/test_encrypted_store.py` passes (8 passed in 0.36s).

## Known limitations

- Each property suite is configured for 100 examples via the shared local profile; longer fuzzing runs can raise `max_examples` without changing tests.
- Property tests use small SQLite page sizes where backup/export speed matters; this changes file size/latency of fixtures only, not store semantics.
- The sensitive-data property uses the committed fictional planted values and configured detection patterns rather than real secrets.

This checkpoint does **not** mark M02 accepted; Owner review remains pending.
