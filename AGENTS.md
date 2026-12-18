# AssetForge agent runbook

AssetForge turns source art into validated, engine-ready assets. It is a CLI (`assetforge`) that owns orchestration and validation; Blender, glTF-Transform, the Khronos validator, comfy-forge, GIMP, img2threejs, teardown and the audio models stay with their owners and are only detected and called.

## Cold start

```text
assetforge brief --json           state, ready/missing providers, every recipe in one line, command names, exit codes, next step
assetforge verify --quick --json  every self-check in under a second; ends with a `failures` list
assetforge doctor --json          health by cause; each WARNING/FAIL carries a fix
assetforge plan "<goal>"          route a plain-language goal to recipes and commands (always JSON)
assetforge probe PATH --json      what a file or folder is, and the recipe commands that fit
```

`brief`, `capabilities` and `providers` cache provider detection for two minutes (`--refresh` re-detects); `doctor` always detects fresh. MCP: `assetforge mcp` (or `python forge_mcp.py`) serves `brief`, `plan`, `probe`, `run_recipe` (detached), `job`, `cancel` and more; `assetforge mcp --print-config` prints host snippets; `engines --print-config` the same for each installed engine's MCP. Details: `docs/AGENT-SURFACE.md`.

## Contract

- Every command takes `--json` (except the stdio servers `mcp` and `gimp-mcp`). JSON is compact when stdout is not a terminal (`ASSETFORGE_PRETTY=1` indents). Success: one document on stdout, stderr empty.
- An error under `--json`: one envelope on stdout, stderr empty: `{"error": {"message", "code", "kind", "hint"?}, "fix", "next"}`; `next` is the exact command to run (a usage error names that sub-command's `--help`).
- Listings are bounded (under 8 KB) and take `--full` for everything: `doctor`, `capabilities`, `providers`, `recipes --json`, `blender-skills`.
- A report command (`doctor`, `verify`, `validate`, `export`, `probe`, `engine-check`, `blender-skills`) that finds a problem prints its report with the FAIL status or `available: false` and exits `5` (or `4`): read the exit code first.
- Exit codes: `0` ok, `2` usage or recipe error, `3` missing project/asset/job, `4` provider unavailable, `5` validation or budget failure, `6` run failure.
- A run can exit `5` with its job `SUCCEEDED`: the output exists but a check is FAIL. Never report a `WARNING` or `NOT_TESTED` check as passed; generated results carry a `*-VISUAL` `NOT_TESTED` check, so render a preview and look.
- `--help` and `--version` never start work, load a model or prompt.

## The loop

1. `assetforge init <folder>` once. All writes go under that project; a source file is never modified.
2. `assetforge run <recipe> --input <path> [--input name=path] [--set key=value] --json`. `--dry-run` shows steps and missing providers. For anything slow use `--detach`, then `status <id> --wait <s> --json` (exits with the job's code once finished, `0` while running), `cancel <id>`, `jobs --active`.
3. `assetforge validate <asset|file.glb> --json`, then `assetforge export <asset> --target roblox|godot|unreal|unity|generic|minecraft --dry-run --json`.
4. On a failure: `assetforge status --last --summary` names the failed step and the tool's own message.

Recipes: `assetforge recipes --json` (one row each), `recipes --search WORDS`, `recipes show ID --json` (the contract). What you cannot draw, a recipe makes: `texture-generate`, `texture-procedural`, `sprite-generate`, `image-edit`, `comfy-3d`, `sdf-sculpt`, `motion-generate` then `motion-retarget`, `audio-voice|sfx|music`. Guide: `docs/RECIPES.md`. No project needed: `audio info|trim|loop|muffle|fade`, `video info|edit|loop|retime|timecode|frames`, `engine-check FILE.glb [--engine godot|unreal]`, `engines`, `measure-profile`, `fidelity`.

## External tools

`assetforge providers --json` is the truth. A missing tool is a `WARNING` whose fix names the variable that selects it (`BLENDER_EXE`, `GODOT_EXE`, `UNREAL_ENGINE_ROOT`, `UNITY_EXE`, `FFMPEG_EXE`, `MAGICK_EXE`, `GIMP_EXE`, `COMFY_FORGE_ROOT`, `BLENDER_SKILLS_ROOT`, ...). A set variable is a decision: a wrong path makes the tool unavailable, it is not bypassed. Never download a second copy of an installed program; point its variable at it. Setup: `assetforge audio-setup` (needs uv, about 35 GB), `assetforge material-maker-setup` (pinned, SHA-256 checked). GPU jobs queue on one AssetForge-wide lock and record other GPU tenants (`GPU-TENANTS`). Per tool: `docs/PROVIDERS.md`. Pins: `upstreams.json` (move `tested` with the pin, or add a `hold`).

## Boundaries

- Recipes cannot run shell strings or arbitrary scripts; external tools get argument lists.
- Evidence tiers are separate claims: structural validation, official glTF validation, export packaging, engine import. An export never launches an engine; `engine-check` proves import and load in Godot (import in Unreal), not rendering; `physics-check` and `mesh-collision` prove collision (Jolt), not looks.

## Sources of truth

- Version: `VERSION` (mirrors listed in `RELEASE.md`; tests check them).
- Recipes `src/assetforge/data/recipes/*.json`; step handlers `src/assetforge/steps/`; CLI and agent surface `src/assetforge/cli.py`; MCP `src/assetforge/mcp.py`; detection `src/assetforge/providers.py`; contracts `schemas/`.
- Policy `DECISIONS.md`; ownership `WORKSPACE_OWNERSHIP.md`; quality `QUALITY.md`; release `RELEASE.md` (the one release path; it ends with the install and doctor on this PC).
- Source checkout only (not in the release zip): `STATE.md` (current truth), `PLAN.md` (open work), `tests/`, `lesson-inbox/`.

## Changing the code

Read `lesson-inbox/` first and judge each lesson on its merits (a defect: failing test, then fix the shared function); close it with `lesson.py done <file> --into <where or "rejected: why">`. What the next agent should not rediscover about another owner's tool, forge or skill goes to that owner: `lesson.py drop <owner>`, defect or not. Then run the gate (Blender, GIMP, FFmpeg and audio tests skip when the tool is absent; say which ran):

```text
python -m unittest discover -s tests
assetforge verify --json
```
