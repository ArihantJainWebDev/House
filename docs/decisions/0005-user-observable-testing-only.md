# 0005: Hands-on user tests only where there is something to observe

- **Date:** 2026-12-05
- **Status:** accepted
- **Scope:** platform
- **Requirements touched:** parent 3.2, 3.3, 26

## Context

Decision 0002 gave every checkpoint a user test guide. For CP0 and CP1 the guides were command and snippet based, because nothing user-facing existed yet. At CP1 the Owner ran six snippets that the agent had already run, and said they did not make sense as user tests: "when i said that i will test them myself, by that i meant to say to test it an user point of view not this terminal thing".

The Owner is right. A test the agent can run and the Owner repeats adds little confidence and costs the Owner time. What only the Owner can supply is judgement as a user: does it feel right, is the reply good, is the behaviour what was meant. That needs something to use.

## Options considered

| Option | Pros | Cons |
| --- | --- | --- |
| A. Hands-on tests only for checkpoints with something to observe; the rest get a short report | Respects the Owner's time; hands-on tests carry real signal | Internal checkpoints are accepted on the agent's evidence plus the Owner's reading |
| B. A. plus a small throwaway `mellow-ask` command now, so every later checkpoint can be felt | Gives the Owner something to use at every checkpoint | Pulls part of CP5 forward, needs wiring that does not exist yet |
| C. Keep a full snippet guide for every checkpoint | No process change | Repeats the busywork the Owner objected to |

## Decision

Option A. The Owner did not choose between A and B, and said "move to next thing", so the lighter option was applied. B stays open and can be adopted later without cost.

Rules from now on:

1. A checkpoint gets a **hands-on user test** only if it produces behaviour the Owner can observe or use. In m01 these are CP1 (one real model reply, optional), CP5 (the two terminals, the first real conversation) and CP8 (live providers).
2. Every other checkpoint (CP2, CP3, CP4, CP6, CP7) gets a **short review guide**: what was built, what passed, known limits, plus the single command `mellow-verify` if the Owner wants to see it. The Owner accepts by reading, or asks to see something specific.
3. The agent never asks the Owner to repeat a check the agent can run. If the agent can verify it, it does, and records it in the evidence file.
4. A checkpoint whose live behaviour cannot be exercised yet is marked as such in its guide and evidence, and the unverified claim is carried forward to the checkpoint that can test it. CP1's real-provider check (T7) is carried forward to m01 task group 9.
5. Decision 0003 is unchanged: commit and push still happen after the Owner's verdict.

## Why

The guide's purpose is the Owner's judgement as a user, not duplicate verification. Moving the Owner's attention to the checkpoints where judgement is possible makes each hands-on test more valuable and keeps the other checkpoints fast.

## Consequences

**Makes easy:** quick acceptance of internal checkpoints, and a hands-on test that means something at CP5.

**Makes hard:** nothing the Owner needs. The risk is that an internal checkpoint hides a defect until CP5. This is mitigated by contract tests, property tests, the architecture rules and the CI run on every push, and by the Owner's right to ask for any check at any time.

**Rules out:** asking the Owner to paste output of checks the agent already ran.

**If revisited:** option B (a small `mellow-ask` command) is the natural upgrade if the Owner wants to feel the system before CP5. It would need its own decision record because it pulls part of CP5 forward.