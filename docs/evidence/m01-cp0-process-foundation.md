# Phase 0 — Process foundation

- **Date:** 2026-12-05
- **Branch:** `milestone/m01-brain` (created from `main`)
- **Machine:** Windows laptop, 12 GB RAM, RTX 3050 6 GB
- **Scope:** Process controls only. No feature code. Recorded in Decision Record 0001.

This is not an m01 checkpoint. It is the foundation that m01's checkpoints depend on. CP0 is m01 task 1.8.

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| `git check-ignore -v .env` | local | `.gitignore:2:.env` — the secrets file is ignored |
| `git status --short --untracked-files=all` | local | `.env` absent; 17 process files untracked, none containing secrets |
| `echo <fake Groq key payload> \| python scripts/guard.py` | local | exit 2 — blocked, "matches a Groq API key pattern" |
| `echo <.env write payload> \| python scripts/guard.py` | local | exit 2 — blocked, "holds local secrets and is gitignored" |
| `echo <.gitignore adding .kiro> \| python scripts/guard.py` | local | exit 2 — blocked, ".gitignore must not ignore .kiro" |
| `echo <write into Mellow/> \| python scripts/guard.py` | local | exit 2 — blocked, "inside a read-only reference project" |
| `echo <normal source write> \| python scripts/guard.py` | local | exit 0 — allowed |
| `echo <.env.example write> \| python scripts/guard.py` | local | exit 0 — allowed |
| `echo '' \| python scripts/guard.py` | local | exit 0 — allowed (an unparseable payload must not block the Owner) |
| `validate_spec_format m01-brain/tasks.md` | local | No format issues found |
| Dependency-graph consistency check | local | see below |

## Dependency graph verification

```
declared tasks  : 72
graph entries   : 72
dependency edges: 121
waves           : 21

Graph is valid: every task appears once, every dependency is declared and in an earlier wave.
```

The check asserted four properties: every declared task appears in the wave graph exactly once; the graph contains no task that is not declared; every `_Depends on_` reference names a declared task; and every dependency sits in a strictly earlier wave than the task that depends on it. The last property rules out cycles and forward references.

## Evaluation run

Not run. The Evaluation Harness is m01 task group 7. `tools/verify.py` (task 1.6) reports the evaluation stage as unavailable until task 7.6 wires it in, rather than reporting a pass.

## Measurements

None. No code runs yet, so there is nothing to measure. Every figure in this record is `local`.

## Property test failures

None. Property tests are m01 tasks 8.1–8.13.

## Skipped or deferred checks

| Deferred | Where it lands |
| --- | --- |
| Offline test suite | m01 task 1.5 |
| Architecture checks via import-linter | m01 task 1.5 |
| Tracked-file secret scan | m01 task 1.5 |
| `mellow-verify` single-command gate | m01 task 1.6 |
| CI on `windows-latest` | m01 task 1.7 |
| `tests-on-save` and `verify-before-stop` hooks | enabled in m01 task 1.8 |
| Evaluation harness and baselines | m01 tasks 7.1–7.6 |

## Known limitations

- No feature code exists; the project is not installable until m01 task 1.2.
- The guard is a pre-write control. It cannot detect a secret already in git history; the tracked-file scan in task 1.5 covers the working tree.
- The guard's key patterns cover eight known formats. An unrecognised credential format would pass; the fail-closed Sensitivity Gate and the tracked-file scan are the backstops.
- Two hooks are intentionally disabled, so the automatic test-on-save and verify-before-stop enforcement is not yet active.

## Verdict

**Demonstrates:** the Owner's API keys are protected from commit; the pre-write guard blocks secret writes, reference-project writes and `.kiro` tampering, and allows legitimate writes; the m01 task plan is internally consistent with a valid dependency order; the project rules are recorded where every future session loads them automatically.

**Does not demonstrate:** any Mellow capability. No provider has been called, no trace emitted, no test suite run, no evaluation scored. m01 begins at task 1.1.

Not an acceptance claim.
