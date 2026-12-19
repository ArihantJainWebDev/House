# M02 CP1 — Encrypted append-only storage

- **Date:** 2026-12-20
- **Commit:** created with `checkpoint(m02): add encrypted append-only storage`
- **Branch:** `main`
- **Machine:** Windows 11, build 10.0.26300, CPython 3.13.17 (`C:\Users\agraw\AppData\Local\Programs\Python\Python313\python.exe`)
- **Requirements covered:** child 2.6 → Requirements 1.2, 1.4, 1.6, 3.1, 3.4

All verification below was local and offline. The test and benchmark commands did not load `.env`, contact hosted providers, call live APIs, read reference projects, or read earlier-Mellow data. Benchmark values were fictional generated data only. This checkpoint does not mark M02 accepted.

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| `python -m mellow.verify` (initial invocation) | local | Exit 1 before tests: architecture stage could not start because `importlinter` was absent from the active Python environment. No project test or live-provider stage ran. |
| `python -m pip install --no-input ".[dev]"` | local setup | Exit 0. Installed the declared project and development dependencies. No `.env` or project source file was modified by installation. |
| `python -m mellow.verify` (after declared dependencies were installed) | local | Exit 0. Architecture: `Analyzed 82 files, 206 dependencies`; `Contracts: 6 kept, 0 broken.` Tests: `1526 passed, 2 skipped, 10 deselected, 1 warning in 44.39s`. Evaluation: `OVERALL score 1.000 verdict PASS`. Summary: architecture PASS, tests PASS, evaluation PASS. |
| `python -m pytest -q tests/integration/memory/test_m02_storage_encryption.py tests/integration/memory/test_sqlite_memory_schema.py tests/integration/memory/test_sqlite_memory_store.py` | local | Exit 0. `14 passed in 0.68s`. |
| `python tools/benchmark_o1_encryption.py --samples 25 --warmup 3 --records 64 --output docs/evidence/m02/o1-encryption-benchmark-run.json` | local | Exit 0. Application AES-GCM: every required measurement PASS. SQLCipher: unavailable because no supported Python binding could be imported. Full JSON output is recorded in `docs/evidence/m02/o1-encryption-benchmark.json`; the run-only output file was used to capture real results and is not part of the checkpoint evidence. |

The full suite warning is the existing `StarletteDeprecationWarning` about using `httpx` with `starlette.testclient`. It did not fail the gate.

## Selected encrypted store verification

The selected O1 mechanism is application-level AES-GCM content encryption with a Windows DPAPI-protected key. The focused 14-test run covered:

- M01 trace rows surviving migration to the M02 schema;
- fresh schema creation, WAL, foreign keys, immediate transactions, required tables, and indexes;
- failed migration rollback with schema version and tables unchanged;
- completed exchange, source, record, and immutable version persistence;
- append-only supersession preserving history;
- transactional forgetting and retrieval exclusion;
- plaintext-sensitive-data rejection before canonical persistence;
- canonical record preservation when a secondary index fails;
- copied-store plaintext resistance;
- wrong-key authentication failure;
- ciphertext tampering authentication failure;
- key-loss failure closed without creating a replacement key.

The selected-adapter integration assertions passed. A copied database did not contain the generated marker, the wrong key was rejected, tampered ciphertext raised the typed authentication failure, and deleting the protected key raised the typed key-unavailable failure without creating a new key.

## O1 benchmark and decision

The benchmark used seed `20261202`, 64 generated records plus one generated copied-database marker, 3 warmups, and 25 measured local round trips. It recorded no plaintext generated values or key material.

| Metric | Application AES-GCM | SQLCipher |
| --- | ---: | --- |
| Authorized round-trip | PASS, 12.721 ms | Not run, binding unavailable |
| Copied database plaintext marker | absent; PASS | Not run, binding unavailable |
| Wrong key rejected | true; PASS | Not run, binding unavailable |
| Migration | PASS, schema 1 to 2, 66 rows preserved, 2.988 ms | Not run, binding unavailable |
| Backup/restore | PASS, 66 rows, content round-trip true, 10.232 ms | Not run, binding unavailable |
| Interruption recovery | PASS, integrity true, committed baseline preserved, interrupted write rolled back | Not run, binding unavailable |
| Local latency | 25 samples; p50 9.134 ms, p95 10.999 ms | Not run, binding unavailable |

**O1 decision:** select application-level AES-GCM with a Windows DPAPI-protected key. The decision status is `not_comparable_sqlcipher_unavailable`, and the basis is that the only available protected-key candidate passed every required check. This is not a claim that AES-GCM outperformed SQLCipher. SQLCipher must be benchmarked in a future environment with an approved Python binding before a two-candidate comparison can be claimed.

The complete machine/configuration and measurement record is in [`m02/o1-encryption-benchmark.json`](m02/o1-encryption-benchmark.json), with the decision narrative in [`m02/o1-encryption-decision.md`](m02/o1-encryption-decision.md).

## Evaluation run

The offline evaluation output ended with:

```text
OVERALL score 1.000 verdict PASS
== summary ==
architecture: PASS
tests: PASS
evaluation: PASS
```

No M01 behavior was removed. The migration tests explicitly retained existing M01 trace data and tables. No import-from-earlier-Mellow adapter, command, fixture, or migration was added; M02 continues to use a fresh store and the architecture gate remained green.

## Property test failures

None. The full offline suite produced no property-test counterexample or seed.

## Skipped or deferred checks

- SQLCipher measurements were not run because `pysqlcipher3` and `sqlcipher3` were unavailable. This limitation is recorded rather than treated as a failed comparison.
- Two tests were intentionally skipped by the repository test configuration, and 10 live-marked tests were deselected. No live tests were run.
- M02 extraction, retrieval, sensitivity, quota, backup service, API/CLI controls, and later checkpoint demonstrations remain deferred to their planned checkpoints.
- No Owner acceptance verdict was recorded. This is a CP1 checkpoint only.

## Known limitations

- Verification used Windows 11 with CPython 3.13.17 only.
- O1 selection is based on one completed application-AES-GCM benchmark run with 25 latency samples after 3 warmups. SQLCipher was unavailable, so cross-candidate latency and security comparisons are not established.
- The existing Starlette/httpx deprecation warning remains.
- The temporary benchmark output path used to capture the run is not part of the committed evidence; only the sanitized canonical JSON and markdown report are retained.

## Verdict

This checkpoint demonstrates passing M02 schema migration, append-only storage, selected encrypted-store corruption/key-loss checks, the complete offline architecture/test/evaluation gate, and a real O1 decision record. It does not demonstrate full M02 completion or Owner acceptance.
