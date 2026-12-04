# Security Policy

## Local-First Guarantees

- **Zero telemetry:** `principal-engineer` never phones home or transmits usage analytics.
- **Offline core:** Memory, planning, handoff generation, repo mapping, verification, and the localhost control panel operate 100% offline.
- **Secret refusal:** The memory store actively scans writes for API keys, tokens, private keys, and credential assignments and refuses to persist them.
- **Localhost-only panel:** The control panel (introduced in M4) binds strictly to `127.0.0.1`, validates the `Host` header, and requires a per-session CSRF token on state-changing requests.
- **Transparent installs & backups:** `--dry-run` previews every change before touching disk, backups are saved prior to first modification, and hooks call short, readable Python scripts directly without shell interpolation.

## Reporting a Vulnerability

Please do **not** open a public GitHub issue for security vulnerabilities (such as hook command injection, path traversal, or secret-filter bypasses).

Instead, report vulnerabilities privately through GitHub Security Advisories on this repository with:
- A concise description of the issue and affected component
- Steps to reproduce (and OS / Python version)
- Expected vs. actual behavior

We will acknowledge reports within 72 hours and coordinate a fix before public disclosure.
