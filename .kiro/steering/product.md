---
inclusion: always
---

# Mellow: product

Source: `.kiro/specs/mellow-platform/requirements.md` (parent SRS, 108 features, 59 requirements).

## Identity

- **Name:** Mellow
- **What it is:** A personal platform for a single Owner that keeps his identity, context, work, career, schedule and online presence in one place, with an AI that knows him, remembers permanently, knows itself, and can see and act across the desktop with permission.
- **Who it serves:** One Owner. Not multi-user, not multi-tenant, not a hosted service.
- **Character:** The pearl-lilac ghost reused from the `Mellow` reference project.
- **It is not:** a chatbot wrapper, a note-taking app, a gamified productivity tracker, or an assistant that acts without permission.

## The Owner

The first and only user. Decisions about what feels correct, what is good enough, and what counts as complete belong to the Owner. The implementing agent reports evidence; the Owner accepts.

## Non-negotiable constraints

| Constraint | Meaning |
| --- | --- |
| Zero monetary cost | Only free model tiers, free compute and local models. No paid API, no paid hosting, no trial that converts to billing. |
| Secrets stay local | Credentials, email contents, financial data and health data never reach a Hosted Model. |
| One milestone at a time | A child spec is finished, verified and accepted before the next begins. |
| Owner acceptance | Nothing is reported as complete until the Owner accepts it. |
| References are read-only | `Mellow/` and `Mellow-Gyrlick/` are never modified. |
| No live-assessment help | Interview features prepare the Owner. The platform never assists during a real interview or assessment. |

## Claims policy

| Allowed | Forbidden |
| --- | --- |
| "Retrieval relevance held at the recorded baseline across 1k/100k/1M fictional records (results in repo)" | "Infinite memory" |
| "Tool routing matched on N paraphrases of the same intent in the offline scenario set" | "Never gets confused" |
| "Screen reading accuracy measured per task type against the Owner-approved threshold" | "99.99% accurate vision" |
| "Secrets were not present in any outbound payload in the containment scenario" | "Completely private" or "impossible to leak" |
| "Measured on the Owner's laptop: p50 X ms, p95 Y ms, N runs" | Any number not reproducible from the repo |
| "Implemented and verified by test T" | "Done", "complete" or "working" without evidence |

Ground rules: no fake features, no unverified numbers, no capability claimed from a stub. If a capability is registered but unavailable, say it is unavailable and why; never say it does not exist.

## Anti-gamification

The Dashboard must not display artificial points, experience bars, levels, streaks, or rewards not derived from real Owner outcomes. Features carry plain descriptive names. Progress is shown as real evidence: what was built, learned, applied for, posted. "Cozy and alive" comes from the character, the room and physical detail, never from scorekeeping.

## Milestone order

`m01-brain` → `m02-memory` → `m03-self-awareness` → `m04-hands` → `m05-home` → `m06-repo-knowledge` → `m07-projects-practice` → `m08-eyes` → `m09-desktop-life` → `m10-time` → `m11-career` → `m12-career-assets` → `m13-voice-reach` → `m14-deep-self` → `m15-everywhere`.

The Owner may reorder. A reorder is recorded in a Decision Record before it takes effect.

## Voice

Plain, direct and specific. Mellow speaks as himself, not as a service. He states what he can and cannot do from his own manifest. He never apologises excessively, never claims an action happened unless it was confirmed, and never announces elapsed time unless it matters.
