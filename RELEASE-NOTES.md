# AssetForge 0.9.7 — GIMP recipes run headless; gimp-mcp 0.8.0 verified

The GIMP recipes no longer need GIMP open or any click in it. gimp-mcp 0.8.0 is verified, AssetForge reports which plug-in version is installed, and the companion tools are rechecked against upstream.

## Changed

- `gimp-cutout` and `gimp-text` start GIMP headless when its server is not running: GIMP's console build with no window and no dialogs. The plug-in's server is started non-interactively, and that GIMP and its plug-in processes are ended when the job finishes or fails. A GIMP you already have open with its server running is used and left open. `ASSETFORGE_GIMP_AUTOSTART=0` turns this off.
- `assetforge providers` and `assetforge doctor` report the installed gimp-mcp plug-in version as `details.plugin_version`.

## Verified

Windows 11, GIMP 3.2.6, gimp-mcp plug-in 0.8.0:

- `gimp-cutout` cleared the background to transparent and kept the subject opaque.
- With GIMP closed, both recipes started a headless GIMP and finished (a cut-out took about 12 s), and no GIMP process and no open port were left afterwards. This held with the plug-in's autostart setting on and off.
- `gimp-text` rendered its text into the exported PNG.
- The GIMP tests and the full local suite pass.

## Upstream recheck

- blender-skills v1.4.0 and img2threejs v2.0.1 are the latest releases, and AssetForge already uses them.
- gimp-mcp 0.7.0 and 0.8.0 add live, non-destructive filters and move the server to MCP SDK 2.x. AssetForge's recipes do not need them; agents can call them through the gimp-mcp server.
- awesome-gamedev-agent-skills and awesome-opus5-5-videos are documented as companion references.
- Fyrox MCP Free, a live Fyrox editor bridge, is documented and not integrated. Importing AssetForge's generic glTF export into Fyrox was not tested.

## Upgrading gimp-mcp

Run `uvx gimp-mcp-plugin@latest install-plugin`, then restart GIMP. Any MCP client that runs the gimp-mcp server must restart it too, because the plug-in and the server must have the same version.
