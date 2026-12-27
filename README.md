# Mellow

<p align="center">
  <strong>A local-first AI assistant brain with one reasoning path, honest capabilities, and a live trace.</strong>
</p>

<p align="center">
  <a href="https://github.com/ArihantJainWebDev/House/actions/workflows/verify.yml"><img src="https://github.com/ArihantJainWebDev/House/actions/workflows/verify.yml/badge.svg?branch=main" alt="Verification status"></a>
  <a href="https://github.com/ArihantJainWebDev/House/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT License"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/python-3.12%2B-3776AB.svg" alt="Python 3.12+"></a>
</p>

Mellow is a local-first AI assistant foundation. It uses one Core Service, one Reasoning Loop, a replaceable OpenAI-compatible provider layer, and a second terminal that shows how each reply was produced.

> **Current status:** M01 Brain and M02 Memory are Owner-accepted and merged to [`main`](https://github.com/ArihantJainWebDev/House/tree/main). M02 Memory was accepted by the Owner on 2026-12-27. The M03 Self-Awareness specification (requirements, design, tasks) is authored; implementation has not started.

## M01 at a glance

- **Streaming conversation** through one Reasoning Loop
- **Same-session context** with isolated Chat sessions
- **Groq integration** using `openai/gpt-oss-120b`
- **Capability Manifest** generated from registered features
- **Honest capability boundaries** for unavailable and nonexistent tools
- **Live Trace terminal** with readable phases, latency, token usage, and outcomes
- **SQLite trace persistence and replay** with redaction
- **Component health reporting** and graceful degradation
- **Timezone-aware replies** configured for the Owner
- **Offline evaluation and property-based verification** on every build

![Mellow M01 terminal preview](docs/assets/m01-terminal-preview.svg)

*Illustrative preview of the two-terminal experience. The verified manual results are in the [M01 acceptance report](docs/evidence/m01-acceptance.md).*

## Architecture

![Mellow M01 architecture](docs/assets/m01-architecture.svg)

Every request follows the same path:

```mermaid
flowchart LR
    U[Owner message] --> C[Chat terminal]
    C --> API[Loopback Core API]
    API --> R[Single Reasoning Loop]
    R --> CT[Context + Capability Manifest]
    CT --> M[Groq model]
    M --> O[Streaming reply]
    R --> T[Readable Trace terminal]
    R --> S[(SQLite trace store)]
```

The architecture is intentionally small: interfaces render, the Core Service owns behavior, and adapters implement provider and storage ports.

```text
interfaces → application → domain → ports → shared
```

- **interfaces:** HTTP API, Chat CLI, Trace CLI, launcher
- **application:** Reasoning Loop and context assembly
- **domain:** tooling, self-model, trace, health, provider decisions
- **ports:** ChatModel, Tool, TraceSink, Clock, HealthCheck
- **adapters:** OpenAI-compatible HTTP provider, SQLite store, system clock
- **bootstrap:** settings, wiring, and feature registration

The domain layer never imports adapters. The rule is enforced by import-linter.

## Try it locally

### Prerequisites

- Python 3.12 or newer
- A free Groq API key
- Windows, Linux, or macOS with a supported Python environment

### Install

```powershell
git clone https://github.com/ArihantJainWebDev/House.git
cd House
python -m venv .venv
.venv\Scripts\activate
pip install ".[dev]"
```

On Linux or macOS:

```bash
source .venv/bin/activate
pip install ".[dev]"
```

### Configure

Create `.env` in the repository root. Never commit it.

```env
MELLOW_CHAT_MODELS=groq:openai/gpt-oss-120b
GROQ_API_KEY=your_groq_api_key_here
MELLOW_TIMEZONE=Asia/Kolkata
```

### Run

```powershell
mellow
```

Mellow opens one Chat terminal and one Trace terminal. Type a message in Chat and watch the request phases appear in Trace.

Useful commands:

```powershell
mellow-verify
mellow-trace --trace <trace-id>
```

`mellow-verify` runs offline and does not require credentials.

## What the Trace shows

A readable Trace request looks like this:

```text
REQUEST  7b1364a2  input=36 chars
CONTEXT  messages=4  tokens≈375/4096  tools=1
REPLY    streaming...
MODEL    groq/openai/gpt-oss-120b  completed  first=620ms
         total=497ms  tokens=398+99  fallback=false
REPLY    completed  chars=127  chunks=31
```

Trace output contains structure and diagnostics, not response text, API keys, or raw provider bodies.

## Capability boundaries

Mellow currently reports:

| Capability | Status |
| --- | --- |
| `capability_status` | Available |
| `screen_observation` | Unavailable: not implemented |
| Permanent memory | Available (M02, Owner-accepted 2026-12-27) |
| Self-awareness, personality records and feedback learning | Specified in M03, not implemented |
| Dashboard | Not implemented |
| Voice and avatar | Not implemented |
| External actions | Not implemented |

Mellow should never claim to see the Owner's screen or perform actions that are not registered capabilities.

## What Mellow does not include yet

- Self-awareness, personality records, and feedback learning (M03 spec authored, not implemented)
- A dashboard or web UI
- Screen vision or screenshot capture
- An avatar or desktop overlay
- Voice recognition or speech synthesis
- Browser, filesystem, terminal, or other external actions
- Automatic provider fallback in the selected production configuration

These are future milestones, not hidden capabilities.

## Verification

The final M01 offline gate passed with:

- Architecture: **6 contracts kept, 0 broken**
- Tests: **1460 passed, 2 skipped, 10 deselected**
- Evaluation: **overall score 1.000, verdict PASS**
- Focused engineering regression suite: **106 passed**
- Property-based checks: **13 properties, at least 100 examples each**

See the full [acceptance report](docs/evidence/m01-acceptance.md), [engineering decisions](docs/decisions/), and [evidence index](docs/evidence/README.md).

M02 Memory offline verification (final gate after post-CP11 corrections; **Owner-accepted 2026-12-27**):

- Architecture: **6 contracts kept, 0 broken**
- Tests: **1823 passed, 3 skipped, 10 deselected**
- Correctness properties: **12 properties passed, ≥100 examples each**
- Evaluation harness: **overall score 1.000, verdict PASS** (all six M02 groups pass)
- O1 encryption benchmark: **application AES-GCM / Windows DPAPI selected** (SQLCipher unavailable)
- O2/O3 benchmark: **blocked_unqualified** (all candidates unavailable offline)

See [M02 acceptance evidence](docs/evidence/m02-acceptance.md) and [M02 CP10 properties](docs/evidence/m02-cp10-properties.md). The initial CP11 run recorded 1793 passed before the post-CP11 product-path corrections; the final gate recorded 1823 passed.

## Project structure

```text
House/
├── src/mellow/          # Core Service and interfaces
│   ├── interfaces/      # API, Chat CLI, Trace CLI, launcher
│   ├── application/     # Reasoning Loop and context
│   ├── domain/          # Self model, tooling, trace, health
│   ├── ports/           # Protocols and contracts
│   ├── adapters/        # HTTP, SQLite, and clock adapters
│   ├── bootstrap/       # Settings and wiring
│   ├── features/        # Capability status and screen stub
│   └── shared/          # Types, errors, IDs
├── tests/               # Unit, property, contract, integration, architecture
├── evals/               # Scenario runner and baselines
├── docs/                # Decisions, evidence, visuals, and user guides
└── tools/               # Verification and qualification utilities
```

## Roadmap

- **M01 Brain:** accepted and merged
- **M02 Memory:** Owner-accepted 2026-12-27 and merged — permanent memory, versioning, private mode, retrieval, encryption, backups, and offline behavior
- **M03 Self-Awareness:** specification authored (requirements, design, tasks); implementation not started
- **Later:** dashboard, vision, voice, avatar, and permissioned external actions

## License

MIT. See [LICENSE](LICENSE).
