# M02 O1 encryption decision record

- **Decision:** Select application-level AES-GCM content encryption with a Windows DPAPI-protected key.
- **Evidence report:** [`o1-encryption-benchmark.md`](o1-encryption-benchmark.md)
- **Machine report:** [`o1-encryption-benchmark.json`](o1-encryption-benchmark.json)
- **Decision status:** Selected for the current M02 benchmark environment.

## Basis

The application AES-GCM candidate passed authorized round-trip, copied-database plaintext resistance, migration, backup/restore, interruption recovery, and local-latency checks in the offline benchmark. The report records 25 measured latency samples after 3 warmups and 66 generated rows preserved by migration and backup/restore.

The selected adapter authenticates content with unique nonces and associated data bound to the record ID, version ID, and schema version. The DPAPI provider stores the protected key under the current Windows user profile. Key loss and authentication failures fail closed without creating a replacement key or an empty store.

## Qualification limit

SQLCipher was unavailable in the benchmark environment because no supported Python binding could be imported. This is a selection of the only available candidate that passed the required checks, not a comparative performance claim. A future SQLCipher-qualified run must add new evidence rather than rewrite this record.

This evidence uses generated fictional values only, does not read `.env` or earlier Mellow projects, and does not call live APIs.
