# m01 CP3 — Capability manifest and health: review guide

- **Status:** User-verified (Owner verdict: Accept), committed
- **Commit:** `checkpoint(m01): add capability manifest and health checks` on `milestone/m01-brain` (see `git log`)
- **Time needed:** about 5 minutes
- **You need:** nothing installed or configured. No user-facing UI exists at this checkpoint.

Per Decision 0005, CP3 is a short review guide. The agent ran the verification checks; the complete record is in [`docs/evidence/m01-cp3-capabilities.md`](../evidence/m01-cp3-capabilities.md). Do not repeat commands already run unless you want to inspect the evidence.

## What was built

CP3 adds the code-owned capability boundary that later reasoning and interfaces will consume:

- `ports/tool.py` and `ports/health.py` define bounded Tool, ToolResult, permission, health, and health-check values. Expected invalid input returns typed errors.
- `domain/tooling/registry.py` registers tools and feature metadata, exposes validated specifications, checks JSON arguments, and dispatches invocations.
- `domain/self_model/manifest.py` generates a deterministic manifest from the registry and health results. An unavailable capability stays listed with a reason.
- `domain/health/monitor.py` runs provider and tool checks concurrently with a timeout, isolates failures, and records availability transitions for trace emission.
- `features/capability_status` is a functional status tool.
- `features/screen_stub` registers `screen_observation` and reports `not_implemented`; it does not capture a screen.
- `application/queries.py` provides read-only manifest and health queries.

Agent verification on Python 3.14.7 reported `1304 passed, 2 skipped`; the architecture checker reported `5 kept, 0 broken`. The strict gate exits 1 only because evaluation is intentionally unavailable until m01 task 7.6. The CP3 focused tests reported `70 passed` on each of three runs. No live model or network call was made.

## Known limitations

- CP3 has no Chat Interface, Trace Interface, Core Service wiring, reasoning loop, or user-facing UI. Capability status is exercised only by tests.
- `screen_observation` is registered and unavailable, not nonexistent. It is a seam, not screen understanding.
- The Evaluation Harness is not built yet, so no evaluation score or baseline exists.
- CI has not run on CP3. Local verification used Python 3.14.7 only. Python 3.12 and 3.13 are supported CI targets and remain unverified until the next push.
- CP2's known trace limitation remains: bounded tool arguments may contain ordinary query text, and identifier-like fields accept some hyphenated words. CP2's two skipped HTTP cases remain unchanged.

## Questions only the Owner can answer

### Q1 — Capability meaning

Does the capability model correctly distinguish **“I cannot do this”** from **“I can do this but it is unavailable right now”**? The screen stub is registered and unavailable, not nonexistent.

**Answer I need:** YES / NO, with a note if NO.

### Q2 — Capability names

Are the plain names `capability_status` and `screen_observation` acceptable?

**Answer I need:** YES / NO, with preferred names if NO.

### Q3 — Future health surface

Anything else Mellow should expose about its health or capabilities before the reasoning loop consumes the manifest?

**Answer I need:** DESCRIBE, or “nothing”.

## Your answers

| Question | Result | Notes |
| --- | --- | --- |
| Q1 — distinguish unavailable from nonexistent | | |
| Q2 — accept capability names | | |
| Q3 — additional health/capability data | | |

## Checkpoint verdict

Accept / Accept with notes / Reject — and any notes. Written by the Owner.
