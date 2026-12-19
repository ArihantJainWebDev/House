# M02 CP0 — Foundation

- **Date:** 2026-12-20
- **Commit:** created after this evidence record with `checkpoint(m02): establish memory foundation`
- **Branch:** `main`
- **Machine:** Windows 11, project-local `.venv`, Python 3.14.7 (`C:\Users\agraw\Music\House\house\.venv\Scripts\python.exe`)
- **Requirements covered:** child 1.6 → Requirements 1.6, 2.6, 5.3, 5.4

All results below are **local**. The commands used the project-local Python interpreter and did not load `.env`, contact hosted providers, or call live APIs. No secret or raw environment value is included here.

## Commands and results

| Command | Kind | Result |
| --- | --- | --- |
| `.venv\\Scripts\\python.exe -m mellow.verify` | local | Exit 0. Architecture: `Analyzed 79 files, 194 dependencies`; `Contracts: 6 kept, 0 broken.` Tests: `1501 passed, 2 skipped, 10 deselected, 1 warning in 36.02s`. Evaluation: `OVERALL score 1.000 verdict PASS`. Summary: architecture PASS, tests PASS, evaluation PASS. |
| `.venv\\Scripts\\python.exe -m pytest -q` | local | Exit 0. `1501 passed, 2 skipped, 10 deselected, 1 warning in 37.46s`. The warning is the existing `StarletteDeprecationWarning` about `httpx` with `starlette.testclient`. |
| `.venv\\Scripts\\python.exe -c "from importlinter.cli import lint_imports_command; lint_imports_command()" --config pyproject.toml` with temporary `src/mellow/domain/architecture_probe.py` importing `mellow.adapters.provider_fake` | local | Exit 1 as required. `Rule 2: domain does not import adapters BROKEN`; `Rule 3: only bootstrap imports adapters BROKEN`; `Contracts: 4 kept, 2 broken.` The linter identified `mellow.domain.architecture_probe -> mellow.adapters.provider_fake (l.3)`. The command also emitted import-linter's deprecation warning for `--config`. |
| Remove `src/mellow/domain/architecture_probe.py`; `.venv\\Scripts\\python.exe -c "from importlinter.cli import lint_imports_command; lint_imports_command()"` | local | Exit 0. `Analyzed 79 files, 194 dependencies`; all six rules KEPT; `Contracts: 6 kept, 0 broken.` The deliberate violation was removed before completion. |
| `python -c "from pathlib import Path; import re; roots=[Path('.kiro/specs/m02-memory/tasks.md'),Path('src')]; files=[p for root in roots for p in (root.rglob('*.py') if root.is_dir() else (root,))]; pattern=re.compile(r'(?im)^\\s*(?:from|import)\\s+(?:legacy[_-]?mellow|mellow[_-]?legacy|mellow[_-]?v(?:0|1)|import[_-]?from[_-]?(?:old|legacy))\\b'); matches=[(p,n) for p in files for n,line in enumerate(p.read_text(encoding='utf-8').splitlines(),1) if pattern.search(line)]; print(f'scanned task/source files: {len(files)}'); print(f'legacy import matches: {len(matches)}'); print('NO_MATCHES' if not matches else '\\n'.join(f'{p}:{n}' for p,n in matches))"` | local | `scanned task/source files: 80`; `legacy import matches: 0`; `NO_MATCHES`. No task or source file contains a legacy import statement for earlier-Mellow identifiers. |
| `.venv\\Scripts\\python.exe tools/check_m02_scaffolding.py` | local | Exit 0. `M02 scaffolding checks passed`. |
| `.venv\\Scripts\\python.exe -m pytest tests/architecture -q` | local | Exit 0. `14 passed in 2.82s`. |
| `.venv\\Scripts\\python.exe -m pytest tests/unit/test_no_secrets_tracked.py -q` | local | Exit 0. `20 passed in 0.52s`. |
| `.venv\\Scripts\\python.exe -c "import sys,platform; print(sys.version); print(sys.executable); print(platform.platform())"` | local | Project interpreter: Python 3.14.7; Windows-11-10.0.26300-SP0. No interpreter-path failure occurred. |
| `git diff --check` and `git diff --cached --check` | local | Exit 0 with no output. |
| `git diff --cached --name-only | Select-String -Pattern '^\\.env($|\\.)'` | local | No output. No `.env` file was staged or touched. |

## Evaluation run

The offline evaluation ran as part of `mellow.verify` and passed all groups. The real report output ended with:

```text
OVERALL score 1.000 verdict PASS
== summary ==
architecture: PASS
tests: PASS
evaluation: PASS
```

No live provider, model, network, or personal data was used.

## Deliberate architecture violation

The temporary probe imported `mellow.adapters.provider_fake` from `mellow.domain`. Import-linter correctly rejected it under both adapter-boundary rules. The probe file was deleted, clean import-linter verification was rerun, and the final staged tree contains no probe. The M02 scaffolding checker also passed after removal.

## Property test failures

None. No property-test counterexample or seed was produced by the CP0 gate.

## Skipped or deferred checks

- Two tests are intentionally skipped by the repository's offline test configuration, and 10 live-marked tests are deselected. No live tests were run.
- M02 memory persistence, encryption, extraction, retrieval, sensitivity enforcement, provider quota, backup, API/CLI controls, and acceptance demonstrations belong to later checkpoints and were not claimed here.
- No Owner acceptance verdict was recorded. This checkpoint is not marked as M02 accepted.

## Known limitations

- Verification was performed on Windows with Python 3.14.7 only.
- The full M02 milestone is not complete; CP0 establishes the foundation and architecture gate only.
- The existing Starlette/httpx deprecation warning remains and did not fail the suite.

## Verdict

This checkpoint demonstrates a passing offline architecture and test gate, a working M02 scaffolding/secret scan, zero earlier-Mellow legacy import statements in the M02 task/source scan, and a deliberate forbidden adapter import that fails and is removed. It does not demonstrate M02 feature behavior or milestone acceptance.
