# AssetForge 0.9.8 — gimp-mcp for every AI chat, with GIMP headless

`assetforge gimp-mcp` gives any AI chat gimp-mcp's GIMP tools without anyone opening GIMP.

## New

- `assetforge gimp-mcp`: register it as the gimp-mcp MCP server. It runs gimp-mcp's own server on stdio, with all 86 of its tools in gimp-mcp 0.8.0, and keeps a GIMP behind it:
  - A GIMP you already have open with its server running is used and left open.
  - Otherwise GIMP starts headless, with no window and no dialog, and stops when the server stops.
  - `--root <checkout>` or `GIMP_MCP_ROOT` picks a gimp-mcp checkout. Without either, the published package matching your installed plug-in is used.

## Changed

- A headless GIMP that AssetForge starts, for a recipe or for the MCP server, now ends with AssetForge even when AssetForge is killed or the chat closes. This also ends GIMP's plug-in process, which used to keep the port open on its own.

## Verified

Windows 11, GIMP 3.2.6, gimp-mcp 0.8.0:

- From a cold start, an MCP client connected through `assetforge gimp-mcp` in 7 s and listed 86 tools. `get_gimp_info` and `list_images` answered.
- After the client disconnected, no GIMP process and no open port were left.
- Killing the launcher alone ended its child and grandchild processes.
- A second MCP client connected through the same launcher: 86 tools.
- The full local suite passes.

## Registering

Use the Python that has AssetForge installed:

```text
python -m assetforge gimp-mcp --root <path to a gimp-mcp checkout>
```

Leave out `--root` to use the published `gimp-mcp-plugin` package.
