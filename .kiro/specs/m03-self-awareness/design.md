# Design Document

## Overview

M03 extends Mellow's Self Model into a self-aware Self Model and adds a Learning Engine. Mellow can explain a past reply from its recorded trace, notice his own capability changes between builds, keep his build/evaluation life story, hold personality records separate from the Owner's records, state uncertainty where evaluation scores are weak, and adjust bounded behavior settings from Owner feedback — with every learned change gated by the existing evaluation harness and reversible by the Owner.

The design inherits the parent platform design (`mellow-platform/design.md`) and the m01/m02 status quo without contradicting either. It reuses what already exists:

- The Trace Store (`traces`, `trace_events`) and its shape-only event schema (Decision 0007) as the evidence for self-explanation.
- The m01 Self Model manifest (`src/mellow/domain/self_model/manifest.py`), projected from the tool registry and a health snapshot.
- The existing SQLite Trace Store tables `builds` and `eval_runs` (created in m01 CP2, still without an API) as the home of build history and evaluation history.
- The M02 Memory Store, `MemoryService`, `MemoryRecord` subject keys, `MemoryVersion`, `MemorySource`, retrieval, sensitivity gate, and private mode as the storage substrate for Mellow records and feedback context.
- The Evaluation Harness runner, models, report, and gate (`src/mellow/evals/harness/`) as the rejection gate for learned changes.
- The single Reasoning Loop and Context Assembler as the only request path.

M03 adds no second reasoning path, no hosted dependency, no new runtime dependency (a Decision Record is required first), and no UI beyond the existing Chat terminal.

## Key decisions

| Decision | Choice | Reason |
| --- | --- | --- |
| Self-explanation evidence | Stored trace + memory record citations assembled by a domain service | The trace already records the shape (context counts, tool calls, model, usage); memory hits and tool results are addressable by ID; no conversation text is needed to answer "why" |
| Self-explanation reply path | The existing Reasoning Loop with a self-explanation context section | One reasoning path is a platform rule; a special-purpose answer path would violate it |
| Build history home | The existing `builds` and `manifests` tables in the Trace Store, given their API in M03 | They were created for exactly this in m01; a second store would duplicate schema and migration work |
| Evaluation history source | The Evaluation Harness's stored runs, mirrored into the existing `eval_runs` table | The harness already scores every group; the Self Model reads, never recomputes |
| Mellow records | M02 `MemoryRecord` with subject `mellow` and the existing versioning, forgetting, and sensitivity machinery | Parent Requirement 23.3 asks for separation, which the subject key already provides; a new store would duplicate privacy and control behavior |
| Weakness awareness | Deterministic lookup of the latest score per Scenario group against the group target, injected into reply context | The loop states uncertainty from data, not from a model's self-assessment |
| Feedback storage | New `feedback` and `learned_changes` tables in the M03 module, owned by the Learning Engine | Matches the parent core schema exactly; feedback is not a Memory Record (it is an Owner action on a turn) and needs its own lifecycle |
| Learned changes | Bounded, typed adjustments to explicit, named behavior settings (preference values, retrieval ranking weights, tool-selection rules), never code or prompt self-modification | The parent allows "adjust preferences, retrieval ranking, and Tool selection"; a bounded settings model is auditable, diffable, and revertible |
| Rejection gate | Run the existing offline Evaluation Harness before a learned change activates; reject on any group below baseline | Parent Requirement 24.4 says the Build Pipeline rejects it; the harness is the pipeline's existing measure |
| Revert | Restore the previous setting value from the `learned_changes` row and mark the change reverted | Parent Requirement 24.5; append-oriented: revert adds state, never rewrites history |
| Personality capture | Extraction of stable self-statements into Mellow records, gated by private mode and the sensitivity gate | Reuses the M02 extraction path and its privacy rules |

## Architecture

```mermaid
flowchart LR
    subgraph existing
        LOOP[Single Reasoning Loop]
        CTX[Context Assembler]
        TRACE[(Trace Store)]
        MEM[(Memory Store)]
        EVALH[Evaluation Harness]
        REG[Tool Registry]
    end
    SM[Self Model service]
    LE[Learning Engine]
    subgraph M03 tables
        BUILDS[(builds, manifests)]
        EVALS[(eval_runs)]
        FB[(feedback)]
        LC[(learned_changes)]
    end

    REG --> MANIFEST[Capability Manifest]
    MANIFEST --> SM
    BUILDS --> SM
    EVALS --> SM
    SM -->|weakness + self context| CTX
    SM -->|announcements| LOOP
    TRACE -->|replayed trace| SM
    MEM -->|mellow records / citations| SM
    LOOP -->|feedback actions| LE
    LE --> FB
    LE --> LC
    LE -->|bounded settings| CTX
    LE -->|gate check| EVALH
```

### Request flow (unchanged where not named)

1. The Interface API authenticates the request and gives it to the existing Reasoning Loop. Nothing changes at this boundary.
2. The Context Assembler loads its existing sections plus two new ones: the self-awareness section (current build label, capability deltas already announced, current weak groups with targets) and relevant Mellow records, retrieved through the existing Retrieval Service subject-filtered to `mellow`.
3. For a "why did you say that" request, the Self Model service resolves the referenced past reply (by trace ID or by the most recent reply in the session), replays its stored trace, resolves the memory hits and tool results it cites, and places the reconstructed evidence in the context as a self-explanation section. The model answers from that evidence in the same single loop.
4. If no trace exists for the referenced reply, the context carries an explicit `trace_unavailable` marker and the reply must state that the reason cannot be reconstructed.
5. Replies stream normally through the existing Sensitivity Gate and Provider Layer.

### Startup flow (new)

1. Bootstrap records the current build (version label, commit, built-at) in `builds`.
2. The manifest is generated after every feature tool is registered (the M02 CP11 ordering) and stored against the build in `manifests`.
3. The Self Model compares this manifest with the previous build's stored manifest, producing added / changed / removed entries.
4. Each delta is stored as a Mellow Memory Record ("I gained the ability to …", "I can no longer …") through the existing `MemoryService`, and the announcement is queued so the Reasoning Loop tells the Owner at the next exchange.
5. The latest evaluation run per Scenario group is read into the Self Model's weakness view.

## Components and interfaces

### Self Model service (`src/mellow/domain/self_model/`)

- `SelfModelService`: the M03 extension of the m01 manifest module. Pure coordination over injected ports; no clock, store, or registry access of its own.
  - `record_build(build, manifest) -> Result[BuildRecorded, SelfModelError]` — append the build and its manifest.
  - `diff_manifests(previous, current) -> ManifestDiff` — deterministic diff of capability entries (added, changed, removed; matched by tool name, compared on description, schema presence, availability, and permission category).
  - `mellow_records_for_diff(diff) -> list[MellowRecordDraft]` — one draft per delta, to be appended through `MemoryService` with subject `mellow`.
  - `life_story(period) -> Result[LifeStoryView, SelfModelError]` — builds, capability changes, and evaluation scores over a time window, as safe structured data for the context.
  - `weak_groups() -> list[WeakGroup]` — Scenario groups whose latest score is below their target.
  - `explain(trace_id) -> Result[SelfExplanation, SelfModelError]` — replay the trace, resolve cited memory hits and tool results, and build the explanation view.
- `LifeStoryView`, `WeakGroup`, `SelfExplanation`, `ManifestDiff`: immutable frozen dataclasses with safe fields only (identifiers, counts, scores, timestamps, bounded summaries; no conversation text, no secrets).

### Learning Engine (`src/mellow/learning/`)

- `LearningEngine`: coordinates feedback capture, learned-change derivation, gating, activation, logging, and revert.
  - `record_feedback(feedback) -> Result[FeedbackId, LearningError]` — store a correction, rating, or dismissal with its turn context reference.
  - `derive_changes(feedback_id) -> Result[list[LearnedChange], LearningError]` — bounded adjustments derived from recorded feedback; deterministic given the feedback history.
  - `gate_changes(changes, evaluation_run) -> Result[list[ApprovedChange], RejectedChanges]` — apply the evaluation gate: a change set is rejected if any Scenario group score is below its baseline with the change active.
  - `activate(changes) -> Result[ActiveChange, LearningError]` — apply the setting values, record `before`/`after`/`reason` in `learned_changes`.
  - `revert(change_id) -> Result[RevertedChange, LearningError]` — restore the previous value, mark the row `reverted`, keep history.
- Bounded adjustment kinds (closed set, extendable only by spec change): `preference_value`, `retrieval_rank_weight`, `tool_selection_rule`. Each is a typed value with a bounded range validated at construction.

### Ports

```python
class BuildStore(Protocol):
    """Append and read builds and their manifests."""
    def append_build(self, build: Build, manifest: ManifestJson) -> Result[BuildId, StoreError]: ...
    def latest_build(self) -> Result[Build | None, StoreError]: ...
    def manifest_for(self, build_id: BuildId) -> Result[ManifestJson | None, StoreError]: ...
    def builds_since(self, since: datetime) -> Result[Sequence[Build], StoreError]: ...

class EvaluationHistoryStore(Protocol):
    """Read-only view over stored evaluation runs (mirrors evals/runs)."""
    def latest_run(self) -> Result[EvaluationRunSummary | None, StoreError]: ...
    def latest_group_results(self) -> Result[Sequence[GroupResult], StoreError]: ...
    def runs_since(self, since: datetime) -> Result[Sequence[EvaluationRunSummary], StoreError]: ...

class FeedbackStore(Protocol):
    def append(self, feedback: Feedback) -> Result[FeedbackId, StoreError]: ...
    def get(self, feedback_id: FeedbackId) -> Result[Feedback | None, StoreError]: ...
    def for_turn(self, turn_ref: TurnRef) -> Result[Sequence[Feedback], StoreError]: ...

class LearnedChangeStore(Protocol):
    def append(self, change: LearnedChange) -> Result[ChangeId, StoreError]: ...
    def active(self) -> Result[Sequence[LearnedChange], StoreError]: ...
    def mark_reverted(self, change_id: ChangeId) -> Result[LearnedChange, StoreError]: ...
    def history(self) -> Result[Sequence[LearnedChange], StoreError]: ...

class BehaviorSettings(Protocol):
    """The bounded, named settings a learned change may adjust."""
    def current(self, key: SettingKey) -> Result[SettingValue, SettingsError]: ...
    def apply(self, key: SettingKey, value: SettingValue) -> Result[SettingValue, SettingsError]: ...  # returns previous value
```

The existing `TraceSink`, `Clock`, `MemoryStore`/`MemoryService`, `RetrievalService`, tool registry, and chat-model ports remain injected and unchanged. No M03 domain package imports a concrete adapter; only bootstrap names adapters (existing import-linter Rules 2 and 3 keep this).

## Data models

All timestamps are timezone-aware UTC. All IDs are opaque. All payloads are safe by construction (identifiers, codes, counts, scores, bounded text). Content-bearing fields follow M02 rules: the sensitivity gate runs before persistence, private mode suppresses capture, and no plaintext Sensitive Data is stored.

- `Build`: build ID, version label, commit hash, built-at timestamp. Stored in the existing `builds` table (API added in M03).
- `ManifestJson`: the stored manifest for one build (`manifests` table, new in M03).
- `CapabilityDelta`: direction (`added`, `changed`, `removed`), tool name, previous and current entry summaries.
- `MellowRecordDraft`: subject `mellow`, record kind (`self_fact`, `self_episode`, `self_opinion`, `self_habit`), content, source (build ID or turn reference).
- `SelfExplanation`: trace ID, model used, tool calls with result references, memory hit references, context counts, usage totals, and a `trace_unavailable` flag.
- `WeakGroup`: group name, latest score, target score, run ID, built-at.
- `LifeStoryView`: builds (version, commit, built-at), capability deltas, and evaluation scores in the requested window.
- `Feedback`: feedback ID, turn reference (session ID + turn sequence or trace ID), kind (`correction`, `rating`, `dismissal`), payload (bounded, sensitivity-gated), created-at.
- `LearnedChange`: change ID, target setting key, before value, after value, reason (bounded, safe), deriving feedback IDs, state (`active`, `reverted`), created-at, reverted-at.
- `SettingKey` / `SettingValue`: the closed set of adjustable behavior settings with validated ranges.

New tables (matching the parent core schema):

| Table | Key columns | Notes |
| --- | --- | --- |
| `manifests` | build_id, manifest_json | one row per build |
| `feedback` | id, turn_ref, kind, payload, at | append-only |
| `learned_changes` | id, target, before, after, reason, state (active, reverted), feedback_ids, at, reverted_at | append-oriented; revert adds state |

`builds` and `eval_runs` already exist in the SQLite Trace Store from m01 CP2; M03 adds their read/write API and no new tables for them. Migrations are versioned, forward-only, and preserve all rows (parent Property 12).

## Self-explanation

The trace records shape, not words (Decision 0007). That is sufficient for a truthful "why" answer:

- which model answered, through which provider, with fallback or not;
- how many context messages and tokens were offered, how many tools were offered;
- which tools were invoked, with their validated arguments and result codes;
- which memory records were retrieved (hit references and counts);
- latency, usage, finish reason.

The Self Model service resolves the memory-hit and tool-result references into safe bounded summaries through the existing stores. The explanation view is data for the model; the model words the answer in the normal reply. Where the trace is missing or the store cannot resolve a reference, the explanation view marks it so rather than guessing, and the reply must state the limit (Requirement 1.3). The turn store from M02 supplies the words of the referenced exchange when available and not sensitive; the trace alone never provides them.

## Manifest comparison and life story

On startup the current manifest is stored against the recorded build and compared with the previous build's stored manifest. The diff is deterministic: entries are matched by tool name and compared field-by-field (description, availability state and reason, permission category, schema presence). Identical manifests produce an empty diff and no records or announcements. Every diff entry becomes:

1. a Mellow Memory Record (subject `mellow`) with the build as its source, so "how have you changed" is answered from retrieval over his own records plus the structured history; and
2. a startup announcement the Reasoning Loop delivers at the next exchange ("I can now …", "I can no longer …").

The life story view combines the structured history (`builds`, `manifests`, `eval_runs`) with Mellow records for narrative answers to "how have you changed over the last month".

## Weakness awareness

The Self Model reads the latest evaluation run and each Scenario group's score against its target from the harness baselines. Weak groups are injected into the context as a structured section. The Reasoning Loop's system instructions state the rule once: when the request falls in a weak group's area, say the uncertainty plainly. "What are you weak at" is answered from the same view in the normal reply path. Scores are never invented: no evaluation history means the answer says so.

## Personality records

Mellow records are ordinary M02 Memory Records with subject `mellow`. Separation (Requirement 4.3) is enforced by the subject key: the Owner profile projection reads only `owner`-subject records (existing M02 behavior), and Mellow self-context retrieval filters to `mellow`-subject records. Capture follows the M02 extraction path: stable self-statements ("I prefer …", "I always …") become `self_opinion` / `self_habit` records in a background job, gated by private mode and the sensitivity gate, with the turn as source. Relevant records are included in reply context through the existing retrieval service. The Owner corrects or removes a trait through the existing memory controls (`/memory forget`, supersession), which apply to `mellow`-subject records identically (Requirement 4.4); no new control path is added.

## Learning from feedback

1. **Capture.** The Owner gives feedback on a past response or suggestion — through an explicit CLI/API action registered as a tool (correction text, rating, dismissal) referencing the turn. The Learning Engine stores it with its context reference. Feedback content passes the sensitivity gate before persistence; private mode suppresses nothing here because feedback is an explicit Owner command, but sensitive payloads are redacted per the same rules.
2. **Derive.** Deterministic rules map feedback kinds to bounded setting adjustments (for example, a dismissal of tool-verbose replies lowers the tool-detail preference within its validated range). No model call derives changes; derivation is pure domain logic over the feedback history.
3. **Gate.** A derived change activates only after the offline Evaluation Harness runs with the change active and every group scores at or above its baseline. Any group below baseline rejects the change set (Requirement 5.4); the rejection is recorded with the failing groups.
4. **Activate and log.** Activation applies the setting and appends a `learned_changes` row with before, after, reason, and deriving feedback (Requirement 5.3). The change is announced in the next reply context.
5. **Revert.** The Owner reverts a learned change by ID or reverts the latest; the previous value is restored, the row is marked `reverted`, and history is kept (Requirement 5.5).

## Error handling

- Build recording or manifest-store failures degrade to the m01 behavior (manifest still generated, no life story update) and emit a typed health event; startup never fails because the Self Model cannot record history.
- Trace replay failures or missing traces return a typed `trace_unavailable` result; the reply states the limit instead of guessing.
- Unresolvable memory-hit or tool-result references are marked in the explanation view, never dropped silently.
- Evaluation-history read failures degrade to "no weakness data"; the loop then states no uncertainty claim rather than an invented one.
- Feedback validation failures return typed errors; invalid payloads never persist partially.
- Gate failures reject the change set atomically: no setting is applied when any group fails.
- Revert of an already-reverted change is a typed no-op error, not a double-apply.
- All error messages are safe by construction: no SQL, paths, secrets, or raw payloads.

## Testing strategy

- **Unit tests:** manifest diff (add/change/remove/identical), mellow record drafts, life-story windows, weak-group lookup, explanation view assembly, feedback validation, derivation rules, gate decisions, activation and revert state machines, bounded setting ranges.
- **Property tests:** one Hypothesis test per design property below, ≥100 examples each on the shared `mellow` profile.
- **Integration tests:** startup build recording and announcement through a real temporary store; self-explanation end-to-end through the Reasoning Loop with a scripted model; personality capture through the extraction worker; feedback → derive → gate → activate → revert through the real Learning Engine and harness; Mellow records kept out of the Owner profile and vice versa.
- **Architecture tests:** M03 domain packages import no concrete infrastructure; feature isolation unchanged; existing six import-linter contracts kept.
- **Security tests:** planted fictional secrets in feedback, self-statements, and explanation views never reach hosted requests, stores, traces, or logs; private mode suppresses personality capture.
- **Evaluation Harness:** new fictional M03 scenario groups (`self_explanation`, `capability_arrival`, `weakness_disclosure`, `personality_separation`, `feedback_learning`) with baselines, wired into the existing report card and gate, including a forced-regression check that a score-lowering learned change is rejected.

## Correctness Properties

### Property 1: Manifest diff is exact

**For every pair of previous and current manifests, the diff lists exactly the entries whose tool name is present in exactly one manifest or whose compared fields differ, and identical manifests produce an empty diff.**

**Validates: Requirements 2.1, 2.2**

### Property 2: Every capability delta becomes exactly one sourced Mellow record

**For every non-empty diff, each delta produces exactly one Mellow Memory Record whose subject is `mellow` and whose source resolves to the build, and an empty diff produces no records.**

**Validates: Requirements 2.2, 4.1**

### Property 3: Life story is faithful to stored history

**For every stored sequence of builds, manifests, and evaluation runs, the life story view over any window contains exactly those builds, deltas, and scores, and nothing outside the window.**

**Validates: Requirements 2.3, 2.4**

### Property 4: Self-explanation cites only recorded evidence

**For every stored trace and referenced reply, the explanation view contains only identifiers, counts, and references that appear in that trace and resolvable stores, and a missing trace yields the `trace_unavailable` marker, never a fabricated explanation.**

**Validates: Requirements 1.1, 1.2, 1.3**

### Property 5: Weak-group disclosure matches evaluation history

**For every evaluation history, the weak-group set is exactly the groups whose latest score is below their target, and a request in a weak group's area always includes the uncertainty statement in its reply context.**

**Validates: Requirements 3.1, 3.2, 3.3**

### Property 6: Mellow and Owner records never mix

**For every store state and retrieval, Owner profile projections derive only from `owner`-subject records and Mellow self-context derives only from `mellow`-subject records, under any sequence of appends, corrections, and forgetting.**

**Validates: Requirements 4.2, 4.3**

### Property 7: Owner trait correction applies

**For every Mellow record the Owner corrects or removes, the subsequent Mellow self-context reflects the correction or omission while history is preserved.**

**Validates: Requirements 4.4, 4.1**

### Property 8: Feedback is recorded with context and never lost

**For every valid feedback action, exactly one feedback row exists afterwards, referencing its turn, and every later derived change lists the feedback it derives from.**

**Validates: Requirements 5.1, 5.3**

### Property 9: Score-lowering learned changes are rejected

**For every derived change set and evaluation run where any group scores below its baseline with the change active, the change set is rejected, no setting value is applied, and the rejection records the failing groups.**

**Validates: Requirements 5.2, 5.4**

### Property 10: Revert restores the previous behavior

**For every active learned change, reverting restores exactly the recorded before-value, marks the row reverted, and leaves every other active change and the feedback history unchanged.**

**Validates: Requirements 5.5, 5.3**

## Observability

Safe, shape-only trace events (no conversation text, no secrets):

- `self.build_recorded`: build id, version label, delta counts
- `self.manifest_diff`: added/changed/removed counts
- `self.announcement_queued`: count
- `self.explanation_built`: trace id, cited memory hits, tool calls, availability flag
- `self.weak_groups`: group names and scores
- `learning.feedback_recorded`: feedback id, kind, turn reference
- `learning.change_derived`: change id, target, bounded value shape
- `learning.gate_result`: verdict, failing group names
- `learning.change_activated` / `learning.change_reverted`: change id, target

## Acceptance demonstration

M03 is ready for Owner review when the following can be demonstrated locally with fictional data:

1. Start on a build, register a new fictional tool, restart: Mellow announces the new ability and stores the change as a record about himself.
2. Ask "why did you say that?" about the previous reply: he answers citing the memory records, tool results, and context the reply used, from its trace.
3. Ask about a reply whose trace was deleted: he states he cannot reconstruct the reason.
4. Ask "what are you weak at": he answers from the evaluation history, naming groups below target.
5. Say something expressing a stable self-preference; it becomes a Mellow record; ask "what do you like": he answers from his own records, and the Owner profile is unaffected.
6. Correct a trait ("you don't actually like X"): the correction applies and history is kept.
7. Give feedback (rate a response down); the derived change is gated: with a forced failing group it is rejected; with passing groups it activates, is logged with a reason, changes the bounded behavior, and reverting it restores the previous behavior.
