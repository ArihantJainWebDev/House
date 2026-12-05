---
inclusion: always
---

# Trace and evaluation rules

Source: parent Requirements 1, 9, 20, 22, 23; `m01-brain/design.md`.

## The trace is the product's conscience

Every request emits ordered trace events covering input, retrieved memory, assembled context, each Tool decision, each model call and the result. The trace is how the Owner judges quality and how regressions are caught.

Rules:

- Events carry a trace id, a strictly increasing sequence number within that trace, a timezone-aware UTC timestamp, an event kind and structured data.
- Emit each stage's event **before** the next stage begins, so a crash still leaves a readable partial trace.
- A model call event records provider, model, task, latency, token usage when reported and whether it was a fallback.
- A tool invocation records name, validated arguments, result status and duration.
- Replay from storage must reproduce the emitted sequence exactly.
- Trace events never contain plaintext Sensitive Data, API keys, tokens or raw provider bodies. The redaction guard runs before persistence and before publication.
- "Why did you say that?" is answered from the stored trace, never from a fresh guess. If the trace is unavailable, say it cannot be reconstructed.

## Evaluation is a build gate, not a report

The Evaluation Harness runs fixed Scenarios on every build, scores them, compares against the recorded baseline and rejects the build on regression.

Rules:

- Scenarios use fictional data only.
- Offline Scenarios run against scripted provider fakes so routing and trace behaviour are deterministic. Live Scenarios run against real free providers, are recorded separately, and never gate CI because free providers are not deterministic.
- A Scenario group's baseline changes only through an explicit command that records the reason. Never lower a baseline to make a build pass.
- Each run is persisted so score trends across builds are viewable.
- The report card shows per-group pass count, score, delta versus the previous run, latency, token use and an overall verdict.
- When a milestone adds a feature, it adds Scenarios covering that feature. A feature with no Scenario is not verified.

## Report card format

```
EVAL RUN #<n>   build <commit>   <timestamp>
-----------------------------------------------
Scenario group        pass   score   Δ vs #<n-1>
<group>                x/y    0.00    =|▲|▼
-----------------------------------------------
latency p50 .. p95 ..   tokens .. avg
OVERALL <score>  <delta>   PASS|FAIL: <regressed group>
```

## Self-knowledge depends on both

- The Capability Manifest is generated from the registry, and the Self Model reports health from real checks. Mellow distinguishes "I cannot do this" from "I can do this but it is unavailable right now, because …".
- Mellow reads his own evaluation results to know which areas score poorly, and states uncertainty in those areas.
- A learned behaviour change that lowers any Scenario group score is rejected. Self-learning may not trade measured quality for adaptability.
- Predictions used to measure how well Mellow knows the Owner are recorded before the outcome is known and must not influence the data representing that outcome.
