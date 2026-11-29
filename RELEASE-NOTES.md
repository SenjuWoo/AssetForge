# AssetForge 0.9.2 — GIMP through gimp-mcp

A provider release: AssetForge can now delegate two raster edits to GIMP 3 through the gimp-mcp plug-in, without an MCP client.

## New recipes

- **`gimp-cutout`** cuts a subject off a flat background with GIMP's contiguous (fuzzy) select. The colour is sampled along the border, selected inwards, grown and feathered, then cleared; the source size is kept and the result is a PNG with alpha. This is GIMP's engine doing the selection, not Pillow's flood fill, so anti-aliased edges behave differently — compare both on your picture.
- **`gimp-text`** adds a text layer in any installed font, size, colour and position, optionally with a drop shadow, and exports a PNG.

## Provider

- **`gimp`** detects GIMP 3.2+ (`GIMP_EXE`, PATH, the usual install folders), reads its version from the console build, finds the gimp-mcp plug-in in the newest `%APPDATA%\GIMP\3.x` folder, and reports the port and whether the plug-in's server is listening.
- AssetForge speaks the plug-in's local JSON protocol directly (`127.0.0.1:9877` by default; `GIMP_MCP_PORT` / `gimp-mcp.json` change it, `GIMP_MCP_TIMEOUT` bounds a command). No MCP client is involved.
- A closed GIMP is reported with the command that starts the server — Tools > MCP > Start MCP Server, or the autostart setting. A missing plug-in names `uvx gimp-mcp-plugin@latest install-plugin`. Both recipes exit with code `4` when the provider is absent.
- New checks: `GIMP-CUT` and `GIMP-TEXT` pass on the exported pixels; `GIMP-CUT-VISUAL` and `GIMP-TEXT-VISUAL` stay `NOT_TESTED` until someone looks.

## Verified

Windows 11, Python 3.14, GIMP 3.2.6, gimp-mcp plug-in 0.6.0: both recipes ran through the CLI on a test picture; the exported PNGs were checked from the pixels (transparent corners, opaque subject, rendered text) and inspected visually. The full local suite passes with every provider present, and the new tests run the client and both recipes against a stub plug-in that speaks the same protocol.

## Not verified

GIMP on macOS and Linux, fonts other than the installed set on this machine, and text layout beyond top-left placement (no wrapping or centring).
