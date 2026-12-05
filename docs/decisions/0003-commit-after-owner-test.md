# 0003: A checkpoint is committed and pushed only after the Owner has tested it
- **Date:** 2026-12-05
- **Status:** accepted
- **Scope:** platform
- **Requirements touched:** parent 3.2, 3.3, 24, 26
## Context
Decision 0002 made the user test guide part of every checkpoint, but kept the order "gate passes, commit, push, then write the guide". Under that order a checkpoint is already on GitHub before the Owner has run it, so a defect the Owner finds afterwards sits in the pushed history. The Owner decided that the commit should record a state the Owner has actually seen working.
This rule was first applied to checkpoint CP0 (m01 task 1.8), whose task text still ends with "Commit ... and push".
## Options considered
| Option | Pros | Cons |
| --- | --- | --- |
| A. Commit and push after the agent gate, test afterwards (Decision 0002) | Every agent-verified state is saved remotely at once | Untested work reaches GitHub; a rejected checkpoint leaves a commit that must be fixed forward |
| B. Commit and push only after the agent gate passes and the Owner accepts | Pushed history holds only states the Owner has seen work | Verified work stays uncommitted for a while and is at risk of local loss |
## Decision
Option B. A checkpoint is committed and pushed only when both of these have happened:
1. The agent gate has passed, and the evidence record, journal entry and user test guide are written.
2. The Owner has run the guide and recorded a verdict of Accept or Accept with notes.
A checkpoint therefore moves through four states:
| State | Meaning |
| --- | --- |
| In progress | Tasks are still being built |
| Agent-verified | Gate passed, evidence, journal entry and guide written. **Uncommitted.** |
| User-verified | The Owner's answers are recorded and the verdict is not Reject. Still uncommitted |
| Committed | The checkpoint is committed on the milestone branch and pushed, after the verdict |
A Reject verdict returns the checkpoint to in progress: fix, re-run the gate, update the guide, retest.
This supersedes:
- the commit and push wording at the end of every checkpoint task in `m01-brain/tasks.md`;
- steps 7 and 8 of the checkpoint list in `.kiro/steering/working-rules.md` (rewritten by this decision so the commit and push come after the Owner's test);
- the statement in Decision 0002 that the commit and push come before the guide.
The task texts in `tasks.md` are intentionally not edited. The task tool uses the task text as the task identifier, so editing it would orphan the task. Where a checkpoint task says "Commit ... and push", this decision overrides it.
## Why
The Owner's rule is that nothing counts as complete until the Owner accepts it. Pushing before the Owner tests contradicts that. Committing afterwards keeps the remote history free of checkpoints the Owner has not seen.
## Consequences
**Makes easy:** the pushed history is a list of states the Owner accepted. A rejected checkpoint never reaches GitHub.
**Makes hard:** the work of an agent-verified checkpoint lives only in the working tree until the Owner tests it. Nothing backs it up remotely in that period. While a checkpoint waits for the Owner, nobody may run `git clean`, `git checkout .`, `git reset --hard` or `git stash` against that tree, and the Owner must not delete the untracked files.
**Rules out:** committing, pushing or staging a checkpoint before the Owner's verdict. The agent does not begin the next checkpoint while the previous one is uncommitted unless the Owner says so.
**If revisited:** if the loss risk proves real, a private WIP branch could be pushed for backup. That would need its own Decision Record, since it would put untested work on the remote.
