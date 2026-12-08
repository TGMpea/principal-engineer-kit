# Contributing to Principal Engineer

Thank you for your interest in contributing! This repository is intentionally small, dependency-free, and readable in under ten minutes.

## Core Constraints

1. **Python 3.10+ standard library only.** Do not add third-party runtime dependencies.
2. **Cross-platform parity.** Nothing may rely on PowerShell-only or bash-only commands, symlinks, or OS-specific path separators. Use `pathlib.Path`, explicit `encoding="utf-8"`, and `\n` (LF) line endings.
3. **Permissive licenses only.** Any borrowed snippet or optional integration must use a permissive license (MIT, Apache-2.0, BSD) and be recorded in `docs/licenses.md`.
4. **No personal data.** Never commit personal home paths, usernames, API keys, or machine-specific configurations.
5. **Honest agent labels.** Every adapter must record the exact agent version and verification date and clearly separate hook-enforced features from advisory-only rules.

## Where things live

See the "How it works" section of the README for the code layout. A change usually touches one adapter, one hook handler or one check in `tools/verify.py`, plus a test.

## Before opening a PR

Run the tests and `principal verify`. If your change alters what an agent reads or does, say in the PR which agent you tried it on, and which you did not. Honest "not tested" beats a guess.

## Running Tests

```bash
python -m unittest discover -s tests -v
```

All tests must pass on Linux, macOS, and Windows (including paths containing spaces and non-ASCII Unicode characters).

## Adding a New Agent Adapter

1. Subclass `BaseAdapter` in `principal_engineer/adapters/base.py`; see [docs/adding-an-adapter.md](docs/adding-an-adapter.md).
2. Document verified config paths, skill directories, MCP config format, and hook capabilities with official source links and date.
3. Implement `detect(home_dir, project_dir, env)`, `plan_install(*, repo_root, data_dir, home_dir, project_dir, scope, enabled_features, python_exe, env, config)` and `plan_uninstall(*, home_dir, project_dir, scope, env)`. They return pure file/command operations, so `--dry-run` works automatically.
4. Register it in `adapters/__init__.py:ALL_ADAPTERS`, add an `agents` entry to `config.example.json`, and, if it has hooks, add the agent to the `--agent` choices and output format in `tools/hook_runner.py`.
5. Add unit tests covering fresh install, idempotent re-install, dry-run, user-content preservation, and uninstall.
6. Open an issue or PR using the Agent Adapter template.

## Adding or Changing a Skill or the Rules

- Skills live in `principal_engineer/features/<name>/SKILL.md`; map a config feature name to it in `adapters/base.py:SKILL_FEATURE_MAP` and list it in `panel/controller.py:FEATURE_LIST`.
- Run `python -m principal_engineer.tools.plugin_sync` afterwards: `skills/` at the repo root is generated and a test checks it.
- Budgets are enforced by `principal verify` and at every agent Stop: a SKILL.md may have at most 40 lines and the always-loaded rules (`features/core-bootstrap/AGENTS.snippet.md`) at most 350 tokens. Run `principal budgets` before committing.
