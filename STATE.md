# State

Current truth only. Release narrative: `CHANGELOG.md` and git history. Open work: `PLAN.md`.
Test counts: see the gate's own output.

- **Version:** 0.27.0 (gated locally, release pending)
- **Last known-good:** tag `v0.26.2` (`c42c71a`; change `42380fc`: shipped `AGENTS.md` gains the learning-loop rule, no code). Evidence: local `verify --quick --json` failures [], `test_fleet_surface` (6 KB AGENTS.md ceiling: 6,136 B), `test_agent_contract`, `test_agent_surface`, `test_repo_hygiene`, `test_upgrade_process` OK (full suite not run locally, CI ran it); CI `ci` 50406175821 and CodeQL 50406175093 success on `c42c71a`; alerts 0/0/0; release run 50407802730 success; `AssetForge-0.26.2.zip` sha256 `172f27ef…b337` = `SHA256SUMS` = local rebuild from the tag, attestation verified; extracted zip `Install.ps1` exit 0, `--version` 0.26.2, doctor exit 0; this PC: `Install.ps1` (PS 5.1, PSModulePath cleared) exit 0, `assetforge --version` 0.26.2, doctor exit 0 (`install` PASS). Rollback `v0.26.1`. Lesson inbox: empty.
- **Previous:** tag `v0.26.1` (`51437dc`; code `b85c651`; CI and CodeQL green on the tagged commit, release zip SHA-256 equals `SHA256SUMS`, attestation verified, alerts 0/0/0, installed here: `assetforge --version` 0.26.1, doctor install PASS); rollback `v0.26.0` (`82e6e77`). 0.26.1 = blender-skills 2.1.1 routes (1.x names kept as fallbacks; `camera`, `compositing`, `splats` added), gimp-mcp-plugin 0.12.0, img2threejs 2.5.0, unity-mcp-cli 2.1.0, moss-tts `6d24d68`, and `upstreams.json` (36 declared external dependencies; torch/torchaudio, the transformers pins, Playwright and dcc-mcp-blender are held with reasons). Evidence: full suite 834 OK / 3 skipped, `verify --json` failures [], upstream blender-skills 146/146 on Blender 5.3.1. Before that: 0.26.0 = `terrain-generate` (Godot FastNoiseLite presets + thermal erosion; unreal/unity/godot-Terrain3D/generic), provider `terrain3d`, heightmap probe route, bounded doctor drops the redundant provider detail. Evidence: full suite 826 OK / 2 skipped, `verify --json` failures [], ruff clean on the final tree; verifier FAIL (bare doctor 8,264 B; heightmap sizing under recipe defaults; 2 low) -> fixed with tests -> re-verify PASS; CI on `82e6e77` 16/16 success; alerts 0/0/0; release run 50176129503; `AssetForge-0.26.0.zip` sha256 `ea890155…715f` = SHA256SUMS = local rebuild from the tag, attestation verified; extracted zip `Install.ps1` exit 0, `--version` 0.26.0, doctor exit 0; this PC: `Install.ps1` (PS 5.1, PSModulePath cleared) exit 0, `--version` 0.26.0, doctor exit 0 (`install`, `godot`, `gltfpack`, `terrain3d` PASS). 0.25.0 (`3551ebc`, release 50170521808, zip `72e6746a…c38e`) was released and installed the same day.
- **Active task:** none. 0.27.0 = `AUDIO-TAIL` (stray second hit after a one-shot's decay; `audio-sfx` `tail=warn` default, `trim` cuts with an 80 ms fade, `keep`; `audio-process` default `keep`) and `assetforge audio first-event`, from the Endless Golems 1.1.0 lesson (closed into this release). Detector thresholds live in `audioedit.TAIL_*` (gap 35 dB, rise 15 dB, level within 30 dB).
- **NEXT ACTION:** PLAN.md later items: TR5 hydraulic erosion, TR3 terrain mesh GLB, TR4 Terrain3D texture layers, GW2 browser proof for glb-web, NV2 navmesh over Terrain3D; or Q1 organic hero.
- **Machine (2026-12-17):** Godot 4.8 stable (winget), Unity 6000.7.0f1 beside 6000.6.8f1 (no licence), Unreal 5.9, Blender 5.3.1; gltfpack 1.3 and Terrain3D 1.1.0 in `.tools`.

## Known good (0.23.0, 2026-12-15)

- Local, on the release tree: full suite OK (`.venv` on the system Python 3.14.11; Blender/GIMP/FFmpeg/audio tests ran, the log holds no stray job output), `verify --json` full failures [], `Install.ps1 -DryRun` under Windows PowerShell 5.1 (PSModulePath cleared) picks the base Python. CI green on `0cf6440` (Windows and Ubuntu 3.11-3.15, wheel and release archive, installer and updater); CodeQL success; alerts 0/0/0. Release run success; `AssetForge-0.23.0.zip` sha256 `81b0c3c1…9024ed` byte-identical to the local rebuild from `v0.23.0`, `sha256sum -c` 3/3, `gh attestation verify` exit 0; the published zip extracted: `Install.ps1` exit 0, `assetforge.cmd --version` 0.23.0, `doctor` exit 0. This PC: `Install.ps1` from PowerShell 5.1 exit 0 (`.venv` home is the system Python, path unchanged for Video-Forge), PATH `assetforge --version` 0.23.0, `doctor --json` exit 0, `install` PASS, DEGRADED only for no project in the folder and the missing Blender VRM add-on. No skill copies are installed.
- Live engines (from 0.22.0, engine code unchanged): Unreal 5.9.0 (changelist 61469031) `engine-check examples/assets/triangle.glb --engine unreal --json` PASS in 10.4 s (StaticMesh, MaterialInstanceConstant saved; `engine_errors` []); a garbage `.glb` FAILs (exit 5); Godot 4.7.2 engine-check PASS. Unity 6000.6.8f1 detected; batchmode `-createProject` exited 198 (no licence), so no Unity import is claimed. `engines --print-config` emits mcpServers JSON, Codex/Grok TOML, Claude CLI and Hermes YAML.

## Open limits (evidence gaps, not known defects)

- `comfy-3d` end to end unproven live (four attempts hit a shared GPU); PLAN G1.
- SwarmUI started by AssetForge for an image job is covered by mocked tests only.
- Roblox Studio and Unity imports never executed; `engine-check` proves Godot import/load and Unreal import, not rendering. The Unreal MCP route was not handshaken against a running editor.
- A passing rig check means consistent data, not a rendered deformation; `*-VISUAL` checks stay `NOT_TESTED` until a person approves. `GLB-018` finds a clip that holds every value, not one whose motion is too small to see.
- Baked maps: Godot `engine-check` PASS on the baked orb, the game-ready morph sphere and the organic-hero GLB; rendering in an engine not run. Subsurface and sheen have no glTF map (`EXPORT-LOSS`). The symlink-escape test skips on Windows without the privilege (runs on Linux CI).
- POSIX process-group kill and the Linux/macOS launcher untested locally (CI runs the suite on Ubuntu).
- `sdf-sculpt`: surface detail (strand grooves, skin micro-detail) is beyond a field (`docs/SCULPT.md`). Audio watchdog and VRAM floor proven by unit tests and a forced stall, not a real shared-GPU stall.
- Installer venv uses `--system-site-packages`: pip prints a resolver notice when a system package (numba) pins an older numpy; AssetForge does not import it, install exits 0.
- Material Maker has no headless mode: `texture-procedural` shows its window for about 5 s (the first export on a PC compiles shaders, about a minute). The setup's 110 MB download path is untested live (the same zip was fetched and SHA-checked by hand).
- `Update.ps1` zip path replaces folders in place (not atomic; re-running finishes it).
- Retarget: GLB-014 WARNING `NODE_SKINNED_MESH_NON_ROOT` on Blender exports (common, engines load it).
- The full gate takes about 12 minutes; Blender tests dominate (PLAN S1).

## Dead ends (do not retry)

- Pillow-side DDS header repair: Pillow 13 reads BC7 game textures unrepaired.
- Pillow mesh sampler for the 2D lattice: combs hard ink edges; bicubic remap is primary.
- Fixed-point cage inverse: diverges above amount ~50; damped Newton is the solver.
- Kontext/Qwen-Edit preset: none installed in the stack; `model=` is the seam.
- MotionBricks (no motion-file writer) and ProtoMotions (RL training) rejected for motion; Kimodo is the provider.
- Retargeting a SOMA BVH with blender-skills' auto map alone: thighs unmapped and shins driven by the thigh; AssetForge repairs limbs structurally and aligns rest first.
- Exporting the retarget with `ACTIVE_ACTIONS`: Godot sees a merged clip named `Animation`; NLA track export keeps the clip name.
- Hollow cavity extruded straight down from the cropped body: eats the lower wall of a body that narrows toward its base; hollow the uncropped body instead (`sdf_field.Hollow`).
- Deleting every non-largest island: silently fills a sealed hollow; only islands under 2% go.
- Tagging the inner wall after smoothing: false wall holes at the rim; tag on the exact iso-surface first.
- blender-mcp-ultra, TRELLIS.2 (>=24 GB), paid/keyed generators: rejected (`docs/UPSTREAM-EVALUATIONS.md`).
- rust-blender-mcp 0.5.7 as a provider (2026-12-17): same tool-call count as mcp-for-blender on a real task, 78 KB schema vs 30 KB; revisit at 1.0.
- Building `.venv` from whatever `python` is first on PATH: inside an agent session that was Hermes' private venv, which Hermes later pruned; `Install.ps1` now builds from a base interpreter and skips tool-private ones.

## Map

- CLI entry `src/assetforge/cli.py` (output helpers `_emit`/`_fail`, bounded listings, `brief`); recipes `src/assetforge/data/recipes/*.json` (51); step handlers `src/assetforge/steps/` by domain, dispatched by `runner.py` (`HANDLERS`, `STEP_PROVIDERS`, checks, `execute()`); step names `recipes.STEP_NAMES` and the enum in `schemas/recipe.schema.json` (all four must agree).
- Agent surface: detached jobs `jobs.py` (spawn/wait/cancel/reconcile over `store.Job` records); MCP server `src/assetforge/mcp.py` with `forge_mcp.py` as launcher; routing `agent.py`.
- External tools: `adapters.py` (argument lists only), detection `providers.py` (one detector per provider), processes `proc.py`/`util.py`.
- Blender scripts `src/assetforge/data/blender/*.py` (read `ASSETFORGE_SRC`, last stdout line `PREFIX {json}`); retarget `retarget.py`, lattice `lattice.py`, jiggle `jiggle.py`, game-ready `gameready.py`, sculpt `sdf_field.py` + `sdf_sculpt.py`, print checks `meshkit.py` + `print_qa.py`, clay `claykit.py` + `clay_sheet.py`, `flatten.py`.
- 2D `images.py`, `texture.py`, `gimp.py`; audio `audio.py`/`audioedit.py`/`audio_worker.py`; video `video.py`; motion `motion.py`; GPU tenants `gpuwatch.py`.
- Self-checks `selfcheck.py`; routing `probe.py`; GLB checks `glb.py`; budgets `data/profiles/*.json`; engines `engines.py`, `data/unreal/import_check.py`.
- Installer `Install.ps1` (base-interpreter venv, `-DryRun`, `INSTALLATION.json` with `python_path`, which `doctor`'s `install` check reads); release payload `scripts/build_release.py`; steps `RELEASE.md`; policy `DECISIONS.md`; quality `QUALITY.md`.

## Commands

```text
python -m unittest discover -s tests          full gate (about 12 min with every provider)
assetforge verify --json                      self-checks (--quick while iterating, under 1 s)
assetforge doctor --json                      health by cause (--full adds every provider record)
python scripts/build_release.py               release zip, SHA256SUMS, MANIFEST, RECEIPT
powershell -NoProfile -ExecutionPolicy Bypass -File Install.ps1 [-DryRun]
```

Logs: each job's record under `<project>/.assetforge/jobs/`; SwarmUI/ComfyUI started for a job log to `<asset>/work/swarmui.log` or `comfyui.log`.

## Integration status

- Ultimate AI Starter Bundle: companion manifest only (`uabs-companion.json` = `integration/COMPANIONS.asset-forge.json`); no bundle file modified. The bundle owner still has to add `engine-unreal` and the AssetForge route in its task recipes, and refresh its copy of this companion entry (now `mcp: "assetforge mcp"`).
- blender-skills (retarget, QA, optimize), comfy-forge, img2threejs, teardown, gimp-mcp, Kimodo: detected and called; no owner files modified. `blender-lab-mcp` and `dcc-mcp-blender` are installed under `.tools` and detected, not bundle-catalog entries.
- Video-Forge reads AssetForge's audio speech runtime (`~/.assetforge/audio`) read-only; the `.venv` path stays fixed.

## Handoff

`forge_mcp.py` is a launcher for `src/assetforge/mcp.py`, and the shared contract test (`tests/test_agent_contract.py`) asserts the four core tools rather than an exact list. If the fleet template owner re-rolls `forge_mcp.py`, fold `mcp.py`'s modern-era + threaded dispatch back instead of overwriting. One unexplained test flake (0.18.0, not seen since): `test_lattice.BlenderLatticeTests.test_bone_anchor_uses_the_skeleton` exited 6 once under load; if it recurs, read the job's step message.
