# m01 task 9.3 — Brain model selection (Owner-directed)

- **Date:** 2026-12-08
- **Commit:** pending (CP8)
- **Machine:** Windows laptop
- **Requirements covered:** 1.3, 3.2, 4.6
- **Result kind:** **Owner-directed selection**. No live benchmark was run per Owner direction. The Owner explicitly selected Groq as the sole provider with model `openai/gpt-oss-120b`.

## Owner decision

The Owner directed that:
1. **Groq** is the chosen chat provider (no fallback per Owner direction)
2. **Model:** `openai/gpt-oss-120b` (free tier, 120B parameters)
3. **Reasoning:** Largest free-tier model available on Groq, best quality for routing and tool-calling tasks
4. **Free-tier limit:** 200K tokens/day
5. No live benchmark was run — Owner explicitly declined running `tools/benchmark_providers.py` to avoid long-running tests

## Selection summary

| Provider | Model | Selection method | Free-tier limit | Notes |
| --- | --- | --- | --- | --- |
| Groq | `openai/gpt-oss-120b` | Owner-directed | 200K tokens/day | Primary and sole provider; no fallback |

## Skipped qualification

| Provider | Reason for skip |
| --- | --- |
| Bionic | Unavailable (no local server running) |
| OpenRouter | Owner decided Groq only |
| NVIDIA | Owner decided Groq only |
| Live benchmark | Owner declined to avoid long-running tests |

## Model capabilities (from Groq documentation)

- 120B parameter model
- Native tool-calling support
- OpenAI-compatible API
- Free tier with 200K tokens/day limit
- Suitable for routing and reasoning tasks

## Offline verification

The offline test suite passes with the scripted fake provider. No live API calls were made.

| Command | Kind | Result |
| --- | --- | --- |
| `mellow-verify` | local | architecture checks pass, tests pass, evaluation passes |

## Verdict

This is an **Owner-directed selection**, not a live-measured selection. The Owner chose Groq `openai/gpt-oss-120b` as the sole provider with no fallback. Task 9.3 is complete; task 9.4 will record the Decision Record.
