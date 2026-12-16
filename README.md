# Mellow

Mellow is a local-first AI assistant brain built with a layered architecture, property-based testing, and an epoch-style evaluation harness.

## m01-brain (Current Milestone)

m01-brain is the foundation milestone. It delivers:

- **Streaming conversation** through a single Reasoning Loop
- **Free model access** through a replaceable Provider Layer (Groq `openai/gpt-oss-120b` selected)
- **Live two-terminal trace** showing the processing path in real time
- **Generated Capability Manifest** — Mellow knows his own capabilities
- **Component health reporting** with graceful degradation
- **Time awareness** with configurable Owner timezone
- **Build-gated evaluation** — every build runs architecture checks, tests, and scenarios

## What m01 Does NOT Include

The following features are explicitly out of scope for m01 and planned for future milestones:

- **Memory:** No persistent conversation history or personal memory extraction
- **Vision:** Screen capability reports unavailable; no screenshot capture
- **Dashboard:** No web UI
- **Avatar:** No desktop ghost overlay
- **Voice:** No speech recognition or synthesis
- **External actions:** No browser or OS automation

## Quick Start

### Prerequisites

- Python 3.12+
- A Groq API key (free tier: 200K tokens/day)

### Installation

```bash
# Clone the repository
git clone <repository-url>
cd house

# Create virtual environment
python -m venv .venv
.venv\Scripts\activate  # Windows
# source .venv/bin/activate  # Linux/macOS

# Install with dev dependencies
pip install ".[dev]"
```

### Configuration

Create a `.env` file in the project root:

```env
MELLOW_CHAT_MODELS=groq:openai/gpt-oss-120b
GROQ_API_KEY=your_groq_api_key_here
MELLOW_TIMEZONE=America/New_York
```

### Run

```bash
# Launch Mellow (opens two terminals: Chat and Trace)
mellow

# Run offline verification (no credentials needed)
mellow-verify

# Replay a trace
mellow-trace --trace <trace-id>
```

## Architecture

Mellow follows a strict layered architecture enforced by import-linter:

```
interfaces → application → domain → ports → shared
```

- **interfaces:** HTTP API, CLI, launcher
- **application:** Reasoning loop, context assembler
- **domain:** Self model, tooling, trace, health
- **ports:** ChatModel, Tool, TraceSink, Clock, HealthCheck
- **adapters:** HTTP provider, SQLite store, system clock
- **bootstrap:** Settings, wiring, feature registry

The domain layer never imports adapters; only bootstrap names concrete implementations.

## Testing

Mellow uses multiple testing layers:

| Layer | Tool | Purpose |
| --- | --- | --- |
| Unit | pytest | Individual component behavior |
| Property | Hypothesis (≥100 examples) | Invariants across generated inputs |
| Contract | pytest per port | Adapters satisfy port protocols |
| Integration | pytest, temp SQLite | End-to-end flows |
| Architecture | import-linter | Layer and isolation rules |
| Evaluation | Scenario runner | Routing and trace behavior |

Run all offline checks:

```bash
mellow-verify
```

## Project Structure

```
house/
├── src/mellow/          # Source code
│   ├── interfaces/      # API, CLI, launcher
│   ├── application/     # Reasoning loop, context
│   ├── domain/          # Self model, tooling, trace
│   ├── ports/           # Protocols
│   ├── adapters/        # HTTP, SQLite, clock
│   ├── bootstrap/       # Settings, wiring
│   ├── features/        # Capability status, screen stub
│   └── shared/          # Types, errors, IDs
├── tests/               # Test suites
│   ├── unit/
│   ├── property/
│   ├── contract/
│   ├── integration/
│   └── architecture/
├── evals/               # Evaluation harness
│   └── scenarios/       # m01 scenarios and baselines
├── docs/                # Documentation
│   ├── decisions/       # Decision records
│   └── evidence/        # Checkpoint evidence
└── .env                 # Configuration (not committed)
```

## Verified Properties

m01 is verified by 13 property-based tests:

1. **Fallback selects the first healthy provider**
2. **Errors never leak secrets**
3. **Every model call is traced with metadata**
4. **Trace events are ordered and well-formed**
5. **Replay reproduces the emitted trace**
6. **Offered tools equal the available manifest capabilities**
7. **Unavailable capabilities remain known**
8. **Tool invocations are fully traced**
9. **Health failures degrade safely**
10. **Availability transitions are traced**
11. **Trace timestamps are timezone-aware UTC and stable**
12. **Truncated streams are marked incomplete**
13. **The evaluation gate is faithful**

## Decision Records

Significant decisions are recorded in `docs/decisions/`:

- **0011:** Brain model selection — Groq `openai/gpt-oss-120b`

## License

MIT
