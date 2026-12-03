# AssetForge agent runbook

AssetForge turns source art into validated, engine-ready assets. It is a CLI; every command takes `--json`. It owns orchestration and validation. Blender, glTF-Transform, the Khronos validator, comfy-forge (formerly comfy-kit), img2threejs, teardown and the audio models stay with their owners and are only detected and called.

## Cold start

```text
assetforge doctor --json          health; a missing optional provider is a WARNING, not a failure
assetforge capabilities --json    what this version does, and which providers are present
assetforge probe PATH --json      what a file or folder is, and the recipe commands that fit
assetforge recipes --json         every recipe with its inputs and parameters
assetforge engine-check FILE.glb  Godot imports and loads the file (needs Godot 4)
assetforge audio-setup --list     audio runtimes (speech, sfx, kokoro); `audio-setup` installs them
assetforge audio trim|loop|muffle|fade SRC OUT   edit a finished clip (no project)
assetforge video edit|loop|retime|frames SRC OUT  edit a clip (no project)
assetforge gimp-mcp              gimp-mcp's MCP server on stdio with a headless GIMP behind it; register it as the GIMP MCP server
```

Route with `probe` before choosing a recipe. Its `recommend` list holds complete commands.

## What you cannot draw, AssetForge makes

| Need | Recipe |
|---|---|
| a surface material from words | `texture-generate --set "prompt=..."` |
| a sprite from words | `sprite-generate --set "prompt=..."`, then `pixel-art` for a pixel game |
| a seamless or PBR version of a picture | `texture-tileable`, `texture-pbr` |
| a sprite from a picture on a plain background | `image-cutout` |
| one shared finish over a picture made from mixed sources | `image-finish` |
| text on a picture, or a fuzzy-select cut-out in GIMP | `gimp-text`, `gimp-cutout` (GIMP 3 with the gimp-mcp plug-in; GIMP is started headless when it is closed) |
| sprites of a 3D model at the game's camera | `sprite-render` (8 facings, every animation, anchors) |
| a 3D model from a picture | `comfy-3d` |
| voice, sound effects, music | `audio-voice`, `audio-sfx`, `audio-music` |

Generated results carry `GEN-VISUAL` `NOT_TESTED`: render a preview and look before shipping. Guide: `docs/TEXTURES-SPRITES.md`.

## The loop

1. `assetforge init <folder>` once. All writes go under that project.
2. `assetforge run <recipe> --input <path> [--set key=value] --json`. Add `--dry-run` to see steps and missing providers first.
3. `assetforge validate <asset> --json`, then `assetforge export <asset> --target roblox|godot|generic|minecraft --dry-run --json`.
4. On a failure read `assetforge status --last --json`: the failed step carries the tool's own message.

Exit codes: `0` ok, `2` usage or recipe error, `3` missing project/asset/job, `4` provider unavailable, `5` validation or budget failure, `6` run failure.

## Sources of truth

- Version: `VERSION`; `pyproject.toml`, `src/assetforge/__init__.py` and the top `CHANGELOG.md` entry are checked against it by `tests/test_schemas.py`.
- Recipes: `src/assetforge/data/recipes/*.json`. A recipe may only name steps in `recipes.STEP_NAMES`; the handlers are in `runner.py`.
- Export budgets: `src/assetforge/data/profiles/*.json`. Game-ready caps: `src/assetforge/gameready.py`.
- Check IDs (`GLB-0xx`): `src/assetforge/glb.py`. Contracts: `schemas/`.
- Progress and gaps: `STATE.md`. Ownership: `WORKSPACE_OWNERSHIP.md`.

## External tools and what each is for

`assetforge providers --json` lists these with a version, a path and a `use` line. A missing one is a `WARNING` and names the variable that selects it.

| Program | AssetForge uses it for | An agent also uses it for | When it is missing |
|---|---|---|---|
| Blender (`blender`) | `mesh-convert`, `mesh-gameready`, `blender-sample`, every `blender.skills.*` step | modelling, rigging and rendering by script: `blender --background --python make.py` | ask the user to install Blender, or set `BLENDER_EXE` |
| Godot 4 (`godot`) | `engine-check` | running a project or its tests headless: `godot --headless --path PROJECT --import` | ask to install Godot 4, or set `GODOT_EXE` |
| FFmpeg (`ffmpeg`, `ffprobe`) | `audio-*` finishing and measurement, `teardown-film` video encoding | preview or turntable video from rendered frames (`ffmpeg -framerate 24 -i frame_%04d.png -pix_fmt yuv420p out.mp4`), audio conversion, reading media facts with `ffprobe` | ask to install FFmpeg, or set `FFMPEG_EXE` |
| ImageMagick (`magick`) | `image-prep format=dds` | formats Pillow does not write (DDS, EXR), contact sheets (`magick montage`), resizing and atlases in one command | ask to install ImageMagick, or set `MAGICK_EXE` |
| uv (`uv`) | `audio-setup` builds the audio runtimes with it | any isolated Python environment | ask to install uv |
| Audio runtimes (`~/.assetforge/audio`) | `audio-voice`, `audio-sfx`: Qwen3-TTS, Dia, Kokoro, MOSS-SoundEffect v2, Whisper and CLAP checks | voice lines, grunts, sound effects for any game | run `assetforge audio-setup` yourself; it needs uv and about 35 GB: 5.5 GB of runtimes sharing one PyTorch, the rest model weights. `audio-setup --link` links identical files of an existing install |
| comfy-forge (`COMFY_FORGE_ROOT`) | `comfy-generate`, `texture-generate`, `sprite-generate` through its SwarmUI (started for the job when it is down); `audio-music` (ACE-Step 1.5) and `comfy-3d` (its `model3d.py`) through its ComfyUI | anything ComfyUI does: its own `TOOLS/image-stack.ps1` and `TOOLS/music.ps1` | ask to install comfy-forge, or set `COMFY_FORGE_ROOT` |
| GIMP 3 + gimp-mcp plug-in (`GIMP_EXE`) | `gimp-cutout` and `gimp-text` through the plug-in's local server | use GIMP's own editor for text and fuzzy-select work | nothing to open: a closed GIMP is started headless for the job and ended after it; a missing plug-in names `install-plugin` |
| Node.js | glTF-Transform, the Khronos validator | | `Install.ps1` reports it |
| Pillow 10.3+ | image recipes, atlases, PBR sets, cut-outs, pixel art | | installed with AssetForge |

Never download a second copy of a program that is installed but not found: set its variable to the real executable instead.

## Boundaries

- Inputs are copied or read; a source file is never modified. Outputs stay inside the project.
- Recipes cannot run shell strings or arbitrary scripts. External tools are called with argument lists.
- Evidence tiers are separate. Structural validation, official glTF validation, export packaging and engine import are four claims; an export never launches an engine, so its engine import is `NOT_TESTED`; `engine-check` is the separate command that does launch Godot, and it proves import and load, not rendering. A passing rig check means consistent data, not a rendered deformation.
- Do not report a `WARNING` or `NOT_TESTED` check as passed.

## Changing the code

Add a failing test beside the existing suite first, fix the shared function, then run `python -m unittest discover -s tests`. Tests that need Blender or blender-skills skip when the provider is absent; say which ran.
