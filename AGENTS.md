# AssetForge agent runbook

AssetForge turns source art into validated, engine-ready assets. It is a CLI. It owns orchestration and validation; Blender, glTF-Transform, the Khronos validator, comfy-forge, GIMP, img2threejs, teardown and the audio models stay with their owners and are only detected and called.

## Cold start

```text
assetforge brief --json           the one small document: state, ready/missing providers, every recipe in one line, commands, exit codes, next step
assetforge verify --quick --json  every self-check in under a second; ends with a `failures` list
assetforge doctor --json          health by cause (toolchain, payload, project, providers); each problem carries a fix
assetforge probe PATH --json      what a file or folder is, and the recipe commands that fit
```

`brief` replaces the old six-command discovery (it carries what `capabilities`, `providers` and `recipes` said, in about 13 KB instead of 183 KB); use those when you need the full detail, and `plan "<plain-language request>"` to route a goal to recipes. Discovery commands (`brief`, `capabilities`, `providers`) reuse provider detection for two minutes; `--refresh` re-detects, and `doctor` always detects fresh. Route with `probe` before choosing a recipe: its `recommend` list holds complete commands.

Over MCP (`assetforge mcp`, or `python forge_mcp.py`): start with the `brief`, `plan` and `probe` tools; `run_recipe` starts a detached job and waits a bounded time, `job` polls it, `cancel` stops it. `assetforge mcp --print-config` prints host registration snippets; `assetforge engines --print-config` does the same for each installed engine's live MCP (Unreal 5.9's built-in Unreal MCP, Unity-MCP, godot-mcp). Details: `docs/AGENT-SURFACE.md`.

## Contract

- Every command takes `--json` (except `gimp-mcp` and `mcp`, stdio servers). Success: one JSON document on stdout, stderr empty. A command that cannot do its job: one `{"error": {"message", "code", "kind"}}` object on stdout (plus `hint` when there is a fix to name) and the plain line on stderr. A report command (`doctor`, `verify`, `validate`, `export`, `probe`, `engine-check`, `blender-skills`) that finds a problem prints its normal report with the FAIL status or `available: false` and exits `5` (or `4`): read the exit code first, then `error` or the report.
- Exit codes: `0` ok, `2` usage or recipe error, `3` missing project/asset/job, `4` provider unavailable, `5` validation or budget failure, `6` run failure.
- A run can exit `5` with its job `SUCCEEDED`: the output exists but one of its checks is FAIL (a batch that lost an item). Read the checks before using it.
- Do not report a `WARNING` or `NOT_TESTED` check as passed. Generated results carry a `*-VISUAL` `NOT_TESTED` check: render a preview and look before shipping.

## The loop

1. `assetforge init <folder>` once. All writes go under that project; a source file is never modified.
2. `assetforge run <recipe> --input <path> [--input name=path] [--set key=value] --json`. `--dry-run` shows the steps and missing providers first. Prefer `--detach` for anything that can take minutes: it returns the job id at once, `status <id> --wait <seconds>` polls it (and exits with the job's own exit code once finished; `0` while still running, with `"done": false`), `cancel <id>` stops it and its tools, `jobs --active` lists what is running. A detached worker's own `--json` answer is kept at `.assetforge/jobs/<id>/result.json`.
3. `assetforge validate <asset> --json` (or `validate path/to/file.glb` for a loose file, no project), then `assetforge export <asset> --target roblox|godot|unreal|unity|generic|minecraft --dry-run --json`.
4. On a failure read `assetforge status --last --json`: the failed step carries the tool's own message. `status <id> --summary` prints the compact job view (current step, step outcomes, validation counts, outputs, next commands) instead of the full record; `--tail N` adds run-log lines. A job whose worker died without finishing is closed as `FAILED` by `status` itself, with the reason named.

## What you cannot draw, AssetForge makes

| Need | Recipe |
|---|---|
| a surface material from words | `texture-generate --set "prompt=..."` |
| a sprite from words | `sprite-generate --set "prompt=..."`, then `pixel-art` for a pixel game |
| a seamless or PBR version of a picture | `texture-tileable`, `texture-pbr` |
| a sprite from a picture on a plain background | `image-cutout` |
| one shared finish over a picture made from mixed sources | `image-finish` |
| text on a picture, or a fuzzy-select cut-out in GIMP | `gimp-text`, `gimp-cutout` (GIMP is started headless when closed) |
| sprites of a 3D model at the game's camera | `sprite-render` (8 facings, every animation, anchors) |
| any mesh as one GLB, under a triangle budget | `mesh-convert`, `mesh-gameready` |
| a character thicker/thinner in one region | `mesh-lattice` (`.blend`/GLB, Blender cage before the Armature, Grease Pencil included), `image-lattice` (same regions on a flat picture) — see `docs/LATTICE.md` |
| secondary motion on chest/hair/skirt | `mesh-jiggle` (secondary bones + baked spring keys; `regions=chest\|hair\|skirt` or `bones=`) |
| a walk, wave or any motion on a rigged character | `motion-generate --set "prompt=..."` (BVH), then `motion-retarget --input target=RIG --input bvh=CLIP` (animated GLB) |
| rework a picture by prompt | `image-edit` (comfy-forge img2img at native size, prompt + `creativity=`; before/after compare) |
| a 3D model from a picture | `comfy-3d` |
| a model from shapes described in JSON (printable, hollow or solid) | `sdf-sculpt` (signed-distance tree; see `docs/SCULPT.md`) |
| 3D-print checks on any mesh, no triangle cap | `print-qa`, or `blender-qa --set profile=print` |
| a form-review sheet in clay beside the reference | `blender-clay-sheet --input reference=PIC` |
| a GLB from a `.blend` with procedural materials | `blender-flatten` |
| voice, sound effects, music | `audio-voice`, `audio-sfx`, `audio-music` |

No project needed: `assetforge audio info|trim|loop|muffle|fade`, `assetforge video info|edit|loop|retime|timecode|frames`, `assetforge engine-check FILE.glb [--engine godot|unreal]` (Godot 4 imports and loads it; Unreal 5.9 imports it headlessly with UnrealEditor-Cmd), `assetforge engines [--engine unreal|unity|godot] [--print-config]` (installed engines and their live-MCP routes, read-only), `assetforge gimp-mcp` (register it as the GIMP MCP server).

## External tools

`assetforge providers --json` is the truth: version, path, what each is for. A missing one is a `WARNING` that names the variable selecting it (`BLENDER_EXE`, `GODOT_EXE`, `UNREAL_ENGINE_ROOT`, `UNITY_EXE`, `FFMPEG_EXE`, `MAGICK_EXE`, `GIMP_EXE`, `COMFY_FORGE_ROOT`, `BLENDER_SKILLS_ROOT`, `BLENDERMCP_ADDONS_DIR`, `BLENDER_LAB_MCP_SERVER`, `DCC_MCP_BLENDER_VENV`, `BLENDER_VRM_ADDON_DIR`). A set variable is a decision: a wrong path makes the tool unavailable, it is not bypassed. Never download a second copy of a program that is installed but not found; set its variable to the real executable.

- Audio runtimes: run `assetforge audio-setup` yourself (needs uv, about 35 GB). `audio-setup --list` shows what is there.
- Node tools: `Install.ps1 -WithNodeTools` installs the pinned glTF-Transform and validator.
- GPU work (audio models, comfy-forge images, music, 3D) queues on one lock across every AssetForge process; a second job waits instead of starting a second backend. Other programs on the GPU (ComfyUI, llama-server, games) do not take that lock: a GPU job records a `GPU-TENANTS` check naming them (WARNING when the card is busy or short on memory; `ASSETFORGE_GPU_PREFLIGHT=0` turns the reading off).

Details per tool: `docs/PROVIDERS.md`. Guides: `docs/RECIPES.md`, `docs/TEXTURES-SPRITES.md`, `docs/GAME-READY.md`, `docs/AUDIO.md`, `docs/VIDEO.md`, `docs/IMAGE-FINISHING.md`, `docs/LATTICE.md`, `docs/SCULPT.md`, `docs/AGENT-SURFACE.md` (brief, detached jobs, MCP).

## Boundaries

- Recipes cannot run shell strings or arbitrary scripts. External tools are called with argument lists.
- Evidence tiers are separate claims: structural validation, official glTF validation, export packaging, engine import. An export never launches an engine, so its engine import is `NOT_TESTED`; `engine-check` proves import and load in Godot (import in Unreal), not rendering. A passing rig check means consistent data, not a rendered deformation.

## Sources of truth

- Version: `VERSION`; `pyproject.toml`, `src/assetforge/__init__.py`, `WORKSPACE_OWNERSHIP.md` and the top `CHANGELOG.md` entry are checked against it by tests.
- Recipes: `src/assetforge/data/recipes/*.json`. A recipe may only name steps in `recipes.STEP_NAMES`; the handlers are in `src/assetforge/steps/` (one module per domain), dispatched by `runner.HANDLERS` in `runner.py`. Self-checks: `selfcheck.py`.
- Agent surface: `brief` and the compact job views in `cli.py`/`jobs.py`; the MCP server in `src/assetforge/mcp.py` (`forge_mcp.py` at the root is its launcher), routing in `agent.py`. Jobs: `jobs.py` (spawn, wait, cancel, reconcile), records in `store.py`.
- Export budgets: `src/assetforge/data/profiles/*.json`. Game-ready caps: `gameready.py`. Check IDs (`GLB-0xx`): `glb.py`. Contracts: `schemas/`.
- Process handling (timeouts, job objects, `.cmd` launching): `proc.py`, `util.py`. Detection: `providers.py`, one detector per provider.
- Node tool pins: `node-tools/package-lock.json`. Release payload: `scripts/build_release.py`.
- Progress and gaps: `STATE.md`. Policy: `DECISIONS.md`. Ownership: `WORKSPACE_OWNERSHIP.md`. Release steps: `RELEASE.md`.

## Changing the code

Read `lesson-inbox/` first. Reproduce a bug with a failing test beside the existing suite, fix the shared function, then run the gate:

```text
python -m unittest discover -s tests
assetforge verify --json
```

Tests that need Blender, GIMP, FFmpeg or the audio runtimes skip when the provider is absent; say which ran.
