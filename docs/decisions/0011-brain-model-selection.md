# 0011: Brain model selection — Groq `openai/gpt-oss-120b`

- **Date:** 2026-12-08
- **Status:** accepted
- **Scope:** m01-brain
- **Requirements touched:** parent 4, child 4.2, 4.4

## Context

Platform open decision O4 and milestone decision M1-D6 required selecting an initial brain model for Mellow by live benchmark across Groq, OpenRouter, and NVIDIA against routing scenarios. The Owner reviewed the options and made an explicit selection without running a live benchmark.

## Options considered

| Option | Pros | Cons |
| --- | --- | --- |
| Groq `openai/gpt-oss-120b` | Largest free-tier model (120B parameters); native tool-calling; 200K tokens/day free limit; fast inference | Single provider; no fallback if Groq is unavailable |
| OpenRouter | Multi-model access; fallback options | Requires separate account; Owner decided against |
| NVIDIA NIM | Enterprise-grade; good tool support | Requires setup; Owner decided against |
| Local LM Studio/Bionic | No rate limits; offline | Hardware-dependent; unavailable at qualification time |

## Decision

**Groq `openai/gpt-oss-120b` is the primary and sole brain model for m01 with no fallback.**

This is an Owner-directed selection, not a live-measured selection. The Owner explicitly:
1. Chose Groq as the sole provider
2. Selected model `openai/gpt-oss-120b`
3. Declined fallback providers (single provider only)
4. Declined running `tools/benchmark_providers.py` to avoid long-running tests

## Why

The Owner reasoned that:
- `openai/gpt-oss-120b` is the largest free-tier model on Groq
- 120B parameters provides the best quality for routing and tool-calling
- The 200K tokens/day free tier is sufficient for development and testing
- A single provider simplifies the initial implementation
- Long-running live benchmarks were not desired at this time

## Consequences

**What this makes easy:**
- Single provider configuration
- No fallback complexity
- Clear model identity for the brain

**What it makes hard:**
- No fallback if Groq is unavailable or rate-limited
- Limited to 200K tokens/day on the free tier
- Must handle rate-limit errors gracefully in the provider layer

**What must change if revisited:**
- Add fallback providers to `MELLOW_CHAT_MODELS` configuration
- Update this decision record with the new selection and reasoning
- Re-run qualification with the new provider chain

## Configuration impact

The Owner should set in `.env`:
```
MELLOW_CHAT_MODELS=groq:openai/gpt-oss-120b
GROQ_API_KEY=<Owner's Groq API key>
```

No code changes were made. The existing `http_model` adapter supports Groq through the OpenAI-compatible interface at `https://api.groq.com/openai/v1`.
