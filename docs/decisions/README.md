# Decision records

One file per significant decision: `NNNN-short-slug.md`, numbered in order.

A Decision Record is written **when the decision is made**, before the code that depends on it. It explains the choice to a future reader who does not share today's context.

## When a record is required

- A platform or child design decision, or a change to one.
- Resolving an open decision (O1–O6) by measurement.
- Choosing a model, provider, library or storage mechanism.
- Adding a third-party dependency.
- Any scope change: adding, deferring or rejecting a feature.
- Reordering milestones.
- Changing an evaluation baseline.
- Any deviation from a steering rule.

## Format

```markdown
# NNNN: <decision in one line>

- **Date:** YYYY-MM-DD
- **Status:** proposed | accepted | superseded by NNNN
- **Scope:** platform | mNN-<spec>
- **Requirements touched:** parent X.Y, child A.B

## Context

What situation forced a choice. What was unknown.

## Options considered

| Option | Pros | Cons |
| --- | --- | --- |
| A | | |
| B | | |

## Decision

What was chosen, stated plainly.

## Why

The reason, including any measurement that decided it. Cite the real output or evidence file.

## Consequences

What this makes easy, what it makes hard, what it rules out, and what must change if it is revisited.
```

## Index

| # | Decision | Date | Status |
| --- | --- | --- | --- |
| 0001 | Process foundation for Mellow | 2026-12-05 | accepted |
| 0002 | User test guide per checkpoint; "run up to checkpoint N" | 2026-12-05 | accepted |
| 0003 | A checkpoint is committed and pushed only after the Owner has tested it | 2026-12-05 | accepted |
| 0004 | A CI defect in an accepted checkpoint is fixed forward and recorded as an addendum | 2026-12-05 | accepted |
| 0005 | Hands-on user tests only where there is something to observe | 2026-12-05 | accepted |
| 0006 | The oldest supported Python runs only in CI; tests assert invariants, not version-specific exception types | 2026-12-05 | accepted |
| 0007 | The trace records the shape of a request, not the conversation text | 2026-12-05 | accepted |
| 0008 | The Trace Store port lives in `domain/trace`, not in `ports` | 2026-12-05 | accepted |
| 0010 | Defer final Chat quality review until real provider qualification | 2026-12-06 | accepted |
| 0011 | Brain model selection — Groq `openai/gpt-oss-120b` | 2026-12-08 | accepted |
| 0013 | O2 vector-index selection deferred pending candidate availability | 2026-12-02 | accepted with qualification gap |
| 0014 | O3 embedder selection deferred pending local model availability | 2026-12-02 | accepted with qualification gap |
