# Implementation Plan

## Overview

Implementation plan for `m03-self-awareness`, the self-awareness milestone. The plan extends the existing Python Mellow Core Service without changing the single Reasoning Loop boundary. It adds build history and manifest comparison, trace-based self-explanation, evaluation weakness awareness, Mellow personality records separated from Owner records, and feedback-driven learned changes gated by the evaluation harness.

Implementation remains inside `House/house`. New runtime code belongs under `src/mellow/` (`domain/self_model/` extension, `learning/`, `features/self_awareness/`), tests under `tests/`, evaluation code under `evals/`, and evidence under `docs/evidence/`. M03 reuses the M02 Memory Store, the M01 Trace Store, and the Evaluation Harness; it adds no new runtime dependency and reads no earlier-Mellow project.

### Rules that apply to every task

- **Dependencies are binding.** A task starts only after every task named in `_Depends on:_` is complete, including its tests and validation.
- **Layer direction.** Interfaces call application services; application services use domain objects and ports; domain logic does not import concrete adapters. Only bootstrap names concrete adapters. The existing six import-linter contracts must stay kept.
- **Port-first design.** Build, evaluation-history, feedback, learned-change, and behavior-settings implementations are injected behind protocols defined before any adapter.
- **One Reasoning Loop.** Every M03 behavior — self-explanation, weakness disclosure, announcements, learned-change effects — flows through the existing Reasoning Loop and Context Assembler. No second request path is added.
- **Deterministic domain logic.** Domain code receives clocks, identifiers, scores, settings, and outcomes as inputs. It does not read the wall clock, environment, filesystem, network, or unseeded randomness directly.
- **Expected failures are typed results.** Storage, replay, evaluation, derivation, gate, and validation failures use safe typed errors. Unexpected exceptions are isolated at the existing request boundary.
- **Privacy inherits M02.** Mellow records, feedback payloads, and explanation views pass the Sensitivity Gate before persistence or hosted delivery. Private Mode suppresses personality capture. No plaintext Sensitive Data enters stores, traces, exports, or logs.
- **Capabilities from code.** The manifest remains a projection of the registry and health snapshot; M03 never hardcodes a capability list in prompts.
- **Learned changes are bounded data.** They adjust named, range-validated behavior settings only. No task adds code or prompt self-modification.
- **Property tests.** Each design property has one dedicated Hypothesis test task. The shared profile runs at least 100 examples per property and prints the failing seed or example.
- **Fictional data only.** All tests, benchmarks, scenarios, and demonstrations use generated fictional data and temporary stores. No Owner store, `.env`, credentials, or network.
- **Checkpoints are gates.** A checkpoint is complete only when its command list passes, evidence is written from real output, and the checkpoint commit is pushed. The final checkpoint reports readiness for Owner review and does not mark the milestone accepted.
- **No new dependency without a Decision Record.**

## Checkpoint Map

| Checkpoint | Tasks | Result |
| --- | --- | --- |
| CP0 | 1.1–1.6 | M03 package foundation, ports, settings, test scaffolding, architecture checks |
| CP1 | 2.1–2.6 | Build history, manifest storage, manifest diff, capability announcements, life story |
| CP2 | 3.1–3.5 | Trace-based self-explanation through the Reasoning Loop |
| CP3 | 4.1–4.4 | Evaluation history reads, weak-group awareness, uncertainty disclosure |
| CP4 | 5.1–5.5 | Mellow personality records, subject separation, Owner trait correction |
| CP5 | 6.1–6.7 | Feedback capture, bounded learned changes, evaluation gate, activation, revert |
| CP6 | 7.1–7.4 | M03 evaluation scenarios, report card groups, forced-regression checks |
| CP7 | 8.1–8.11 | All design correctness properties execute and pass |
| CP8 | 9.1 | Clean install, acceptance demonstrations, evidence, commit/push, Owner review pending |

## Tasks

### 1. Foundation types, ports, and settings (CP0)

- [ ] 1.1 Create the M03 package and test layout under the existing project: `src/mellow/learning/`, `src/mellow/features/self_awareness/`, and extensions under `src/mellow/domain/self_model/`, plus matching unit, property, integration, and fixture directories. Preserve the existing M01/M02 package boundaries and add no legacy-import package.
  - _Depends on:_ none
  - _Requirements:_ 2.1, 4.1, 5.1

- [ ] 1.2 Define shared M03 domain types and safe errors: `Build`, `ManifestJson`, `CapabilityDelta`, `ManifestDiff`, `MellowRecordDraft`, `SelfExplanation`, `WeakGroup`, `LifeStoryView`, `Feedback`, `FeedbackKind`, `LearnedChange`, `SettingKey`, `SettingValue`, change/feedback lifecycle states, and typed failure codes. Make IDs opaque, timestamps timezone-aware UTC, and error strings safe by construction.
  - _Depends on:_ 1.1
  - _Requirements:_ 1.1, 2.1, 2.3, 3.1, 4.1, 5.1, 5.3

- [ ] 1.3 Define the injected ports in `src/mellow/ports/`: `BuildStore`, `EvaluationHistoryStore`, `FeedbackStore`, `LearnedChangeStore`, and `BehaviorSettings`. Keep interfaces free of concrete SQLite, model, filesystem, and network imports. Reuse the existing Trace, Clock, Memory, Retrieval, and Tool ports unchanged.
  - _Depends on:_ 1.2
  - _Requirements:_ 1.1, 2.1, 2.3, 3.1, 5.1, 5.2, 5.5

- [ ] 1.4 Extend `bootstrap/settings.py` with typed M03 settings: build version label source, announcement enablement, self-context record budget, weak-group disclosure formatting, feedback payload bounds, derivation rule toggles, and learned-change gate policy. Validate loopback-only operation, reject unsafe values, and exclude secrets from `repr` and diagnostics.
  - _Depends on:_ 1.2, 1.3
  - _Requirements:_ 2.2, 3.2, 5.1, 5.2

- [ ] 1.5 Add M03 test scaffolding and architecture checks: shared Hypothesis profile with at least 100 examples, temporary-store fixtures extending the M02 encrypted fixtures, fictional build/manifest/feedback factories, import-layer rules for the new packages, and a tracked-file scan that rejects plaintext secret fixtures and legacy-import references.
  - _Depends on:_ 1.2, 1.4
  - _Requirements:_ 2.1, 4.3, 5.1

- [ ] 1.6 **CP0 checkpoint.** Run the offline architecture and test suite, confirm a deliberate forbidden adapter import in the new packages fails and is then removed, write `docs/evidence/m03-cp0-foundation.md` from real output, commit `checkpoint(m03): establish self-awareness foundation`, and push.
  - _Depends on:_ 1.5
  - _Requirements:_ 2.1, 4.3, 5.1

### 2. Build history, manifest comparison, and life story (CP1)

- [ ] 2.1 Implement the `BuildStore` adapter over the existing Trace Store tables: the `builds` read/write API, a versioned forward-only migration adding `manifests`, append-only semantics, and typed store errors. Startup recording must not fail the launch on store errors.
  - _Depends on:_ 1.3, 1.4
  - _Requirements:_ 2.1, 2.3

- [ ] 2.2 Implement the deterministic manifest diff in `domain/self_model/`: match entries by tool name, compare description, availability state and reason, permission category, and schema presence, and produce added/changed/removed `CapabilityDelta` values. Identical manifests produce an empty diff.
  - _Depends on:_ 1.2
  - _Requirements:_ 2.1, 2.2

- [ ] 2.3 Implement startup integration: bootstrap records the build, stores the manifest against it after every feature tool is registered, diffs against the previous build's manifest, appends one Mellow record per delta through the existing `MemoryService` (subject `mellow`, build as source), and queues the announcement for the next exchange. Empty diffs produce no records and no announcement.
  - _Depends on:_ 2.1, 2.2
  - _Requirements:_ 2.1, 2.2, 4.1

- [ ] 2.4 Implement the `life_story` view: builds, version labels, capability deltas, and evaluation scores over a requested window, assembled as safe structured data for the context, answering "how have you changed" through the normal reply path.
  - _Depends on:_ 2.3
  - _Requirements:_ 2.3, 2.4

- [ ] 2.5 Write unit and integration tests for build recording, manifest storage, diff correctness across add/change/remove/identical cases, one-record-per-delta with resolvable build sources, announcement delivery on the next exchange, empty-diff silence, and store-failure degradation.
  - _Depends on:_ 2.4
  - _Requirements:_ 2.1, 2.2, 2.3, 2.4

- [ ] 2.6 **CP1 checkpoint.** Run the build-history and diff suite against a fresh temporary store, demonstrate a fictional tool registration announcing a new ability on restart, write `docs/evidence/m03-cp1-build-history.md`, commit `checkpoint(m03): add build history and manifest diff`, and push.
  - _Depends on:_ 2.5
  - _Requirements:_ 2.1, 2.2, 2.3, 2.4

### 3. Trace-based self-explanation (CP2)

- [ ] 3.1 Implement `SelfModelService.explain`: resolve the referenced past reply (trace ID or latest session reply), replay its stored trace through the existing replay path, resolve cited memory-hit and tool-result references into safe bounded summaries through the existing stores, and build the `SelfExplanation` view. Missing traces return the typed `trace_unavailable` result; unresolvable references are marked, never dropped silently.
  - _Depends on:_ 1.3, 2.5
  - _Requirements:_ 1.1, 1.2, 1.3

- [ ] 3.2 Integrate self-explanation into the Context Assembler and the single Reasoning Loop: a "why did you say that" request places the explanation view in the context as a self-explanation section, and the model answers from it in the normal reply path. No second request path is added.
  - _Depends on:_ 3.1
  - _Requirements:_ 1.1, 1.2

- [ ] 3.3 Implement the unavailable-trace behavior: when the trace for the referenced reply is missing, the context carries the `trace_unavailable` marker and the reply states that the reason cannot be reconstructed.
  - _Depends on:_ 3.2
  - _Requirements:_ 1.3

- [ ] 3.4 Write unit and integration tests for explanation assembly (model used, tool calls with result references, memory hit references, context counts, usage totals), reference resolution, missing-trace answers, marked unresolvable references, and end-to-end scripted-model "why" answers citing memory records and tool results.
  - _Depends on:_ 3.3
  - _Requirements:_ 1.1, 1.2, 1.3

- [ ] 3.5 **CP2 checkpoint.** Run the self-explanation suite end-to-end with a scripted model and a fresh temporary store, demonstrate a "why did you say that" answer citing its trace evidence, write `docs/evidence/m03-cp2-self-explanation.md`, commit `checkpoint(m03): answer why from recorded traces`, and push.
  - _Depends on:_ 3.4
  - _Requirements:_ 1.1, 1.2, 1.3

### 4. Weakness awareness from evaluation (CP3)

- [ ] 4.1 Implement the `EvaluationHistoryStore` read path over the existing `eval_runs` data (or its harness mirror): latest run, latest per-group results with scores and targets, and runs over a window, with typed read errors that degrade to "no weakness data".
  - _Depends on:_ 1.3, 1.4
  - _Requirements:_ 3.1, 3.3

- [ ] 4.2 Implement weak-group disclosure: the Self Model computes the groups whose latest score is below their target, injects them as a structured context section, and the Reasoning Loop's system instructions state the uncertainty rule once. Requests falling in a weak group's area state the uncertainty plainly in the reply.
  - _Depends on:_ 4.1
  - _Requirements:_ 3.1, 3.2

- [ ] 4.3 Implement the "what are you weak at" answer through the normal reply path from the evaluation history, stating groups below target with scores, and stating honestly when no evaluation history exists.
  - _Depends on:_ 4.2
  - _Requirements:_ 3.3

- [ ] 4.4 Write unit and integration tests for history reads, weak-group computation against baselines, uncertainty statements in replies for weak-group requests, absence of invented scores, and degradation on read failure.
  - _Depends on:_ 4.3
  - _Requirements:_ 3.1, 3.2, 3.3

- [ ] 4.5 **CP3 checkpoint.** Run the weakness suite, demonstrate a scripted weak group producing an uncertainty statement and an honest "weak at" answer, write `docs/evidence/m03-cp3-weakness-awareness.md`, commit `checkpoint(m03): disclose weak areas from evaluation`, and push.
  - _Depends on:_ 4.4
  - _Requirements:_ 3.1, 3.2, 3.3

### 5. Mellow personality records (CP4)

- [ ] 5.1 Implement personality capture: stable self-statements from completed non-private exchanges become `self_opinion` / `self_habit` Mellow records (subject `mellow`) through the existing M02 extraction path, gated by Private Mode and the Sensitivity Gate, with the turn as source. Background capture never delays the reply.
  - _Depends on:_ 1.4, 2.5
  - _Requirements:_ 4.1

- [ ] 5.2 Implement subject separation in context: relevant `mellow`-subject records are retrieved through the existing Retrieval Service into a self-context section, and the Owner Profile projection continues to derive only from `owner`-subject records. Add tests proving neither side ever includes the other's records.
  - _Depends on:_ 5.1
  - _Requirements:_ 4.2, 4.3

- [ ] 5.3 Implement Owner trait correction: the existing memory controls (supersession, `/memory forget`) apply to `mellow`-subject records identically, and the corrected or removed trait is reflected in subsequent self-context while history is preserved.
  - _Depends on:_ 5.2
  - _Requirements:_ 4.4

- [ ] 5.4 Write unit, integration, and security tests for capture rules, private-mode suppression, sensitivity gating of self-statements, separation under arbitrary append/correct/forget sequences, trait correction application, and no personality content in traces beyond shape.
  - _Depends on:_ 5.3
  - _Requirements:_ 4.1, 4.2, 4.3, 4.4

- [ ] 5.5 **CP4 checkpoint.** Run the personality suite, demonstrate a fictional self-preference becoming a Mellow record, recalled in later context, correctable by the Owner, and never entering the Owner profile, write `docs/evidence/m03-cp4-personality.md`, commit `checkpoint(m03): add separated personality records`, and push.
  - _Depends on:_ 5.4
  - _Requirements:_ 4.1, 4.2, 4.3, 4.4

### 6. Feedback capture, learned changes, gate, and revert (CP5)

- [ ] 6.1 Implement the `FeedbackStore` adapter and feedback capture: append-only `feedback` table with versioned migration, feedback kinds (correction, rating, dismissal), turn references, bounded sensitivity-gated payloads, and an explicit Owner feedback action registered as a tool and exposed through the loopback API and Chat CLI.
  - _Depends on:_ 1.3, 1.4, 5.4
  - _Requirements:_ 5.1

- [ ] 6.2 Implement the `BehaviorSettings` port and the closed set of bounded, range-validated settings (preference values, retrieval rank weights, tool-selection rules) with a small SQLite-backed adapter. No setting value outside its validated range can be applied.
  - _Depends on:_ 6.1
  - _Requirements:_ 5.2

- [ ] 6.3 Implement deterministic derivation rules: pure domain logic maps recorded feedback to bounded setting adjustments; no model call derives changes; every derived change lists the feedback it derives from.
  - _Depends on:_ 6.2
  - _Requirements:_ 5.2, 5.3

- [ ] 6.4 Implement the evaluation gate for learned changes: a derived change set activates only after the offline Evaluation Harness runs with the change active and every Scenario group scores at or above its baseline; any failing group rejects the change set atomically, records the failing groups, and applies nothing.
  - _Depends on:_ 6.3, 4.4
  - _Requirements:_ 5.2, 5.4

- [ ] 6.5 Implement activation, logging, and revert: activation applies the setting and appends a `learned_changes` row with before, after, reason, and deriving feedback; the change is announced in the next reply context; revert restores the recorded before-value, marks the row reverted, keeps history, and is a typed no-op when already reverted.
  - _Depends on:_ 6.4
  - _Requirements:_ 5.2, 5.3, 5.5

- [ ] 6.6 Write unit, integration, and security tests for feedback validation and capture through the tool/API/CLI boundary, derivation determinism, bounded ranges, gate rejection on any failing group with nothing applied, activation logging with reasons, revert restoration, double-revert no-op, and no feedback content beyond shape in traces.
  - _Depends on:_ 6.5
  - _Requirements:_ 5.1, 5.2, 5.3, 5.4, 5.5

- [ ] 6.7 **CP5 checkpoint.** Run the learning suite end-to-end: record fictional feedback, derive a change, show gate rejection under a forced failing group, then activation under passing groups, then revert restoring the previous behavior, write `docs/evidence/m03-cp5-feedback-learning.md`, commit `checkpoint(m03): add gated feedback learning`, and push.
  - _Depends on:_ 6.6
  - _Requirements:_ 5.1, 5.2, 5.3, 5.4, 5.5

### 7. Evaluation scenarios and report card integration (CP6)

- [ ] 7.1 Add fictional M03 evaluation scenarios for self-explanation citation, unavailable-trace honesty, capability arrival announcements, weak-group disclosure, personality separation, feedback capture, gate rejection of score-lowering changes, and revert restoration. Keep the harness unable to access Owner data.
  - _Depends on:_ 3.5, 4.5, 5.5, 6.7
  - _Requirements:_ 1.1, 1.3, 2.2, 3.2, 3.3, 4.2, 4.3, 5.1, 5.4, 5.5

- [ ] 7.2 Extend the Evaluation Harness report card with the M03 groups (`self_explanation`, `capability_arrival`, `weakness_disclosure`, `personality_separation`, `feedback_learning`), baseline entries, and regression gating, following the existing M02 group integration pattern.
  - _Depends on:_ 7.1
  - _Requirements:_ 3.1, 5.4

- [ ] 7.3 Write evaluation integration tests including a forced-regression check that a score-lowering learned change fails the gate with the failing group identified, and that report-card persistence contains no plaintext personality, feedback, or explanation content.
  - _Depends on:_ 7.2
  - _Requirements:_ 5.4, 3.1

- [ ] 7.4 **CP6 checkpoint.** Run the full M03 evaluation harness with the new groups passing and forced-regression checks failing as expected, write `docs/evidence/m03-cp6-evaluation.md` with the report card, commit `checkpoint(m03): integrate self-awareness evaluation scenarios`, and push.
  - _Depends on:_ 7.3
  - _Requirements:_ 3.1, 3.2, 5.4

### 8. Property-based correctness verification (CP7)

- [ ] 8.1 Write the Hypothesis test for **Design Property 1: Manifest diff is exact**. Generate previous/current manifest pairs and assert the diff lists exactly the added, changed, and removed entries, with identical manifests producing an empty diff.
  - _Depends on:_ 2.5
  - _Requirements:_ 2.1, 2.2

- [ ] 8.2 Write the Hypothesis test for **Design Property 2: Every capability delta becomes exactly one sourced Mellow record**. Generate diffs and assert one `mellow`-subject record per delta with a resolvable build source, and none for empty diffs.
  - _Depends on:_ 2.5
  - _Requirements:_ 2.2, 4.1

- [ ] 8.3 Write the Hypothesis test for **Design Property 3: Life story is faithful to stored history**. Generate build/manifest/eval sequences and windows and assert the view contains exactly the in-window builds, deltas, and scores.
  - _Depends on:_ 2.5
  - _Requirements:_ 2.3, 2.4

- [ ] 8.4 Write the Hypothesis test for **Design Property 4: Self-explanation cites only recorded evidence**. Generate stored traces and references and assert explanation views contain only trace- and store-resolvable identifiers, and missing traces yield the `trace_unavailable` marker.
  - _Depends on:_ 3.4
  - _Requirements:_ 1.1, 1.2, 1.3

- [ ] 8.5 Write the Hypothesis test for **Design Property 5: Weak-group disclosure matches evaluation history**. Generate evaluation histories and assert the weak-group set equals the below-target groups and weak-area requests always include the uncertainty statement.
  - _Depends on:_ 4.4
  - _Requirements:_ 3.1, 3.2, 3.3

- [ ] 8.6 Write the Hypothesis test for **Design Property 6: Mellow and Owner records never mix**. Generate mixed-subject store states and retrievals and assert Owner projections use only `owner` records and self-context uses only `mellow` records under any operation sequence.
  - _Depends on:_ 5.4
  - _Requirements:_ 4.2, 4.3

- [ ] 8.7 Write the Hypothesis test for **Design Property 7: Owner trait correction applies**. Generate Mellow records with Owner corrections/removals and assert subsequent self-context reflects the change while history is preserved.
  - _Depends on:_ 5.4
  - _Requirements:_ 4.4, 4.1

- [ ] 8.8 Write the Hypothesis test for **Design Property 8: Feedback is recorded with context and never lost**. Generate feedback actions and assert exactly one row per action with a resolvable turn reference, and that derived changes list their feedback.
  - _Depends on:_ 6.6
  - _Requirements:_ 5.1, 5.3

- [ ] 8.9 Write the Hypothesis test for **Design Property 9: Score-lowering learned changes are rejected**. Generate change sets and evaluation runs with failing groups and assert atomic rejection with nothing applied and the failing groups recorded.
  - _Depends on:_ 6.6
  - _Requirements:_ 5.2, 5.4

- [ ] 8.10 Write the Hypothesis test for **Design Property 10: Revert restores the previous behavior**. Generate active learned changes and assert revert restores exactly the before-value, marks the row reverted, and leaves other changes and feedback history unchanged.
  - _Depends on:_ 6.6
  - _Requirements:_ 5.5, 5.3

- [ ] 8.11 **CP7 checkpoint.** Run all 10 M03 correctness properties with at least 100 examples each, record any discovered seed and repair evidence, write `docs/evidence/m03-cp7-properties.md`, commit `checkpoint(m03): verify self-awareness correctness properties`, and push.
  - _Depends on:_ 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 8.9, 8.10
  - _Requirements:_ 1.1, 1.2, 1.3, 2.1, 2.2, 2.3, 2.4, 3.1, 3.2, 3.3, 4.1, 4.2, 4.3, 4.4, 5.1, 5.2, 5.3, 5.4, 5.5

### 9. Final M03 verification and Owner review gate (CP8)

- [ ] 9.1 **CP8 final M03 checkpoint.** Run a clean non-editable install from a clean checkout with no credentials or network dependency; run architecture checks, the full offline suite, all 10 properties, and the Evaluation Harness including the M03 groups. Execute the acceptance demonstrations: add a fictional tool and hear the new ability announced on restart; ask why he said something and get an answer from that reply's trace; ask about a trace-less reply and hear the honest limit; ask what he is weak at and get the evaluation-based answer; store a fictional self-preference, recall it, and keep it out of the Owner profile; correct a trait and see it apply; give feedback and show a score-lowering change rejected, a passing change activated with a logged reason, and revert restoring the previous behavior. Write `docs/evidence/m03-acceptance.md` with commands, outputs, skipped checks, and known limitations; update verified capability documentation; commit `checkpoint(m03): verify self-awareness milestone`; push; and report **Owner review pending** without marking M03 accepted.
  - _Depends on:_ 7.4, 8.11
  - _Requirements:_ 1.1, 1.2, 1.3, 2.1, 2.2, 2.3, 2.4, 3.1, 3.2, 3.3, 4.1, 4.2, 4.3, 4.4, 5.1, 5.2, 5.3, 5.4, 5.5

## Requirement-to-Task Map

| Requirement | Covered by tasks |
| --- | --- |
| 1. Explains himself | 1.2–1.3, 3.1–3.5, 7.1, 8.4, 9.1 |
| 2. Feature arrival and life story | 1.2–1.4, 2.1–2.6, 7.1, 8.1, 8.2, 8.3, 9.1 |
| 3. Knows his weaknesses | 1.3–1.4, 4.1–4.5, 7.1–7.4, 8.5, 9.1 |
| 4. His own personality | 1.2, 2.3, 5.1–5.5, 7.1, 8.2, 8.6, 8.7, 9.1 |
| 5. Self-learning | 1.2–1.5, 6.1–6.7, 7.1–7.3, 8.8, 8.9, 8.10, 9.1 |

## Notes

- All checkboxes are intentionally unchecked. Tasks marked as checkpoints are implementation gates, not Owner acceptance.
- This plan reuses the M02 Memory Store, the M01 Trace Store tables (`builds`, `eval_runs`), and the Evaluation Harness; it adds `manifests`, `feedback`, and `learned_changes` tables only, each through a versioned forward-only migration.
- Learned changes are bounded data-level adjustments to named settings. No task adds code, prompt, or configuration self-modification.
- The Companion Character reaction to capability changes (parent design's `ghost` node) belongs to m05+ and is deliberately absent here; M03 announces through the existing Chat terminal only.
- The final checkpoint reports **Owner review pending**. Owner acceptance is outside this implementation task list.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2"] },
    { "id": 2, "tasks": ["1.3", "2.2"] },
    { "id": 3, "tasks": ["1.4"] },
    { "id": 4, "tasks": ["1.5", "2.1", "4.1"] },
    { "id": 5, "tasks": ["1.6", "2.3", "4.2"] },
    { "id": 6, "tasks": ["2.4", "4.3"] },
    { "id": 7, "tasks": ["2.5", "4.4"] },
    { "id": 8, "tasks": ["2.6", "3.1", "4.5", "5.1", "8.1", "8.2", "8.3", "8.5"] },
    { "id": 9, "tasks": ["3.2", "5.2"] },
    { "id": 10, "tasks": ["3.3", "5.3"] },
    { "id": 11, "tasks": ["3.4", "5.4"] },
    { "id": 12, "tasks": ["3.5", "5.5", "6.1", "8.4", "8.6", "8.7"] },
    { "id": 13, "tasks": ["6.2"] },
    { "id": 14, "tasks": ["6.3"] },
    { "id": 15, "tasks": ["6.4"] },
    { "id": 16, "tasks": ["6.5"] },
    { "id": 17, "tasks": ["6.6"] },
    { "id": 18, "tasks": ["6.7", "8.8", "8.9", "8.10"] },
    { "id": 19, "tasks": ["7.1", "8.11"] },
    { "id": 20, "tasks": ["7.2"] },
    { "id": 21, "tasks": ["7.3"] },
    { "id": 22, "tasks": ["7.4"] },
    { "id": 23, "tasks": ["9.1"] }
  ]
}
```
