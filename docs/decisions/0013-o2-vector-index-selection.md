# Decision 0013: defer O2 vector-index selection until candidates are available

- **Date:** 2026-12-02
- **Status:** accepted with qualification gap
- **Scope:** m02-memory O2 vector index
- **Requirements touched:** 4.2, 4.3
- **Evidence:** [`docs/evidence/m02/o2-o3-vector-embedding-benchmark.md`](../evidence/m02/o2-o3-vector-embedding-benchmark.md)
- **Machine report:** [`docs/evidence/m02/o2-o3-vector-embedding-benchmark.json`](../evidence/m02/o2-o3-vector-embedding-benchmark.json)

## Context

M02 requires `sqlite-vec`, `hnswlib`, and LanceDB to be measured through the `VectorIndex` port at 1,000, 100,000, and 1,000,000 fictional records. Production wiring must not be chosen from an unmeasured assumption.

## Options considered

| Option | Pros | Cons |
| --- | --- | --- |
| Select one requested index now | Keeps implementation moving | Would fabricate a comparison because no requested dependency was available |
| Install dependencies or download them | Could enable a complete comparison | Violates the offline, no-network benchmark boundary for this run |
| Defer selection and preserve the port boundary | Honest, reversible, and keeps canonical memory independent of the index | O2 remains unqualified until a dependency-complete run |

## Decision

Do not select `sqlite-vec`, `hnswlib`, or LanceDB for production wiring from this run. Keep O2 explicitly `blocked_unqualified` and retain the `VectorIndex` port as the integration boundary.

## Why

The reproducible run found all three Python packages unavailable. Every required scale was recorded as unavailable with null measurements. No recall, latency, RAM, build/update, persistence, or crash-recovery result was fabricated. The benchmark harness contains local adapters and will record a real result when a candidate is present, but it does not install packages or access a network.

## Consequences

- No requested O2 candidate is production-selected.
- The existing local retrieval path can continue to exercise the port without being misreported as a candidate qualification result.
- A future run must measure all technically supported scales, retain the same safe schema and fictional fixture protocol, and add a new decision record before production wiring.
