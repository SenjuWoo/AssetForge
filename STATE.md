# State

Current truth only. Release narrative: `CHANGELOG.md` and git history. Open work: `PLAN.md`.

- **Version:** 0.21.2
- **Last known-good:** tag `v0.21.2` (`acd9481`); rollback `v0.20.0`
- **Active task:** none
- **NEXT ACTION:** build and score one organic hero with `organic-hero` (QUALITY.md "Next"), or pick from PLAN.md "Next candidates" (P1 slicer comparison for print-qa, M6 retarget onto Rigify/VRM)

## Known good (0.21.2, 2026-12-12)

- Release: full suite 712 OK / 5 skipped on the 0.21.0 tree (304 s); `verify --json` full, 20 checks, failures [] (429 s); CI 12/12 green on `acd9481` (Windows 3.11-3.15, Ubuntu 3.11-3.15, wheel/archive, installer) after one Ubuntu hang was found and fixed (below); alerts 0/0/0; release run 48928700102 green; `AssetForge-0.21.2.zip` sha256 `420f8350…8aeee` (3,568,165 B) byte-identical to the local rebuild from `v0.21.2`, `sha256sum -c` 3/3, attestation verify exit 0; published zip `Install.ps1 -WithImages` exit 0, `--version` 0.21.2, doctor exit 0 (DEGRADED outside a project), `verify --quick` failures [], `brief` 45 recipes.
- The Ubuntu hang: `cancel`'s POSIX `killpg` signalled the worker's whole process group; the cancel test's child shared the suite's group, so cancel killed the suite itself and all five Ubuntu jobs sat in "Test suite" until cancelled. Fixed in `ca35efd` (group signal only when the worker leads it; test child gets its own session), proven by a temporary verbose diag workflow on Ubuntu, then the full matrix green. The diag workflow and branch are removed.
- Tag note: `v0.21.1` points at `ed84b1f`, an intermediate commit whose CI was superseded by the fix commits before it could pass; its release run failed at the CI gate (nothing published). Repository rules reject moving or deleting the tag, so the release shipped as 0.21.2. `ed84b1f` also missed the `WORKSPACE_OWNERSHIP.md` version mirror; fixed in `350f786`.

## Known good (0.20.0, 2026-12-11)

- Release: full suite 699 OK / 5 skipped on `54e9e4c` (451 s, Blender tests ran, 0 ResourceWarnings); `verify --quick` failures []; CI 15/15 on `54e9e4c` (the first push `e17601c` failed on Ubuntu: `is_blender` read Windows paths with `Path.stem`; fixed and tested); alerts 0/0/0; release run 48901985497 green; `AssetForge-0.20.0.zip` sha256 `01d31fdb…c42a44` (3,530,825 B) byte-identical to the local rebuild from `v0.20.0`, `sha256sum -c` 3/3, attestation verify exit 0; published zip `Install.ps1 -WithImages` exit 0, `--version` 0.20.0, 45 recipes, doctor exit 0 stderr empty, verify --quick failures []; checkout installed with `-AddToPath`, `assetforge` 0.20.0 from PowerShell and Git Bash.

## Built in 0.20.0

- Lessons folded in (all eleven inbox entries): extension-safe Blender resets and isolation, EEVEE probe, PATH launchers, morph/flat-animation/genus checks, shape keys through game-ready, procedural bakes, profile/rings/noise/mask nodes and sculpt materials, `measure-profile`/`fidelity`, preview tier and exposure check, jiggle peak-frame previews, `organic-hero` and `docs/ORGANIC-PROPS.md`.
- Live on Blender 5.3.1 / OptiX: morph sphere through `mesh-gameready` (9,024 -> 1,200 tris, keys and clip kept, GLB-017/018 PASS); procedural orb `blender-flatten bake=1024` (5 maps, 5.6 s, shape key kept); `organic-hero` preview (27,696 -> 4,000 tris, render inspected: textured, no seams); `fidelity` IoU 0.832 on the noised profile sculpt; user extension site-packages unchanged after every run.
- Not reproduced: the lesson's wheel deletion by `read_factory_settings` (three runs left the wheels); the fix is preventive.
- Audited, nothing to change: AssetForge has no op-list replay (cross-forge readback lesson); Blender script outputs are always absolute paths; compressed `.blend` (zstd) is never magic-sniffed.

## Map

- CLI entry `src/assetforge/cli.py`; recipes `src/assetforge/data/recipes/*.json` (44); step handlers `src/assetforge/steps/` by domain, dispatched by `runner.py` (`HANDLERS`, `STEP_PROVIDERS`, checks, `execute()`), step names `recipes.STEP_NAMES` and the enum in `schemas/recipe.schema.json` (all four must agree).
- Agent surface (0.21.0): `brief` in `cli.py`; detached jobs `jobs.py` (spawn/wait/cancel/reconcile over `store.Job` records: pid/host/current/exit_code); MCP server `src/assetforge/mcp.py` with `forge_mcp.py` as launcher; routing `agent.py` (`plan`, `brief` command table).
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

## Previous (0.19.1, 2026-12-11)

- Release: full suite 672 OK / 2 skipped on the 0.19.1 tree (569 s, Blender tests ran, 0 ResourceWarnings), the sealed-hollow cause test re-run after its last edit, `verify` failures [] stderr empty; verifier pass (two stale doc lines, fixed); docs sample run through `sdf-sculpt` (every check PASS); CI 16/16 on `961739a`; alerts 0/0/0; release run 48720007070 green; `AssetForge-0.19.1.zip` sha256 `548f27f7…` (3,485,632 B) byte-identical to the local rebuild from `v0.19.1`, `sha256sum -c` 3/3, attestation verify exit 0; published zip `Install.ps1 -WithImages` exit 0, doctor exit 0 stderr empty, verify --quick failures []; PATH `assetforge` 0.19.1.
- Installer note: with a system Python that has numba, `-WithImages` prints pip's resolver complaint (numba wants numpy<2.4) about a package outside `.venv`; harmless, install exits 0.

## Open limits (evidence gaps, not known defects)

- `comfy-3d` end to end unproven live (four attempts hit a shared GPU); rerun on an idle GPU: `assetforge run comfy-3d --input <picture>`.
- SwarmUI started by AssetForge for an image job is covered by mocked tests only.
- Roblox Studio and Unity imports never executed; `engine-check` proves Godot import/load, not rendering.
- A passing rig check means consistent data, not a rendered deformation; `*-VISUAL` checks stay `NOT_TESTED` until a person approves. `GLB-018` finds a clip that holds every value, not one whose motion is too small to see.
- Baked maps: Godot 4.7.2 `engine-check` PASS (no engine errors) on the baked orb (1 clip), the game-ready morph sphere (1 clip) and the organic-hero GLB; rendering in an engine not run. Subsurface and sheen have no glTF map (`EXPORT-LOSS`). Symlink-escape test skips on Windows without the privilege (runs on Linux CI).
- POSIX process-group kill and the Linux/macOS launcher untested locally (CI runs the suite on Ubuntu).
- `sdf-sculpt`: surface detail (strand grooves, skin micro-detail) is beyond a field; quality bar and gaps in `docs/SCULPT.md`. Audio watchdog and VRAM floor proven by unit tests and a forced stall, not a real shared-GPU MOSS stall.
- Installer venv uses `--system-site-packages`: pip prints a resolver notice when a system package (numba) pins an older numpy; AssetForge does not import it.
- `Update.ps1` zip path replaces folders in place (not atomic; re-running finishes it).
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

0.21.2 released 2026-12-12 (0.21.0/0.21.1 never shipped as tags-to-release; 0.20.0 before them). The agent surface (brief, detached jobs, MCP) was built in one session; a bundle-wide rollout landed mid-session (`agent.py`, `plan`, the `forge_mcp.py` template, `tests/test_agent_contract.py`) and was kept and built on — `forge_mcp.py` is now a launcher for `src/assetforge/mcp.py`, and the shared contract test asserts the four core tools rather than an exact list. If the template owner session re-rolls `forge_mcp.py`, fold `mcp.py`'s modern-era + threaded dispatch back instead of overwriting. One unexplained test flake (0.18.0, not seen since): `test_lattice.BlenderLatticeTests.test_bone_anchor_uses_the_skeleton` exited 6 once under load (message not captured); it passed in every later run (alone, the class, and three full gates). If it recurs, read the job's step message.
