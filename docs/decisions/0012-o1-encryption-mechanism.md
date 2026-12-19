# Decision 0012: select the O1 encryption mechanism

- **Status:** accepted for the current M02 benchmark environment
- **Date:** 2026-12-02
- **Scope:** M02 O1 local encryption candidate qualification
- **Evidence:** [`docs/evidence/m02/o1-encryption-benchmark.md`](../evidence/m02/o1-encryption-benchmark.md)
- **Machine report:** [`docs/evidence/m02/o1-encryption-benchmark.json`](../evidence/m02/o1-encryption-benchmark.json)

## Decision

Select **application-level AES-GCM content encryption with a Windows DPAPI-protected key** for the M02 production encryption mechanism.

The selected candidate passed authorized round-trip, copied-database plaintext resistance, migration, backup/restore, interruption recovery, and local latency checks. The measured local latency was p50 7.559 ms and p95 7.867 ms over 25 samples after 3 warmups.

## Qualification limits

SQLCipher was not available in this environment. Neither `pysqlcipher3` nor `sqlcipher3` could be imported, so SQLCipher was recorded as unavailable and no SQLCipher measurements were fabricated. The result is therefore **not a comparative performance win**. It is a selection of the only available candidate that passed all required checks.

A later SQLCipher-qualified run may reopen this decision. That run must use the same fictional-data protocol, temporary stores, protected keys, sample counts, and secret-safe report schema, and it must add a new evidence report rather than altering this record.

## Security and recovery basis

- The application candidate uses the existing AES-GCM adapter with unique nonces and associated data bound to record and version identifiers.
- The key is obtained from the Windows DPAPI provider. No deterministic fake key was used by the benchmark.
- The copied database did not contain the generated plaintext marker, and a wrong key was rejected.
- Migration preserved all 66 generated rows.
- Backup/restore reproduced all 66 rows and authorized content round-tripped successfully.
- Forced interruption left the database integrity check valid, preserved the committed baseline, and rolled back the uncommitted write.

This decision does not add import-from-earlier-Mellow behavior and does not change live APIs or `.env` handling.
