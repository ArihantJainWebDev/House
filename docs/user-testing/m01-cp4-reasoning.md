# m01 CP4 — Single reasoning loop and context: review guide

- **Status:** User-verified (Owner verdict: Accept), committed
- **Commit:** `checkpoint(m01): implement single reasoning loop with tool calling` on `milestone/m01-brain` (see `git log`)
- **Time needed:** about 5 minutes
- **You need:** nothing installed or configured. There is no UI yet and no live model call at CP4.

Per Decision 0005, this is a short review guide. The agent ran the verification checks; the complete record is in [`docs/evidence/m01-cp4-reasoning.md`](../evidence/m01-cp4-reasoning.md). Do not repeat commands already run unless you want to inspect the evidence.

## What was built

CP4 adds one native tool-calling reasoning path for every chat message:

- The loop assembles one bounded request from the persona, generated Capability Manifest, timezone-aware Time Context and in-process session turns.
- Every round offers all currently available tools. The model chooses whether to call one; there is no keyword or phrase routing in the loop.
- Tool arguments are parsed and validated through the registry. Tool rounds are bounded, and the loop reports invalid, unavailable, cancelled, truncated and round-limit outcomes without claiming more than the result says.
- The registered screen capability remains known but unavailable. It reports unavailable and performs no capture.
- Trace events record input shape, context counts and budget, model calls, tool decisions/results, reply chunks and the terminal outcome. Prompt and reply bodies are not stored in the trace tests; validated tool arguments remain the CP2 documented limitation.
- Cancellation closes the active provider stream. Truncated streams are incomplete rather than complete. Context assembly keeps higher-priority current/system content within a token budget and omits older turns that do not fit.

Agent verification after the architecture gate remediation reported `1346 passed, 2 skipped`; the CP4 focused suite previously reported `42 passed` in each of three runs, and the focused architecture suite now reports `6 passed`. The clean import-linter run reports `6 kept, 0 broken`. The strict gate remains intentionally unavailable until m01 task 7.6. No UI, real model, network call or evaluation score exists yet.

## Known limitations

- The Evaluation Harness and baselines are not built, so evaluation remains **NOT AVAILABLE**.
- Python 3.12 and 3.13 were not installed or run locally. They remain CI targets, and this checkpoint records a reading audit rather than a test on those versions.
- Hosted-model routing quality is not measured. The paraphrase tests use a scripted provider fake and therefore show deterministic loop behavior, not live model accuracy.
- CP2's trace limitation remains: bounded validated tool arguments can contain ordinary query text, and some identifier-like fields accept short hyphenated text. Secrets are still checked by the existing redaction and repository controls.
- The former Rule 1 layers contract allowed a direct `interfaces -> domain` import. The architecture-only remediation adds `Rule 1a: interfaces do not import domain directly`; the real probe now reports Rule 1a BROKEN and `5 kept, 1 broken`, while the clean rerun reports all six contracts kept. No product source was changed.
- CP3 CI has not been checked in this session. No green CI claim is made.

## Questions only the Owner can answer

### Q1 — One reasoning path

Does “one reasoning path for every wording” match the intended Mellow behavior, including screen questions?

**Answer I need:** YES / NO, with a note if NO.

### Q2 — Unavailable versus nonexistent

Is the distinction between an unavailable capability and a nonexistent capability still correct after seeing the reasoning-loop behavior?

**Answer I need:** YES / NO, with a note if NO.

### Q3 — Trace emphasis

Anything you want the Trace terminal to emphasize when this becomes visible at CP5?

**Answer I need:** DESCRIBE, or “nothing”.

## Your answers

| Question | Result | Notes |
| --- | --- | --- |
| Q1 — one reasoning path for every wording, including screen questions | | |
| Q2 — unavailable versus nonexistent capability | | |
| Q3 — Trace terminal emphasis at CP5 | | |

## Checkpoint verdict

Accept / Accept with notes / Reject — and any notes. Written by the Owner.
