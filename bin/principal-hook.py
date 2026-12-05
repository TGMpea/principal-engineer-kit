"""Plugin launcher: run the Principal Engineer hook runner from the plugin directory."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from principal_engineer.tools.hook_runner import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(["--agent", "claude-code", "--event", sys.argv[1], "--with-rules"]))
