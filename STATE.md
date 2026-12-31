# State

Latest change, 0.36.1 (2026-12-30): see the top of `CHANGELOG.md`; evidence in `QUALITY.md`. The open rows of the audit of that day are in the bundle's `PLAN.md` (T01).

Current truth only: rewrite it, do not append. Release narrative: `CHANGELOG.md` and Git history. Open work: `PLAN.md`.

- **Version:** 0.36.1 (not released yet). Last known good: `v0.36.0` on `0b3685d`, released and installed 2026-12-29 (CI 52645819825, CodeQL 52645819142, release 52646520528, 0 alerts, zip sha256 `0d4db742…`, attested; doctor ready).
- **Next:** PLAN.md, starting with G1 (`comfy-3d` live on an idle GPU).
- **Tested with:** Blender 5.3.1, Godot 4.8, Unreal 5.9, GIMP 3.2.6 with gimp-mcp 0.12.0, FFmpeg 9.1, comfy-forge 0.20.0, blender-skills 2.1.4, img2threejs `6ea58e1`, DCC-MCP Blender 0.2.35, gltfpack 1.3, Terrain3D 1.1.0, Material Maker 1.8, godot-mcp `1209744`, MotionBricks 0.2.0 `54fc563`, ACE-Step 1.5 `2e59c9d`, eyeproof 1.2.0. Unity 6000.7.1f1, 6000.7.0f1 and 6000.6.8f1 with glTFast 6.22.0.

## What is not proven

- `comfy-3d` and `character-generate` have never finished end to end here. The image and music adapters were last run live on comfy-forge 0.8.0; on 0.20.0 the variant lists were read and `comfy-workflow` ran a small graph without a model.
- `look`, the QA gate's sheets and `MESH-SIDES` inside `mesh-gameready` and `blender-flatten` ran on the real Blender with a baked crate and the example sword, not yet on a generated model. The QA gate's material sheet comes from blender-skills and shows viewport colours: a procedural material is grey there.
- `audio-sfx` ranks takes by kind of sound since 0.35.0: the rule was replayed on 360 finished takes of a game (results in QUALITY.md), the project its idea came from. With the real models 18 takes of nine prompts were judged as expected; nobody listened. Its wait for GPU memory was tested with a stand-in card only.
- Roblox Studio imports were never run. `engine-check` proves import and load in Godot, Unity and Unreal, not rendering, playback or physics. The turned normal maps and Unity's mask were checked by pixel values and importer settings, not on a lit picture. glTFast for Unity 2022.3 and 2021.3 is chosen from the packages' own data, not run.
- Unity's missing-licence answer was tested with stand-in output only.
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
| Reinstalling dcc-mcp-blender with Blender open | the running process holds `_core.pyd` | close Blender, pass `--factory-startup` without `--enable` (together they save the factory preferences) |
| gimp-mcp checkout and plug-in at different versions | version warning, headless start times out | the same tag for both |
| Deleting a `.venv` an MCP server runs from | locked files, a half-deleted folder | rename it aside, delete it on the next install (`Remove-Environment`) |
| `git fetch` of one commit from a repository with LFS files | the checkout holds text pointers instead of the model | `checkouts.fetch(lfs=...)` pulls the named files |
| uv with this kind of machine setting (`UV_PYTHON`, `UV_PYTHON_DOWNLOADS=never`) | upstream locks have no wheels for that Python | `--python 3.12` and `UV_PYTHON_DOWNLOADS=automatic` for that call (`checkouts.uv_sync`) |
| ACE-Step's own start-up | downloads 10 GB, a language model included | the worker overrides `_ensure_models_present`; setup fetches the needed folders at pinned revisions |
| A repainted stretch as ACE-Step returns it | 4 dB louder than the track, and the rest re-encoded | match the level, splice the source's own samples back (`acestep_worker.splice`) |
| `ffmpeg -ac` to change the channels | mono to stereo 3 dB quieter, equal stereo to mono 3 dB louder, 5.1 to stereo louder still | `audio.mix_to` |
| A check that renders with the code it checks | a mono file 3 dB too loud passed | compare with a mix written out in the check (`kept_difference`) |
| A check on the raw take | passed while finishing had faded and turned down the file | measure the finished sound (`steps/audio._kept_check`) |
| Looping or extending a track across its fade-out | the seam sits in near silence | leave the quiet ends out first (`without_fades`) |
| MotionBricks at the seam | hands twitch: the model meets poses, not speeds | blend the upper body's speed (`match_speed`); on the legs it doubled the foot slide |
| A version number as proof that a tool has a command | eyeproof 1.0.0 answers `--version` and has no `model` | ask for the command itself (`model --help`) |
| Every picture input as a model's reference | a texture or a turnaround sheet reads as a bad likeness | only `comfy-3d`'s one picture, or the one the caller names (`sides.picture_of`) |
| Tests on the shared GPU lock | hang behind somebody's real job | a private `ASSETFORGE_GPU_LOCK` per class (`gate.py`) |

## Map

- CLI `src/assetforge/cli.py`; MCP server `mcp.py` (launcher `forge_mcp.py`); routing `agent.py`; detached jobs `jobs.py` over `store.Job`.
- Recipes `src/assetforge/data/recipes/*.json` (56); step handlers `src/assetforge/steps/`, dispatched by `runner.py`. Four tables must agree: `recipes.STEP_NAMES`, `runner.HANDLERS`, `runner.STEP_PROVIDERS` and the enum in `schemas/recipe.schema.json`.
- Judgement: `look.py` with `data/blender/look.py`; `review.py`; every side measured through eyeproof: `sides.py`. Own scripts: `steps/script.py` with `data/blender/run_script.py`.
- Runtimes and tools from a pinned commit: `checkouts.py`. The two workers run inside the upstream environment and never import `assetforge`. Written asset lists: `assetspec.py`.
- External tools: `adapters.py` (argument lists, comfy-forge variants), `providers.py` (one detector each), `proc.py`/`util.py`, GPU lock in `audio.py`, tenants and the wait for memory in `gpuwatch.py` (a job with a measured need passes `gpu_lock(need_mib=...)`; only MOSS has one).
- Blender scripts `src/assetforge/data/blender/*.py`: read `ASSETFORGE_SRC`, last stdout line `PREFIX {json}`.
- 2D `images.py`, `texture.py`, `sprites.py`, `gimp.py`; audio `audio.py`, `audioedit.py`, `audio_worker.py`, verdicts on takes `soundkind.py` (kind of sound) and `musiccheck.py` (tempo, steady tones); video `video.py`; motion `motion.py`, `motionbricks.py` with `motionbricks_worker.py`, `bvh.py`; music editing `acestep.py` with `acestep_worker.py`; terrain `terrain.py`.
- Checks `selfcheck.py`, `probe.py`, `glb.py`, `official.py`; budgets and targets `data/profiles/*.json` with `exporters.py`; engines `engines.py`.
- Install `Install.ps1`, `Update.ps1`; release `scripts/build_release.py`; tests `scripts/gate.py`.

## Commands

```text
python scripts/gate.py [words]                every test in parallel, or only matching classes (--patience 10 on a PC at full load)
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
