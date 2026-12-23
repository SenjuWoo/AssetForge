# Security

## Supported versions

The latest release is supported. Fixes land on `main` and ship in the next release.

## Reporting a vulnerability

Report it privately through GitHub: **Security > Report a vulnerability** on
<https://github.com/SenjuWoo/AssetForge/security/advisories/new>. Do not open a public issue for
an unfixed vulnerability. Expect a first answer within a week.

Useful in a report: the AssetForge version (`assetforge --version`), the command, the input file if
it can be shared, and what happened.

## What AssetForge treats as untrusted

- **Input files.** GLB, images, audio and video are parsed as hostile: sizes and counts are bounded,
  offsets are checked, and a file's references to other files must stay inside its own folder.
  `validate` and `probe` never open a network path named by a file.
- **External tools.** Blender, Godot, FFmpeg, ImageMagick, Node, GIMP and the comfy-forge scripts are
  started with argument lists, never a shell string. A recipe file cannot carry a command or code.
- **Your own scripts.** `blender-script` runs the Blender Python its caller passes, with the caller's
  rights; Blender is not a sandbox. Nothing else in AssetForge runs caller code, no recipe file can
  name a script, and over MCP it is a separate tool marked destructive so a host can ask first (`assetforge_run`, which passes any command, carries the same mark).
  Set `ASSETFORGE_ALLOW_SCRIPTS=0` to switch it off, for example on a shared machine.
- **Writes.** Every other recipe writes inside the project folder. Source files are copied, never modified.

## What is out of scope

- The optional providers themselves (Blender, FFmpeg, GIMP, ComfyUI, the audio models). Report those
  to their owners.
- A local user who can already run code as you. AssetForge is a local tool with no service of its own;
  the GIMP and ComfyUI servers it talks to listen on 127.0.0.1.

## Verifying a download

Each release carries `SHA256SUMS`, `MANIFEST.json` (every file with its hash), `RECEIPT.json` (commit
and build tools) and a build provenance attestation:

```text
gh attestation verify AssetForge-<version>.zip -R SenjuWoo/AssetForge
```
