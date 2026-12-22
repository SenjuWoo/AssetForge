# State

Current truth only. Release narrative: `CHANGELOG.md` and git history. Open work: `PLAN.md`.
Test counts: see the gate's own output.

- **Version:** 0.30.0 in the tree (budgets, routing, fast refusals; see `CHANGELOG.md`), committed locally, not pushed or released.
- **Last known-good release:** tag `v0.29.1` (`3883249`): CI and CodeQL green, release zip attested and equal to a local rebuild, installed on this PC. Rollback `v0.29.0`.
- **CharBaby WIP (optional):** CharBaby 0.1.0 at `.tools/charbaby` (`cc93f6225e5e929a9e40f76e92c49c9fb28e04a9`; pinned in `providers.CHARBABY_PIN` and `upstreams.json`, drift reported by `providers --full` as `revision`/`pin_matches`) with its isolated `.venv`; MPFB assets, `faceunits01` and `visemes01` target packs are copied into Blender's extension user-data (and `.tools/charbaby/mpfb-data`). The worker, recipe, body fit and mocked contract tests exist; a raw portrait build was run by hand through CharBaby (base 67 morphs after the target packs, skin and hair), but no full `character-generate` job has completed through AssetForge and no game-budget/engine-import/preview approval exists. `CHARACTER-VISUAL` stays `NOT_TESTED`.
- **NEXT ACTION:** release 0.30.0 by `RELEASE.md` when the owner says so, then PLAN.md C1 (CharBaby WIP validation), Q1 organic hero, U1 Unity engine-check once licensed, M6 VRM/Rigify retarget, and the later terrain items.
- **Machine (2026-12-22):** Blender 5.3.1 with Blender MCP addon 2.11 (server 2.7.0 via uvx), VRM Add-on 4.10.6, dcc-mcp-blender 0.2.34, Blender Lab MCP 1.0.3; GIMP 3.2.6 with gimp-mcp 0.12.0 (checkout in `.tools/gimp-mcp`); Godot 4.8; Unity 6000.7.0f1 (no licence); Unreal 5.9; img2threejs 2.5.0 at `959fb8ee`; comfy-forge 0.18.4; FFmpeg 9.1; uv/uvx 0.13.5; gltfpack 1.3 and Terrain3D 1.1.0 in `.tools`.

## Engine and tool facts (from 0.22.0-0.23.0, still valid)

- Unreal 5.9.0 (changelist 61469031) `engine-check examples/assets/triangle.glb --engine unreal --json` PASS in 10.4 s (StaticMesh, MaterialInstanceConstant saved; `engine_errors` []); a garbage `.glb` FAILs (exit 5); Godot engine-check PASS (re-run on Godot 4.8 in the 0.28.0 suite). Unity 6000.7.0f1 detected; batchmode `-createProject` exited 198 (no licence), so no Unity import is claimed. `engines --print-config` emits mcpServers JSON, Codex/Grok TOML, Claude CLI and Hermes YAML.

## Open limits (evidence gaps, not known defects)

- `comfy-3d` end to end unproven live (four attempts hit a shared GPU); PLAN G1. Provider detection rechecked with comfy-forge 0.18.4; the image, music and image-to-3D adapters were last run end to end on 0.8.0.
- SwarmUI started by AssetForge for an image job is covered by mocked tests only.
- Roblox Studio and Unity imports never executed; `engine-check` proves Godot import/load and Unreal import, not rendering. The Unreal MCP route was not handshaken against a running editor.
- Blender MCP 2.7.0 live Blender tool calls and the dcc-mcp-blender GUI route were not rerun on the new versions (tools/list and the headless gateway proof only).
- A passing rig check means consistent data, not a rendered deformation; `*-VISUAL` checks stay `NOT_TESTED` until a person approves. `GLB-018` finds a clip that holds every value, not one whose motion is too small to see.
- Baked maps: Godot `engine-check` PASS on the baked orb, the game-ready morph sphere and the organic-hero GLB; rendering in an engine not run. Subsurface and sheen have no glTF map (`EXPORT-LOSS`). The symlink-escape test skips on Windows without the privilege (runs on Linux CI).
- POSIX process-group kill and the Linux/macOS launcher untested locally (CI runs the suite on Ubuntu).
- `sdf-sculpt`: surface detail (strand grooves, skin micro-detail) is beyond a field (`docs/SCULPT.md`). Audio watchdog and VRAM floor proven by unit tests and a forced stall, not a real shared-GPU stall.
- Installer venv uses `--system-site-packages`: pip prints a resolver notice when a system package (numba) pins an older numpy; AssetForge does not import it, install exits 0.
- Material Maker has no headless mode: `texture-procedural` shows its window for about 5 s (the first export on a PC compiles shaders, about a minute). The setup's 110 MB download path is untested live (the same zip was fetched and SHA-checked by hand).
- `Update.ps1` zip path replaces folders in place (not atomic; re-running finishes it).
- Retarget: GLB-014 WARNING `NODE_SKINNED_MESH_NON_ROOT` on Blender exports (common, engines load it).
- The full gate takes about 9 minutes here; real Blender, Unreal and audio runs dominate (PLAN S1).
- `hero`, `accessory` and `character` budgets are AssetForge defaults, not engine limits; only `game` (20,000) is a published one (Roblox, one mesh). `tris`/`texture` override all of them and `full` keeps everything.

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
- Spawning `assetforge` (or `npx`) from a Windows stdio MCP host without a shell: the PATH launcher is a `.cmd` shim and CreateProcess fails (`WinError 2`); use the interpreter (`<checkout>/.venv/Scripts/python.exe -m assetforge mcp`, which `mcp --print-config` prints on Windows since 0.28.0).
- Reinstalling the dcc-mcp-blender extension while a Blender process holds the old `dcc_mcp_core/_core.pyd`: the copy fails mid-install; close Blender and pass `--factory-startup`, or upgrade the headless venv only.
- Running the `.tools/gimp-mcp` checkout at a different version from the installed GIMP plug-in: the server logs a version-mismatch warning and headless initialize times out; replace the checkout from the plug-in's tag and reinstall the plug-in from it.

## Map

- CLI entry `src/assetforge/cli.py` (output helpers `_emit`/`_fail`, bounded listings, `brief`); recipes `src/assetforge/data/recipes/*.json` (52); step handlers `src/assetforge/steps/` by domain, dispatched by `runner.py` (`HANDLERS`, `STEP_PROVIDERS`, checks, `execute()`); step names `recipes.STEP_NAMES` and the enum in `schemas/recipe.schema.json` (all four must agree).
- Agent surface: detached jobs `jobs.py` (spawn/wait/cancel/reconcile over `store.Job` records); MCP server `src/assetforge/mcp.py` with `forge_mcp.py` as launcher; routing `agent.py`.
- External tools: `adapters.py` (argument lists only), detection `providers.py` (one detector per provider), processes `proc.py`/`util.py`.
- Blender scripts `src/assetforge/data/blender/*.py` (read `ASSETFORGE_SRC`, last stdout line `PREFIX {json}`); retarget `retarget.py`, lattice `lattice.py`, jiggle `jiggle.py`, game-ready `gameready.py`, sculpt `sdf_field.py` + `sdf_sculpt.py`, print checks `meshkit.py` + `print_qa.py`, clay `claykit.py` + `clay_sheet.py`, `flatten.py`.
- 2D `images.py`, `texture.py`, `gimp.py`; audio `audio.py`/`audioedit.py`/`audio_worker.py`; video `video.py`; motion `motion.py`; GPU tenants `gpuwatch.py`.
- Self-checks `selfcheck.py`; routing `probe.py`; GLB checks `glb.py`; budgets `data/profiles/*.json`; engines `engines.py`, `data/unreal/import_check.py`.
- Installer `Install.ps1` (base-interpreter venv, `-DryRun`, `INSTALLATION.json` with `python_path`, which `doctor`'s `install` check reads); release payload `scripts/build_release.py`; steps `RELEASE.md`; policy `DECISIONS.md`; quality `QUALITY.md`.

## Commands

```text
python -m unittest discover -s tests          full gate (about 9 min with every provider)
assetforge verify --json                      self-checks (--quick while iterating, under 1 s)
assetforge doctor --json                      health by cause (--full adds every provider record)
python scripts/build_release.py               release zip, SHA256SUMS, MANIFEST, RECEIPT
powershell -NoProfile -ExecutionPolicy Bypass -File Install.ps1 [-DryRun]
```

Logs: each job's record under `<project>/.assetforge/jobs/`; SwarmUI/ComfyUI started for a job log to `<asset>/work/swarmui.log` or `comfyui.log`.

## Integration status

- Ultimate AI Starter Bundle: companion manifest only (`uabs-companion.json` = `integration/COMPANIONS.asset-forge.json`); no bundle file modified. The bundle owner still has to add `engine-unreal` and the AssetForge route in its task recipes, sync the active `blender` / `creative` Hermes profiles from `mcp-for-blender@2.6.7` to the catalog's 2.7.0, and refresh its copy of this companion entry. Two lessons were dropped to the bundle inbox on 2026-12-21: the stale 2.6.7 profile pins, and that `assetforge mcp` needs the `.venv` interpreter on Windows.
- blender-skills (retarget, QA, optimize), comfy-forge, img2threejs, teardown, gimp-mcp, Kimodo: detected and called; no owner files modified. `blender-lab-mcp` 1.0.3 and `dcc-mcp-blender` 0.2.34 are installed under `.tools` and detected, not bundle-catalog entries. VRM Add-on 4.10.6 is installed in Blender and detected (`blender-vrm-addon`).
- AssetForge MCP is registered in local hosts with the `.venv` interpreter: Hermes `code` profile, Claude Code (`~/.claude.json`), Codex (`~/.codex/config.toml`), Grok (`~/.grok/config.toml`), Kimi (`~/.kimi-code/mcp.json`), Gemini/Antigravity (`~/.gemini/config/mcp_config.json`).
- Video-Forge reads AssetForge's audio speech runtime (`~/.assetforge/audio`) read-only; the `.venv` path stays fixed.

## Handoff

`forge_mcp.py` is a launcher for `src/assetforge/mcp.py`, and the shared contract test (`tests/test_agent_contract.py`) asserts the four core tools rather than an exact list. If the fleet template owner re-rolls `forge_mcp.py`, fold `mcp.py`'s modern-era + threaded dispatch back instead of overwriting. One unexplained test flake (0.18.0, not seen since): `test_lattice.BlenderLatticeTests.test_bone_anchor_uses_the_skeleton` exited 6 once under load; if it recurs, read the job's step message. The `.tools/gimp-mcp` checkout and the installed GIMP plug-in must stay on the same version; replace the checkout from the plug-in's tag and reinstall the plug-in from it.
