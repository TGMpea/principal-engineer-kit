# Changelog

All notable changes to `principal-engineer` will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added (M2 - Engineering Discipline, Feasibility Gate & Verify)
- Canonical `principal-discipline` and `principal-feasibility-gate` skills (`<= 40` lines each), with 3-level strictness rendering (`occasionally`, `usually`, `always`).
- Modular `principal verify` CLI (`budgets`, `evidence`, `patterns`, `integrity`) with `# principal-ignore` opt-out and git-diff line scanning.
- `Stop` hook enforcement in `tools/hook_runner.py` with max-retry loop guard (`continuationActive`/`stop_hook_active`) and warn-only default for `patterns`.

### Added (M1 - Installer, Memory MCP & Context Engine)
- Pure-Python stdlib `principal` CLI (`install`, `update`, `status`, `uninstall`, `mem`, `handoff`, `repomap`, `run`, `budgets`).
- Dynamic cross-platform adapters (`antigravity`, `claude-code`, `codex`) with backups, SHA-256 manifest, reference-counted shared paths, and runtime path validation.
- Offline SQLite WAL+FTS5 memory store (`LIKE` fallback, secret refusal, `setup_fact` priority, `auto_capture` 30d/500-row TTL) and 4-tool stdio MCP server.

### Added (M0 - Preflight & Foundation)
- Initial open-source repository skeleton (`LICENSE`, `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, `config.example.json`).
- Cross-platform GitHub Actions CI matrix (Linux, macOS, Windows on Python 3.10 and 3.12).
- Preflight documentation (`docs/preflight-research.md`, `docs/decisions.md`, `docs/licenses.md`, `docs/baseline.md`).
- Preflight environment, Unicode-path, config validation, and personal-path leak guard tests (`tests/test_preflight_env.py`).
