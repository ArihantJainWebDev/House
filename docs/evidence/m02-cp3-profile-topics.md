# M02 CP3 — Profile projection and topic controls

- **Date:** 2026-12-20
- **Commit:** created with `checkpoint(m02): add profile and topic controls`
- **Branch:** `main`
- **Machine:** Windows (`win32`), CPython 3.13.17
- **Requirements covered:** child 4.5 → Requirements 6.1, 6.2, 6.3, 6.4, 7.1, 7.2, 7.3

All verification below was local and offline. The tests and demonstration used fresh temporary SQLite stores and fictional profile/topic values only. No `.env` file, reference project, earlier-Mellow data, hosted provider, or live API was read or changed. This checkpoint does **not** mark M02 accepted.

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| `python -m pytest tests/unit/profile tests/unit/memory/test_topic_state.py tests/integration/profile/test_context_state_integration.py -q` | local | `19 passed in 0.72s` |
| `python -m mellow.verify` | local | Architecture: `Analyzed 89 files, 260 dependencies`; `Contracts: 6 kept, 0 broken.` Tests: `1573 passed, 2 skipped, 10 deselected, 1 warning in 88.96s (0:01:28)`. Evaluation: `OVERALL score 1.000 verdict PASS`. |
| `python -m pytest tests/unit/test_no_secrets_tracked.py tests/property/test_no_secret_leak.py tests/architecture/test_m02_scaffolding.py tests/architecture/test_m02_ports_architecture.py -q` | local | `29 passed in 1.50s` |
| `git diff --check` | local | Exit 0. Git reported only existing LF-to-CRLF conversion warnings for changed Python/spec files. |

The full offline verification output ended with:

```text
Contracts: 6 kept, 0 broken.
1573 passed, 2 skipped, 10 deselected, 1 warning in 88.96s (0:01:28)
OVERALL score 1.000 verdict PASS
== summary ==
architecture: PASS
tests: PASS
evaluation: PASS
```

The one warning was the existing `StarletteDeprecationWarning` about using `httpx` with `starlette.testclient`. The two skips and ten live-test deselections were unchanged by this checkpoint; no live tests ran.

## Fresh-store profile and topic demonstration

The command was a temporary local Python demonstration using a fresh SQLite file under the operating system temporary directory. The values `record-profile-1`, `record-topic-1`, `source-profile-1`, `source-correction-1`, `command-pause-1`, and `command-resume-1` are fictional identifiers. Encrypted-content markers were fictional and were not printed.

Command:

```text
python cp3_demo.py
```

Real output:

```text
profile.initial {'likes': ['record-profile-1']}
profile.supporting_source {'record_id': 'record-profile-1', 'source_id': 'source-profile-1', 'source_kind': 'system', 'provenance': 'fictional owner preference exchange'}
profile.corrected {'projection_version': 2, 'supporting_record_ids': ['record-profile-1'], 'version_chain': ['version-profile-1', 'version-profile-2'], 'current_version': 'version-profile-2', 'correction_source_id': 'source-correction-1', 'correction_source_kind': 'owner_command'}
profile.forgotten {'likes_supporting_record_ids': [], 'proactive_profile_records': 0, 'canonical_versions_retained': 2}
topic.pause_resume {'paused_proactive_ids': [], 'direct_override_ids': ['record-topic-1'], 'records_before_topic': 1, 'records_during_pause': 2, 'resumed_proactive_ids': ['record-topic-1'], 'paused_state_after_resume': False}
```

This direct state inspection demonstrates:

- The initial profile projection cited `record-profile-1` and its supporting `source-profile-1` source.
- Correction created projection version 2 and retained both immutable versions. The current version became `version-profile-2`, sourced from the fictional Owner correction command.
- Forgetting removed the record from the `likes` projection and from proactive profile summaries while retaining both canonical versions for explicit historical inspection.
- Pausing the fictional `travel` topic produced no proactive result, but a direct Owner question returned `record-topic-1`.
- The record count increased from 1 to 2 while the topic was paused, proving pause did not delete records. Resuming returned `record-topic-1` to proactive results and left the topic unpaused.

## Profile inclusion and retrieval behavior

The focused tests cover the context boundary as well as store state:

- `test_profile_is_in_every_reply_context_and_cites_supporting_records` verifies profile summaries and supporting record IDs are present in an assembled reply context.
- `test_profile_is_retained_in_every_reassembled_reply_context` verifies the profile remains in every model request after a tool round.
- `test_paused_topics_are_filtered_but_direct_topic_mode_overrides_pause` verifies the proactive/direct-topic distinction through the Reasoning Loop.
- `test_direct_topic_mode_still_excludes_forgotten_and_sensitive_records` verifies direct-topic mode does not bypass forget or sensitivity filters.
- `test_context_budget_keeps_profile_and_highest_relevance_memory` verifies profile inclusion is preserved while lower-priority memory is omitted under budget.

No profile plaintext was placed in the evidence. The profile context uses safe summaries and supporting record IDs only.

## Fresh-store and legacy-import boundaries

The verification used newly created temporary SQLite stores. No command, adapter, fixture, migration, or evidence path imports data from an earlier Mellow project. The CP3 changes remain behind the existing injected ports and the single Reasoning Loop. The full architecture gate passed with all six contracts kept.

## Failed or deferred checks

- Two initial attempts to wrap the temporary demonstration were discarded before producing verification output: one had a PowerShell quoting error, and one used an exchange source without a corresponding exchange row. Neither touched a project store, and neither result is used as evidence.
- No live provider, network API, `.env` file, reference project, or real personal data was used.
- This checkpoint does not verify later M02 retrieval-at-scale, sensitivity, quota, backup, API/CLI, evaluation, or property checkpoints.
- The existing Starlette/httpx deprecation warning remains.

## Verdict

CP3 verification passed locally. Profile projection supports source citations, correction creates a new version without overwriting history, forgetting removes profile eligibility, pause/resume controls proactive retrieval without deleting records, direct-topic retrieval overrides pause only, and profile context is included in reply assembly. M02 remains **not accepted** and requires the later checkpoints and Owner review gate.
