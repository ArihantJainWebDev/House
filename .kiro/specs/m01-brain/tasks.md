# Implementation Plan

## Overview

This is the implementation-only plan for `m01-brain`. Tasks are ordered so each checkpoint leaves a runnable, tested slice. The implementation must remain inside `House/house`; `Mellow` and `Mellow-Gyrlick` are read-only references.

The plan implements Parent Requirements 1–10 through this child spec's Requirements 1–10. Every task includes traceability. Property-test tasks map one-to-one to the 13 design properties.

## Tasks

### 1. Project foundation

- [ ] 1.1 Create the Python package layout under `src/mellow` with `shared`, `ports`, `domain`, `application`, `adapters`, `interfaces`, and `bootstrap` packages, plus `tests`, `evals`, `tools`, and `.github/workflows` directories. _Requirements: 2.1, 2.5_
- [ ] 1.2 Add `pyproject.toml`, development dependencies, package metadata, console entry points, and a committed `.env.example` documenting `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `NVIDIA_API_KEY`, `LOCAL_BASE_URL`, provider models, fallback chains, bind address, and Owner timezone. _Requirements: 4.1, 4.2, 10.2_
- [ ] 1.3 Implement typed shared identifiers, result types, safe error types, timezone-aware clock port, and configuration loading with environment-over-file precedence and no import-time I/O. _Requirements: 2.1, 4.2, 5.1, 10.1, 10.2, 10.4_
- [ ] 1.4 Add `.gitignore` rules for `.env`, local databases, trace output, evaluation runs containing provider metadata, caches, and virtual environments, then add a secret-scanning test for tracked files. _Requirements: 3.1, 4.5, 6.6_
- [ ] 1.5 Configure pytest, Hypothesis, coverage reporting, import-linter, and the offline test command. _Requirements: 1.1, 1.6, 2.2, 2.3_
- [ ] 1.6 Add the initial GitHub Actions workflow on `windows-latest` to install the package and run architecture checks, offline tests, and offline evaluations without credentials. _Requirements: 1.1, 1.6_

**Checkpoint:** The package installs in a clean environment, the offline test command runs, and the dependency direction check is active.

### 2. Provider layer

- [ ] 2.1 Define the `ChatModel` port, model request/event types, task configuration, provider health status, and contract-test fixtures. _Requirements: 4.1, 4.2_
- [ ] 2.2 Implement the OpenAI-compatible asynchronous HTTP adapter for hosted providers and the local Bionic/LM Studio endpoint, including streamed text deltas, tool-call events, usage events, completion events, timeouts, and cancellation. _Requirements: 4.3, 5.1, 5.2, 5.5_
- [ ] 2.3 Implement the scripted provider fake for deterministic tests, including normal streams, truncated streams, tool calls, retryable failures, non-retryable failures, and token usage. _Requirements: 1.6, 4.7, 5.3, 5.4_
- [ ] 2.4 Implement task-specific provider selection and ordered fallback for timeout, connection, rate-limit, server, and malformed-stream failures; fail fast on configuration and authentication failures. _Requirements: 4.2, 4.4, 4.5_
- [ ] 2.5 Implement safe provider error normalization and metadata capture without raw response bodies, headers, API keys, or request secrets. _Requirements: 4.5, 4.6, 6.6_
- [ ] 2.6 Add provider contract tests for the HTTP adapter and scripted fake, including cancellation and malformed-stream behavior. _Requirements: 2.3, 4.1, 4.3, 4.7, 5.3, 5.4, 5.5_

**Checkpoint:** A scripted provider can stream a reply and tool call through the common port; a live health probe can reach Bionic or a configured hosted provider without exposing keys.

### 3. Trace stream and persistence

- [ ] 3.1 Define the versioned `TraceEvent` schema, event-kind constants, trace identifiers, sequence allocation, UTC timestamp serialization, and safe-data validation. _Requirements: 6.1, 6.2, 6.6, 10.4_
- [ ] 3.2 Implement the append-only SQLite Trace Store with migrations for traces, trace events, builds, evaluation runs, and evaluation group results. _Requirements: 1.4, 6.5, 10.4_
- [ ] 3.3 Implement the in-process trace bus with subscriber lifecycle, bounded delivery, disconnect handling, and non-blocking event publication. _Requirements: 6.4, 6.5_
- [ ] 3.4 Implement trace replay by trace identifier, preserving stored sequence and returning a typed not-found result for unknown traces. _Requirements: 6.5_
- [ ] 3.5 Add trace redaction before persistence and publication for configured secret values, credential-shaped values, raw provider bodies, and API headers. _Requirements: 4.5, 6.6_

**Checkpoint:** A synthetic trace persists, streams to a subscriber, replays in order, and contains no test secrets.

### 4. Capability registry and health

- [ ] 4.1 Define the `Tool` port, JSON argument schemas, `ToolContext`, `ToolResult`, permission categories, and health-check port. _Requirements: 7.1, 7.2, 8.2, 8.7, 9.1_
- [ ] 4.2 Implement the static feature and Tool Registry, including the functional capability-status Tool and the non-functional screen-capability stub that never captures a screen. _Requirements: 7.1, 7.4, 8.5, 8.6_
- [ ] 4.3 Implement the Capability Manifest generator from registered Tools and feature metadata, retaining unavailable capabilities with safe reasons. _Requirements: 7.1, 7.2, 7.4, 7.5_
- [ ] 4.4 Implement bounded provider and Tool health checks with timeout/error isolation and availability transition detection. _Requirements: 9.1, 9.2, 9.3, 9.5_
- [ ] 4.5 Add the manifest and health-report application queries used by the Chat Interface and API. _Requirements: 7.3, 9.4_
- [ ] 4.6 Add registry, manifest, unavailable-stub, and health transition tests. _Requirements: 2.3, 7.1, 7.2, 7.4, 8.5, 8.6, 9.1, 9.3, 9.5_

**Checkpoint:** Mellow can list every registered capability, distinguish unavailable from nonexistent, and report provider/tool health without crashing when checks fail.

### 5. Reasoning loop and context

- [ ] 5.1 Implement the in-session conversation state, request context, message types, and token-aware context assembler containing the Capability Manifest, Time Context, configured persona, and recent session turns. _Requirements: 5.1, 7.3, 8.2, 10.1, 10.3_
- [ ] 5.2 Implement the single Reasoning Loop with streamed text, native tool-call handling, argument validation, tool-result continuation, maximum tool rounds, and final-answer enforcement. _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 8.1, 8.2, 8.3, 8.5_
- [ ] 5.3 Implement tool invocation tracing with validated arguments, result status, duration, and safe error results. _Requirements: 6.1, 6.6, 8.7_
- [ ] 5.4 Implement configurable timezone-aware Time Context and elapsed-time calculation from the previous request in the current process. _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5_
- [ ] 5.5 Add reasoning-loop integration tests for normal replies, tool calls, unavailable tools, multiple tool rounds, provider fallback, cancellation, and truncated streams. _Requirements: 5.1, 5.3, 5.4, 5.5, 8.1, 8.3, 8.5, 9.2_

**Checkpoint:** The same reasoning path handles ordinary chat, capability questions, and screen-capability questions without keyword routing; the screen stub reports unavailable rather than falsely denying its existence.

### 6. Core API and terminal interfaces

- [ ] 6.1 Implement the loopback Interface API with per-launch token authentication, streamed chat responses, manifest, health, and trace replay endpoints. _Requirements: 5.1, 6.5, 7.3, 9.4_
- [ ] 6.2 Implement the Chat CLI with prompt input, streamed rendering, cancellation, typed provider failures, capability/health responses, and clean shutdown. _Requirements: 3.1, 5.2, 5.5, 5.6, 7.3, 9.4_
- [ ] 6.3 Implement the Trace CLI with live WebSocket subscription, readable event formatting, reconnect behavior, trace filtering, and safe display of failures and fallbacks. _Requirements: 3.1, 6.4, 6.6_
- [ ] 6.4 Implement the launcher that starts one Core Service and opens exactly one Chat CLI terminal and one Trace CLI terminal with the per-launch connection token. _Requirements: 6.3_
- [ ] 6.5 Add interface integration tests for streamed responses, trace delivery, reconnect, cancellation, no-provider recovery, and one-core-service behavior. _Requirements: 5.2, 5.5, 5.6, 6.3, 6.4, 6.5_

**Checkpoint:** Running Mellow opens two terminals: chat and live trace. Chat remains usable after cancellation and provider failure.

### 7. Evaluation harness and build gate

- [ ] 7.1 Define Scenario, ScenarioGroup, scorer, baseline, EvaluationRun, and report-card data models with fictional fixtures only. _Requirements: 1.3, 1.4, 1.5, 1.6_
- [ ] 7.2 Implement offline Scenario execution using the scripted provider fake, temporary stores, isolated configuration, and recorded latency/token measurements. _Requirements: 1.1, 1.6, 4.7_
- [ ] 7.3 Implement report-card rendering with per-group pass count, score, delta, latency, token usage, overall verdict, build identifier, and timestamp. _Requirements: 1.3, 1.4, 3.2_
- [ ] 7.4 Implement baseline comparison and build rejection when any test or Scenario group falls below baseline. _Requirements: 1.2_
- [ ] 7.5 Add offline Scenarios for provider fallback, streaming completion/truncation, capability manifest truth, paraphrased tool routing, unavailable screen stub behavior, health failure isolation, and live trace safety. _Requirements: 1.5, 4.4, 5.4, 6.6, 7.4, 8.3, 8.4, 9.5_
- [ ] 7.6 Add the single-command Build Pipeline entry point that runs architecture checks, tests, and offline evaluations, returning a non-zero exit code on failure. _Requirements: 1.1, 1.2, 1.6, 2.2_

**Checkpoint:** A normal offline evaluation prints an epoch-style report; intentionally lowering a baseline or breaking a Scenario rejects the build and identifies the regression.

### 8. Property-based verification

- [ ] 8.1 Write the Hypothesis test for Design Property 1, fallback selects the first healthy provider, with at least 100 generated provider chains and failure patterns. _Requirements: 4.4_
- [ ] 8.2 Write the Hypothesis test for Design Property 2, errors never leak secrets, with generated keys, bodies, and provider failures. _Requirements: 4.5, 6.6_
- [ ] 8.3 Write the Hypothesis test for Design Property 3, every model call is traced with metadata. _Requirements: 4.6_
- [ ] 8.4 Write the Hypothesis test for Design Property 4, trace events are ordered and well-formed. _Requirements: 6.1, 6.2_
- [ ] 8.5 Write the Hypothesis test for Design Property 5, replay reproduces the emitted trace. _Requirements: 6.5_
- [ ] 8.6 Write the Hypothesis test for Design Property 6, offered tools equal available manifest capabilities. _Requirements: 7.3, 8.2_
- [ ] 8.7 Write the Hypothesis test for Design Property 7, unavailable capabilities remain known. _Requirements: 7.2, 7.4, 8.5, 9.2_
- [ ] 8.8 Write the Hypothesis test for Design Property 8, tool invocations are fully traced. _Requirements: 8.7_
- [ ] 8.9 Write the Hypothesis test for Design Property 9, health failures degrade safely. _Requirements: 9.5_
- [ ] 8.10 Write the Hypothesis test for Design Property 10, availability transitions are traced. _Requirements: 9.3_
- [ ] 8.11 Write the Hypothesis test for Design Property 11, trace timestamps are timezone-aware UTC and stable. _Requirements: 10.4_
- [ ] 8.12 Write the Hypothesis test for Design Property 12, truncated streams are marked incomplete. _Requirements: 5.4_
- [ ] 8.13 Write the Hypothesis test for Design Property 13, the evaluation gate is a faithful function of results. _Requirements: 1.2_

**Checkpoint:** All 13 design properties run offline with at least 100 examples each and pass in the Build Pipeline.

### 9. Live provider benchmark and milestone verification

- [ ] 9.1 Implement a credential-safe live benchmark runner that tests configured Groq, OpenRouter, NVIDIA, and local Bionic/LM Studio candidates against the m01 routing scenarios without storing keys or personal data. _Requirements: 3.1, 4.3, 4.6, 8.4_
- [ ] 9.2 Record provider/model tool-call correctness, first-token latency, completion latency, fallback behavior, and free-tier response metadata in a dated benchmark result. _Requirements: 1.3, 3.2, 4.6_
- [ ] 9.3 Select the initial brain model and fallback order from benchmark evidence and write the m01 Decision Record for O4/M1-D6. _Requirements: 2.4, 4.2, 4.4_
- [ ] 9.4 Add the clean-install verification script and run the complete offline Build Pipeline from a fresh virtual environment. _Requirements: 1.1, 1.6, 2.1, 2.2_
- [ ] 9.5 Run the two-terminal manual acceptance scenario, record known limitations and measurements, and prepare the m01 verification report without marking the milestone accepted. _Requirements: 3.2, 3.3, 3.4, 6.3, 6.4, 7.3, 9.4_

**Checkpoint:** m01 produces a dated verification report and benchmark evidence. The Owner decides acceptance separately.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.2", "1.3", "1.4", "1.5", "1.6"] },
    { "id": 1, "tasks": ["2.1", "2.2", "2.3", "2.4", "2.5", "2.6"] },
    { "id": 2, "tasks": ["3.1", "3.2", "3.3", "3.4", "3.5"] },
    { "id": 3, "tasks": ["4.1", "4.2", "4.3", "4.4", "4.5", "4.6"] },
    { "id": 4, "tasks": ["5.1", "5.2", "5.3", "5.4", "5.5"] },
    { "id": 5, "tasks": ["6.1", "6.2", "6.3", "6.4", "6.5"] },
    { "id": 6, "tasks": ["7.1", "7.2", "7.3", "7.4", "7.5", "7.6"] },
    { "id": 7, "tasks": ["8.1", "8.2", "8.3", "8.4", "8.5", "8.6", "8.7", "8.8", "8.9", "8.10", "8.11", "8.12", "8.13"] },
    { "id": 8, "tasks": ["9.1", "9.2", "9.3", "9.4", "9.5"] }
  ]
}
```

## Notes

- Tasks are implementation, integration, testing, benchmarking, or verification work only. No task marks m01 accepted; acceptance remains the Owner's decision.
- Live provider benchmarking uses only fictional prompts and must run with the Owner's local `.env`; keys never enter source, test fixtures, traces, or reports.
- If Bionic's API shape or port differs from the configured OpenAI-compatible endpoint, the adapter task records the observed interface and updates configuration without changing the Provider Layer contract.
