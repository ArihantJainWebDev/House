# 0002: Every checkpoint ships a user test guide, and "run up to checkpoint N" is the working command

- **Date:** 2026-12-05
- **Status:** accepted
- **Scope:** platform
- **Requirements touched:** parent 3.2, 3.3, 24, 26

## Context

Checkpoints were verified by tests and by the agent's own gate run. Both are real checks, but neither is the Owner's. A suite can be green while the thing it checks feels wrong, is awkward to run, or does not do what the Owner meant. The Owner asked for a third layer, and for a simple way to drive the work: say which checkpoint to run up to, and have everything through it completed and handed over.

## Options considered

| Option | Pros | Cons |
| --- | --- | --- |
| A. Agent verification only | Fast | The Owner discovers problems late and cannot judge how the thing behaves |
| B. Owner tests ad hoc | Flexible | No record, inconsistent, easy to skip, nothing says what to look for |
| C. A written guide per checkpoint, with required answer types, recorded in the repo | Repeatable, auditable, tells the Owner exactly what to run and what to report | One more document per checkpoint |

## Decision

Option C. Each checkpoint produces `docs/user-testing/mNN-cpN-<slug>.md` containing setup, tests with expected results, a "should not work yet" list, and a table of answer types that the Owner fills in. Status moves from agent-verified to user-verified only on the Owner's recorded answers.

The working command is **"run up to checkpoint N"**: execute every unfinished task through checkpoint N in dependency order, run the gate, write the journal entry, evidence record and user test guide, commit, push, and stop. The agent does not begin checkpoint N+1.

## Why

The Owner's constraint is that a feature is complete only when the Owner says so. Guides turn that from a statement into a procedure. Naming the answer type per test keeps replies short and removes ambiguity about what evidence is wanted. The "should not work yet" list guards against both mistaking absence for a bug and mistaking a stub for a feature.

## Consequences

**Makes easy:** the Owner can verify a checkpoint in minutes, any later regression can be traced to the checkpoint where the Owner last saw it work, and the record shows what was tested by hand.

**Makes hard:** declaring a checkpoint finished the moment the agent's gate passes. It is agent-verified until the Owner answers.

**Rules out:** the agent filling in the Owner's answers, and advancing to the next checkpoint without being told to.

**If revisited:** a checkpoint with no user-observable behaviour, for example a pure internal layer, still gets a guide, built around commands and pasted output rather than screenshots.
