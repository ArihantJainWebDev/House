# Design Document

## Overview

This is the platform-level design for Mellow. It defines the architecture every child specification builds inside: process layout, layers and dependency rules, how features plug in, the data architecture, the model and tool path, the self model, the safety boundaries, and the verification system. Child designs inherit everything here and add detail for their own features. They do not contradict it; a change here requires a Decision Record.

The design covers parent Requirements 1–59. Requirements 1–3 and 25 shape the whole structure; every other requirement maps to a feature module described in [Feature modules](#feature-modules).

### Key decisions

| # | Decision | Chosen | Main alternative | Reason |
| --- | --- | --- | --- | --- |
| D1 | Process model | One local **Core Service** process; every Interface is a client | Each interface embeds its own logic (Mellow v2 subprocess per UI) | One conversation, one memory, one trace, one permission system across CLI, dashboard, island, desktop ghost, and phone (Req 5.5, 8.1) |
| D2 | Interface protocol | HTTP + WebSocket on loopback with a per-launch token | Pipes / stdin framing | Works for Python CLI, web dashboard, C# native shell, and later a phone through a paired tunnel |
| D3 | Architecture style | Ports and adapters, with features as self-contained modules registered in a static registry | Plugin framework with dynamic loading | Add or remove a feature by adding or removing one folder and one registry line (Req 2.3) without the complexity of runtime plugins |
| D4 | Reasoning | One Reasoning Loop using model tool calling; all tools offered every turn | Keyword routing or a classifier choosing a model | The Gyrlick and Mellow v2 failure: routing stranded screen questions at a blind model (Req 8) |
| D5 | Model access | One OpenAI-compatible HTTP adapter configured per provider (OpenRouter, NVIDIA, Groq, LM Studio) | Provider SDKs | All four expose the same chat-completions shape; one tested adapter, no SDK churn (Req 4) |
| D6 | System of record | SQLite in WAL mode, append-oriented schema, versioned migrations | Postgres, document store | Zero install, single file, proven in Mellow v2, fast enough for one user at millions of rows |
| D7 | Vector search | A `VectorIndex` port with a benchmarked implementation selected in m02 | Committing now to one library | The 1M-record guarantee (Req 14) must be decided by measurement on the Owner's 12 GB laptop, not by preference |
| D8 | Embeddings | Local embedding model, called through a port | Hosted embeddings | Embedding every memory through a hosted API would leak data and burn quota |
| D9 | Capability truth | Capability Manifest generated from the feature registry at startup | Capabilities described in the system prompt | A prompt can drift from the code; a generated manifest cannot (Req 7.4) |
| D10 | Native surfaces | Island and Desktop Companion share one C# WPF shell reused from Mellow v2 | Electron or Tauri | Non-activating, click-through, always-on-top windows are mature in WPF; the ghost rig already exists there |
| D11 | Dashboard | Web application served by the Core Service; Room rendered with WebGL | Native WPF dashboard | Faster to build a rich, decorated, spacious UI; the same UI later works on the phone |
| D12 | Sensitivity default | Fail closed: if classification is uncertain or unavailable, content is treated as Sensitive Data | Fail open | A free-tier provider seeing a password once is unrecoverable (Req 15) |
| D13 | Tests | pytest, Hypothesis for property tests, import-linter for layer rules, custom Evaluation Harness | unittest only | Property tests and layer enforcement are required by Req 1 and 2 |

### Open decisions (resolved by measurement inside the named child spec)

| # | Question | Candidates | Resolved in | Deciding measurement |
| --- | --- | --- | --- | --- |
| O1 | Encryption at rest mechanism | SQLCipher build for Windows; application-level AES-GCM on content columns with a DPAPI-protected key | m02 | Works on Windows with Python 3.12+, supports full-text search over protected content, backup and restore round-trip |
| O2 | Vector index implementation | sqlite-vec, hnswlib, LanceDB | m02 | Recall@k and p95 latency at 1k / 100k / 1M on the laptop, RAM use, durability under crash |
| O3 | Embedding model and dimension | nomic-embed-text v1.5 (Matryoshka 768→256), bge-small, MiniLM | m02 | Retrieval relevance on the fictional Scenario set versus memory footprint at 1M |
| O4 | Primary chat model | Free tool-calling models on OpenRouter, NVIDIA, Groq | m01 | Tool-call correctness on routing Scenarios, first-token latency, free-tier limits |
| O5 | Dashboard framework | Svelte, React, Solid | m05 | Bundle size, WebGL integration, Room frame time |
| O6 | Free fine-tuning compute | Kaggle free GPU, Colab free GPU, local QLoRA on RTX 3050 | m14 | A completed small style fine-tune within free limits |

## Architecture

### Process layout

```mermaid
flowchart LR
    subgraph Owner machine
        CLI[Chat CLI] -->|HTTP + WS| CORE
        TRACE[Trace CLI] -->|WS subscribe| CORE
        DASH[Dashboard web UI] -->|HTTP + WS| CORE
        SHELL[Native shell C# WPF\nIsland + Desktop Companion] -->|HTTP + WS| CORE
        subgraph CORE[Core Service - Python]
            API[Interface API] --> APP[Application layer]
            APP --> DOM[Domain services]
            DOM --> PORTS[Ports]
            WORKER[Background workers] --> DOM
        end
        PORTS --> DB[(SQLite system of record)]
        PORTS --> VEC[(Vector index)]
        PORTS --> LMS[LM Studio / local models]
        PORTS --> OS[Windows, terminal, browser]
    end
    PORTS -->|Sensitivity Gate first| HOSTED[Free hosted models]
    PHONE[Phone Interface] -.->|paired, revocable, later| CORE
```

The Core Service is the only process that touches storage, models, or the operating system. Interfaces hold no business logic; they render and collect input. The Core Service binds to `127.0.0.1` only and requires a per-launch token written to a user-only file.

### Layers and dependency rule

```mermaid
flowchart TD
    I[interfaces\ncli, api, trace view] --> A[application\nreasoning loop, context assembler, feature orchestration]
    A --> D[domain\nmemory, self model, permissions, learning, feature services]
    D --> P[ports\nabstract interfaces]
    X[adapters\nsqlite, vector, http models, windows, browser] -.implements.-> P
    B[bootstrap\nwires adapters into ports] --> X
    B --> A
    S[shared\ntypes, errors, clock, ids] 
    D --> S
    A --> S
    X --> S
```

Rules, enforced by import-linter on every build (Req 2.2):

1. `interfaces → application → domain → ports`. Nothing imports upward.
2. `domain` never imports `adapters`. Adapters implement ports.
3. Only `bootstrap` knows concrete adapters.
4. Feature modules may import `domain` core services and `ports`, never another feature module's internals. Features talk through domain events or the Tool interface.
5. `shared` imports nothing from the project.

### Request flow

```mermaid
sequenceDiagram
    participant O as Owner (Chat CLI)
    participant API as Interface API
    participant RL as Reasoning Loop
    participant CA as Context Assembler
    participant SG as Sensitivity Gate
    participant PL as Provider Layer
    participant T as Tools
    participant TR as Trace Stream
    O->>API: message
    API->>RL: handle(request)
    RL->>TR: input.received
    RL->>CA: assemble(request)
    CA->>TR: memory.retrieved, context.assembled
    RL->>SG: check(context, tools)
    SG->>TR: sensitivity.decision
    RL->>PL: complete(context, tool specs, task=chat)
    PL->>TR: model.call
    PL-->>RL: tool call
    RL->>T: invoke(tool, args)
    T->>TR: tool.result
    RL->>SG: check(tool result)
    RL->>PL: complete(with tool result)
    PL-->>API: streamed tokens
    API-->>O: streamed reply
    RL->>TR: reply.completed
    RL->>RL: enqueue background extraction
```

The loop allows a bounded number of tool rounds per request (configured, default 5). Every step emits a trace event before the next begins, so a crash still leaves a partial, readable trace.

## Components and Interfaces

### Ports

All ports are Python `Protocol` classes in `ports/`. Every adapter has a contract test suite that any implementation must pass.

```python
class ChatModel(Protocol):
    async def stream(self, messages: list[Message], tools: list[ToolSpec],
                     options: CallOptions) -> AsyncIterator[ModelEvent]: ...

class Embedder(Protocol):
    def embed(self, texts: list[str], purpose: Literal["query", "document"]) -> list[Vector]: ...

class VectorIndex(Protocol):
    def upsert(self, items: list[VectorItem]) -> None: ...
    def delete(self, ids: list[RecordId]) -> None: ...
    def search(self, query: Vector, k: int, filter: IndexFilter) -> list[Hit]: ...

class Store(Protocol):            # unit-of-work over SQLite
    def transaction(self) -> ContextManager[Tx]: ...

class TraceSink(Protocol):
    def emit(self, event: TraceEvent) -> None: ...

class Action(Protocol):           # OS, terminal, browser effects
    def perform(self, request: ActionRequest, grant: Grant) -> ActionOutcome: ...

class Clock(Protocol):
    def now(self) -> datetime: ...  # timezone-aware
```

### Core components

| Component | Responsibility | Parent requirements |
| --- | --- | --- |
| Interface API | HTTP + WebSocket endpoints: chat stream, trace subscription, feature queries, health | 5, 6, 29 |
| Reasoning Loop | One path per request; offers all available tools; bounded tool rounds; streams reply | 5, 8, 22 |
| Context Assembler | Builds the token-budgeted context: system persona, Capability Manifest, Profile, retrieved memories, recent turns, time | 10, 14, 16, 23 |
| Provider Layer | Per-task model selection, fallback chain, quota tracking, local-only routing | 4, 19 |
| Sensitivity Gate | Classifies outbound content, redacts or forces local routing, fails closed | 15, 18.4 |
| Memory service | Append-only records, versions, sources, forgetting, pausing, export, reset | 11, 12, 17 |
| Retrieval service | Hybrid retrieval: vector search plus full-text search, merged and ranked | 14 |
| Extraction worker | Durable leased jobs that derive Memory Records from completed turns | 11.7 |
| Self Model | Capability Manifest, health, build history, evaluation awareness, predictions | 7, 9, 20–22, 57 |
| Learning Engine | Feedback capture, bounded behavior adjustments, change log, revert | 24, 46.5, 47.3 |
| Permission Broker | Grants by category and per item, idempotency keys, audit | 25–28, 36.4, 49.7, 52.3, 53.3, 55.4 |
| Action Layer | Windows apps and windows, terminal commands, browser automation | 26, 28 |
| Trace Stream | Ordered events, persistence, live fan-out, replay | 6, 20 |
| Backup Service | Scheduled encrypted backups, restore-verify, extra destinations | 13 |
| Evaluation Harness | Scenario runner, scoring, baselines, run history, report card | 1, 22 |

### Feature modules

Every feature beyond the core lives in `features/<name>/` and exposes a single `register(registry)` function. A module may contribute:

- **Tools** the Reasoning Loop can call, each with a JSON schema and a sensitivity declaration.
- **Domain service** with its own tables.
- **Migrations** for its tables, ordered within the global migration sequence.
- **Background jobs** run by the shared worker.
- **API routes** for the Dashboard section.
- **Scenarios** added to the Evaluation Harness.
- **Manifest entry**: name, description, required permissions, health check.

```python
@dataclass(frozen=True)
class FeatureModule:
    name: str                       # "repo_knowledge"
    version: str
    tools: list[Tool]
    migrations: list[Migration]
    jobs: list[JobType]
    routes: list[Route]
    scenarios: list[Scenario]
    permissions: list[PermissionCategory]
    health: Callable[[], HealthStatus]
```

The registry is a static list in `bootstrap/features.py`. Removing a feature means removing its folder and its line; its tables remain in the database (data is never dropped by code removal) and its Tools disappear from the Capability Manifest, which the Self Model reports as a lost capability.

| Feature module | Child spec | Parent requirements |
| --- | --- | --- |
| `self_awareness` | m03 | 20–24 |
| `actions`, `workspaces`, `git_helper`, `browser` | m04 | 25–28 |
| `dashboard`, `journal`, `ideas`, `search` | m05 | 29–33 |
| `repo_knowledge`, `repo_insights` | m06 | 34–36 |
| `oss_tracker`, `hackathons`, `practice_coach` | m07 | 37, 38 |
| `vault`, `island`, `vision` | m08 | 39–41 |
| `desktop_companion`, `activity`, `screen_memory` | m09 | 42–44 |
| `schedule`, `focus`, `goals`, `study_music`, `reviews` | m10 | 45–47 |
| `skills`, `jobs`, `resume` | m11 | 48–50 |
| `documents`, `people`, `portfolio` | m12 | 51, 52 |
| `social`, `voice`, `mail`, `messages`, `webcam` | m13 | 53–55 |
| `consolidation`, `knows_you`, `graph`, `dataset`, `style_model` | m14 | 56–58 |
| `sync`, `phone` | m15 | 59 |

### Self Model and feature arrival

```mermaid
flowchart LR
    REG[Feature registry] --> GEN[Manifest generator]
    BUILD[Build metadata: version, commit, eval run id] --> GEN
    GEN --> MAN[Capability Manifest]
    MAN --> CA[Context Assembler]
    MAN --> STORE[(manifests table)]
    STORE --> DIFF{Diff with previous build}
    DIFF -->|added / changed / removed| MEM[Memory Record about Mellow]
    DIFF --> NOTE[Tell the Owner]
    DIFF --> GHOST[Companion Character reaction]
    HEALTH[Health checks per tool and provider] --> MAN
```

The manifest lists only Tools whose health check passes, and separately lists registered-but-unavailable Tools with the reason. The Reasoning Loop therefore always knows the difference between "I cannot do this" and "I can do this but it is down right now" (Req 9.2).

### Provider Layer

- Task types: `chat`, `extraction`, `classification`, `consolidation`, `vision`, `summarization`, `embedding`.
- Each task has an ordered list of `{provider, model, locality}` in configuration.
- Fallback moves to the next entry on timeout, 429, 5xx, or a protocol error. 4xx configuration errors fail fast with a typed error.
- Quota tracker keeps per-provider rolling counters of requests and tokens and pre-emptively skips a provider near its configured limit.
- A request flagged local-only by the Sensitivity Gate skips every hosted entry. If no local model is available, the request fails with a typed `LocalModelUnavailable` error rather than falling back to hosted.

### Sensitivity Gate

Two stages, both local:

1. **Deterministic detectors**: credential and key patterns, card and account numbers, email bodies from mail sources, vault-origin content, and any content from features declared sensitive.
2. **Local classifier**: a Local Model classifies remaining text into Sensitive Data categories.

Decisions: `allow`, `redact` (replace spans with typed placeholders), or `local_only`. Unavailable classifier or low confidence results in `local_only` (D12). The gate runs on the final outbound payload, not on individual pieces, so nothing assembled later can bypass it.

### Trace Stream

```python
@dataclass(frozen=True)
class TraceEvent:
    trace_id: str          # one per request
    seq: int               # strictly increasing within a trace
    at: datetime
    kind: str              # "input.received", "memory.retrieved", "tool.invoked", ...
    data: dict             # schema per kind; never plaintext Sensitive Data
```

Events are written to SQLite and published to an in-process bus. The Trace CLI and Dashboard subscribe through WebSocket. Replay reads the stored events for a `trace_id`.

### Evaluation Harness

- A Scenario declares fixtures (fictional memories, fake tools, scripted model responses where determinism is needed), an input, and a scorer returning 0.0–1.0.
- Scenario groups have a baseline stored in `evals/baselines.json`. Baselines change only through an explicit command that records the reason.
- Each run is stored in `evals/runs/<run_id>.json` and printed as the report card:

```
EVAL RUN #14   build a7f3c2   2026-12-05 18:40
-----------------------------------------------
Scenario group        pass   score   Δ vs #13
identity recall        8/8    1.00    =
correction & forget    5/6    0.83    ▼ -0.17
tool routing           7/7    1.00    ▲ +0.14
-----------------------------------------------
latency p50 0.61s  p95 1.9s   tokens 1.2k avg
OVERALL 0.94  ▼ -0.03   FAIL: correction & forget below baseline
```

- Offline Scenarios run in CI with scripted model responses. Live Scenarios run against real free models on demand and are recorded separately; they never block CI because free providers are not deterministic.

## Data Models

### Principles

- **Append-oriented.** Records are inserted, never updated in place, except status fields with their own history and explicit Owner deletion.
- **Versioned.** A correction inserts a new version and sets `superseded_by` on the old one.
- **Sourced.** Every derived record links to the turn, document, commit, or observation it came from.
- **Owner deletion is real.** Forgetting tombstones the record and purges its content and embeddings; the tombstone keeps only the id and time so that late background work cannot resurrect it.
- **Timezone-aware** timestamps everywhere, stored as UTC ISO-8601 with the Owner's zone recorded separately.

### Core schema (m01–m03)

```mermaid
erDiagram
    sessions ||--o{ turns : contains
    turns ||--o{ trace_events : produces
    turns ||--o{ memory_sources : "source of"
    memory_records ||--o{ memory_sources : "derived from"
    memory_records ||--o| memory_records : superseded_by
    memory_records ||--o| embeddings : indexed_as
    turns ||--o| jobs : schedules
    builds ||--|| manifests : has
    eval_runs }o--|| builds : evaluates
    feedback }o--|| turns : about
    learned_changes }o--o{ feedback : "derived from"
    grants ||--o{ action_log : authorizes
```

| Table | Key columns | Notes |
| --- | --- | --- |
| `sessions` | id, started_at | |
| `turns` | id, session_id, user_text, reply_text, status (pending, completed, failed, interrupted), created_at, finished_at | status history kept in `turn_status_log` |
| `memory_records` | id, subject (owner, mellow), kind (fact, episode, preference, opinion, relationship, goal), content, confidence, valid_from, superseded_by, state (active, paused, forgotten) | content purged on forget |
| `memory_sources` | record_id, source_type, source_id, excerpt_ref | many sources per record |
| `embeddings` | record_id, model, dim, vector | owned by the chosen VectorIndex adapter |
| `jobs` | id, type, payload_ref, state, attempts, lease_until, idempotency_key | shared durable queue |
| `trace_events` | trace_id, seq, at, kind, data | append-only |
| `builds` | id, version, commit, built_at | |
| `manifests` | build_id, manifest_json | |
| `eval_runs` | id, build_id, summary_json | mirrors `evals/runs` |
| `feedback` | id, turn_id, kind (correction, rating, dismissal), payload, at | |
| `learned_changes` | id, target, before, after, reason, state (active, reverted) | |
| `grants` | id, category, scope, expires_at, revoked_at | |
| `action_log` | id, grant_id, idempotency_key, request, outcome, confirmed_by_os | |
| `schema_migrations` | version, applied_at, module | |

Feature modules add their own tables through migrations owned by the module.

### Retrieval at scale

Hybrid retrieval: vector top-k plus full-text top-k, merged by reciprocal rank fusion, then filtered by state (active, not forgotten) and re-ranked by recency and importance. Context is filled in priority order: persona and manifest, Profile, top-ranked memories, recent turns, until the token budget is reached (Req 14.4, 14.5). Scale is proven by the Evaluation Harness generating synthetic fictional corpora of 1k, 100k, and 1M records with planted target memories, measuring recall@k and p95 latency against recorded bounds.

## Error Handling

| Situation | Behavior |
| --- | --- |
| Hosted model timeout, 429, 5xx | Next provider in the task's chain; trace records the fallback |
| All providers fail | Typed `ProviderUnavailable`; reply marked failed; turn status `failed`; no secrets or raw bodies in the message |
| Stream ends without completion signal | Reply marked incomplete, turn status `interrupted`, partial text shown as incomplete |
| Tool raises or times out | Tool result is a typed error passed back to the model; trace records it; loop continues within the round limit |
| Tool unavailable | Manifest marks it unavailable with a reason; the reply states it is temporarily unavailable |
| Sensitivity classifier unavailable | Fail closed: `local_only` |
| Local model unavailable for a local-only request | Typed `LocalModelUnavailable`; nothing sent to hosted |
| Background job fails | Retry with backoff up to the attempt limit, then `failed` with the error code; visible in the inspector |
| Worker crashes holding a lease | Lease expires; another claim proceeds; idempotency key prevents duplicate records |
| Source forgotten while a job runs | Commit transaction re-checks the source state and discards the result |
| External Action retried | Idempotency key; the second attempt returns the first outcome |
| OS does not confirm an action | Outcome `unconfirmed`; never reported as success |
| Migration fails | Transaction rolls back; the Core Service refuses to start and reports the failing migration; backup taken before migrating |
| Database corruption detected | Refuse writes, report, offer restore from the latest verified backup |

Errors shown to the Owner never contain API keys, tokens, raw provider bodies, or Sensitive Data.

## Testing Strategy

### Layers of verification

| Layer | Tool | Runs | What it proves |
| --- | --- | --- | --- |
| Unit tests | pytest | every build, offline | Each function and class behaves as specified |
| Property tests | Hypothesis, at least 100 examples per property | every build, offline | Invariants hold across generated inputs |
| Contract tests | pytest, one suite per port | every build, offline | Every adapter satisfies its port, including fakes used in other tests |
| Integration tests | pytest with fake providers and temporary databases | every build, offline | Components work together through real storage |
| Architecture tests | import-linter | every build | Layer and feature-isolation rules hold |
| Offline Scenarios | Evaluation Harness with scripted models | every build | Behavioral quality does not regress |
| Live Scenarios | Evaluation Harness with real free models | on demand, recorded | Real model quality, latency, and token use |
| Manual acceptance | scripted demo per child spec | per milestone | The Owner's acceptance |

The Build Pipeline (local command and GitHub Actions on `windows-latest`) runs everything marked "every build" and fails on any failure (Req 1.1, 1.2).

## Correctness Properties

These are the platform-wide invariants, stated as universal properties and each mapped to a property test (Hypothesis, at least 100 examples). They are owned at the platform level because they cut across features. Each child design re-states the properties its features touch, refines their generators for its own data, and adds feature-specific properties after classifying its own acceptance criteria. Criteria classified as EXAMPLE, EDGE_CASE, INTEGRATION, or SMOKE are verified by the corresponding test layer rather than by a property.

### Property 1: Memory is append-only outside Owner deletion.
For any sequence of memory operations containing no explicit Owner deletion, the set of stored Memory Record ids only grows and the content of every existing record is unchanged.
**Validates: Requirements 11.2, 11.3**

### Property 2: Corrections preserve history.
For any sequence of corrections to a fact, exactly one version is active and every prior version remains retrievable as history linked to its source.
**Validates: Requirements 11.4, 56.4**

### Property 3: Every derived record is sourced.
For any derived or consolidated Memory Record, at least one source link resolves to the turn, document, commit, observation, or evidence it came from.
**Validates: Requirements 11.5, 56.2**

### Property 4: Forgetting is total and permanent.
For any record the Owner forgets, no subsequent retrieval, assembled context, export, Profile, or newly derived record contains its content, and no late background job can restore it.
**Validates: Requirements 12.2, 16.4**

### Property 5: Private mode leaves no trace in storage.
For any sequence of exchanges in private mode, the Memory Store and job queue are unchanged afterward.
**Validates: Requirements 12.6**

### Property 6: No Sensitive Data reaches a hosted model or persistent sinks.
For any input containing planted Sensitive Data, no outbound hosted payload, Memory Record, trace event, export, or log contains that data.
**Validates: Requirements 6.6, 15.1, 15.2, 15.3, 15.4**

### Property 7: Context stays within budget by priority.
For any set of candidate context items and any token budget, the assembled context is within the budget, and no omitted item outranks an included item of the same section.
**Validates: Requirements 14.4, 14.5**

### Property 8: The Capability Manifest equals the healthy registry.
For any registry composition and set of tool health states, the manifest's available tools are exactly the registered tools whose health check passes, and the context assembler includes the manifest in every request.
**Validates: Requirements 7.1, 7.2, 8.1**

### Property 9: Trace is ordered, complete, and replayable.
For any handled request, its trace events have strictly increasing sequence numbers, contain the required event kinds in order including a tool.invoked and tool.result for each tool call, and replay from storage reproduces the emitted sequence.
**Validates: Requirements 6.1, 6.5, 8.5**

### Property 10: Provider selection follows the configured order safely.
For any task chain, failure pattern, and usage state, the provider used is the first entry that is neither failing nor over its free-tier limit, a local-only request never selects a hosted provider, and no resulting error text contains a configured secret.
**Validates: Requirements 4.3, 4.4, 19.2**

### Property 11: External Actions are authorized and at most once.
For any sequence of action requests with retries, an action is performed only with a valid grant and at most once per idempotency key, and is reported successful only when the operating system confirms it.
**Validates: Requirements 25.1, 25.4, 26.4**

### Property 12: Backup and migration preserve all data.
For any generated database, restoring its verified backup reproduces it exactly, and applying any pending schema migration preserves every existing row.
**Validates: Requirements 13.3, 13.4, 11.6**

### Property 13: Imports are non-destructive and deduplicated.
For any reference database, importing it leaves the source file unchanged, tags every imported record with its origin, and importing the same source twice creates no duplicate records.
**Validates: Requirements 18.1, 18.2, 18.3**

### Property 14: Paused topics are hidden but retained.
For any paused topic, its records never appear as proactive-mention candidates yet remain stored and retrievable, and resuming restores their eligibility.
**Validates: Requirements 17.1, 17.3**

### Property 15: Timestamps are timezone-aware and stable.
For any stored record, its timestamp carries timezone information and round-trips through storage without change.
**Validates: Requirements 10.2**

### Property 16: Predictions do not disturb their outcomes.
For any recorded prediction about the Owner, the prediction is stored before the outcome is observed and does not alter the data representing that outcome.
**Validates: Requirements 57.1, 57.3**

### Property 17: The evaluation gate is a faithful function of scores.
For any set of group scores and baselines, the build verdict is a failure exactly when some group scores below its baseline or some test fails.
**Validates: Requirements 1.2**

## Repository Structure

```
house/
├─ .kiro/
│  ├─ steering/            product.md, tech.md, structure.md, working-rules.md
│  └─ specs/               mellow-platform (parent), m01-…m15 (children)
├─ docs/
│  ├─ adr/                 decision records, numbered
│  ├─ evidence/            verification record per milestone
│  └─ architecture.md      component map kept in sync with this design
├─ src/mellow/
│  ├─ shared/              types, errors, ids, clock
│  ├─ ports/               protocols
│  ├─ domain/              memory, retrieval, self_model, permissions, learning, sensitivity, trace
│  ├─ application/         reasoning_loop, context_assembler, orchestration
│  ├─ adapters/            sqlite, vector, http_models, embeddings, windows, browser
│  ├─ features/            one folder per feature module
│  ├─ interfaces/          api, cli_chat, cli_trace
│  └─ bootstrap/           settings, wiring, features registry, launcher
├─ evals/                  scenarios/, baselines.json, runs/, harness
├─ tests/                  unit/, property/, contract/, integration/, architecture/
├─ apps/dashboard/         web UI (from m05)
├─ native/shell/           C# WPF island and desktop companion (from m08)
├─ tools/                  developer scripts
├─ .github/workflows/      build pipeline
└─ pyproject.toml · README.md · CHANGELOG.md · LICENSE
```

## Technology Stack

| Area | Choice | Notes |
| --- | --- | --- |
| Core language | Python 3.12+ | asyncio for the Core Service |
| Web server | Starlette + Uvicorn | small, async, WebSocket support |
| HTTP client | httpx | async streaming |
| Storage | SQLite (WAL) | encryption mechanism per O1 |
| Vector index | per O2 | behind `VectorIndex` |
| Local models | LM Studio OpenAI-compatible server; ONNX Runtime where a model should not depend on LM Studio | |
| Hosted models | OpenRouter, NVIDIA, Groq free tiers | through one adapter |
| Tests | pytest, Hypothesis, import-linter | |
| Terminal UI | rich | chat and trace rendering |
| Windows automation | UI Automation via pywinauto, Win32 | m04 |
| Browser automation | Playwright, visible mode | m04 |
| Dashboard | TypeScript, framework per O5, WebGL for the Room | m05 |
| Native shell | C# WPF on .NET, reused ghost rig | m08 |
| Speech | local Whisper-family STT, local TTS | m13 |

Dependencies are added only with a Decision Record naming why the standard library or an existing dependency is insufficient.

## Future Scope

Kept outside committed scope until added through the change process: multi-user operation, cloud hosting of private data, paid services, other operating systems, and any assistance during a live interview or assessment.
