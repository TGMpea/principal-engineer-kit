# Optional Configuration Examples

Shipped core files in `principal-engineer` intentionally stay engine-agnostic and free of project-specific paths or workflows.

Use this folder as a reference for customizing your own local `~/.principal/config.json` (or `--config path/to/config.json`) without modifying the repository itself:

- [game-engine-config.example.json](game-engine-config.example.json): Shows how to prioritize official documentation domains in `research.preferred_sources`, adjust `feasibility_strictness`, and optionally turn `verify.patterns_block_stop` to `true`.
