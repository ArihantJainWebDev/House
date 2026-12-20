# Decision 0014: defer O3 embedder selection until local models are available

- **Date:** 2026-12-02
- **Status:** accepted with qualification gap
- **Scope:** m02-memory O3 local embedder
- **Requirements touched:** 4.2, 4.3
- **Evidence:** [`docs/evidence/m02/o2-o3-vector-embedding-benchmark.md`](../evidence/m02/o2-o3-vector-embedding-benchmark.md)
- **Machine report:** [`docs/evidence/m02/o2-o3-vector-embedding-benchmark.json`](../evidence/m02/o2-o3-vector-embedding-benchmark.json)

## Context

M02 requires local-only measurement of `nomic-embed-text`, `bge-small`, and MiniLM through the `Embedder` port at 1,000, 100,000, and 1,000,000 fictional records. Model choice must be based on relevance, latency, memory footprint, and scale completion rather than model-name assumptions.

## Options considered

| Option | Pros | Cons |
| --- | --- | --- |
| Select a named model now | Provides an immediate default | Would claim relevance or footprint evidence that was not measured |
| Download model weights during the benchmark | Could enable measurement | Violates the offline and no-hosted-model boundary for this run |
| Defer selection and keep the embedder injected | Honest, reversible, and keeps hosted embeddings out of the system | O3 remains unqualified until local weights are available |

## Decision

Do not select `nomic-embed-text`, `bge-small`, or MiniLM for production wiring from this run. Keep O3 explicitly `blocked_unqualified` and retain the `Embedder` port as the integration boundary.

## Why

The benchmark environment did not have the `sentence_transformers` package, so none of the three local model candidates could be loaded with `local_files_only=True`. All required scales were recorded as unavailable with null latency, RAM, relevance, dimension, and model-footprint measurements. No model result was inferred from a hosted service or a download.

## Consequences

- No requested O3 model is production-selected.
- Future model runs must use locally cached weights, no network, the same fictional generated-data protocol, and the bounded scale time limit.
- A future qualified run must add a new decision record rather than rewriting this evidence.
