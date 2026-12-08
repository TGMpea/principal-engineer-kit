# Third-Party Licenses & Dependencies Log

## Project License
- **principal-engineer:** MIT License (`LICENSE`)

## Runtime Dependencies
- **None (Python 3.10+ standard library only).**
  - Uses Python built-in `sqlite3`, `http.server`, `html.parser`, `json`, `pathlib`, `urllib.request`, and `unittest`.
  - No external PyPI, npm, or binary packages are bundled or required in v1.

## Optional External Tools (Not Required, User-Opt-In Only)
| Tool | License | Status | Notes |
| :--- | :--- | :--- | :--- |
| Repomix (`--compress`) | MIT | Optional passthrough only | Checked in preflight (Dec 2026); offline repo map works via built-in `tools/repomap.py` without installing Repomix. |

*(Every future adopted tool or snippet must be permissive - MIT, Apache-2.0, or BSD - and logged here before merging.)*
