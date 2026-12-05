# Engineering journal

One entry per working session, appended by hand from **real output**. Never generated, never estimated, never written from memory after the fact.

The journal is the project's development record: what was attempted, what the tests actually said, what broke, what was decided and why. It is the source for checkpoint reports, the README's verified-capability list, and any later explanation of how Mellow was built.

## Rules

- Write the entry at the end of the session, before the checkpoint commit.
- Copy numbers from real command output. No approximations, no "about", no filled-in expectations.
- Record failures as prominently as successes, including property-test counterexamples and their seeds.
- Label every result **mock**, **local** or **live**.
- Name skipped checks and known limitations.
- Reference the commit the session produced.

## Entry format

```markdown
## <date> — <checkpoint or spec/task> — <short title>

**Session goal:** one line.

**Tasks attempted:** task ids from the child spec.

**What was built:** files added or changed, and what each does. Mention anything deliberately not built.

**Tests run:** exact commands and real results.
| Command | Result |
| --- | --- |
| `...` | `N passed, M skipped` |

**Evaluation:** report-card figures if the harness ran, or "not run" and why.

**Bugs found:** what broke, how it was found (property test, example test, architecture check, hook, manual), the seed and counterexample for property failures, and the fix.

**Decisions:** any choice made, with a link to its Decision Record.

**Assumptions still unverified:** anything labelled assumption that a live run has not confirmed.

**Known limitations:** carried into the checkpoint report.

**Commit:** `<sha>` on `<branch>`. Pushed: yes/no.
```

## Entries

Append new entries below, newest last.

## 2026-12-05 — Phase 0, process foundation — Establish evidence-gated process before feature code

**Session goal:** Put the process controls in place that keep a 108-feature project from drifting, before any m01 feature code is written.

**Tasks attempted:** None from `m01-brain/tasks.md`. This session is Phase 0, the process foundation, recorded in Decision Record 0001.

**What was built:**

- `.gitignore` — protects `.env`, all local data stores, backups, trace output, evaluation runs, and scratch files. Written first, because four real API keys were sitting untracked in `.env`.
- `.env.example` — documents all variables with empty values. Renamed the local-model variable from the reference project's `LMSTUDIO_BASE_URL` to `LOCAL_BASE_URL`, since the Owner runs Bionic rather than LM Studio and the adapter only needs an OpenAI-compatible `/v1` endpoint.
- Seven steering files in `.kiro/steering/`: `product.md` (identity, constraints, claims policy, anti-gamification), `architecture.md` (layers, one-way dependency rule, one-reasoning-path rule, capabilities-from-code rule), `testing-and-security.md` (eight verification layers, secret controls, release blockers), `privacy-and-data.md` (sensitive data, append-only memory, provenance-based forgetting, permission before action), `trace-and-evaluation.md` (trace rules, evaluation as a build gate, report-card format), `working-rules.md` (spec hierarchy, task and checkpoint rules, scope-change path, honesty rules), and `claims-and-limitations.md` (`inclusion: auto`, loaded on demand when writing any claim).
- `docs/journal/`, `docs/decisions/`, `docs/evidence/` with formats and rules for each.
- `docs/decisions/0001-process-foundation.md` — the decision to complete this phase before feature code, with the three reference-project failure modes each mapped to a specific control.
- `scripts/guard.py` — pre-write guard blocking `.env` writes, eight API-key and private-key patterns, `.gitignore` edits that would ignore `.kiro`, and any write into the read-only reference projects.
- Three hooks in `.kiro/hooks/`: `guard-secrets-and-kiro` (PreToolUse, **enabled now**), `tests-on-save` and `verify-before-stop` (both **disabled** until their commands exist; m01 task 1.8 enables them).
- Rewrote `.kiro/specs/m01-brain/tasks.md`: 72 tasks across 9 checkpoints, each with an explicit `_Depends on_` line, exact verification commands, and 9 dedicated checkpoint tasks that are the only ones permitted to commit and push.

**Tests run:**

| Command | Kind | Result |
| --- | --- | --- |
| `git check-ignore -v .env` | local | `.gitignore:2:.env` — ignored |
| `git status --short --untracked-files=all` | local | `.env` absent from output |
| `scripts/guard.py` × 7 cases | local | 4 blocks (fake Groq key, `.env` write, `.gitignore` hiding `.kiro`, reference-project write), 3 allows (normal source, `.env.example`, empty stdin) — all exit codes as expected |
| `validate_spec_format` on `m01-brain/tasks.md` | local | No format issues found |
| Dependency-graph consistency check | local | 72 declared tasks, 72 graph entries, 121 dependency edges, 21 waves; every task appears exactly once, every dependency is declared and sits in an earlier wave |

**Evaluation:** Not run. The Evaluation Harness is built in m01 task group 7; `tools/verify.py` (task 1.6) reports the eval stage as unavailable until then rather than passing silently.

**Bugs found:** None in the controls. One pre-existing risk was found and closed: `.env` with four live API keys had no `.gitignore` protecting it, so any `git add -A` would have committed it. Fixed before anything else in this session.

**Decisions:** `0001-process-foundation` — adopt an evidence-gated process foundation before feature code. Chose per-task dependencies over the reference project's coarser wave-only graph, because m01's true dependencies cross group boundaries (the trace schema is required by the provider, tool and reasoning layers alike).

**Assumptions still unverified:**

- Bionic exposes an OpenAI-compatible `/v1/chat/completions` endpoint at the configured port. m01 task 9.2 probes it and records the observed interface.
- The free hosted tiers support native tool calling well enough for the one-reasoning-path design. m01 tasks 9.1–9.4 measure this and pick the brain model from the evidence (open decision O4).
- No hosted-provider behaviour has been measured yet. Every figure in this session is `local`.

**Known limitations:**

- No feature code exists. The project is not installable yet; `pyproject.toml` is m01 task 1.2.
- Two of the three hooks are disabled by design until their commands exist.
- The guard is a pre-write control, not a history scanner. The tracked-file secret scan is m01 task 1.5.

**Commit:** see `docs/evidence/m01-cp0-process-foundation.md`. Branch `milestone/m01-brain`.
