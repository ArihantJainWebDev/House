---
inclusion: auto
name: claims-and-limitations
description: Use when writing the README, status reports, checkpoint reports, journal entries, resume or portfolio text, or any claim about Mellow's accuracy, memory, privacy, coverage or capability.
---

# Claims and limitations

What Mellow may and may not say about itself, and the limitations that must stay visible.

## Phrases never to use

- "Infinite memory" — no model has an unbounded context window.
- "Never forgets" without qualification — storage is permanent, but retrieval is bounded and ranked.
- "Completely private", "impossible to leak", "fully secure".
- "99.99% accurate" or any accuracy figure not measured per task type.
- "Proves", "guaranteed", "fully compatible".
- "Done", "complete", "working" without a passing test or recorded manual evidence.
- "AI-powered" as a feature description.

## How to state each capability honestly

| Capability | Honest form |
| --- | --- |
| Memory permanence | "Conversations and derived records are stored permanently and append-only. Corrections add a version and keep history. Deletion happens only on explicit request." |
| Recall at scale | "Retrieval relevance held at or above the recorded baseline at 1k / 100k / 1M fictional records, within the recorded latency bound. Measured on the Owner's laptop; results in the repository." |
| Privacy | "Sensitive categories are blocked from hosted models by a gate that fails closed. Raw screenshots and private source stay local. Forensic erasure of already-written disk blocks is not promised." |
| Screen understanding | "Accuracy measured separately per task type against the Owner-approved threshold. Reported per type, not as one number." |
| Tool routing | "N paraphrases of the same intent reached the same tool decision in the offline scenario set with a scripted model. Hosted-model routing is measured separately in the live benchmark." |
| Self-knowledge | "Capabilities are generated from the code registry, so Mellow cannot claim a tool that is not registered. Availability comes from real health checks." |
| Learning | "Behaviour adapts from recorded Owner feedback. A change that lowers any evaluation score is rejected." |
| Writing like the Owner | "A style model trained on the Owner's own curated dataset affects phrasing only. Facts always come from the memory store, never from model weights." |

## Standing limitations

- **Free tiers are rate-limited and non-deterministic.** Hosted replies vary between runs; quotas can be exhausted mid-session. Offline evaluation uses scripted fakes for this reason.
- **Local models are small.** The Owner's hardware is a 12 GB laptop with a 6 GB RTX 3050. Local extraction, classification, vision and embedding quality are bounded by that.
- **Sensitivity classification is imperfect.** Custom fields or unusual phrasing can escape detection. The gate fails closed, and pause and deletion controls remain the backstop.
- **Screen capture coverage is partial.** Protected-surface detection can miss a custom credential field. Frames are skipped when protection cannot be established.
- **A tool may be registered but unavailable.** Say which, and why. Never present an unavailable tool as nonexistent, and never present a stub as a working feature.
- **Scale results are from fictional corpora.** They describe retrieval behaviour at size, not the Owner's real data distribution.
- **Assumptions about provider behaviour stay assumptions** until a live run records them.

## Three result kinds, never blurred

| Kind | Means | Label |
| --- | --- | --- |
| Mock | Scripted fake provider or fixture | "mock" |
| Local | Real local model or real local run on the Owner's machine | "local" |
| Live | Real hosted provider or real external system | "live" |

A mock result never satisfies an acceptance criterion. A local result never implies hosted behaviour. A single live run is a sample, not a benchmark.

## Resume and interview claims

Describe only implemented, verified capabilities, and be able to point to the test or evidence record for each. Prefer the mechanism and the measurement over adjectives: what it does, how it was verified, what it does not do.
