# 0001: Adopt an evidence-gated process foundation before writing feature code

- **Date:** 2026-12-05
- **Status:** accepted
- **Scope:** platform
- **Requirements touched:** parent 1, 2, 3, 8, 22, 24, 25, 26

## Context

Mellow is a 108-feature platform delivered through 15 milestone child specs. Two earlier attempts exist as read-only references. The first (`Mellow-Gyrlick`) drifted: its README described files that did not exist, its "private/local" path sent full-desktop screenshots to a hosted model, its memory de-duplication destroyed facts as a side effect, and it had no tests. The second (`Mellow`) was disciplined but still relied on the implementer remembering to verify.

The Owner reviewed a comparable project (`hauntproof`) that ran smoothly across a team and identified why: process controls were explicit before implementation — steering rules, per-task dependencies, checkpoint gates, an evidence journal, enforcement hooks, and a strict separation between mock, local and live results.

The parent spec and the `m01-brain` child spec were already written and validated, but the repository had no steering files, no journal, no evidence format, no hooks, no `.gitignore`, and a task graph whose dependencies were expressed only at group level. A `.env` file containing four real API keys sat untracked and unprotected.

## Options considered

| Option | Pros | Cons |
| --- | --- | --- |
| A. Start implementing m01 immediately | Fastest to first running code | Repeats the failure mode of both reference projects: no gate stops a regression, no record explains a decision, secrets unprotected |
| B. Add process controls as we go, per checkpoint | Spreads the cost | The controls that matter most (secret protection, dependency order, baseline gates) are needed from the first commit, not the fifth |
| C. Complete a process foundation phase first, then implement | Every later checkpoint is verifiable and reproducible; secrets protected before any commit | Delays the first feature commit by one session |

## Decision

Option C. A process foundation phase (Phase 0) is completed and committed before any feature code is written. It establishes:

1. `.gitignore` and `.env.example`, protecting the Owner's API keys and all personal data paths.
2. Seven steering files, loaded into every session: product identity and claims policy, architecture and the one-way dependency rule, testing and security, privacy and data handling, trace and evaluation rules, working rules, and an on-demand claims-and-limitations guide.
3. An engineering journal written by hand from real output, one entry per session.
4. A Decision Record format and index.
5. A verification evidence format, one record per checkpoint.
6. Enforcement hooks: targeted tests on save, full verification before the agent stops, and a pre-write guard blocking secret and `.kiro` tampering.
7. A rewritten `m01-brain/tasks.md` with per-task dependencies, checkpoint ownership, exact verification commands, and explicit commit-and-push tasks.
8. A `milestone/m01-brain` branch, keeping `main` stable until the Owner accepts the milestone.

## Why

The three failures that produced drift in the reference projects are each addressed by a specific control rather than by intention:

- Docs diverging from code → claims policy plus the rule that no figure may appear outside an evidence record.
- Silent privacy violation → privacy steering, a fail-closed gate requirement, and a pre-write secret guard.
- Destructive memory behaviour → append-only and provenance rules stated as steering, enforced by correctness properties.

Per-task dependencies are chosen over Hauntproof's coarser wave graph because Mellow's m01 has 57 subtasks whose true dependencies cross group boundaries, for example the trace schema being required by the provider, tool and reasoning layers alike.

The cost is one session. The reference projects show the cost of skipping it is a rewrite.

## Consequences

**Makes easy:** reproducing any result, locating the reason for any decision, detecting a regression at the checkpoint that caused it, reporting status honestly, and resuming after a gap without re-deriving context.

**Makes hard:** adding a feature on impulse. Every scope change now requires a parent-requirement entry and a Decision Record before implementation. This is intentional.

**Rules out:** committing secrets, claiming an unverified capability, lowering an evaluation baseline silently, and reporting a milestone complete without Owner acceptance.

**If revisited:** the steering files are the binding artifact. Relaxing a rule there requires a superseding Decision Record naming what replaced the control.
