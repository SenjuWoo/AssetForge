# State

Current truth only. Release narrative: `CHANGELOG.md` and git history. Open work: `PLAN.md`.
Test counts: see the gate's own output.

- **Version:** 0.29.1 (released; CharBaby WIP route pinned to upstream commit).
- **Last known-good:** tag `v0.29.1` (`3883249`; code `d819ead` pins the WIP CharBaby provider to `cc93f6225e5e929a9e40f76e92c49c9fb28e04a9` and reports `upstream`/`pinned_commit`/`revision`/`pin_matches` in `providers --full`; `3883249` records QUALITY). Evidence: CharBaby/recipe tests 12 OK and fleet-surface 25 OK (`-W error::DeprecationWarning`), `verify --json` 20 PASS failures [], `providers --full --refresh` `pin_matches: true`; CI `50985756176` and CodeQL success on `3883249`; alerts 0/0/0; release run `50986296248` success; zip sha256 `b6111d95…aac3` = `SHA256SUMS` = local `build_release.py v0.29.1` rebuild, attestation verified, `sha256sum -c` 3/3; `Install.ps1` exit 0, `assetforge --version` 0.29.1, `doctor` exit 0 (missing []). The 0.29.0 code tree passed the local full suite 856 OK / 2 skipped. Rollback `v0.29.0`. Lesson inbox: empty.
- **Previous known-good:** tag `v0.29.0` (`ebb28d7`; code `0cdffb8` adds the new optional WIP `character-generate` CharBaby route, its worker/body fit and the recipe-schema step entries; `ebb28d7` records QUALITY). Evidence: local full suite 856 OK / 2 skipped (568 s, `-W error::DeprecationWarning`; Blender, GIMP, FFmpeg and audio tests ran), `verify --json` 20 PASS failures [], `Install.ps1 -DryRun` names 0.29.0, `build_release.py v0.29.0` builds `AssetForge-0.29.0.zip`; CI `50983942605` and CodeQL success on `ebb28d7`; alerts 0/0/0; release run `50984401579` success; zip sha256 `d9fee584…df63` = `SHA256SUMS` = local rebuild, attestation verified; `Install.ps1` on this PC exit 0, `assetforge --version` 0.29.0, `doctor` exit 0 (missing []). Rollback `v0.28.0`.
- **Older known-good:** tag `v0.28.0` (`9bfdbf4`; code `2fb4cbf` adds `mesh-gameready` budget `character` 100,000 / texture 2048, finds the VRM add-on extension folder (`extensions/user_default/vrm`), Blender MCP 2.7.0 (addon 2.11 / protocol 23), Unity-MCP CLI 2.1.1, img2threejs revision `959fb8ee`, DCC-MCP Blender 0.2.34, `.tools/gimp-mcp` checkout 0.12.0 matching the plug-in, and a Windows-spawnable `mcp --print-config`; `9bfdbf4` records QUALITY). Evidence: full suite 844 OK / 2 skipped on `2fb4cbf` (Blender, GIMP, FFmpeg and audio tests ran), `verify --json` 20 PASS failures [], `Install.ps1 -DryRun` names 0.28.0 and base Python 3.14.11, `build_release.py HEAD` builds `AssetForge-0.28.0.zip`. Live: `mesh-gameready --set budget=character` on the showcase sword SUCCEEDED (21,856 tris, cap 100,000, asked 85,000; glTF PASS=15 FAIL=0) and `tris=150000` refused before Blender with exit 2; `img2threejs-probe` and `img2threejs-codegen` SUCCEEDED on `959fb8ee`; `assetforge gimp-mcp --root .tools/gimp-mcp` reported server 0.12.0, 86 tools, `get_gimp_info` plug-in 0.12.0, no version-mismatch warning; dcc-mcp-blender 0.2.34 (extension + headless venv) headless bootstrap: gateway health, 4 gateway tools, `search` returned the live backend tool `blender.b3b244e2.blender_dev__list_addons`, 52 skills; `uvx mcp-for-blender@2.7.0` `tools/list` 14 tools / 31,999 bytes, addon installed at 2.11 / protocol 23; `unity-mcp-cli@2.1.1 install-plugin` on a scratch project wrote 2.1.1; VRM Add-on 4.10.6 installed and `providers` reports `blender-vrm-addon` 4.10.6 available; `doctor` missing []. CI `ci` 50825736464 and CodeQL 50825735571 success on `9bfdbf4`; alerts 0/0/0; release run 50826363184 success; `AssetForge-0.28.0.zip` sha256 `6d917803…c997` = `SHA256SUMS` = local rebuild from the tag, `sha256sum -c` 3/3, attestation verified; extracted zip `Install.ps1` exit 0, `--version` 0.28.0, `doctor` exit 0; this PC: `Install.ps1` (PS 5.1, PSModulePath cleared) exit 0, `assetforge --version` 0.28.0, `doctor` exit 0 (`install` PASS, `missing` []); AssetForge MCP registered with the `.venv` interpreter in Hermes `code` profile (`mcp test` connected, 13 tools), Claude Code, Codex, Grok, Kimi and Gemini configs, re-probed after the reinstall. Rollback `v0.27.0`. Lesson inbox: empty (two bundle lessons dropped for the stale 2.6.7 profile pins and the Windows spawn rule).
- **Previous:** tag `v0.27.0` (`1b11626`; audio SFX tail-hit check `AUDIO-TAIL` + `status --wait` exit-code race fix); rollback from it `v0.26.2`. Older releases: CHANGELOG.md and git history.
- **Active task:** 0.29.0 ships the new CharBaby route as an optional WIP, not fully tested or developed. Next work is PLAN C1: validate `character-generate` end to end, body fitting and a clothed test; the owner stopped visual iteration on a test portrait.
- **CharBaby WIP (optional):** CharBaby 0.1.0 at `.tools/charbaby` (`cc93f6225e5e929a9e40f76e92c49c9fb28e04a9`; pinned in `providers.CHARBABY_PIN` and `upstreams.json`, drift reported by `providers --full` as `revision`/`pin_matches`) with its isolated `.venv`; MPFB assets, `faceunits01` and `visemes01` target packs are copied into Blender's extension user-data (and `.tools/charbaby/mpfb-data`). The worker, recipe, body fit and mocked contract tests exist; a raw portrait build was run by hand through CharBaby (base 67 morphs after the target packs, skin and hair), but no full `character-generate` job has completed through AssetForge and no game-budget/engine-import/preview approval exists. `CHARACTER-VISUAL` stays `NOT_TESTED`.
- **NEXT ACTION:** PLAN.md C1 (CharBaby WIP validation), then Q1 organic hero, U1 Unity engine-check once licensed, M6 VRM/Rigify retarget (VRM add-on now installed), and the later terrain items (TR3, TR4, TR5, NV2, GW2).
- **Machine (2026-12-21):** Blender 5.3.1 with Blender MCP addon 2.11 (server 2.7.0 via uvx), VRM Add-on 4.10.6, dcc-mcp-blender 0.2.34, Blender Lab MCP 1.0.3; GIMP 3.2.6 with gimp-mcp 0.12.0 (checkout in `.tools/gimp-mcp`); Godot 4.8; Unity 6000.7.0f1 (no licence); Unreal 5.9; img2threejs 2.5.0 at `959fb8ee`; comfy-forge 0.18.4; FFmpeg 9.0.1-11; uv/uvx 0.13.5; gltfpack 1.3 and Terrain3D 1.1.0 in `.tools`.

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
- The full gate takes about 11-12 minutes; Blender tests dominate (PLAN S1).
- The `character` budget (100,000 triangles, texture 2048) is this pipeline's ceiling for a full character mesh, not a published engine limit.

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

- Ultimate AI Starter Bundle: companion manifest only (`uabs-companion.json` = `integration/COMPANIONS.asset-forge.json`); no bundle file modified. The bundle owner still has to add `engine-unreal` and the AssetForge route in its task recipes, sync the active `blender` / `creative` Hermes profiles from `mcp-for-blender@2.6.7` to the catalog's 2.7.0, and refresh its copy of this companion entry. Two lessons were dropped to the bundle inbox on 2026-12-21: the stale 2.6.7 profile pins, and that `assetforge mcp` needs the `.venv` interpreter on Windows.
- blender-skills (retarget, QA, optimize), comfy-forge, img2threejs, teardown, gimp-mcp, Kimodo: detected and called; no owner files modified. `blender-lab-mcp` 1.0.3 and `dcc-mcp-blender` 0.2.34 are installed under `.tools` and detected, not bundle-catalog entries. VRM Add-on 4.10.6 is installed in Blender and detected (`blender-vrm-addon`).
- AssetForge MCP is registered in local hosts with the `.venv` interpreter: Hermes `code` profile, Claude Code (`~/.claude.json`), Codex (`~/.codex/config.toml`), Grok (`~/.grok/config.toml`), Kimi (`~/.kimi-code/mcp.json`), Gemini/Antigravity (`~/.gemini/config/mcp_config.json`).
- Video-Forge reads AssetForge's audio speech runtime (`~/.assetforge/audio`) read-only; the `.venv` path stays fixed.

## Handoff

`forge_mcp.py` is a launcher for `src/assetforge/mcp.py`, and the shared contract test (`tests/test_agent_contract.py`) asserts the four core tools rather than an exact list. If the fleet template owner re-rolls `forge_mcp.py`, fold `mcp.py`'s modern-era + threaded dispatch back instead of overwriting. One unexplained test flake (0.18.0, not seen since): `test_lattice.BlenderLatticeTests.test_bone_anchor_uses_the_skeleton` exited 6 once under load; if it recurs, read the job's step message. The `.tools/gimp-mcp` checkout and the installed GIMP plug-in must stay on the same version; replace the checkout from the plug-in's tag and reinstall the plug-in from it.
