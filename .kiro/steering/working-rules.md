---
inclusion: always
---

# Working rules

How work proceeds on Mellow. These rules exist to keep a 108-feature project from drifting.

## Spec hierarchy

```
.kiro/specs/mellow-platform/   parent: all 108 features, platform architecture, milestone tracker
.kiro/specs/mNN-<name>/        child: one milestone, requirements + design + tasks
```

- Every child requirement traces to a parent requirement.
- A child spec cannot introduce scope absent from the parent. New scope goes into the parent first, with a Decision Record.
- Child designs inherit the parent design and do not contradict it.
- Child specs are written one at a time, immediately before their milestone is built.

## Task rules

- A task is ready only when every task it depends on is complete. Dependencies are listed per task in the child `tasks.md`.
- A task is complete only when its code exists, its own tests are written, and those tests pass. Not when the code merely compiles.
- Tasks are implementation, integration, testing, benchmarking or verification work. A task never marks a milestone accepted.
- Work only on the task at hand. Do not implement a later task early because it seems convenient.
- If a task cannot be done as written, stop and report. Do not improvise a different design.

## Checkpoint rules

A checkpoint is a verified state that reaches GitHub only after the Owner has tested it, not merely a commit. It is valid only when all of the following have happened in order:

1. Every task in the checkpoint is complete.
2. Targeted tests for the changed code pass.
3. The full offline suite passes: unit, property, contract, integration, architecture.
4. The offline evaluation harness passes with no group below baseline.
5. The secret scan passes and the diff has been inspected for scope.
6. A journal entry is written from the real output.
7. A user test guide is written to `docs/user-testing/mNN-cpN-<slug>.md`, following `docs/user-testing/README.md`, and an evidence record to `docs/evidence/`.
8. A checkpoint report is given to the Owner: what was built, what was tested, measurements, known limitations, and the path to the guide. The work is still **uncommitted** at this point.
9. The Owner runs the guide and records answers and a verdict of Accept or Accept with notes.
10. Only then is a commit created on the milestone branch and the branch pushed.

If a step fails, the checkpoint is not reported as reached. Fix and re-run. Decision 0003 sets this order. It overrides the commit and push wording at the end of each checkpoint task in `tasks.md`.

### Running a checkpoint

The Owner drives the work with **"run up to checkpoint N"**. That means: execute every unfinished task through checkpoint N in dependency order, run the gate, produce the journal entry, evidence record and user test guide, and stop. Do **not** commit or push at that point. Never begin checkpoint N+1 without being told to.

A checkpoint has three verification layers and four statuses:

- **Logical:** tests, properties, architecture checks, evaluation.
- **Agent:** the full gate run, diff and secret scan, evidence record.
- **User:** the Owner runs the guide and records answers.

Status is **agent-verified** after step 8 (gate passed, evidence, journal entry and guide written, work **uncommitted**), **user-verified** only after the Owner's answers are recorded and the verdict is not Reject, and **committed** after the commit and push that follow the verdict. Never write the Owner's answers or verdict. Report an agent-verified checkpoint as "ready for your test", never as done.

While a checkpoint is uncommitted, the working tree holds the only copy. Never run `git clean`, `git checkout .`, `git reset --hard` or `git stash` against it.

## Branches and commits

- `main` stays stable. Milestone work happens on `milestone/mNN-<name>`.
- Checkpoint commits use `checkpoint(mNN): <what the checkpoint delivered>`.
- Merge into `main` only after the Owner accepts the milestone.
- Never force push, never rewrite shared history, never amend after a hook failure. Fix and make a new commit.
- Stage files by name. Never `git add -A` when untracked files are present.

## Scope changes

An idea that arrives during implementation follows this path and no other:

```
idea → backlog entry → impact analysis → decide (now / later / reject)
     → update parent requirements if accepted → Decision Record
     → update child spec and task graph → implement
```

No feature is added directly to code because it seemed useful mid-task.

## Honesty rules

- Report what tests show, not what the code was intended to do.
- Name skipped checks, known limitations and unverified assumptions in every checkpoint report.
- Distinguish three result kinds and never blur them: **mock** (scripted fake), **local** (real local model or real local run), **live** (real hosted provider or real external system).
- An assumption stays labelled an assumption until a real run confirms it.
- Never say a milestone is complete. Report it as ready for review and let the Owner accept.

## Session discipline

- Read the relevant steering, child requirements, child design and the task before writing code.
- Keep the journal current: one entry per working session, written from real output.
- Record a Decision Record the moment a significant choice is made, not afterwards from memory.
