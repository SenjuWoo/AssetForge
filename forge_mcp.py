#!/usr/bin/env python3
"""Opt-in MCP server (stdio) for AssetForge. Standard library only.

This file is a thin launcher: the server itself lives in
`src/assetforge/mcp.py` (the same code `assetforge mcp` runs), so the tool
surface cannot drift between entry points. It exists for MCP hosts that
register a file path instead of a command.

Register it in an MCP host (Hermes, Claude, Codex, ...):
    command: python
    args:    ["<forge root>/forge_mcp.py"]
or simply `assetforge mcp` (see `assetforge mcp --print-config`).

Self-check without a host:  python forge_mcp.py --check
"""
from __future__ import annotations

import os
import sys

# ---- per-forge configuration (the only part that differs between forges) ----
FORGE = {
    "id": "assetforge",
    "title": "AssetForge",
    "argv": ["-P", "-m", "assetforge"],            # how to start the CLI, after the Python interpreter
    "pythonpath": ["src"],    # folders (relative to this file) put on PYTHONPATH
}
# -----------------------------------------------------------------------------

ROOT = os.path.dirname(os.path.abspath(__file__))
for _rel in FORGE["pythonpath"]:
    _folder = os.path.join(ROOT, _rel)
    if os.path.isdir(_folder) and _folder not in sys.path:
        sys.path.insert(0, _folder)

try:
    from assetforge.mcp import SERVER_VERSION, check, serve
except ImportError as _exc:  # not installed and no src/ beside this file
    _IMPORT_ERROR = _exc  # the except name is unbound after the block; keep the message

    def check() -> int:  # type: ignore[no-redef]
        import json

        print(json.dumps({"ok": False, "forge": FORGE["id"],
                          "error": f"cannot import assetforge ({_IMPORT_ERROR}); install AssetForge or run from its source tree"}))
        return 1

    def serve() -> int:  # type: ignore[no-redef]
        print(f"[assetforge mcp] cannot import assetforge ({_IMPORT_ERROR}); install AssetForge or run from its source tree",
              file=sys.stderr)
        return 3

    SERVER_VERSION = "1.1.0"  # type: ignore[no-redef]

BRIDGE_VERSION = SERVER_VERSION



if __name__ == "__main__":
    if "--check" in sys.argv[1:]:
        sys.exit(check())
    if "--version" in sys.argv[1:]:
        print(BRIDGE_VERSION)
        sys.exit(0)
    sys.exit(serve())
