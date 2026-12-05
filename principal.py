"""Root CLI entry point for Principal Engineer."""

from __future__ import annotations

import sys

from principal_engineer.tools.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
