# AssetForge agent runbook

AssetForge turns source art, words or your own code into checked, engine-ready assets. The CLI (`assetforge`) owns orchestration and validation; Blender, Godot, comfy-forge, GIMP, FFmpeg and the models stay with their owners and are only detected and called.

## Cold start

```text
assetforge brief --json           state, missing providers, every recipe in one line, exit codes, next step
assetforge plan "<goal>"          route a plain-language goal to recipes and commands (always JSON)
assetforge probe PATH --json      what a file or folder is, and the recipe commands that fit
assetforge doctor --json          health by cause; each WARNING/FAIL carries a fix
assetforge verify --quick --json  self-checks in under a second; ends with a `failures` list
```

`brief`, `capabilities` and `providers` cache detection for two minutes (`--refresh`). MCP: `assetforge mcp` serves the same as tools and returns pictures; `mcp --print-config` prints host snippets, `engines --print-config` those of each engine. Details: `docs/AGENT-SURFACE.md`.

## Contract

- Every command takes `--json` (except the stdio servers `mcp` and `gimp-mcp`): one document on stdout, stderr empty. An error is one envelope: `{"error": {"message", "code", "kind", "hint"?}, "fix", "next"}`; `next` is the exact command to run.
- Listings are bounded and take `--full` for everything: `doctor`, `capabilities`, `providers`, `recipes --json`, `blender-skills`.
- Exit codes: `0` ok, `2` usage or recipe error, `3` missing project/asset/job, `4` provider unavailable, `5` validation or budget failure, `6` run failure. A run can exit `5` with its job `SUCCEEDED`: the output exists but a check is FAIL.
- Never report `WARNING` or `NOT_TESTED` as passed.

## The loop

1. `assetforge init <folder>` once. All writes go under that project; a source file is never modified.
2. `assetforge run <recipe> --input <path> [--input name=path] [--set key=value] --json`. `--dry-run` shows steps and missing providers. Slow work: `--detach`, then `status <id> --wait <s> --json`, `cancel <id>`, `jobs --active`.
3. `assetforge look <asset|job|file> --json` makes pictures of any result. Models come from every side, because a matching front proves only the front. Open the pictures, judge against the request, then `assetforge review <asset> --verdict pass|fail --by "<you>" --note "what was seen"`. Never pass what you did not open; `warnings` names sides nobody drew.
4. `assetforge validate <asset|file.glb> --json` (`MESH-SIDES` WARNING: open the side it names; `open_looks`: not judged yet), then `assetforge export <asset> --target roblox|godot|unreal|unity|generic|minecraft --json` (a project adds targets as `profiles/<name>.json`).
5. On a failure: `assetforge status --last --summary`.

## Choosing the tool

`recipes --search WORDS`, then `recipes show ID --json` for the contract; guide `docs/RECIPES.md`. Recipe numbers are defaults, not quality targets: set what the job needs.

- **No recipe fits?** Write the Blender Python yourself and run it with `blender-script` (`--input script=FILE.py`; MCP `blender_script`): same records, checks, look and export.
- **A model or medium no recipe names** (video, speech, segmentation, something released today): `comfy-workflow` runs any ComfyUI workflow.
- **Changing what exists**: motion clips with `motion-inbetween` (join, loop, path, key poses), a music track with `audio-music-edit` (new stretch, extend, loop, cover, stems), a picture with `image-edit`.
- **A written asset list** (`## ASSET-001 — name` blocks): `probe LIST.md` names the recipe and its params for each asset.
- No project needed: `audio`, `video`, `look FILE`, `engine-check FILE.glb`, `engines`, `measure-profile`, `fidelity`.

## External tools

`assetforge providers --json` is the truth. A missing tool names the variable that selects it (`BLENDER_EXE`, `COMFY_FORGE_ROOT`, ...). A set variable is a decision: a wrong path is reported, not bypassed. Never download a second copy of an installed program. AssetForge's own runtimes install with `audio-setup`, `motion-setup` and `tool-setup` (`--list` shows what is there). GPU jobs queue on one lock (`waiting` in `status` names the holder; `ASSETFORGE_GPU_LOCK` for a second card). Guards you can raise: `ASSETFORGE_IMAGE_MEMORY_GB`, `ASSETFORGE_SDF_MAX_CELLS`, `ASSETFORGE_TEARDOWN_MAX_MB`. Per tool: `docs/PROVIDERS.md`; pins: `upstreams.json`.

## Boundaries

- A recipe file cannot carry code or shell strings. Only `blender-script` runs code: the caller's script, with the caller's rights (`ASSETFORGE_ALLOW_SCRIPTS=0` switches it off). Never run one from an untrusted source.
- Structure, official glTF validation, export packaging, engine import and looks are separate claims; one never proves another.

## Changing the code

Source map, commands and what failed before: `STATE.md`. Open work: `PLAN.md`. Policy: `DECISIONS.md` (a decision stands while its reason does). Release: `RELEASE.md`. Version: `VERSION`.

Source checkout only: `STATE.md`, `PLAN.md`, `tests/`, `lesson-inbox/`.

A new limit needs a format, engine or arithmetic reason beside it; otherwise make it a default the caller can change. Ask an installed tool for its models instead of listing them. Read `lesson-inbox/` first and judge each lesson on its merits; a finding about another owner's tool goes to that owner. The gate (tests of an absent tool skip; say which ran):

```text
python scripts/gate.py            every test in parallel; words narrow it (`gate.py look audio`)
assetforge verify --json
```
