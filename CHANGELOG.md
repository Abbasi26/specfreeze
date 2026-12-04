# Changelog

## Unreleased

- Removed internal restore notes and the original agent task prompt (`RESTORE_REPORT.md`, `SPEC.md`) from the repository root.
- `specfreeze verify --format markdown`: heading with result (passed / failed) and a Markdown table of problems for pull-request comments and job summaries. Default remains text output; exit codes unchanged.
- `specfreeze verify` reports source line numbers for located problems in text and JSON output.
- `specfreeze catalog check`: warn when two top-level questions share the same `ask` text, a copy-paste mistake that is easy to miss by eye.
- CI: the setuptools build backend is in the hash-pinned `requirements-ci.txt`, and the project is installed with `--no-build-isolation`, so the build no longer downloads an unhashed setuptools.
- Dependabot: weekly Python updates (uv ecosystem) for `pyproject.toml`, `requirements-ci.in` and the hash-pinned `requirements-ci.txt`. `requirements-ci.txt` is now compiled from `requirements-ci.in` so Dependabot can recompile it with hashes.
- Dependencies: runtime, dev and build requirements in `pyproject.toml` are pinned to exact versions (`==`). CI installs from the hash-pinned `requirements-ci.txt` (`pip install --require-hashes`), then the project itself with `--no-deps`. Prompted by the malicious `agent-framework` 1.26.1/1.26.2 releases on PyPI ([MAL-2026-20101](https://osv.dev/vulnerability/MAL-2026-20101)); none of these projects depend on it.
- `specfreeze verify --pair MODULE=CONTRACT` (repeatable): check several modules against their contracts in one call. Exit 1 if any module drifts; `--json` prints `ok` plus one single-module result per pair. The single-module form is unchanged.

## 0.2.0 - 2026-10-28

- `specfreeze verify MODULE --contract RUN_DIR|contract.json`: static, offline check of any module against a frozen contract (signatures, frozen constants, calls, async drift, extra public names). `--json`; exit 0 clean, 1 drift, 2 error. Tampered contracts are refused.
- `specfreeze catalog check FILE...` and `specfreeze catalog print`: validate catalogs and print the shipped general catalog as a starting point.
- Example GitHub Actions contract gate in `examples/github-actions/contract-gate.yml`.
- CI runs Python 3.11 to 3.13 and a demo plus verify smoke step.
- ROADMAP.md, issue forms, and a pull request template.
- Renamed the project from `specforge` to `specfreeze`: package, CLI, environment variables, files and docs. Entries below use the old name.

## 0.1.0 - 2026-10-21

- Command-line tool `specforge` with `ask`, `spec`, `build`, `fix`, `run`, and offline `demo`.
- Editable YAML question catalogs, including follow-ups and a cap of 100 questions.
- Distilled specification and a frozen interface contract (signatures, constants, errors, examples, calls) with a digest.
- OpenAI-compatible chat client configured only through `SPECFORGE_*` environment variables.
- Test-driven repair loop that keeps a candidate only when failures drop and passes do not, and that rejects contract drift.
- Conflict questions for a shared traceback and for a missing attribute on a frozen import. A "change the header" answer is recorded and not applied.
- Artifacts per run: answers, spec, contract, prompts, and a generation log.
- Offline demo that builds the fictional `portion` module with a recorded provider.
- pytest suite with a fake provider, and a GitHub Actions workflow for Python 3.11 and 3.12. No network in CI.
