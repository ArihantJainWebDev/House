# Implementation Plan

## Overview

Implementation plan for `m01-brain`, the foundation milestone. It delivers a tested Python Core Service that holds one streaming conversation through a single Reasoning Loop, calls only free models through a replaceable Provider Layer, emits a live trace to a second terminal, knows its own capabilities from a generated manifest, reports component health, and is gated on every build by an epoch-style Evaluation Harness.

Source files go under `src/mellow/`, tests under `tests/`, evaluation assets under `evals/`. All work happens inside `House/house`; `Mellow/`, `Mellow-Gyrlick/` and `hauntproof/` are read-only references and no task modifies them.

This plan implements Parent Requirements 1–10 through this child spec's Requirements 1–10, delivering Features F1–F11.

### Rules that apply to every task

- **Dependencies are binding.** A task starts only when every task in its `_Depends on_` line is complete. "Complete" means its code exists, its own tests are written, and those tests pass.
- **Layer direction.** `interfaces → application → domain → ports`. `domain` never imports `adapters`. Only `bootstrap` names concrete adapters. A violation fails the build.
- **No module-level mutable state.** Context is passed explicitly. Configuration performs no I/O at import time.
- **Expected failures are return values.** Only the outermost request boundary may catch an unexpected exception, and it reports it with an internal-error marker so tests can see it.
- **Determinism in domain logic.** No wall-clock reads and no unseeded randomness below `application`; time comes from the `Clock` port.
- **Offline means offline.** Every test in the default suite runs without network access, credentials or personal data. A test needing a key is a live check, marked and excluded from the default run.
- **Secrets never surface.** No typed error, log line, trace event or test fixture contains an API key, token or raw provider body.
- **Property tests** use the shared Hypothesis profile with at least 100 examples, and print the seed on failure. Each maps to exactly one design property.
- **Checkpoint tasks are gates, not commits.** A checkpoint task is complete only when its full command list passes, the journal entry is written from real output, the evidence record is filled in, the user test guide is written, and the branch is pushed. It is then **agent-verified**. It becomes **user-verified** only when the Owner records answers in the guide.
- **"Run up to checkpoint N"** executes every unfinished task through checkpoint N in dependency order and stops. Checkpoint N+1 never starts without an instruction.
- **Stop and report** if a task cannot be done as written. Do not improvise a different design.

### User test guides

Every checkpoint task also writes its guide, following `docs/user-testing/README.md`:

| CP | Guide |
| --- | --- |
| CP0 | `docs/user-testing/m01-cp0-foundation.md` |
| CP1 | `docs/user-testing/m01-cp1-providers.md` |
| CP2 | `docs/user-testing/m01-cp2-trace.md` |
| CP3 | `docs/user-testing/m01-cp3-capabilities.md` |
| CP4 | `docs/user-testing/m01-cp4-reasoning.md` |
| CP5 | `docs/user-testing/m01-cp5-terminals.md` |
| CP6 | `docs/user-testing/m01-cp6-evaluation.md` |
| CP7 | `docs/user-testing/m01-cp7-properties.md` |
| CP8 | `docs/user-testing/m01-cp8-live-qualification.md` |

### Checkpoint map

| CP | Tasks | Branch state after push |
| --- | --- | --- |
| CP0 | 1.1–1.8 | Installable project, config, architecture and secret checks, CI, test and eval scaffold |
| CP1 | 2.1–2.7 | Provider contract, HTTP adapter, scripted fake, fallback, safe errors |
| CP2 | 3.1–3.6 | Trace schema, store, live bus, replay, redaction |
| CP3 | 4.1–4.7 | Tool registry, capability manifest, status tool, screen stub, health checks |
| CP4 | 5.1–5.6 | One reasoning loop with tool calling, context assembly, time context |
| CP5 | 6.1–6.6 | Core API, Chat CLI, Trace CLI, launcher — two terminals working |
| CP6 | 7.1–7.7 | Scenario runner, report card, baselines, build gate |
| CP7 | 8.1–8.14 | All 13 design properties verified |
| CP8 | 9.1–9.6 | Live provider benchmark, brain-model decision, milestone verification report |

## Tasks

### 1. Project foundation (CP0)

- [x] 1.1 Create the package skeleton: `src/mellow/` with `shared/`, `ports/`, `domain/`, `application/`, `adapters/`, `features/`, `interfaces/`, `bootstrap/`, each with `__init__.py`; and `tests/unit/`, `tests/property/`, `tests/contract/`, `tests/integration/`, `tests/architecture/`, `evals/scenarios/`, `tools/`.
  - _Depends on: none_
  - _Requirements: 2.1, 2.5_

- [x] 1.2 Write `pyproject.toml`: project metadata, Python >=3.12, pinned dev dependencies (pytest, hypothesis, import-linter, httpx, starlette, uvicorn, rich), console entry points for `mellow`, `mellow-trace` and `mellow-verify`, and packaging that includes `src/mellow`. Install editable into the existing `.venv` and confirm the package imports.
  - _Depends on: 1.1_
  - _Requirements: 2.1_

- [x] 1.3 Implement `shared/`: `ids.py` (trace, run and request identifiers), `errors.py` (typed error hierarchy whose string form is safe by construction and never carries a provider body), `types.py` (shared value types), `clock.py` (timezone-aware UTC `Clock` protocol default implementation lives in adapters).
  - _Depends on: 1.1_
  - _Requirements: 2.1, 4.5, 10.4_

- [x] 1.4 Implement `bootstrap/settings.py`: load `.env` then environment with environment winning, no I/O at import, provider chains parsed from `provider:model` strings per task, Owner timezone required and never defaulted to a geographic zone, bind address rejected unless loopback, secret fields excluded from `repr`. Write unit tests for precedence, missing-value errors, loopback rejection and `repr` safety.
  - _Depends on: 1.3_
  - _Requirements: 2.1, 4.2, 4.5, 10.2_

- [x] 1.5 Add the test harness: `tests/conftest.py` with the shared Hypothesis profile (≥100 examples, seed printed on failure) and temp-store fixtures; `pytest.ini` settings registering the `live` marker and excluding it by default; `tests/architecture/test_layers.py` driving import-linter contracts for the five layer rules; `tests/unit/test_no_secrets_tracked.py` scanning tracked files for key patterns.
  - _Depends on: 1.2, 1.3_
  - _Requirements: 1.1, 1.6, 2.2, 2.3_

- [x] 1.6 Implement `tools/verify.py` and the `mellow-verify` entry point: run architecture checks, the offline test suite, then the offline evaluation harness in order, stopping at the first failure and returning a non-zero exit code. Until the harness exists (task 7.6) it reports the eval stage as not yet available rather than passing silently.
  - _Depends on: 1.5_
  - _Requirements: 1.1, 1.2, 1.6, 2.2_

- [x] 1.7 Add `.github/workflows/verify.yml`: on `windows-latest`, Python 3.12 and 3.13, non-editable install from a clean checkout, then `mellow-verify`. No credentials are provided to the workflow.
  - _Depends on: 1.6_
  - _Requirements: 1.1, 1.6_

- [x] 1.8 **CP0 checkpoint.** Run `mellow-verify`; confirm a deliberately added upward import fails the architecture check and then remove it; confirm the secret scan passes; enable the `tests-on-save` and `verify-before-stop` hooks now that their commands exist. Write the journal entry and `docs/evidence/m01-cp0-foundation.md` from real output. Commit `checkpoint(m01): establish project foundation` and push `milestone/m01-brain`.
  - _Depends on: 1.4, 1.6, 1.7_
  - _Requirements: 1.1, 1.2, 1.6, 2.2, 2.4, 3.2_

### 2. Provider layer (CP1)

- [x] 2.1 Define `ports/chat_model.py`: the `ChatModel` protocol with a streaming method, plus `ModelRequest`, `ModelEvent` variants (text delta, tool call, usage report, completion, error), `CallOptions` and `ModelTask`. Types only, no I/O.
  - _Depends on: 1.3_
  - _Requirements: 4.1, 4.2_

- [x] 2.2 Implement `adapters/provider_fake.py`: a scripted `ChatModel` replaying fixed sequences — normal stream, truncated stream, single tool call, multiple tool rounds, retryable failure, non-retryable failure, usage report. Deterministic, no network.
  - _Depends on: 2.1_
  - _Requirements: 1.6, 4.7, 5.3, 5.4_

- [x] 2.3 Implement `adapters/http_model.py`: one async OpenAI-compatible adapter over httpx serving Groq, OpenRouter, NVIDIA and the local server from `LOCAL_BASE_URL`. Parse the SSE stream into `ModelEvent`s including tool-call deltas and usage; enforce timeouts; support cancellation; require an explicit completion signal.
  - _Depends on: 2.1_
  - _Requirements: 4.3, 5.1, 5.2, 5.5_

- [x] 2.4 Implement `domain/providers/errors.py`: normalise every provider failure into typed variants carrying a short code and a safe message, classified retryable (timeout, connection, 429, 5xx, malformed stream) or fatal (401, 403, 404, 422, configuration). Raw bodies, headers and keys are never included.
  - _Depends on: 2.1, 1.3_
  - _Requirements: 4.5_

- [x] 2.5 Implement `domain/providers/selection.py`: resolve the ordered chain for a task from settings, try entries in order, fail over on retryable failures, fail fast on fatal ones, and return a single typed error when the chain is exhausted. Pure decision logic; the chain and the failure outcomes are inputs.
  - _Depends on: 2.4, 1.4_
  - _Requirements: 4.2, 4.4, 4.5_

- [x] 2.6 Implement `domain/providers/layer.py`: the Provider Layer facade combining selection and the adapters, emitting one model-call record per attempt with provider, model, task, latency, token usage when reported and fallback status. The trace emitter is injected, not imported.
  - _Depends on: 2.5, 2.3, 2.2_
  - _Requirements: 4.1, 4.2, 4.6_

- [x] 2.7 Write `tests/contract/test_chat_model.py`: one contract suite both `http_model` (against a local stub server, no network) and `provider_fake` must pass, covering streaming, tool-call events, usage, truncation, cancellation, timeout and each error classification.
  - _Depends on: 2.6_
  - _Requirements: 2.3, 4.1, 4.3, 4.7, 5.3, 5.4, 5.5_

- [x] 2.8 **CP1 checkpoint.** Run `mellow-verify`. Write the journal entry and `docs/evidence/m01-cp1-providers.md`. Commit `checkpoint(m01): add provider layer and fallback` and push.
  - _Depends on: 2.7_
  - _Requirements: 1.1, 1.2, 3.2_

### 3. Trace stream and persistence (CP2)

- [x] 3.1 Implement `domain/trace/events.py`: the versioned `TraceEvent` with trace id, strictly increasing sequence, timezone-aware UTC timestamp, event kind and structured data; the event-kind constants for input, context, model call, tool invoked, tool result, reply delta, reply completed, reply incomplete and health changed; and per-kind data validation.
  - _Depends on: 1.3_
  - _Requirements: 6.1, 6.2, 10.4_

- [x] 3.2 Implement `domain/trace/redaction.py`: strip configured secret values, credential-shaped patterns, raw provider bodies and authorization headers from event data before it leaves the emitter. Returns new data; never mutates the input.
  - _Depends on: 3.1_
  - _Requirements: 4.5, 6.6_

- [x] 3.3 Implement `adapters/sqlite_trace_store.py`: the append-only store with versioned migrations for traces, trace events, builds, evaluation runs and evaluation group results; `PRAGMA foreign_keys`, WAL, immediate transactions; primary key on trace id and sequence. Include a migration test asserting no row loss.
  - _Depends on: 3.1_
  - _Requirements: 1.4, 6.5, 10.4_

- [x] 3.4 Implement `domain/trace/bus.py` and `domain/trace/emitter.py`: the emitter allocates sequence numbers, applies redaction, persists, then publishes; the bus manages subscriber lifecycle with bounded delivery and non-blocking publication, and a store write failure still delivers to live subscribers.
  - _Depends on: 3.2, 3.3_
  - _Requirements: 6.1, 6.4, 6.5, 6.6_

- [x] 3.5 Implement trace replay in `domain/trace/replay.py`: read a stored trace by id in sequence order, returning a typed not-found result for an unknown id.
  - _Depends on: 3.3_
  - _Requirements: 6.5_

- [x] 3.6 Write `tests/integration/test_trace_flow.py`: a synthetic request persists, streams to a subscriber, replays in order and contains no planted test secret; a subscriber disconnecting mid-stream does not affect the emitter.
  - _Depends on: 3.4, 3.5_
  - _Requirements: 6.1, 6.4, 6.5, 6.6_

- [x] 3.7 **CP2 checkpoint.** Run `mellow-verify`. Write the journal entry and `docs/evidence/m01-cp2-trace.md`. Commit `checkpoint(m01): add trace persistence, live bus and replay` and push.
  - _Depends on: 3.6_
  - _Requirements: 1.1, 1.2, 3.2_

### 4. Capability registry and health (CP3)

- [x] 4.1 Define `ports/tool.py` and `ports/health.py`: the `Tool` protocol with name, description, permission category, JSON argument schema, health check and invoke; `ToolContext`, `ToolResult`, `PermissionCategory`; the `HealthCheck` protocol and `HealthStatus` with available, unavailable and unknown variants each carrying a safe reason.
  - _Depends on: 1.3_
  - _Requirements: 7.1, 7.2, 8.2, 8.7, 9.1_

- [x] 4.2 Implement `domain/tooling/registry.py`: register tools and features, expose tool specifications, validate invocation arguments against each schema, and dispatch. Rejects an unknown tool and invalid arguments with typed results rather than exceptions.
  - _Depends on: 4.1_
  - _Requirements: 7.1, 8.2, 8.7_

- [x] 4.3 Implement the two m01 tools: `features/capability_status/` exposing a functional tool that reports Mellow's own capabilities and health, and `features/screen_stub/` exposing a registered screen tool whose health check always reports unavailable with a reason and which captures nothing. Each registers through a single `register(registry)`.
  - _Depends on: 4.2_
  - _Requirements: 7.4, 8.5, 8.6_

- [x] 4.4 Implement `domain/self_model/manifest.py`: generate the Capability Manifest from the registry and health results, listing every registered capability with id, description, permission category and availability, retaining unavailable capabilities with their reason. No hand-written capability list exists anywhere in the project.
  - _Depends on: 4.2, 4.1_
  - _Requirements: 7.1, 7.2, 7.4, 7.5_

- [x] 4.5 Implement `domain/health/monitor.py`: run bounded health checks for every configured provider and registered tool concurrently, isolate timeouts and unexpected errors into unknown or unavailable results, detect availability transitions and emit a health-changed trace event per transition. No check failure propagates out.
  - _Depends on: 4.1, 3.4_
  - _Requirements: 9.1, 9.2, 9.3, 9.5_

- [x] 4.6 Implement `application/queries.py`: the manifest query and the health-report query used by the Interface API and the capability-status tool.
  - _Depends on: 4.4, 4.5_
  - _Requirements: 7.3, 9.4_

- [x] 4.7 Write `tests/unit/test_registry_and_manifest.py` and `tests/unit/test_health_monitor.py`: registration, schema rejection, manifest contents across health states, the screen stub reporting unavailable without capturing, transition events, and a hanging or raising check leaving the service running.
  - _Depends on: 4.6, 4.3_
  - _Requirements: 2.3, 7.1, 7.2, 7.4, 8.5, 8.6, 9.1, 9.3, 9.5_

- [x] 4.8 **CP3 checkpoint.** Run `mellow-verify`. Write the journal entry and `docs/evidence/m01-cp3-capabilities.md`. Commit `checkpoint(m01): add capability manifest and health checks` and push.
  - _Depends on: 4.7_
  - _Requirements: 1.1, 1.2, 3.2_

### 5. Reasoning loop and context (CP4)

- [x] 5.1 Implement `domain/time_context.py`: timezone-aware current local date and time from the `Clock` port using the configured Owner timezone, plus elapsed time since the previous request in this process. No geographic timezone is hard-coded, and no instruction to mention elapsed time is produced.
  - _Depends on: 1.3, 1.4_
  - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5_

- [x] 5.2 Implement `application/context_assembler.py`: build the model request from the configured persona, the Capability Manifest, the Time Context and the in-session turns, within the configured token budget, including higher-priority content first. Session state is in-process only; durable memory is m02.
  - _Depends on: 4.4, 5.1, 2.1_
  - _Requirements: 5.1, 7.3, 8.2, 10.1, 10.3_

- [x] 5.3 Implement `application/reasoning_loop.py`: one path per request. Offer every available tool specification each turn, stream text deltas, handle native tool calls by validating arguments and dispatching through the registry, append results and continue up to the configured maximum tool rounds, then force a final text answer. Mark the response complete, incomplete or cancelled. No keyword or phrase routing exists in this module or anywhere else.
  - _Depends on: 5.2, 4.2, 2.6_
  - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 8.1, 8.2, 8.3, 8.5_

- [x] 5.4 Add reasoning-loop trace emission: input received, context assembled, each model call, each tool invoked and its result with validated arguments, status and duration, reply deltas, and the final outcome. Each event is emitted before the next stage begins.
  - _Depends on: 5.3, 3.4_
  - _Requirements: 6.1, 6.6, 8.7_

- [x] 5.5 Write `tests/integration/test_reasoning_loop.py`: ordinary reply, single tool call, multiple tool rounds, round limit reached, unavailable tool reported as unavailable rather than nonexistent, provider fallback mid-request, cancellation, truncated stream, and invalid tool arguments.
  - _Depends on: 5.4, 2.2, 4.3_
  - _Requirements: 5.1, 5.3, 5.4, 5.5, 8.1, 8.3, 8.5, 9.2_

- [x] 5.6 Write `tests/integration/test_routing_paraphrases.py`: with the scripted fake, several phrasings of the same intent reach the same tool decision, and a screen-related question reaches the screen tool rather than a reply denying the capability exists.
  - _Depends on: 5.5_
  - _Requirements: 8.3, 8.4, 8.5_

- [ ] 5.7 **CP4 checkpoint.** Run `mellow-verify`. Write the journal entry and `docs/evidence/m01-cp4-reasoning.md`. Commit `checkpoint(m01): implement single reasoning loop with tool calling` and push.
  - _Depends on: 5.6_
  - _Requirements: 1.1, 1.2, 3.2_

### 6. Core API and terminal interfaces (CP5)

- [x] 6.1 Implement `interfaces/api/`: a Starlette application bound to loopback only, authenticated by a per-launch token written to a user-only file, exposing a streamed chat endpoint, a manifest endpoint, a health endpoint, a trace replay endpoint and a live trace WebSocket. A non-loopback bind address is refused at startup.
  - _Depends on: 5.4, 4.6, 3.5_
  - _Requirements: 5.1, 6.5, 7.3, 9.4_

- [x] 6.2 Implement `interfaces/cli_chat.py`: prompt input, incremental rendering of streamed replies, cancellation returning to an input-ready state, concise typed provider failures that leave the terminal usable, and capability and health output. Rendering only; no business logic.
  - _Depends on: 6.1_
  - _Requirements: 3.1, 5.2, 5.5, 5.6, 7.3, 9.4_

- [x] 6.3 Implement `interfaces/cli_trace.py`: subscribe to the live trace WebSocket, render each event kind readably with its sequence and timing, reconnect on drop without losing its place, filter by trace, and show provider failures and fallbacks without keys or raw bodies.
  - _Depends on: 6.1_
  - _Requirements: 3.1, 6.4, 6.6_

- [x] 6.4 Implement `interfaces/launcher.py` and the `mellow` entry point: start one Core Service, then open exactly one Chat terminal and one Trace terminal passing the per-launch token; shut down cleanly; refuse to start a second Core Service against the same store.
  - _Depends on: 6.2, 6.3_
  - _Requirements: 6.3_

- [x] 6.5 Write `tests/integration/test_interfaces.py`: streamed response delivery, live trace delivery to a subscriber, reconnect, cancellation, recovery after a no-provider failure, token rejection of an unauthenticated client, and refusal of a non-loopback bind.
  - _Depends on: 6.4_
  - _Requirements: 5.2, 5.5, 5.6, 6.3, 6.4, 6.5_

- [x] 6.6 **CP5 checkpoint.** Run `mellow-verify`, then manually launch `mellow` and confirm two terminals appear, a reply streams in one while its decision path streams in the other, and cancellation leaves the chat usable. Write the journal entry and `docs/evidence/m01-cp5-terminals.md` including the manual observation. Commit `checkpoint(m01): add chat and trace terminals` and push.
  - _Depends on: 6.5_
  - _Requirements: 1.1, 1.2, 3.2, 6.3, 6.4_

### 7. Evaluation harness and build gate (CP6)

- [x] 7.1 Implement `evals/harness/models.py`: `Scenario`, `ScenarioGroup`, scorer protocol, `Baseline`, `EvaluationRun` and group result types. Fictional fixtures only; no Owner data path is reachable from the harness.
  - _Depends on: 1.3_
  - _Requirements: 1.3, 1.4, 1.5, 1.6_

- [x] 7.2 Implement `evals/harness/runner.py`: execute each scenario against the Core Service with the scripted fake wired in, isolated configuration and a temporary store, recording per-scenario score, latency and token usage.
  - _Depends on: 7.1, 5.4, 2.2_
  - _Requirements: 1.1, 1.6, 4.7_

- [x] 7.3 Implement `evals/harness/report.py`: render the report card with per-group pass count, score, delta against the previous run, latency, token usage, overall verdict, build identifier and timestamp; persist each run to `evals/runs/` and to the store.
  - _Depends on: 7.2, 3.3_
  - _Requirements: 1.3, 1.4, 3.2_

- [x] 7.4 Implement `evals/harness/gate.py`: compare each group against its recorded baseline, fail when any test failed or any group scores below baseline, and name the failing test or group. Baselines change only through an explicit command that records the reason.
  - _Depends on: 7.3_
  - _Requirements: 1.2_

- [x] 7.5 Write the m01 scenario set in `evals/scenarios/`: provider fallback, stream completion and truncation, capability-manifest truth, paraphrased tool routing, unavailable screen stub, health-failure isolation, trace completeness and ordering, and trace secret safety. Record initial baselines from the first real run.
  - _Depends on: 7.4, 5.6, 4.7_
  - _Requirements: 1.5, 4.4, 5.4, 6.6, 7.4, 8.3, 8.4, 9.5_

- [x] 7.6 Wire the harness into `tools/verify.py` as the final stage so `mellow-verify` runs architecture checks, tests, then evaluation, and returns non-zero on any failure.
  - _Depends on: 7.5, 1.6_
  - _Requirements: 1.1, 1.2, 1.6, 2.2_

- [x] 7.7 Write `tests/unit/test_eval_gate.py`: a passing run reports pass; a deliberately broken scenario and a deliberately lowered score each fail the build and name the regressed group; run persistence and delta computation across two runs.
  - _Depends on: 7.6_
  - _Requirements: 1.2, 1.3, 1.4_

- [x] 7.8 **CP6 checkpoint.** Run `mellow-verify`; demonstrate the gate by temporarily breaking one scenario, confirming rejection, then restoring it. Write the journal entry and `docs/evidence/m01-cp6-evaluation.md` with the report card pasted verbatim. Commit `checkpoint(m01): add evaluation regression gate` and push.
  - _Depends on: 7.7_
  - _Requirements: 1.1, 1.2, 1.3, 3.2_

### 8. Property-based verification (CP7)

- [ ] 8.1 Write `tests/property/test_provider_fallback.py` for **Design Property 1**: for any provider chain and failure pattern, the provider used is the first non-failing entry in order, and an exhausted chain yields a single typed error.
  - _Depends on: 2.5_
  - _Requirements: 4.4_

- [ ] 8.2 Write `tests/property/test_no_secret_leak.py` for **Design Property 2**: for any provider failure and any configured secret values, neither the typed error message nor any emitted trace event contains a secret value or a raw response body.
  - _Depends on: 2.4, 3.2_
  - _Requirements: 4.5, 6.6_

- [ ] 8.3 Write `tests/property/test_model_call_traced.py` for **Design Property 3**: every completed or failed model call has exactly one model-call trace event carrying provider, model, task, latency, token usage when reported and fallback status.
  - _Depends on: 2.6, 3.4_
  - _Requirements: 4.6_

- [ ] 8.4 Write `tests/property/test_trace_order.py` for **Design Property 4**: for any handled request, trace sequence numbers strictly increase from the first, every event carries the required fields with a timezone-aware UTC timestamp, and the required kinds appear in their defined order.
  - _Depends on: 3.4, 5.4_
  - _Requirements: 6.1, 6.2_

- [ ] 8.5 Write `tests/property/test_trace_replay.py` for **Design Property 5**: reading a stored trace reproduces the emitted events in the emitted order.
  - _Depends on: 3.5_
  - _Requirements: 6.5_

- [ ] 8.6 Write `tests/property/test_tools_equal_manifest.py` for **Design Property 6**: for any registry composition and health states, the tool specifications offered to the model are exactly the capabilities the manifest marks available, and the manifest is present in every request.
  - _Depends on: 5.2, 4.4_
  - _Requirements: 7.3, 8.2_

- [ ] 8.7 Write `tests/property/test_manifest_completeness.py` for **Design Property 7**: every registered capability appears in the manifest with its required fields, and an unavailable capability is marked unavailable with a reason rather than removed.
  - _Depends on: 4.4_
  - _Requirements: 7.2, 7.4, 8.5, 9.2_

- [ ] 8.8 Write `tests/property/test_tool_invocation_traced.py` for **Design Property 8**: every tool invocation produces a tool-invoked event and a matching tool-result event carrying name, validated arguments, status and duration.
  - _Depends on: 5.4_
  - _Requirements: 8.7_

- [ ] 8.9 Write `tests/property/test_health_degrades_safely.py` for **Design Property 9**: for any health check that times out or raises, the component is reported unknown or unavailable, no exception escapes, and the service keeps handling requests.
  - _Depends on: 4.5_
  - _Requirements: 9.5_

- [ ] 8.10 Write `tests/property/test_health_transitions.py` for **Design Property 10**: any change in a component's availability between checks emits a health-changed trace event describing the transition.
  - _Depends on: 4.5, 3.4_
  - _Requirements: 9.3_

- [ ] 8.11 Write `tests/property/test_timestamps.py` for **Design Property 11**: every emitted trace event timestamp is timezone-aware UTC and round-trips through the store unchanged.
  - _Depends on: 3.3_
  - _Requirements: 10.4_

- [ ] 8.12 Write `tests/property/test_truncated_incomplete.py` for **Design Property 12**: any stream ending without a normal completion marker yields a response marked incomplete.
  - _Depends on: 5.3, 2.2_
  - _Requirements: 5.4_

- [ ] 8.13 Write `tests/property/test_eval_gate_faithful.py` for **Design Property 13**: for any set of test outcomes and group scores with baselines, the verdict fails exactly when some test failed or some group scored below baseline, and the report names the failure.
  - _Depends on: 7.4_
  - _Requirements: 1.2_

- [ ] 8.14 **CP7 checkpoint.** Run `mellow-verify` and confirm all 13 properties execute with at least 100 examples each. Write the journal entry and `docs/evidence/m01-cp7-properties.md` recording example counts and any seed that surfaced a defect. Commit `checkpoint(m01): verify m01 correctness properties` and push.
  - _Depends on: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 8.9, 8.10, 8.11, 8.12, 8.13_
  - _Requirements: 1.1, 1.2, 3.2_

### 9. Live qualification and milestone verification (CP8)

- [ ] 9.1 Implement `tools/benchmark_providers.py`: a credential-safe live runner that exercises each configured candidate (Groq, OpenRouter, NVIDIA, local Bionic or LM Studio) against the m01 routing scenarios with fictional prompts only, recording nothing that could identify the Owner and printing no key material. Marked `live` and excluded from the default suite.
  - _Depends on: 7.5, 2.3_
  - _Requirements: 3.1, 4.3, 4.6, 8.4_

- [ ] 9.2 Confirm the local server's real interface: probe `LOCAL_BASE_URL` for the OpenAI-compatible chat endpoint, record the observed shape and port for Bionic, and correct configuration if it differs without changing the `ChatModel` contract.
  - _Depends on: 9.1_
  - _Requirements: 4.3, 9.1_

- [ ] 9.3 Run the benchmark and record results: per provider and model, tool-call correctness on the routing scenarios, first-token and completion latency, fallback behaviour and observed free-tier limits. Label every figure `live`, state the sample size, and record that a single run is a sample rather than a benchmark.
  - _Depends on: 9.2_
  - _Requirements: 1.3, 3.2, 4.6_

- [ ] 9.4 Select the initial brain model and fallback order from the recorded evidence and write the Decision Record resolving O4 and M1-D6, citing the real measurements. Update the default provider chains in configuration.
  - _Depends on: 9.3_
  - _Requirements: 2.4, 4.2, 4.4_

- [ ] 9.5 Run clean-install verification: fresh virtual environment, non-editable install from a clean checkout, `mellow-verify` offline with no credentials present, confirming the suite and the harness pass without network access.
  - _Depends on: 9.4_
  - _Requirements: 1.1, 1.6, 2.1, 2.2_

- [ ] 9.6 **CP8 checkpoint and milestone verification.** Run the two-terminal manual acceptance scenario; write `docs/evidence/m01-acceptance.md` with every command, result, measurement, skipped check and known limitation; update the README to describe only verified m01 capabilities and state plainly that memory, vision, dashboard, avatar, voice and external actions are not implemented. Write the journal entry, commit `checkpoint(m01): qualify live providers and record m01 verification` and push. Report readiness for Owner review; do not mark the milestone accepted.
  - _Depends on: 9.5, 8.14_
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 6.3, 6.4, 7.3, 9.4_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "1.3"] },
    { "id": 2, "tasks": ["1.4", "1.5"] },
    { "id": 3, "tasks": ["1.6", "2.1", "3.1", "4.1", "7.1"] },
    { "id": 4, "tasks": ["1.7", "2.2", "2.3", "2.4", "3.2", "3.3", "4.2", "5.1"] },
    { "id": 5, "tasks": ["1.8", "2.5", "3.4", "4.3", "8.11"] },
    { "id": 6, "tasks": ["2.6", "3.5", "4.4", "4.5", "8.1", "8.2"] },
    { "id": 7, "tasks": ["2.7", "3.6", "4.6", "5.2", "8.3", "8.5", "8.7", "8.9", "8.10"] },
    { "id": 8, "tasks": ["2.8", "3.7", "4.7", "5.3", "8.6"] },
    { "id": 9, "tasks": ["4.8", "5.4", "8.12"] },
    { "id": 10, "tasks": ["5.5", "7.2", "8.4", "8.8"] },
    { "id": 11, "tasks": ["5.6", "7.3"] },
    { "id": 12, "tasks": ["5.7", "6.1", "7.4"] },
    { "id": 13, "tasks": ["6.2", "6.3", "7.5", "8.13"] },
    { "id": 14, "tasks": ["6.4", "7.6"] },
    { "id": 15, "tasks": ["6.5", "7.7", "9.1"] },
    { "id": 16, "tasks": ["6.6", "7.8", "9.2"] },
    { "id": 17, "tasks": ["8.14", "9.3"] },
    { "id": 18, "tasks": ["9.4"] },
    { "id": 19, "tasks": ["9.5"] },
    { "id": 20, "tasks": ["9.6"] }
  ]
}
```

## Notes

- Every task is implementation, integration, testing, benchmarking or verification work. No task marks m01 accepted; acceptance is the Owner's decision after CP8.
- Each task's `_Depends on_` line is the binding order. The wave graph above is the same information arranged for parallel execution: tasks in one wave have no dependency on each other.
- Checkpoint tasks (1.8, 2.8, 3.7, 4.8, 5.7, 6.6, 7.8, 8.14, 9.6) are the only tasks that commit and push, and each requires its full command list to pass plus a journal entry and an evidence record written from real output.
- All work happens on `milestone/m01-brain`. `main` stays stable until the Owner accepts m01.
- Live provider work (9.1–9.4) uses the Owner's local `.env`. Keys never enter source, fixtures, traces, reports or commits.
- If Bionic's interface differs from the configured OpenAI-compatible shape, task 9.2 records the observed interface and adjusts configuration without changing the Provider Layer contract.
- The 13 property tasks (8.1–8.13) map one-to-one to the design's 13 correctness properties and may be written as soon as the code each one verifies is complete, which is why they appear across several waves rather than only at the end.
