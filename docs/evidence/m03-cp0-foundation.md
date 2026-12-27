# M03 CP0 — Foundation

- **Date:** 2026-12-27
- **Commit:** created after this evidence record with `checkpoint(m03): establish self-awareness foundation`
- **Branch:** `main`
- **Machine:** Windows 11, project-local `.venv`, Python 3.14.7 (`C:\Users\agraw\Music\House\house\.venv\Scripts\python.exe`)
- **Requirements covered:** child 1.6 → Requirements 2.1, 4.3, 5.1 (parent 20–24 / F23–F28 traceability begins here)

All results below are **local**. The commands used the project-local Python interpreter and did not load `.env`, contact hosted providers, or call live APIs. No secret or raw environment value is included here. All fixtures and datasets are fictional generated data.

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| `.venv\\Scripts\\python.exe -m mellow.verify` | local | Exit 0. Architecture: `Analyzed 106 files, 321 dependencies`; `Contracts: 6 kept, 0 broken.` Tests: `1854 passed, 3 skipped, 10 deselected, 1 warning in 224.83s` (0:03:44). Evaluation: `OVERALL score 1.000 verdict PASS`. Summary: architecture PASS, tests PASS, evaluation PASS. |
| `.venv\\Scripts\\python.exe -m pytest -q` | local | Exit 0. `1854 passed, 3 skipped, 10 deselected, 1 warning in 224.83s`. The warning is the existing `StarletteDeprecationWarning` about `httpx` with `starlette.testclient`. |
| `.venv\\Scripts\\python.exe -c "from importlinter.cli import lint_imports_command; lint_imports_command()"` with temporary `src/mellow/domain/learning/_probe_forbidden_import.py` importing `mellow.adapters.sqlite_trace_store` | local | Exit 1 as required. `Rule 2: domain does not import adapters BROKEN`; `Rule 3: only bootstrap imports adapters BROKEN`; `Contracts: 4 kept, 2 broken.` |
| Remove `src/mellow/domain/learning/` probe; `.venv\\Scripts\\python.exe -c "from importlinter.cli import lint_imports_command; lint_imports_command()"` | local | Exit 0. `Analyzed 106 files, 321 dependencies`; all six rules KEPT; `Contracts: 6 kept, 0 broken.` The deliberate violation was removed before completion. |
| Legacy-import scan over `.kiro/specs/m03-self-awareness/tasks.md` and `src/` | local | `scanned task/source files: 107`; `legacy import matches: 0`; `NO_MATCHES`. No task or source file contains a legacy import statement for earlier-Mellow identifiers. |
| `.venv\\Scripts\\python.exe tools/check_m02_scaffolding.py` | local | Exit 0. Tracked-file scan found no plaintext-secret patterns, no non-fictional fixture secrets, and no legacy-import references. |
| `.venv\\Scripts\\python.exe -m pytest tests/architecture -q` | local | Exit 0. `17 passed in 2.94s`. (Adds `test_m03_scaffolding.py` checks to the existing architecture suite.) |
| `.venv\\Scripts\\python.exe -m pytest tests/unit/test_no_secrets_tracked.py -q` | local | Exit 0. `20 passed in 0.52s`. |
| `.venv\\Scripts\\python.exe -c "import sys,platform; print(sys.version); print(sys.executable); print(platform.platform())"` | local | Project interpreter: Python 3.14.7; Windows-11-10.0.26300-SP0. No interpreter-path failure occurred. |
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

## Deliberate architecture violation

The temporary probe imported `mellow.adapters.sqlite_trace_store` from `mellow.domain.learning`. Import-linter correctly rejected it under both adapter-boundary rules (Rule 2 and Rule 3). The probe directory was deleted, clean import-linter verification was rerun (`6 kept, 0 broken`), and the final staged tree contains no probe. The M03 scaffolding scan passed after removal.

## Property test failures

None. No property-test counterexample or seed was produced by the CP0 gate.

## Skipped or deferred checks

- Two tests are intentionally skipped by the repository's offline test configuration, and 10 live-marked tests are deselected. No live tests were run.
- Self-explanation, build history, weakness awareness, personality records, feedback learning, and their acceptance demonstrations belong to later checkpoints (CP1–CP5) and were not claimed here.
- No Owner acceptance verdict was recorded. This checkpoint is not marked as M03 accepted.

## Known limitations

- Verification was performed on Windows with Python 3.14.7 only.
- The full M03 milestone is not complete; CP0 establishes the foundation, ports, settings, and architecture gate only.
- The existing Starlette/httpx deprecation warning remains and did not fail the suite.

## Verdict

This checkpoint demonstrates a passing offline architecture and test gate, a working M03 scaffolding/secret scan, zero earlier-Mellow legacy import statements in the M03 task/source scan, and a deliberate forbidden adapter import that fails and is removed. It does not demonstrate M03 feature behavior or milestone acceptance.
