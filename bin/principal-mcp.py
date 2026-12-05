"""Plugin launcher: run a Principal Engineer MCP server (`memory` or `research`)."""

import runpy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

_MODULES = {
    "memory": "principal_engineer.memory.mcp_server",
    "research": "principal_engineer.research.mcp_server",
}

if __name__ == "__main__":
    module = _MODULES[sys.argv[1]]
    sys.argv = [module, *sys.argv[2:]]
    runpy.run_module(module, run_name="__main__", alter_sys=True)
