# Implementation Plan

## Overview

This is the platform **milestone roadmap**, not an executable build list. Each item is an acceptance checkpoint: a child specification is authored and built through its own `tasks.md`, evidence is gathered, and the milestone is marked complete only when the Owner records acceptance. Do not execute these items directly; execute the child specification's tasks.

Each milestone names the child spec, the features it delivers (F-ids from the parent requirements), and the demonstration that defines "done" before Owner acceptance.

## Tasks

- [ ] 1. Milestone m01-brain — the brain wakes up
  - Author and build the `m01-brain` child specification.
  - Delivers F1–F11: build pipeline and epoch-style evaluation, clean architecture and decision records, honest status, free-model provider layer with fallback, streaming chat, live trace terminal, self-manifest, one-brain tool routing, self-health, time awareness.
  - Also establishes the shared foundation: repository scaffold, steering files, decision-record log, ports, SQLite bootstrap, trace stream, test and eval harness.
  - Demonstration: two terminals open; chat streams a reply from a free model; the trace shows the full decision path; Mellow states accurately what he can and cannot do from his generated manifest; an eval run prints the report card and a forced regression fails the build.
  - _Requirements: 1, 2, 3, 4, 5, 6, 7, 8, 9, 10_

- [ ] 2. Milestone m02-memory — he remembers you
  - Author and build the `m02-memory` child specification.
  - Delivers F12–F22: permanent versioned memory, data control and private mode, encryption at rest, backup and restore, recall at any scale, secrets-stay-local gate, Owner profile, pause a topic, import from earlier Mellow versions, quota tracking, offline mode.
  - Resolves open decisions O1 (encryption), O2 (vector index), O3 (embedding model) by measurement on the Owner's laptop.
  - Demonstration: restart and he recalls you, including imported history; retrieval holds quality and latency at 1k/100k/1M; a planted secret never leaves the machine; backup then restore reproduces the data.
  - _Requirements: 11, 12, 13, 14, 15, 16, 17, 18, 19_

- [ ] 3. Milestone m03-self-awareness — he knows himself
  - Author and build the `m03-self-awareness` child specification.
  - Delivers F23–F28: explains his own replies from their trace, notices capability changes between builds, keeps his life story, knows his weak areas from evaluation, forms his own personality, learns from Owner feedback without lowering eval scores.
  - Demonstration: add a tool and he announces the new ability on next start; ask why he said something and he answers from that reply's trace; a learned change that lowers a score is rejected.
  - _Requirements: 20, 21, 22, 23, 24_

- [ ] 4. Milestone m04-hands — he gets hands
  - Author and build the `m04-hands` child specification.
  - Delivers F29–F36: permission system, inspector, terminal and app control, take-me-back, workspace setups, git helper, browsing access, visible browser agent.
  - Demonstration: with permission he opens apps, runs a safe command, refuses a destructive one without confirmation, restores a workspace, and researches in a window the Owner can watch; every action appears in the trace and is reported only after the OS confirms it.
  - _Requirements: 25, 26, 27, 28_

- [ ] 5. Milestone m05-home — he gets a home
  - Author and build the `m05-home` child specification.
  - Delivers F37–F47: dashboard shell, ghost in the dashboard reacting to his own changes, settings, notifications inbox, start-with-Windows and single instance, search everything, memory control center, journal, ideas inbox, Mellow's room.
  - Resolves open decision O5 (dashboard framework).
  - Demonstration: the dashboard and room open with the ghost living in them; one search spans memory, notes and ideas; the memory control center shows sources; no artificial points appear anywhere.
  - _Requirements: 29, 30, 31, 32, 33_

- [ ] 6. Milestone m06-repo-knowledge — he knows your work
  - Author and build the `m06-repo-knowledge` child specification.
  - Delivers F48–F55: repository knowledge with cited defense notes, knowledge of his own code, concept notes, health checks, stack inventory, project stories, checkpoints, honest README writer.
  - Demonstration: connect GitHub; pick a repository and defend it from its notes with every claim citing a file, line, or commit; he explains his own architecture; private repositories are analyzed only with local models.
  - _Requirements: 34, 35, 36_

- [ ] 7. Milestone m07-projects-practice — he prepares you
  - Author and build the `m07-projects-practice` child specification.
  - Delivers F56–F60: open-source tracker, hackathon tracker, interview practice, project time-lapse, hackathon mode.
  - Demonstration: a mock interview on your own repository asks deepening follow-ups and scores answers against the cited code; open-source and hackathon work is tracked and linked to repositories.
  - _Requirements: 37, 38_

- [ ] 8. Milestone m08-eyes — he gets eyes
  - Author and build the `m08-eyes` child specification.
  - Delivers F61–F65: credential vault (first), floating island, screen understanding, region vision, clipboard awareness.
  - Resolves screen understanding accuracy thresholds per task type with the Owner.
  - Demonstration: the vault stores a dummy secret that never appears in any capture or export; ask about the screen in several phrasings and each gets a real answer from a local vision model; sign-in surfaces are skipped.
  - _Requirements: 39, 40, 41_

- [ ] 9. Milestone m09-desktop-life — he lives on the desktop
  - Author and build the `m09-desktop-life` child specification.
  - Delivers F66–F73: desktop ghost, error-to-line pointer, progress-bar watcher, activity timeline, scoped corrections, screenshot memory, moments, daily recap.
  - Demonstration: an error appears and the ghost walks over and points beside the line without covering it; the activity timeline and bounded screenshot memory answer "what did I do" and delete a time range completely.
  - _Requirements: 42, 43, 44_

- [ ] 10. Milestone m10-time — he manages your time
  - Author and build the `m10-time` child specification.
  - Delivers F74–F80: schedule, college deadlines, focus mode, goals, well-timed help, study music, weekly review.
  - Demonstration: a pasted notice updates a deadline and shows what changed; focus mode defers interruptions and changes no system settings; a weekly review is built from real activity with no scores.
  - _Requirements: 45, 46, 47_

- [ ] 11. Milestone m11-career — he runs your job search
  - Author and build the `m11-career` child specification.
  - Delivers F81–F87: skills map with evidence, job tracker and finder, gap analysis, resume and cover letters, follow-ups, interview log.
  - Demonstration: every skill links to proof; a pasted job description yields what you can evidence, what is missing, and a plan; no resume claim lacks a cited source; nothing is submitted without authorization.
  - _Requirements: 48, 49, 50_

- [ ] 12. Milestone m12-career-assets — he keeps your assets
  - Author and build the `m12-career-assets` child specification.
  - Delivers F88–F92: documents vault, people, coding practice tracker, self-updating portfolio site, public project question bot.
  - Demonstration: documents and contacts are searchable and local; the portfolio rebuilds from verified public data with per-publication approval; the public bot answers only from public repository data and leaks nothing private.
  - _Requirements: 51, 52_

- [ ] 13. Milestone m13-voice-reach — he speaks and reaches out
  - Author and build the `m13-voice-reach` child specification.
  - Delivers F93–F98: social tracking and drafts, voice, voice mock interviews, read-only mail, message drafts, webcam cues.
  - Demonstration: talk to him aloud with local transcription and spoken replies; a voice mock interview produces a transcript with feedback; social, mail-derived, and message drafts all require per-item authorization to send or publish.
  - _Requirements: 53, 54, 55_

- [ ] 14. Milestone m14-deep-self — he becomes you
  - Author and build the `m14-deep-self` child specification.
  - Delivers F99–F105: nightly memory consolidation, opinion timeline, knows-you score, walkable knowledge graph, personal dataset, writes like you, speaks in your voice.
  - Resolves open decision O6 (free fine-tuning compute).
  - Demonstration: overnight consolidation produces higher-level understanding linked to evidence and deletes nothing; the knows-you score is measured from predictions made before outcomes; a style model drafts in your voice while memory remains the source of facts.
  - _Requirements: 56, 57, 58_

- [ ] 15. Milestone m15-everywhere — he is everywhere
  - Author and build the `m15-everywhere` child specification.
  - Delivers F106–F108: encrypted cloud sync across your own storage, revocable phone access, ghost on the phone.
  - Demonstration: data is encrypted on-device before sync and uses only storage you control; a paired phone shares history and the ghost, and revoking access stops further requests.
  - _Requirements: 59_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2"] },
    { "id": 2, "tasks": ["3"] },
    { "id": 3, "tasks": ["4"] },
    { "id": 4, "tasks": ["5"] },
    { "id": 5, "tasks": ["6"] },
    { "id": 6, "tasks": ["7"] },
    { "id": 7, "tasks": ["8"] },
    { "id": 8, "tasks": ["9"] },
    { "id": 9, "tasks": ["10"] },
    { "id": 10, "tasks": ["11"] },
    { "id": 11, "tasks": ["12"] },
    { "id": 12, "tasks": ["13"] },
    { "id": 13, "tasks": ["14"] },
    { "id": 14, "tasks": ["15"] }
  ]
}
```


## Notes

- Milestones are delivered strictly one at a time; each wave contains a single milestone because each depends on the one before it.
- The order after m01 may be changed by the Owner; a reorder is recorded in a Decision Record and this graph is updated to match.
- A milestone is executed through its own child specification's `requirements.md`, `design.md`, and `tasks.md`. This file only tracks milestone-level delivery and Owner acceptance.
- Checking a milestone box here requires a dated verification record and the Owner's recorded acceptance, per parent Requirement 3 and 26.
