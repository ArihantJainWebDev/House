# Design Document

## Overview

m01-brain is the first build of Mellow and the foundation every later milestone sits on. It delivers a tested Python Core Service that holds one streaming conversation through a single Reasoning Loop, calls only free models through a replaceable Provider Layer, emits a live trace to a second terminal, knows its own capabilities from a generated manifest, reports component health, and is gated on every build by an epoch-style Evaluation Harness.

This design inherits the platform design (`../mellow-platform/design.md`) without contradiction. It details only the m01 slice: Requirements 1–10 of this child spec, which implement parent Requirements 1–10 and Features F1–F11. It builds the ports and layers the platform defines, but implements only the adapters and services m01 needs. Memory, retrieval, encryption, real vision, external actions, the Dashboard, the avatar, and voice are explicitly deferred; where a later seam is required now, m01 provides a non-functional stub that reports itself unavailable.

### What m01 deliberately excludes

No personal conversation history is retained as memory, no embeddings or semantic retrieval, no sensitive-data classifier, no screenshots or real screen reading, no OS or browser actions, no Dashboard or avatar UI, no voice. The Trace Store persists events for replay, and chat history within a single running session is kept in memory only; durable personal memory is m02.

### Key decisions (m01-specific; platform decisions D1–D13 still apply)

| # | Decision | Choice | Reason |
| --- | --- | --- | --- |
| M1-D1 | Reasoning style | Native tool-calling loop: the brain model is offered every available Tool each turn and chooses via function calls, bounded to a max tool-round count | Fulfils "one brain, all tools" (Req 8); avoids the keyword routing that stranded screen questions in both reference projects |
| M1-D2 | Local model naming | One `LOCAL_BASE_URL` env var for the local OpenAI-compatible server (LM Studio or Bionic) | The adapter only needs a `/v1` endpoint; the concrete app is interchangeable |
| M1-D3 | Chat history scope in m01 | Kept in process memory for the running session only; not persisted as memory | Session continuity is demonstrable now; durable memory and resume-across-restart are m02 (parent Req 11) |
| M1-D4 | Screen seam | A registered but non-functional screen Tool whose health check always reports unavailable | Proves the manifest/health/routing path end to end without building vision (Req 8.6) |
| M1-D5 | Deterministic evaluation | Offline Scenarios run against scripted provider fakes that replay fixed tool-call and text sequences | Makes routing and trace behavior testable without a live, non-deterministic model (Req 1.6, 4.7) |
| M1-D6 | Brain model selection | Chosen at the end of m01 by live benchmark across Groq, OpenRouter, NVIDIA against the routing Scenarios; recorded in a Decision Record | Resolves platform open decision O4 by measurement, not preference |
| M1-D7 | Terminal launch | A launcher process starts the Core Service, then opens the Chat terminal and the Trace terminal, the Trace terminal subscribing over WebSocket | Satisfies the two-terminal requirement (Req 6.3) while keeping one Core Service (platform D1) |

## Architecture

### m01 process and layers

```mermaid
flowchart TD
    subgraph Launch
        L[launcher] --> CHAT[Chat CLI terminal]
        L --> TRC[Trace CLI terminal]
        L --> CORE
    end
    CHAT -->|HTTP stream + WS| API
    TRC -->|WS subscribe| API
    subgraph CORE[Core Service]
        API[Interface API] --> RL[Reasoning Loop]
        RL --> CA[Context Assembler]
        RL --> TR[Tool Registry]
        RL --> PL[Provider Layer]
        SM[Self Model] --> RL
        SM --> CA
        HC[Health monitor] --> SM
        RL --> TE[Trace emitter]
        TE --> TS[(Trace Store SQLite)]
        TE --> BUS[In-process trace bus]
        API --> BUS
    end
    PL --> AD1[OpenAI-compatible HTTP adapter]
    PL --> FAKE[Scripted provider fake - tests]
    AD1 --> HOSTED[Groq / OpenRouter / NVIDIA free]
    AD1 --> LOCAL[Local server LM Studio / Bionic]
    TR --> STATUS[status tool - functional]
    TR --> SCREEN[screen stub - unavailable]
    EVAL[Evaluation Harness] -.offline.-> CORE
```

The Core Service owns everything below the Interface API. The two terminals are thin clients. The launcher is the only piece that opens windows. Offline tests and the Evaluation Harness drive the Core Service directly through its application layer with the scripted fake wired in place of the HTTP adapter.

### Layer placement (platform dependency rule enforced by import-linter)

| Layer | m01 contents |
| --- | --- |
| `interfaces` | `api` (HTTP + WS), `cli_chat`, `cli_trace`, `launcher` |
| `application` | `reasoning_loop`, `context_assembler` |
| `domain` | `self_model`, `tooling` (registry + base), `trace` (events, emitter, bus), `health` |
| `ports` | `ChatModel`, `TraceSink`, `Tool`, `Clock`, `HealthCheck` |
| `adapters` | `http_model` (OpenAI-compatible), `provider_fake`, `sqlite_trace_store`, `system_clock` |
| `bootstrap` | `settings`, `wiring`, `features` registry, `launcher` entry |
| `shared` | `types`, `errors`, `ids`, `tokens` |

`domain` never imports `adapters`; only `bootstrap` names concrete adapters. A dependency going the wrong way fails the build (Req 2.2).

### Request flow

```mermaid
sequenceDiagram
    participant U as Chat CLI
    participant API as Interface API
    participant RL as Reasoning Loop
    participant SM as Self Model
    participant PL as Provider Layer
    participant TR as Tool Registry
    participant TE as Trace emitter
    U->>API: POST /chat (message)
    API->>RL: handle(request)
    RL->>TE: input.received
    RL->>SM: current manifest + time context
    RL->>RL: assemble context (persona, manifest, time, session turns)
    RL->>TE: context.assembled
    loop up to max tool rounds
        RL->>PL: stream(messages, tool specs, task=chat)
        PL->>TE: model.call (provider, model, latency, tokens, fallback)
        PL-->>RL: tool_call?  or  text delta
        alt tool call
            RL->>TR: invoke(tool, validated args)
            TR->>TE: tool.invoked / tool.result
            RL->>RL: append tool result
        else text
            RL-->>API: stream delta
            API-->>U: delta
        end
    end
    RL->>TE: reply.completed (or reply.incomplete)
```

Every stage emits its trace event before the next begins, so a crash leaves a readable partial trace. The loop stops at a configured maximum number of tool rounds and then forces a final text answer.

## Components and Interfaces

### Ports (m01 subset of the platform ports)

```python
class ChatModel(Protocol):
    async def stream(self, req: ModelRequest) -> AsyncIterator[ModelEvent]: ...
        # ModelEvent is a text delta, a tool-call, a usage report, or a done/error marker

class Tool(Protocol):
    name: str
    description: str
    permission: PermissionCategory       # m01 capabilities are all "none"
    schema: dict                         # JSON schema for arguments
    def health(self) -> HealthStatus: ...
    async def invoke(self, args: dict, ctx: ToolContext) -> ToolResult: ...

class TraceSink(Protocol):
    def emit(self, event: TraceEvent) -> None: ...

class HealthCheck(Protocol):
    name: str
    async def check(self) -> HealthStatus: ...   # available | unavailable(reason) | unknown(reason)

class Clock(Protocol):
    def now_utc(self) -> datetime: ...           # timezone-aware UTC
```

Each port has a contract-test suite (Req 2.3) that both the real adapter and the fake must pass.

### Core components

| Component | Responsibility | Child requirements |
| --- | --- | --- |
| Interface API | HTTP `/chat` (streamed), `/health`, `/manifest`, `/trace/{id}` replay; WebSocket `/trace` live feed; per-launch token auth; loopback bind | 5, 6, 9 |
| Launcher | Start Core Service, open Chat and Trace terminals, pass the per-launch token | 6.3 |
| Reasoning Loop | One path per request; offers all available Tools; bounded tool rounds; streams reply; marks complete/incomplete | 5, 8 |
| Context Assembler | Build the model request: persona, Capability Manifest, Time Context, in-session turns | 7.3, 8.2, 10 |
| Provider Layer | Per-task provider/model selection, fallback chain, typed errors, trace of each call | 4 |
| Tool Registry | Register Tools, expose specs and manifest view, dispatch invocations, validate args | 7, 8 |
| Self Model | Generate Capability Manifest from the registry; aggregate health; emit transitions | 7, 9 |
| Health monitor | Run bounded per-provider and per-Tool health checks; never let a check crash the service | 9 |
| Trace emitter + Trace Store + bus | Ordered events, SQLite persistence, live fan-out, replay | 6 |
| Evaluation Harness | Scenario runner, scoring, baselines, run history, report card, build gate | 1 |
| Feature registry | Static list binding Tools, scenarios, and health checks into the Core Service | 2, 7, 8 |

### Provider Layer

- Model Tasks in m01: `chat` and `evaluation`. Each maps to an ordered list of `{provider, model}` in configuration.
- An adapter call fails over to the next entry on timeout, 429, 5xx, connection error, or malformed stream. A 4xx configuration or auth error fails fast with a typed error (no silent fallback that hides misconfiguration).
- All provider errors are normalized to typed `ProviderError` variants carrying a short code and safe message. Raw bodies, headers, and keys are never included (Req 4.5).
- Every call emits a `model.call` trace event with provider, model, task, latency, token usage when the provider reports it, and whether it was a fallback (Req 4.6).
- The scripted fake implements the same `ChatModel` port and replays a fixed sequence of tool-calls and text, so routing and trace tests are deterministic.

### Capability Manifest and Self Model

```mermaid
flowchart LR
    FR[Feature registry: tools + health checks] --> GEN[Manifest generator]
    HC[Health monitor results] --> GEN
    GEN --> MAN[Capability Manifest]
    MAN --> CA[Context Assembler]
    MAN --> API_M[/manifest endpoint/]
```

The manifest is generated from the registry at startup and refreshed when health changes. It lists every registered capability with id, description, permission category, and availability. An unavailable capability stays listed with a reason; it is never dropped (Req 7.4). There is no second hand-written capability list; the generator is the only source (Req 7.5). The Context Assembler places the manifest into every request so the brain always answers capability questions from truth (Req 7.3, 8.2).

### Trace

```python
@dataclass(frozen=True)
class TraceEvent:
    trace_id: str
    seq: int                 # strictly increasing within a trace
    at: datetime             # timezone-aware UTC
    kind: str                # input.received, context.assembled, model.call,
                             # tool.invoked, tool.result, reply.delta,
                             # reply.completed, reply.incomplete, health.changed
    data: dict               # schema per kind; no secrets, no raw bodies
```

Events are appended to the Trace Store (SQLite) and published on the in-process bus; the WebSocket `/trace` endpoint relays them to the Trace terminal live. Replay reads stored events for a `trace_id` in sequence order. A redaction guard strips known secret-shaped values before any event is emitted.

## Data Models

m01 stores only traces and evaluation runs. No personal data is persisted.

```mermaid
erDiagram
    traces ||--o{ trace_events : contains
    builds ||--o{ eval_runs : evaluated_by
    eval_runs ||--o{ eval_group_results : contains
```

| Table | Columns | Notes |
| --- | --- | --- |
| `traces` | id, started_at, request_summary | one row per handled request |
| `trace_events` | trace_id, seq, at, kind, data_json | append-only; PK (trace_id, seq) |
| `builds` | id, version, commit, built_at | |
| `eval_runs` | id, build_id, started_at, summary_json, verdict | mirrors `evals/runs/<id>.json` |
| `eval_group_results` | run_id, group, score, passed, total, baseline, delta | |
| `schema_migrations` | version, applied_at | versioned migration log |

Configuration (`settings`) is loaded from `.env` then environment, with environment winning, and performs no I/O at import. Secrets carry no `repr`. The `.env` file is gitignored; a committed `.env.example` documents the variables.

## Error Handling

| Situation | Behavior |
| --- | --- |
| Provider timeout / 429 / 5xx / bad stream | Fail over to the next configured provider; trace records the fallback |
| Provider 4xx auth/config error | Fail fast with a typed error naming the misconfiguration; no fallback |
| All providers for a task fail | Typed `ProviderUnavailable`; Chat shows a concise message; terminal stays usable |
| Stream ends before completion | Response marked incomplete; partial text shown as incomplete; trace `reply.incomplete` |
| Owner cancels | Active stream aborted; `reply.incomplete` with reason cancelled; input-ready |
| Tool args fail schema validation | Tool not invoked; typed tool error returned to the model; trace records the rejection |
| Tool raises or times out | `tool.result` with error status; loop continues within the round limit |
| Tool unavailable (e.g. screen stub) | Manifest marks it unavailable; loop reports unavailable; never claims nonexistent |
| Health check hangs or raises | Component reported unknown/unavailable; service keeps running |
| Trace Store write fails | Event still delivered to the live bus; failure logged without secrets; request continues |
| Secret-shaped value in event data | Redaction guard replaces it before emit |
| Migration fails | Transaction rolls back; Core Service refuses to start and names the failing migration |

No error surfaced to the Owner or into a trace contains API keys, tokens, or raw provider bodies.

## Testing Strategy

| Layer | Tool | Runs | Proves |
| --- | --- | --- | --- |
| Unit | pytest | every build, offline | Each unit behaves as specified |
| Property | Hypothesis, ≥100 examples each | every build, offline | The invariants below hold across generated inputs |
| Contract | pytest per port | every build, offline | Real adapters and the fake satisfy each port |
| Integration | pytest, fake provider, temp SQLite | every build, offline | Streaming, trace fan-out, replay, and routing work end to end |
| Architecture | import-linter | every build | Layer and feature-isolation rules hold |
| Offline Scenarios | Evaluation Harness, scripted fakes | every build | Routing and trace behavior do not regress |
| Live Scenarios | Evaluation Harness, real free providers | on demand, recorded | Real tool-call accuracy, latency, token use; selects the brain model (M1-D6) |
| Manual | scripted two-terminal demo | milestone review | Owner acceptance |

The Build Pipeline runs every "every build" layer locally and in GitHub Actions on `windows-latest`, and fails on any failure (Req 1.1, 1.2).

## Correctness Properties

The properties below come from the m01 prework. Only criteria classified PROPERTY appear here; EXAMPLE, EDGE_CASE, INTEGRATION, and SMOKE criteria are covered by the matching test layer above. Each property maps to one Hypothesis test running at least 100 examples. These refine the platform-level properties for the m01 scope.

### Property 1: Fallback selects the first healthy provider
For any configured provider chain for a task and any pattern of per-provider retryable failures, the provider whose result is used is the first entry in order that does not fail, and if every entry fails the result is a single typed error.
**Validates: Requirements 4.4**

### Property 2: Errors never leak secrets
For any provider failure and any configured API keys or secret values, the resulting typed error message and every emitted trace event contain none of those secret values and no raw response body.
**Validates: Requirements 4.5, 6.6**

### Property 3: Every model call is traced with its metadata
For any completed or failed model call, exactly one `model.call` trace event exists for it carrying provider, model, task, latency, token usage when reported, and fallback status.
**Validates: Requirements 4.6**

### Property 4: Trace events are ordered and well-formed
For any handled request, its trace events have strictly increasing sequence numbers starting from the first, every event carries a trace id, sequence, timezone-aware UTC timestamp, kind, and data object, and the required kinds appear in their defined order.
**Validates: Requirements 6.1, 6.2**

### Property 5: Replay reproduces the emitted trace
For any handled request, reading the stored trace reproduces the same events in the same order that were emitted live.
**Validates: Requirements 6.5**

### Property 6: Offered tools equal the available manifest capabilities
For any registry composition and any set of tool health states, the tool specifications offered to the model for a request are exactly the capabilities the manifest marks available, and the manifest is present in every request.
**Validates: Requirements 7.3, 8.2**

### Property 7: Unavailable capabilities remain known
For any set of tool health states, every registered capability appears in the manifest with its id, description, permission category, and availability, and an unavailable capability is marked unavailable with a reason rather than removed.
**Validates: Requirements 7.2, 7.4, 8.5, 9.2**

### Property 8: Tool invocations are fully traced
For any tool invocation the Reasoning Loop performs, a `tool.invoked` event and a matching `tool.result` event exist carrying the tool name, validated arguments, result status, and duration.
**Validates: Requirements 8.7**

### Property 9: Health failures degrade safely
For any health check that times out or raises, the component is reported as unknown or unavailable, no exception escapes the health monitor, and the Core Service continues handling requests.
**Validates: Requirements 9.5**

### Property 10: Availability transitions are traced
For any change in a component's availability between checks, a `health.changed` trace event is emitted describing the transition.
**Validates: Requirements 9.3**

### Property 11: Trace timestamps are timezone-aware UTC and stable
For any emitted trace event, its timestamp is timezone-aware, expressed in UTC, and round-trips through the Trace Store without change.
**Validates: Requirements 10.4**

### Property 12: Truncated streams are marked incomplete
For any model stream that ends without a normal completion marker, the response is marked incomplete rather than complete.
**Validates: Requirements 5.4**

### Property 13: The evaluation gate is a faithful function of results
For any set of test outcomes and Scenario group scores with baselines, the build verdict is a failure exactly when some test fails or some group scores below its baseline, and the report identifies the failing test or group.
**Validates: Requirements 1.2**
