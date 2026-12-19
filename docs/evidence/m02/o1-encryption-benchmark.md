# M02 O1 encryption candidate benchmark

## Scope

This evidence records the repeatable offline O1 benchmark for the two candidates named by the M02 design:

- application-level AES-GCM content encryption with a Windows DPAPI-protected key;
- SQLCipher database encryption through a supported Python SQLCipher binding.

The benchmark generated fictional values in temporary stores only. It did not read `.env`, reference projects, earlier Mellow data, or any live API. The JSON report contains no generated plaintext, key material, temporary paths, or raw failure details.

## Command and configuration

```text
python tools/benchmark_o1_encryption.py --samples 25 --warmup 3 --records 64 --output docs/evidence/m02/o1-encryption-benchmark-run.json
```

The committed JSON evidence is `docs/evidence/m02/o1-encryption-benchmark.json`. The command used seed `20261202`, 64 generated dataset records plus one generated copied-database marker, 3 warmups, and 25 measured local round trips. The benchmark used no network.

Machine details recorded by the run:

| Field | Value |
| --- | --- |
| OS | Windows 11, build 10.0.26300 |
| Python | CPython 3.13.17 |
| Architecture | AMD64 |
| Processor | AMD64 Family 25 Model 68 Stepping 1 |
| SQLite | 3.50.4 |
| SQLCipher binding | unavailable |

## Measurements

| Check | Application AES-GCM | SQLCipher |
| --- | ---: | --- |
| Authorized round-trip | PASS, 12.721 ms, 1 sample | Not run, binding unavailable |
| Copied DB contains generated plaintext marker | `false` | Not run, binding unavailable |
| Wrong key rejected | `true` | Not run, binding unavailable |
| Migration | PASS, schema 1 to 2, 66 rows preserved, 2.988 ms | Not run, binding unavailable |
| Backup/restore | PASS, 66 rows, content round-trip true, 10.232 ms | Not run, binding unavailable |
| Interruption recovery | PASS, integrity check true, committed baseline preserved, uncommitted write rolled back | Not run, binding unavailable |
| Local latency | 25 samples after 3 warmups, p50 9.134 ms, p95 10.999 ms, min 8.555 ms, max 12.964 ms | Not run, binding unavailable |

The interruption child exited with code `1` after being terminated during an uncommitted write. Recovery assertions passed because the committed baseline remained, the integrity check returned `ok`, and the interrupted row was absent.

## Availability and failure record

`pysqlcipher3` and `sqlcipher3` were not importable in the benchmark environment. SQLCipher therefore has no measurements in this evidence. This is an unavailable-candidate result, not a SQLCipher failure and not a comparison result.

The application AES-GCM candidate completed every required check with no recorded failure.

## Decision

The production mechanism selected for O1 is **application-level AES-GCM with a Windows DPAPI-protected key**, as recorded in [`docs/decisions/0012-o1-encryption-mechanism.md`](../../decisions/0012-o1-encryption-mechanism.md).

This run selects the only available and passing candidate. It does **not** claim that AES-GCM outperformed SQLCipher. A future run with an approved SQLCipher Python binding may produce a comparable two-candidate measurement; it must retain this report and record a new decision rather than rewriting this evidence.
