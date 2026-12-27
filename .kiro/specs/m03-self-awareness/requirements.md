# Requirements Document

## Introduction

M03 adds self-awareness to Mellow. The milestone lets Mellow explain his own past replies from their recorded traces, notice capability changes between builds and keep his life story, know his weak areas from evaluation history, hold his own personality as Memory Records separate from the Owner's, and learn from Owner feedback without ever lowering an evaluation score. The design extends the existing Self Model, Memory Store, Trace Store, Reasoning Loop, and Evaluation Harness without adding a second request path, a hosted dependency, or a new external service. Every child requirement below traces to one parent requirement in `mellow-platform/requirements.md` (Requirements 20–24, Features F23–F28) and adds no scope absent from the parent.

## Glossary

- **Owner**: Arihant Jain, the sole person authorized to control Mellow's stored data, personality traits, feedback, and learned changes.
- **Core Service**: The local Python service that owns conversations, memory, retrieval, providers, tools, traces, and the Self Model.
- **Self Model**: The component that owns the Capability Manifest, build history, manifest comparison, evaluation awareness, and self-explanation. It already exists from m01; M03 extends it.
- **Capability Manifest**: The generated, immutable view of the capabilities registered in Mellow for one build, projected from the tool registry and a health snapshot.
- **Build**: One recorded version of the running Core Service: build id, version label, commit, and built-at time, stored on startup.
- **Manifest comparison (diff)**: The deterministic comparison of the current build's manifest with the previous build's stored manifest, producing added, changed, and removed capability entries.
- **Trace**: The recorded shape of one request: ordered events (input received, context assembled, memory retrieved, tool invoked, model call, reply completed) with identifiers, counts, codes, and durations, and no conversation text.
- **Self-explanation**: An answer to "why did you say that?" assembled from a past reply's trace, the Memory Records and Tool results it used, and the context it was given.
- **Evaluation history**: The record of Evaluation Runs per Scenario group, each with pass counts, score, delta, and verdict, stored by the Evaluation Harness.
- **Weakness awareness**: The Self Model's view of which Scenario groups currently score below their target, used to state uncertainty in replies.
- **Mellow Memory Record**: A Memory Record whose subject is Mellow himself (an opinion, habit, trait, or self-observation), stored separately from Memory Records about the Owner.
- **Personality records**: The set of Mellow Memory Records that express stable opinions and habits.
- **Feedback**: An explicit Owner action on a past response or suggestion: a correction, a rating, or a dismissal, recorded with the context it was about.
- **Learned change**: A bounded, reversible adjustment to behavior (a preference, a retrieval ranking weight, a tool-selection rule) derived from recorded feedback, logged with its reason and gated by evaluation.
- **Learning Engine**: The component that records feedback, derives bounded learned changes, logs them, and reverts them on request.
- **Evaluation gate**: The existing offline gate that fails a build when any Scenario group scores below its baseline; M03 reuses it to reject learned changes.
- **Evaluation Harness**: The existing offline scenario runner that measures behavior against recorded baselines.
- **Reasoning Loop**: The single request path that assembles context, calls the model, and streams replies.

## Requirements

### Requirement 1: Explains himself (parent Requirement 20, F23)

**User Story:** As the Owner, I want to ask Mellow why he said something and get the real reason, so that I can trust or correct him.

#### Acceptance Criteria

1. WHEN the Owner asks why Mellow produced a past reply, THE Core Service SHALL answer from that reply's recorded trace.
2. THE Core Service SHALL cite the Memory Records, Tool results, and context that the reply used.
3. IF the trace for a reply is unavailable, THEN THE Core Service SHALL state that it cannot reconstruct the reason.

_Traces to parent 20.1, 20.2, 20.3 (Features F23)._

### Requirement 2: Feature arrival and life story (parent Requirement 21, F24, F25)

**User Story:** As the Owner, I want Mellow to notice when he gains or loses an ability and remember his own history, so that he grows visibly with every build.

#### Acceptance Criteria

1. WHEN the Platform starts on a new build, THE Self Model SHALL compare the Capability Manifest with the previous build's manifest.
2. WHEN a capability is added, changed, or removed, THE Self Model SHALL tell the Owner and store the change as a Memory Record about Mellow.
3. THE Self Model SHALL keep a history of builds, versions, capability changes, and evaluation scores.
4. WHEN the Owner asks how Mellow has changed over a period, THE Core Service SHALL answer from that history.

_Traces to parent 21.1, 21.2, 21.3, 21.4 (Features F24, F25)._

### Requirement 3: Knows his weaknesses (parent Requirement 22, F26)

**User Story:** As the Owner, I want Mellow to know where he performs poorly, so that he is careful and honest in those areas.

#### Acceptance Criteria

1. THE Self Model SHALL read the latest evaluation results for each Scenario group.
2. WHILE a request falls in a Scenario group scoring below its target, THE Reasoning Loop SHALL state its uncertainty in the reply.
3. WHEN the Owner asks what Mellow is weak at, THE Core Service SHALL answer from the evaluation history.

_Traces to parent 22.1, 22.2, 22.3 (Feature F26)._

### Requirement 4: His own personality (parent Requirement 23, F27)

**User Story:** As the Owner, I want Mellow to develop his own opinions and habits over time, so that my Mellow feels distinct.

#### Acceptance Criteria

1. WHEN Mellow expresses a stable opinion or habit in conversation, THE Core Service SHALL store it as a Memory Record about Mellow.
2. THE Core Service SHALL include relevant Memory Records about Mellow in reply context.
3. THE Core Service SHALL keep Memory Records about Mellow separate from Memory Records about the Owner.
4. WHEN the Owner corrects or removes a trait of Mellow, THE Core Service SHALL apply the change.

_Traces to parent 23.1, 23.2, 23.3, 23.4 (Feature F27)._

### Requirement 5: Self-learning (parent Requirement 24, F28)

**User Story:** As the Owner, I want my corrections, ratings, and dismissals to change how Mellow behaves, so that he improves from using him.

#### Acceptance Criteria

1. WHEN the Owner corrects, rates, or dismisses a response or suggestion, THE Learning Engine SHALL record the feedback with its context.
2. THE Learning Engine SHALL adjust preferences, retrieval ranking, and Tool selection from recorded feedback.
3. WHEN the Learning Engine changes a behavior, THE Learning Engine SHALL record the change and its reason.
4. IF a learned change lowers any Scenario group score, THEN THE Build Pipeline SHALL reject it.
5. WHEN the Owner reverts a learned change, THE Learning Engine SHALL restore the previous behavior.

_Traces to parent 24.1, 24.2, 24.3, 24.4, 24.5 (Feature F28)._

## Out of scope

The following are named as absent so no task adds them; none appears in parent Requirements 20–24:

- Any new Tool that acts outside the existing Core Service boundary (external actions, browsing, vision are m04+).
- Any new hosted provider, hosted embedding, or network dependency.
- Any new runtime dependency without a Decision Record.
- The Dashboard, Companion Character, or any UI beyond the existing Chat terminal (the parent design's `ghost` reaction node belongs to m05+).
- Multi-user operation or any change to loopback-only operation.
- Reading or modifying earlier-Mellow projects.
- Autonomous self-modification of code or configuration; learned changes are bounded data-level adjustments only.
