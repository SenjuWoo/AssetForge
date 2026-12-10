# State

Current truth only. Release narrative: `CHANGELOG.md` and git history. Open work: `PLAN.md`.

- **Version:** 0.19.0 (in release)
- **Last known-good:** tag `v0.18.0` (`8201b55`); rollback `v0.17.0`
- **Active task:** 0.19.0 release (PLAN.md R1): code, docs and lessons done; gate, verifier, push, CI, tag, install remain
- **NEXT ACTION:** finish R1 in PLAN.md, then pick from "Next candidates"

## Map

- CLI entry `src/assetforge/cli.py`; recipes `src/assetforge/data/recipes/*.json` (44); step handlers `runner.py` (`HANDLERS`, `STEP_PROVIDERS`), step names `recipes.STEP_NAMES` and the enum in `schemas/recipe.schema.json` (all four must agree).
- External tools: `adapters.py` (argument lists only), detection `providers.py` (one detector per provider), processes `proc.py`/`util.py` (job objects, kill-tree, `child_env`/`isolate_python`).
- Blender scripts `src/assetforge/data/blender/*.py`: read `ASSETFORGE_SRC`, last stdout line `PREFIX {json}`. Retarget `retarget.py`, lattice `lattice.py`, jiggle `jiggle.py`, game-ready `gameready.py`; sculpt `sdf_field.py` (pure numpy field) + `sdf_sculpt.py`, mesh/print checks `meshkit.py` + `print_qa.py`, clay `claykit.py` + `clay_sheet.py`, `flatten.py`. Shared runner: `adapters.blender_script`.
- 2D: `images.py`, `texture.py`, `lattice.py` (shared preset table + 2D cage), `gimp.py`; audio `audio.py`/`audioedit.py`/`audio_worker.py`; video `video.py`; motion `motion.py` (Kimodo).
- GPU tenant reading `gpuwatch.py` (GPU-TENANTS); audio stall watchdog and VRAM floor in `audio_worker.py`.
- Self-checks `selfcheck.py` (`verify`); routing `probe.py`; GLB checks `glb.py` (`GLB-0xx`); budgets `data/profiles/*.json`, `gameready.py`.
- Release payload `scripts/build_release.py`; steps `RELEASE.md`; policy `DECISIONS.md`; ownership `WORKSPACE_OWNERSHIP.md`; quality `QUALITY.md`.

## Commands

```text
python -m unittest discover -s tests          full gate (about 10 min with every provider; Blender tests dominate)
assetforge verify --json                      self-checks (--quick while iterating, under 1 s)
assetforge doctor --json                      health by cause
python scripts/build_release.py               release zip, SHA256SUMS, MANIFEST, RECEIPT
powershell -NoProfile -ExecutionPolicy Bypass -File Install.ps1 -WithImages -WithNodeTools
```

Logs: each job's record under `<project>/.assetforge/jobs/`; SwarmUI/ComfyUI started for a job log to `<asset>/work/swarmui.log` or `comfyui.log`.

## Known good (0.18.0, 2026-12-08)

- Release: full suite 648 OK / 2 skipped @ `3bf9ac8` (0 ResourceWarnings), `verify` failures []; CI 15/15 (incl. CodeQL) on `8201b55`; alerts 0/0/0; release run 48168936543 green; `AssetForge-0.18.0.zip` sha256 `313729f8…6993` (3,428,798 B) byte-identical to the local rebuild from `v0.18.0`, `sha256sum -c` 3/3, attestation verify exit 0; downloaded zip `Install.ps1 -WithImages`, `--version` 0.18.0, 40 recipes incl. motion-retarget, doctor exit 0 (zip-layout WARNINGs only).
- Live: Kimodo walk (120 frames, 30 fps, SOMA-77) retargeted onto an A-pose rig: `RETARGET-001` PASS, 22/22 bones, hips travel 5.83 m, alignment drift 0.004 mm, limbs repaired; `engine-check` Godot 4.7.2 PASS with clip `Walk`; strip inspected (correct walk).
- Live: `motion-generate` under a PYTHONPATH that shadows Pillow: exit 0, stderr empty.
- Scratch-zip install with `-WithImages -WithNodeTools`: Pillow 13.0.0 and numpy 2.5.5 owned by `.venv`; doctor and verify exit 0; `-Uninstall` removed `.venv`, `.tools` contents it installed, kept the audio home.
- Earlier live proofs stand (see CHANGELOG): every audio engine, music, image generation via SwarmUI, masked `image-edit`, lattice and jiggle on a real 225 MB character, `engine-check`, mesh-gameready, GIMP headless.

## Open limits (evidence gaps, not known defects)

- `comfy-3d` end to end unproven live (four attempts hit a shared GPU); rerun on an idle GPU: `assetforge run comfy-3d --input <picture>`.
- SwarmUI started by AssetForge for an image job is covered by mocked tests only.
- Roblox Studio and Unity imports never executed; `engine-check` proves Godot import/load, not rendering.
- A passing rig check means consistent data, not a rendered deformation; `*-VISUAL` checks stay `NOT_TESTED` until a person approves.
- `mesh-gameready` drops animations (job warning). Symlink-escape test skips on Windows without the privilege (runs on Linux CI).
- POSIX process-group kill and the Linux/macOS launcher untested locally (CI runs the suite on Ubuntu).
- `sdf-sculpt`: surface detail (strand grooves, skin micro-detail) is beyond a field; quality bar and gaps in `docs/SCULPT.md`. Audio watchdog and VRAM floor proven by unit tests and a forced stall, not a real shared-GPU MOSS stall.
- `Update.ps1` zip path replaces folders in place (not atomic; re-running finishes it). The "waiting for the GPU" notice goes to stderr even with `--json`.
- Retarget: GLB-014 WARNING `NODE_SKINNED_MESH_NON_ROOT` on Blender exports (common, engines load it).

## Dead ends (do not retry)

- Pillow-side DDS header repair: Pillow 13 reads BC7 game textures unrepaired.
- Pillow mesh sampler for the 2D lattice: combs hard ink edges; bicubic remap is primary.
- Fixed-point cage inverse: diverges above amount ~50; damped Newton is the solver.
- Kontext/Qwen-Edit preset: none installed in the stack; `model=` is the seam.
- MotionBricks (no motion-file writer) and ProtoMotions (RL training) rejected for motion; Kimodo is the provider.
- Retargeting a SOMA BVH with blender-skills' auto map alone: thighs unmapped and shins driven by the thigh (lesson filed to blender-skills); AssetForge repairs limbs structurally and aligns rest first.
- Exporting the retarget with `ACTIVE_ACTIONS`: Godot sees a merged clip named `Animation`; NLA track export keeps the clip name.
- Hollow cavity extruded straight down from the cropped body: eats the lower wall of a body that narrows toward its base; hollow the uncropped body instead (`sdf_field.Hollow`).
- Deleting every non-largest island: silently fills a sealed hollow; only islands under 2% go.
- Tagging the inner wall after smoothing: false wall holes at the rim; tag on the exact iso-surface first.
- blender-mcp-ultra, TRELLIS.2 (>=24 GB), paid/keyed generators: rejected (`docs/UPSTREAM-EVALUATIONS.md`).

## Integration status

- Ultimate AI Starter Bundle: proposal only; no bundle file modified. `blender-lab-mcp` and `dcc-mcp-blender` are installed and parked but not bundle-catalog entries (field report filed 2026-12-06).
- blender-skills: two more lessons dropped in its inbox 2026-12-10 (qa_check print profile; relative render paths).
- blender-skills (retarget, QA, optimize), comfy-forge, img2threejs, teardown, gimp-mcp, Kimodo: detected and called; no owner files modified.

## Handoff

0.18.0 released. One unexplained test flake: `test_lattice.BlenderLatticeTests.test_bone_anchor_uses_the_skeleton` exited 6 once under load (message not captured); it passed in every later run (alone, the class, and three full gates). If it recurs, read the job's step message.
