# 0004: A CI defect in an accepted checkpoint is fixed forward and recorded as an addendum

- **Date:** 2026-12-05
- **Status:** accepted
- **Scope:** platform
- **Requirements touched:** parent 3.2, 3.3, 24 (checkpoint and verification rules); child m01 task 1.8 (CP0), task 2.8 (CP1)

## Context

CP0 was accepted by the Owner and then pushed as commit `0b7c922`. The GitHub Actions workflow `verify` (run `47497360718`) failed on Python 3.12 and 3.13: install succeeded, the `Verify` step exited 1 after about 5 seconds. The log cannot be read without GitHub authentication, so the cause is not known from the log.

CP0's evidence and guide had both said the workflow "has not run" and listed it as unverified, so no claim was false. The CP0 acceptance covered local verification only. What was open was how to handle a defect found in an accepted, pushed checkpoint while CP1 is uncommitted in the working tree, under Decision 0003 (commit and push only after the Owner's test).

## Options considered

| Option | Pros | Cons |
| --- | --- | --- |
| A. Fix at once in a separate commit and push it | CI could go green quickly | A push before the Owner has seen the change breaks Decision 0003. The fix would also be mixed with CP1 files already in the tree, so a clean separate commit needs staging by name and the Owner's say-so |
| B. Fix forward inside the CP1 working tree. Append a dated addendum to the CP0 records. Leave the Owner's recorded CP0 answers and verdict untouched. Verify on GitHub at the first push the Owner approves | Respects Decision 0003. History is not rewritten. The record shows both the failure and the fix. The Owner tests the fix inside the CP1 guide | CI stays red on the remote until that push. The fix is unverified on GitHub until then |
| C. Amend or rewrite the CP0 commit | Tidy history | Rewrites pushed history. Forbidden by the working rules |

## Decision

Option B.

- The defect is fixed in the smallest way in `tests/architecture/test_layers.py`, with regression tests that fail on the old logic.
- `docs/evidence/m01-cp0-foundation.md` and `docs/user-testing/m01-cp0-foundation.md` each get a dated post-acceptance addendum. The Owner's answers and verdict in the guide are not edited.
- The CI fix is reported as **unverified until a green GitHub run**. It is never described as fixed. The first push the Owner approves is the definitive check.
- Cause is labelled by evidence: what was reproduced here is CONFIRMED as a defect; that it is what failed on GitHub is INFERRED, because the log is unavailable.

## Why

Decision 0003 exists so that the pushed history holds only states the Owner has seen work. A hurried push to turn CI green would repeat the mistake it was written to prevent. The reproduction was run on this machine: with the interpreter at a system-Python layout (interpreter at the install root, no `lint-imports` beside it), the old test file failed 4 tests, and with the fix the full suite passed (866 passed, 2 skipped). Evidence: `docs/evidence/m01-cp1-providers.md`.

## Consequences

**Makes easy:** the failure and the fix are both visible in the record; nothing is rewritten.
**Makes hard:** GitHub stays red for CP0 until the Owner approves a push of the CP1 checkpoint (or of a separate fix commit, if the Owner prefers).
**Rules out:** claiming CI is fixed before a green run; editing the Owner's recorded answers; amending `0b7c922`.
**Lesson carried forward:** a green local run in a project-local virtualenv is not evidence about a system-Python CI layout. Any test that depends on where the interpreter or its scripts live must be written layout-independently, and a regression test must exercise the other layout.
**If revisited:** if the Owner wants CI green sooner, a separate fix-only commit can be made after the Owner's explicit approval, staging only `tests/architecture/test_layers.py` by name.
