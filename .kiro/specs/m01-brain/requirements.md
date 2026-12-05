# Requirements Document

## Introduction

This child specification defines **m01-brain**, the first implementation milestone for Mellow. It delivers the foundation that every later child specification depends on: a tested Python project, a free-model Provider Layer, streaming command-line conversation, a live two-terminal Trace Interface, a generated Capability Manifest, one Reasoning Loop, component health reporting, and time awareness.

This milestone does not implement durable personal memory, semantic retrieval, encryption, screen vision, the Dashboard, the desktop ghost, voice, browser actions, or any other later feature. It includes only the registry and non-functional capability stubs needed to prove that all requests use one reasoning path and that unavailable capabilities are reported accurately.

The parent specification is the source of platform scope. This child implements Parent Requirements 1–10 and Features F1–F11. The existing `Mellow` and `Mellow-Gyrlick` folders remain read-only references and are not modified.

### Milestone boundary

- **In scope:** repository scaffold, configuration, provider contracts and free-provider adapter, scripted provider fakes, streaming chat, terminal launcher, trace persistence and live subscription, feature registry and capability manifest, reasoning loop with tool registry, health checks, time context, offline tests, architecture checks, and the epoch-style evaluation harness.
- **Out of scope:** storing personal conversation history, extracting memories, semantic embeddings, personal profile data, sensitive-data classification, screenshots, real screen vision, external actions, Dashboard UI, avatar UI, and voice.
- **Model credentials:** live-provider checks may use locally configured keys. Keys are never committed, printed, stored in fixtures, or included in trace data. Offline tests must not require network access or credentials.

## Glossary

- **Mellow**: The AI platform being built.
- **Owner**: The single human user of Mellow.
- **Core Service**: The local Python process that owns request handling, model access, the trace, and the feature registry.
- **Chat Interface**: The terminal where the Owner enters messages and reads streamed replies.
- **Trace Interface**: The separate terminal that displays Trace Events live.
- **Trace Stream**: The ordered stream of Trace Events for a request.
- **Trace Event**: A structured record describing one processing step, such as input receipt, model invocation, tool selection, or reply completion.
- **Provider Layer**: The boundary that selects and calls configured model providers.
- **LLM Provider**: A concrete hosted free-tier or local model backend.
- **Model Task**: A configured use of a model, such as chat or evaluation.
- **Reasoning Loop**: The single request path that receives every message and controls model calls and Tools.
- **Tool**: A registered capability that the Reasoning Loop can invoke.
- **Tool Registry**: The registry of Tools exposed to the Reasoning Loop.
- **Capability Manifest**: The machine-readable description of registered capabilities, their availability, and their health state.
- **Self Model**: The component that generates the Capability Manifest and reports component health.
- **Health Check**: A bounded local check that reports whether a provider or Tool is available.
- **Evaluation Harness**: The offline runner that executes fixed Scenarios and produces an Evaluation Run.
- **Scenario**: A fictional, repeatable test case with a scorable expected outcome.
- **Evaluation Run**: One execution of all Scenarios, including scores, deltas, measurements, and a verdict.
- **Build Pipeline**: The local and CI commands that run tests, architecture checks, and the Evaluation Harness.
- **Baseline**: The approved score or threshold against which a later Evaluation Run is compared.
- **Decision Record**: A dated record of a significant technical choice, alternatives, and reason.
- **Free Provider**: A provider usable without monetary cost under its published free allowance or a local model provider.
- **Fallback**: The next configured provider attempted after a provider failure.
- **Time Context**: The timezone-aware current time and relevant elapsed-time information supplied to the Reasoning Loop.

## Requirements

### Requirement 1: Build verification and evaluation report

**User Story:** As the Owner, I want every m01 build tested and scored like a training epoch, so that regressions are visible immediately.

_Parent: Requirement 1; Features F1 and F2._

#### Acceptance Criteria

1. WHEN the Build Pipeline runs, THE Build Pipeline SHALL execute the complete offline test suite, architecture checks, and every registered Scenario.
2. IF any test fails or any Scenario group falls below its Baseline, THEN THE Build Pipeline SHALL reject the build and identify the failing test or group.
3. WHEN an Evaluation Run finishes, THE Evaluation Harness SHALL report each Scenario group's score, pass count, change from the previous run, latency measurements, token measurements when available, and overall verdict.
4. THE Evaluation Harness SHALL persist each Evaluation Run with the build identifier and timestamp.
5. WHEN m01 adds a behavior, THE Evaluation Harness SHALL include at least one fictional Scenario that exercises that behavior.
6. THE Build Pipeline SHALL run its offline checks without network access, real Owner data, or API credentials.
7. WHEN a defect is fixed during m01, THE Build Pipeline SHALL include a regression test that fails against the unfixed behavior.

### Requirement 2: Maintainable foundation and decision records

**User Story:** As the Owner, I want the foundation to stay understandable and enforceable, so that later features do not recreate the earlier Mellow projects' drift.

_Parent: Requirement 2; Feature F3._

#### Acceptance Criteria

1. THE Core Service SHALL separate interfaces, application orchestration, domain logic, ports, adapters, and bootstrap wiring according to the parent architecture.
2. IF a project import violates the defined one-way dependency direction, THEN THE Build Pipeline SHALL reject the build.
3. THE Provider Layer, Trace Stream, Tool Registry, Evaluation Harness, and configuration loader SHALL each have a documented boundary and contract test.
4. WHEN a significant technical choice is made during m01, THE project SHALL contain a Decision Record that names the choice, alternatives, and reason.
5. THE project SHALL document the purpose and connection of each m01 component before the milestone review.

### Requirement 3: Honest status reporting

**User Story:** As the Owner, I want m01 status to distinguish implemented behavior from planned behavior, so that no capability is overstated.

_Parent: Requirement 3; Feature F4._

#### Acceptance Criteria

1. THE project README and m01 status report SHALL describe only capabilities verified by tests or recorded manual evidence.
2. WHEN m01 checks finish, THE status report SHALL list passed checks, failed checks, skipped checks, measurements, and known limitations.
3. THE status report SHALL state that later memory, vision, Dashboard, avatar, voice, and external-action features are not implemented in m01.
4. THE m01 milestone SHALL remain unaccepted until the Owner records acceptance.

### Requirement 4: Free provider abstraction and fallback

**User Story:** As the Owner, I want Mellow to use free models through replaceable provider adapters, so that I can change models without rewriting the Reasoning Loop or paying for usage.

_Parent: Requirement 4; Feature F5._

#### Acceptance Criteria

1. THE Provider Layer SHALL expose one contract for streaming model calls and non-streaming evaluation calls.
2. THE Provider Layer SHALL select a provider and model for each Model Task from configuration.
3. THE Provider Layer SHALL support OpenAI-compatible hosted endpoints, including OpenRouter, NVIDIA, Groq, and a local LM Studio endpoint, through the provider contract.
4. WHEN a configured provider fails with a retryable failure, THE Provider Layer SHALL attempt the next configured Fallback for the same Model Task.
5. IF every configured provider for a Model Task fails, THEN THE Provider Layer SHALL return a typed failure without exposing API keys, raw response bodies, or request secrets.
6. THE Provider Layer SHALL record provider, model, task, latency, token usage when supplied, and fallback status in the Trace Stream.
7. THE offline test suite SHALL use provider fakes and SHALL NOT require a live provider or API key.

### Requirement 5: Streaming conversation

**User Story:** As the Owner, I want Mellow to stream replies in the terminal, so that I see useful output without waiting for the entire response.

_Parent: Requirement 5; Feature F6._

#### Acceptance Criteria

1. WHEN the Owner submits a non-empty message in the Chat Interface, THE Core Service SHALL send it through the Reasoning Loop and Provider Layer.
2. WHILE the selected provider emits reply content, THE Chat Interface SHALL display the content incrementally.
3. WHEN a provider signals normal completion, THE Core Service SHALL mark the response complete.
4. IF a stream ends before normal completion, THEN THE Core Service SHALL mark the response incomplete and display that state.
5. WHEN the Owner cancels an active response, THE Core Service SHALL stop the active provider stream and return the Chat Interface to an input-ready state.
6. IF no configured provider is available, THEN THE Chat Interface SHALL display a concise typed failure and remain usable for another input.

### Requirement 6: Live two-terminal trace

**User Story:** As the Owner, I want a second terminal to show Mellow's live processing path, so that I can inspect each response while it happens.

_Parent: Requirement 6; Feature F7._

#### Acceptance Criteria

1. WHILE the Core Service handles a request, THE Core Service SHALL emit ordered Trace Events for input receipt, context preparation, provider calls, Tool decisions, reply chunks, and final outcome.
2. THE Trace Stream SHALL assign each event a trace identifier, sequence number, timestamp, event kind, and structured data.
3. WHEN Mellow starts in default mode, THE launcher SHALL open one Chat Interface terminal and one Trace Interface terminal.
4. WHILE a response is active, THE Trace Interface SHALL display its Trace Events without requiring the Owner to restart it.
5. THE Core Service SHALL persist Trace Events so that a past trace can be replayed in sequence.
6. THE Trace Interface SHALL show provider failures and fallbacks without showing API keys or raw provider response bodies.

### Requirement 7: Generated capability manifest

**User Story:** As the Owner, I want Mellow to know his capabilities from the code that is actually registered, so that he never claims a feature that does not exist.

_Parent: Requirement 7; Feature F8._

#### Acceptance Criteria

1. WHEN the Core Service starts, THE Self Model SHALL generate the Capability Manifest from the Tool Registry and feature registry.
2. THE Capability Manifest SHALL identify each registered capability, its description, its required permission category, and its current availability.
3. WHEN the Owner asks what Mellow can do, THE Reasoning Loop SHALL provide the current Capability Manifest to the selected model.
4. IF a registered capability is unavailable, THEN THE Capability Manifest SHALL identify it as unavailable with a reason rather than remove it from Mellow's known capability set.
5. THE project SHALL not use a separate hand-written capability list as the source of truth.

### Requirement 8: One reasoning loop and tool registry

**User Story:** As the Owner, I want every message to enter one reasoning path with capabilities available as Tools, so that different wording cannot strand a request at the wrong model.

_Parent: Requirement 8; Feature F9._

#### Acceptance Criteria

1. THE Core Service SHALL send every Chat Interface message through one Reasoning Loop.
2. THE Reasoning Loop SHALL receive the current Capability Manifest and all available Tool specifications for every request.
3. THE Reasoning Loop SHALL decide Tool use from the request, context, and Tool specifications rather than from fixed keyword trigger lists.
4. WHERE multiple fictional messages express the same intent with different wording, THE Evaluation Harness SHALL verify that the Reasoning Loop makes the same Tool decision.
5. IF a Tool is registered but unavailable, THEN THE Reasoning Loop SHALL be able to return its unavailable status without claiming that the capability does not exist.
6. THE minimum m01 registry SHALL include a functional capability-status Tool and a non-functional screen-capability stub that reports unavailable without capturing a screen.
7. WHEN the Reasoning Loop invokes a Tool, THE Trace Stream SHALL record the Tool name, validated arguments, result status, and duration.

### Requirement 9: Component health

**User Story:** As the Owner, I want Mellow to know when one of his components is unavailable, so that failures are explained instead of hidden.

_Parent: Requirement 9; Feature F10._

#### Acceptance Criteria

1. THE Self Model SHALL run bounded Health Checks for each configured provider and registered Tool.
2. WHEN a Health Check reports a component unavailable, THE Core Service SHALL expose the component's unavailable state and reason through the Capability Manifest.
3. WHEN a component changes from available to unavailable or recovers, THE Core Service SHALL emit a Trace Event describing the state transition.
4. WHEN the Owner asks for Mellow's health, THE Reasoning Loop SHALL report the current state of each checked provider and Tool.
5. IF a Health Check times out or raises an unexpected error, THEN THE Self Model SHALL report the component as unknown or unavailable and SHALL keep the Core Service running.

### Requirement 10: Time awareness

**User Story:** As the Owner, I want Mellow to understand the current time and recent timing, so that responses have accurate temporal context.

_Parent: Requirement 10; Feature F11._

#### Acceptance Criteria

1. THE Core Service SHALL provide the Reasoning Loop with the current timezone-aware local date and time for each request.
2. THE Core Service SHALL use a configurable Owner timezone and SHALL not hard-code a geographic timezone into the reasoning logic.
3. THE Core Service SHALL provide elapsed time since the previous request when that request exists.
4. THE Core Service SHALL store trace timestamps as timezone-aware UTC timestamps.
5. THE Core Service SHALL not instruct the model to mention elapsed time unless it is relevant to the Owner's request.

## Milestone acceptance boundary

m01-brain is ready for Owner review only when all required tasks are implemented, the offline Build Pipeline is green, the Evaluation Harness report is recorded, live provider checks are recorded if credentials are available, and known limitations are documented. The milestone is not called accepted until the Owner explicitly accepts it.
