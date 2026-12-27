# M03 CP1 — Build History and Manifest Diff

- **Date:** 2026-12-27
- **Commit:** created after this evidence record with `checkpoint(m03): add build history and manifest diff`
- **Branch:** `main`
- **Machine:** Windows 11, project-local `.venv`, Python 3.14.7 (`C:\Users\agraw\Music\House\house\.venv\Scripts\python.exe`)
- **Requirements covered:** child 2.6 → Requirements 2.1, 2.2, 2.3, 2.4 (parent 21 / F24, F25)

All results below are **local**. The commands used the project-local Python interpreter and did not load `.env`, contact hosted providers, or call live APIs. No secret or raw environment value is included here. All fixtures and datasets are fictional generated data.

## What was built

- `src/mellow/adapters/sqlite_build_store.py` — `SqliteBuildStore`, the Build Store adapter over the Trace Store's SQLite connection. Records builds and their manifests, reads the latest build, reads a manifest by build id, and lists builds since a timestamp. Ensures the `manifests` table and `builds.build_ref` column exist idempotently. All storage errors degrade to typed `LearningFailure` values; a closed connection is handled without crashing.
- `src/mellow/domain/self_model/service.py` — `SelfModelService`, the read-only Self Model service. `record_build()` delegates to the `BuildStore` port and degrades on errors. `life_story()` returns builds, capability deltas, and weakness data over a time window; `weak_groups()` returns groups below target (empty at CP1, wired to evaluation history at CP3).
- `src/mellow/bootstrap/wiring.py` — `build_core` now records the build and stores its manifest after every feature tool is registered (post-manifest build), diffs against the previous build's manifest, and appends one Mellow-subject Memory Record per capability delta through the existing `MemoryService`. Every step is wrapped in `try/except` so a store error never fails the launch.
- `src/mellow/bootstrap/settings.py` — M03 settings (`self_awareness_announcements`, `self_context_budget`, `weakness_disclosure`, `feedback_payload_limit`, `derivation_rules`, `learned_change_gate_policy`) wired into `load_settings`.
- `src/mellow/domain/self_model/manifest.py` — unchanged; `CapabilityEntry`/`CapabilityManifest` from m01 are reused. M03's `CapabilityEntry` in `learning/types.py` is a comparable projection (name, available, description).
- `src/mellow/learning/types.py` — `Build`, `CapabilityEntry`, `CapabilityDelta`, `ManifestDiff`, `diff_manifests`, `entries_from_manifest_json`, `manifest_json_for`, and related types. `diff_manifests` is deterministic: entries matched by name, compared on availability and description.

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| `.venv\\Scripts\\python.exe -m mellow.verify` | local | Exit 0. Architecture: `Analyzed 108 files, 336 dependencies`; `Contracts: 6 kept, 0 broken.` Tests: `1874 passed, 3 skipped, 10 deselected, 1 warning in 229.83s` (0:03:49). Evaluation: `OVERALL score 1.000 verdict PASS`. Summary: architecture PASS, tests PASS, evaluation PASS. |
| `.venv\\Scripts\\python.exe -m pytest -q` | local | Exit 0. `1874 passed, 3 skipped, 10 deselected, 1 warning in 229.83s`. The warning is the existing `StarletteDeprecationWarning` about `httpx` with `starlette.testclient`. |
| `.venv\\Scripts\\python.exe -c "from importlinter.cli import lint_imports_command; lint_imports_command()"` | local | Exit 0. `Analyzed 108 files, 336 dependencies`; all six rules KEPT; `Contracts: 6 kept, 0 broken.` |
| `.venv\\Scripts\\python.exe tools/check_m02_scaffolding.py` | local | Exit 0. Tracked-file scan found no plaintext-secret patterns, no non-fictional fixture secrets, and no legacy-import references. |
| `.venv\\Scripts\\python.exe -m pytest tests/architecture -q` | local | Exit 0. Architecture suite passes (includes `test_m03_scaffolding.py`). |
| `.venv\\Scripts\\python.exe -m pytest tests/unit/test_no_secrets_tracked.py -q` | local | Exit 0. `20 passed in 0.52s`. |
| `git diff --check` and `git diff --cached --check` | local | Exit 0 with no output. |
| `git diff --cached --name-only | Select-String -Pattern '^\.env($|\.)'` | local | No output. No `.env` file was staged or touched. |

## Evaluation run

The offline evaluation ran as part of `mellow.verify` and passed all existing groups. The real report output ended with:

```text
OVERALL score 1.000 verdict PASS
== summary ==
architecture: PASS
tests: PASS
evaluation: PASS
```

No live provider, model, network, or personal data was used. M03 adds no new evaluation groups yet; those arrive at CP6.

## Property test failures

None. No property-test counterexample or seed was produced by the CP1 gate.

## Skipped or deferred checks

- Two tests are intentionally skipped by the repository's offline test configuration, and 10 live-marked tests are deselected. No live tests were run.
- Self-explanation (CP2), weakness awareness (CP3), personality records (CP4), feedback learning (CP5), evaluation scenarios (CP6), correctness properties (CP7), and acceptance demonstrations (CP8) belong to later checkpoints and were not claimed here.
- The Companion Character reaction to capability changes (parent design's `ghost` node) belongs to m05+ and is deliberately absent; M03 announces through the existing Chat terminal only.
- No Owner acceptance verdict was recorded. This checkpoint is not marked as M03 accepted.

## Known limitations

- Verification was performed on Windows with Python 3.14.7 only.
- The full M03 milestone is not complete; CP1 establishes build history, manifest diff, and the life story view only.
- Build version label (`"m03"`) and commit (`"000000"`) are placeholders; real build metadata (from git or a build system) is a future enhancement.
- Weak-group data is empty at CP1 because the `EvaluationHistoryStore` is not yet wired (CP3 task 4.1).

## Verdict

This checkpoint demonstrates a passing offline architecture and test gate, working build history with manifest diff, a degradable life story view, and startup build recording that never fails the launch. It does not demonstrate M03 feature behavior beyond build history or milestone acceptance.
