# State

Current truth only: rewrite it, do not append. Release narrative: `CHANGELOG.md` and Git history. Open work: `PLAN.md`.

- **Version:** 0.31.0. Released when tag `v0.31.0` exists; otherwise finish `RELEASE.md` from step 2.
- **Next:** PLAN.md, starting with G1 (`comfy-3d` live on an idle GPU).
- **Tested with:** Blender 5.3.1, Godot 4.8, Unreal 5.9, GIMP 3.2.6 with gimp-mcp 0.12.0, FFmpeg 9.1, comfy-forge 0.20.0, blender-skills 2.1.2, img2threejs `d4a6795`, gltfpack 1.3, Terrain3D 1.1.0, Material Maker 1.8. Unity 6000.7 is detected without a licence.

## What is not proven

- `comfy-3d` and `character-generate` have never finished end to end here. The image and music adapters were last run live on comfy-forge 0.8.0; on 0.20.0 the variant lists were read and `comfy-workflow` ran a small graph without a model.
- Unity and Roblox Studio imports were never run. `engine-check` proves import and load in Godot and Unreal, not rendering. The Unreal MCP route has not met a running editor.
- A SwarmUI that AssetForge starts itself for an image job is covered by mocked tests only.
- A passing rig check means consistent data, not a good deformation: `look` at the animation strips. `GLB-018` finds a clip that holds every value, not one whose motion is too small to see.
- Subsurface and sheen have no glTF map (`EXPORT-LOSS`).
- The Linux and macOS launchers and POSIX process-group kill run in CI only.
- `Update.ps1` on a zip install replaces folders in place, which is not atomic; running it again finishes it.
- Blender exports of rigs carry a `GLB-014` WARNING `NODE_SKINNED_MESH_NON_ROOT`; engines load them.

## What failed before, and why

These are reasons, not rules. If the reason no longer holds, or you have a different way in, try it.

| Tried | What happened | Works instead |
| --- | --- | --- |
| Pillow mesh sampler for the 2D lattice | combs hard ink edges at quad seams | bicubic remap |
| Fixed-point inverse of the cage | diverges above amount 50 | damped Newton |
| blender-skills' auto map alone on a SOMA BVH | thighs unmapped, shins driven by the thigh | structural limb repair and rest alignment first |
| Retarget export with `ACTIVE_ACTIONS` | Godot sees one merged clip called `Animation` | NLA track export |
| Cavity extruded down from the cropped body | eats the wall of a body that narrows toward its base | hollow the uncropped body (`sdf_field.Hollow`) |
| Deleting every island but the largest | fills a sealed hollow | only islands under 2 % go |
| Tagging the inner wall after smoothing | false wall holes at the rim | tag on the exact iso-surface first |
| Building `.venv` from the first `python` on PATH | an agent host's private interpreter, later pruned | the base interpreter (`Install.ps1` does this) |
| Starting `assetforge` or `npx` from a Windows stdio MCP host | `.cmd` shims cannot be spawned (`WinError 2`) | the interpreter: `mcp --print-config` prints it |
| Reinstalling dcc-mcp-blender with Blender open | the running process holds `_core.pyd` | close Blender, pass `--factory-startup` |
| gimp-mcp checkout and plug-in at different versions | version warning, headless start times out | the same tag for both |
| Deleting a `.venv` an MCP server runs from | locked files, a half-deleted folder | rename it aside, delete it on the next install (`Remove-Environment`) |
| Tests on the shared GPU lock | hang behind somebody's real job | a private `ASSETFORGE_GPU_LOCK` per class (`gate.py`) |

## Map

- CLI `src/assetforge/cli.py`; MCP server `mcp.py` (launcher `forge_mcp.py`); routing `agent.py`; detached jobs `jobs.py` over `store.Job`.
- Recipes `src/assetforge/data/recipes/*.json` (54); step handlers `src/assetforge/steps/`, dispatched by `runner.py`. Four tables must agree: `recipes.STEP_NAMES`, `runner.HANDLERS`, `runner.STEP_PROVIDERS` and the enum in `schemas/recipe.schema.json`.
- Judgement: `look.py` with `data/blender/look.py`; `review.py`. Own scripts: `steps/script.py` with `data/blender/run_script.py`.
- External tools: `adapters.py` (argument lists, comfy-forge variants), `providers.py` (one detector each), `proc.py`/`util.py`, GPU lock in `audio.py`, tenants in `gpuwatch.py`.
- Blender scripts `src/assetforge/data/blender/*.py`: read `ASSETFORGE_SRC`, last stdout line `PREFIX {json}`.
- 2D `images.py`, `texture.py`, `sprites.py`, `gimp.py`; audio `audio.py`, `audioedit.py`, `audio_worker.py`; video `video.py`; motion `motion.py`; terrain `terrain.py`.
- Checks `selfcheck.py`, `probe.py`, `glb.py`, `official.py`; budgets and targets `data/profiles/*.json` with `exporters.py`; engines `engines.py`.
- Install `Install.ps1`, `Update.ps1`; release `scripts/build_release.py`; tests `scripts/gate.py`.

## Commands

```text
python scripts/gate.py [words]                every test in parallel, or only matching classes
assetforge verify --json                      self-checks (--quick: under 1 s)
assetforge doctor --json                      health by cause
python scripts/build_release.py               release zip, SHA256SUMS, MANIFEST, RECEIPT
powershell -NoProfile -ExecutionPolicy Bypass -File Install.ps1 [-DryRun]
```

Logs: each job's record is under `<project>/.assetforge/jobs/`; a SwarmUI or ComfyUI started for a job logs to `<asset>/work/`.

## Neighbours

- Ultimate AI Starter Bundle: this repository ships only the companion manifest (`uabs-companion.json` equals `integration/COMPANIONS.asset-forge.json`).
- Video-Forge reads the speech runtime in `~/.assetforge/audio`, so that path and `.venv` stay where they are.
- `forge_mcp.py` comes from a fleet template. If the template is rolled out again, keep the launcher: the server is `mcp.py`. `tests/test_agent_contract.py` holds the shared contract.
