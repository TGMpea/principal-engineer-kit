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

1. Copy the base adapter contract in `principal_engineer/adapters/base.py` (introduced in M1).
2. Document verified config paths, skill directories, MCP config format, and hook capabilities with official source links and date.
3. Implement `detect()`, `plan_install(config)`, and `plan_uninstall(manifest)` returning pure file/command operations so `--dry-run` works automatically.
4. Add unit tests covering fresh install, idempotent re-install, dry-run, user-content preservation, and uninstall.
5. Open an issue or PR using the Agent Adapter template.
