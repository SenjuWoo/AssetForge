# Providers

Providers are optional external owners. Detection is read-only: AssetForge never installs, updates, launches a server or changes another tool's configuration.

Missing providers produce an actionable reason. Jobs that require one exit with code `4` instead of silently selecting a different method.

## Detection order

1. Explicit environment variable. A set `BLENDER_EXE`, `GODOT_EXE`, `UNREAL_ENGINE_ROOT`, `UNITY_EXE`, `FFMPEG_EXE`, `MAGICK_EXE` or `GIMP_EXE` is a decision: only that file is probed, and a missing or wrong one makes the provider unavailable with the reason. It is never bypassed in favour of another install.
2. Project configuration in `assetforge.json` under `integrations`.
3. Standard install locations.
4. Declared tool roots from `ASSETFORGE_ROOTS` and `~/.uabs/profile/TOOL-ROOTS.txt`, searched breadth-first with a small limit.

## Pillow

- Kind: Python package.
- Used for: image inspection, resize, re-encode, thumbnail and comparison.
- Detect: import/package metadata.
- If absent: image recipes fail with an install hint. `Install.ps1 -WithImages` installs it into the local environment.

## glTF-Transform

- Kind: Node CLI.
- Used for: conservative GLB optimization.
- Detect: `gltf-transform` on `PATH`, or `.tools/node_modules/@gltf-transform/cli/bin/cli.js` in the project or AssetForge root.
- Setup, pinned by `node-tools/package-lock.json` (exact versions with integrity hashes):

```text
powershell -ExecutionPolicy Bypass -File Install.ps1 -WithNodeTools     # Windows: npm ci into .tools
npm ci --prefix node-tools && ln -s node-tools .tools                  # Linux / macOS
```

No recipe installs it. The optimizer runs with simplification, compression, flattening, joining, instancing, palette merging and solid-texture pruning disabled, so hierarchy and textures are preserved.

## gltfpack

- Kind: native CLI (meshoptimizer 1.3, Windows release build with BasisU and WebP).
- Used for: `glb-web` (meshopt geometry, quantization, KTX2 or WebP textures for browsers).
- Detect: `GLTFPACK_EXE` (a set variable is a decision; a wrong path is reported, not replaced), else `gltfpack` on `PATH`, else `.tools/gltfpack-1.3/gltfpack.exe`. Probe: `gltfpack -v`.
- Setup: `assetforge tool-setup gltfpack` downloads the pinned release zip (1.5 MB), checks its SHA-256 before unpacking and refuses an entry that would land outside the folder; `--archive <zip>` installs a copy you downloaded. `assetforge tool-setup --list` shows every pin and whether it is installed.

## Terrain3D (`terrain3d`)

- Kind: Godot 4 GDExtension addon (Terrain3D 1.1.0, MIT), used only inside AssetForge's throwaway Godot projects.
- Used for: `terrain-generate --set target=godot` (region files and a scene, reloaded as proof).
- Detect: `TERRAIN3D_ADDON` (the `addons/terrain_3d` folder, or a folder holding it; a set variable is a decision), else `.tools/terrain3d-1.1.0/addons/terrain_3d`. Detection reads `plugin.cfg` and checks for `terrain.gdextension`; it never loads the addon.
- Setup: `assetforge tool-setup terrain3d` downloads the pinned release zip (45.7 MB), checks its SHA-256 before unpacking.
- Facts it relies on (Terrain3D 1.1.0 on Godot 4.8, headless): `data.import_images([height, control, null], position, 0, 1)` with FORMAT_RF heights in metres and the control map as raw uint32 bits (base id 32-28, overlay 27-23, blend 22-15; the encoding is compared with `Terrain3DUtil` on every run); `save_directory` needs the folder to exist; in a scene `data_directory` must come after `region_size` and `vertex_spacing`, because setting those after the data loads crashes the engine. The "Cannot find clipmap target or active camera" ERROR in a camera-less headless run is ignored.

## Khronos glTF Validator

- Kind: Node package plus the packaged `validate_glb.mjs` bridge.
- Detect: `node` plus `.tools/node_modules/gltf-validator/index.js`.
- Setup: the same `-WithNodeTools` / `npm ci` step as glTF-Transform; both come from one lock file (Node.js 20 or newer).

When absent, validation reports `GLB-014 NOT_TESTED`; when present, the official report is recorded alongside AssetForge's structural checks.

## Blender

- Kind: external application, background mode.
- Detect: `BLENDER_EXE`, legacy `BLENDER`, `PATH`, the Blender Foundation install folders, the folder the Windows uninstall registry records, every Steam library, and a portable copy under a declared tool root.
- The probe runs `--version` and requires a `Blender x.y` version string. A shim that starts some other program is reported as unavailable rather than accepted. Candidate paths are tried in order, so a broken PATH shim does not hide a real install.
- Used by: `mesh-gameready`, `blender-sample`, and all `blender.skills.*` steps. `mesh-gameready` imports a GLB directly and does not need blender-skills. The default cap is 20,000 triangles. See [GAME-READY.md](GAME-READY.md).
- Your extensions are left alone: every Blender AssetForge starts gets `BLENDER_USER_EXTENSIONS` pointed at an empty AssetForge folder in the temp directory, and scripts reset the scene with `read_homefile(use_empty=True, use_factory_startup=True)`, never `read_factory_settings` (resetting preferences runs Blender 5.3's extension wheel sync, reported to delete the extracted wheels of user extensions). `ASSETFORGE_BLENDER_ISOLATE=0` turns the redirect off.
- EEVEE's engine id is `BLENDER_EEVEE` in Blender 5.x and 4.1 or older, `BLENDER_EEVEE_NEXT` in 4.2-4.5; scripts probe the enum and fail loudly instead of silently rendering with Cycles on the CPU.
- Blender is GPL software and remains independently installed and maintained.

## blender-skills

- Kind: optional external skill owner.
- Upstream: [EL4CTEO/blender-skills](https://github.com/EL4CTEO/blender-skills), MIT License, Copyright (c) 2026 EL4CTEO.
- Tested release: **v2.1.1** (`main` at `164b01d`, 2026-12-16), with Blender 5.3.1 on Windows: `validate_skills.py` OK and 146 of 146 upstream headless tests. 2.0 consolidated the set (texturing into `blender-pbr-materials`, time-of-day into `blender-weather-fx`, workflow-recipes into `blender-pipeline-automation`) and added `blender-camera-framing`, `blender-compositing` and `blender-gaussian-splats`; still 28 skills, and the scripts AssetForge runs keep their paths. AssetForge 0.26.1 routes both the 1.x and the 2.x names. Earlier: v1.4.2 (`9e2c3aa`, 2026-12-04), with Blender 5.3.0 on Windows. 1.4.1 adds WSL2/Windows-Blender autodetect to `run_in_blender.py` and 1.4.2 fixes the installer, WSL handling and `batch_process.py`; the command lines AssetForge passes are unchanged and its real-Blender runner tests pass against 1.4.2. 1.4.0 (`e21818b`, 2026-12-01) added an npm installer (`npx @el4cteo/blender-skills`) and changed no skill script. AssetForge starts the runner from a native argument list, so it clears `MSYSTEM` for that call: an inherited value would otherwise turn an argument such as `/Root` into `//Root`. Earlier, v1.3.1 (`b1b21df`, 2026-11-13): Upstream `validate_skills.py` passed and its 72 headless tests passed with Blender 5.3.0; AssetForge's full suite and its real-Blender runner tests (LODs, auto-retopo, UV pack, texel density, mesh stats) passed against it. v1.3.1 makes auto-retopo try voxel remesh first, adds a review grid to `review_shots.py` and warns about seams in `uv_pack.py`; the command lines AssetForge passes are unchanged. v1.3.0 (`3e481ad`) and v1.2.0 (`389f28a`) remain compatible.
- Detect: `BLENDER_SKILLS_ROOT`, project `integrations.blender_skills`, `~/blender-skills`, `~/.claude/skills`, `~/.agents/skills`, then a checkout under a declared tool root (same bounded search as comfy-forge). Both a checkout (`<root>/skills/<name>/SKILL.md`) and an installed folder (`<root>/<name>/SKILL.md`) are accepted. Required markers are `blender-core` and `blender-asset-qa`. A set variable that points at the wrong folder is reported, never bypassed.
- Version: the release number comes from upstream `.claude-plugin/plugin.json`; the per-skill metadata version, which can lag a release, is reported as `details.skill_version`.
- All 28 discovered skills are exposed in the catalog. The verified surface executes six upstream skills: `blender-core` (headless runner), `blender-pbr-materials`, `blender-asset-qa`, `blender-export-pipelines`, `blender-game-optimization` (`mesh_stats.py`, `make_lods.py`) and `blender-retopology-uv` (`auto_retopo.py`, `uv_pack.py`, `texel_density.py`). Other skills are cataloged and tested upstream, not claimed as executed by AssetForge.
- AssetForge reports the detected commit when the root is a Git checkout. It never installs, updates or rewrites upstream skills.
- Catalog and routing:

```bash
assetforge blender-skills --json
assetforge blender-skills --route materials
```

Routes cover core, scene, modeling, sculpting, UV, texturing, materials, baking, rigging, animation, optimization, export, QA, rendering, lighting, simulation, clothing, hair, facial, NPR, weather, video, addon, pipeline and recipes. The JSON includes each skill's `SKILL.md`, scripts and absolute path for the agent.

- Execution: all skill scripts go through upstream `blender-core/scripts/run_in_blender.py` with `BLENDER_EXE` set to the executable AssetForge verified. No Blender MCP server is required; the integration is headless.
- Whitelist: `blender.skills.run` accepts only the operations documented for `blender-optimize` and `blender-retopo-uv` (`mesh-stats`, `make-lods`, `auto-retopo`, `uv-pack`, `texel-density`) and only their documented arguments. It has no arbitrary script path or shell access.
- Recipes: `blender-pipeline`, `blender-qa`, `blender-optimize` and `blender-retopo-uv`.
- QA gate: `blender-asset-qa/scripts/qa_check.py` runs on the generated `.blend` before delivery. Any reported error fails the job. Warnings must be fixed or explicitly accepted with `warning_note`; zero warnings is the verified path. `review_shots.py` writes random and wire contact sheets. A generated sheet is recorded as `BLENDER-QA-RENDER PASS`, while `BLENDER-QA-VISUAL` remains `NOT_TESTED` until `visual_review=approved` and a recorded `approval_note` are supplied. QA numeric results and project-relative review paths are stored in the asset provenance.
- Current pipeline result: 108 triangles, 0 QA errors, 0 warnings, GLB exported, optimized and validated with `GLB-014 PASS` when the Khronos validator is installed.

### Hermes Agent compatibility

The skills use standard `SKILL.md` frontmatter and are compatible with Hermes's external skill directories. AssetForge exposes them without copying them. To also load them natively in Hermes, add the directory to `~/.hermes/config.yaml` or the active profile config:

```yaml
skills:
  external_dirs:
    - ${BLENDER_SKILLS_ROOT}/skills
```

Then restart the Hermes session. External dirs are scanned alongside the local profile; project skills still take precedence. Do not add the directory if you do not want the 28 skills in the agent's skill index. AssetForge does not edit Hermes configuration.

### Install blender-skills

A plain clone is enough for AssetForge. Put it in a declared tool root, or anywhere and set `BLENDER_SKILLS_ROOT`:

```bash
git clone --branch v1.3.5 https://github.com/EL4CTEO/blender-skills
```

To also load the skills into your agents, run an upstream installer; AssetForge does not duplicate it:

```bash
npx @el4cteo/blender-skills                  # 1.4.0+: Claude Code, Codex, OpenCode, Gemini CLI, Copilot, Cursor
./blender-skills/install/install.sh          # macOS / Linux
.\blender-skills\install\install.ps1          # Windows
```

Update with `git -C blender-skills fetch --tags` and check out the new tag, then rerun `python tools/validate_skills.py` and `python tools/run_tests.py` in the checkout before relying on it.

## Blender MCP (mcp-for-blender)

- Kind: optional MCP server, run pinned through `uvx`. No AssetForge recipe uses it; the verified Blender path stays headless (the `blender` provider and blender-skills above).
- Upstream: [ahujasid/mcp-for-blender](https://github.com/ahujasid/mcp-for-blender), **GPL-3.0-or-later** (the licence changed from MIT in 2.4.0; upstream keeps `LICENSE-MIT` for older releases). A community project, not affiliated with the Blender Foundation. The PyPI package was renamed `blender-mcp` to `mcp-for-blender`; the old name still runs the server, but new configuration uses the new name.
- Pinned release: **2.7.0** (PyPI, 2026-12-21; wheel SHA-256 `be4f62f6...270236c`, matching the PyPI digest). The pin is deliberate: an unpinned `uvx` run can change its tool surface mid-session.
- Detect: `uvx` on `PATH`, plus the installed addon file parsed read-only (its `bl_info` version and `ADDON_PROTOCOL_VERSION`), searched in `BLENDER_USER_ADDONS` / `BLENDERMCP_ADDONS_DIR` first, then each Blender version's `scripts/addons` and `extensions/user_default`, newest version first. The provider is available only when `uvx` exists and the addon speaks protocol 23 or newer (2.7.0 ships addon 2.11). Detection never downloads, installs or launches the server. `providers.get("blender_mcp")` and `providers.get("mcp-for-blender")` are aliases.
- Refresh the addon: `uvx mcp-for-blender@2.7.0 install-addon` copies the bundled addon into the newest Blender version's user addons folder and keeps a `.bak` of the old file; then disable and re-enable **Interface: MCP for Blender** in Blender, or restart Blender. An outdated addon is reported with exactly this command, never updated silently.
- Run it through the bundle's `engine-blender` (or `creative`) profile, which sets `BLENDER_MCP_DISABLE_TELEMETRY=true` and `BLENDER_MCP_SAFE_MODE=true`. Safe mode validates generated Python before it reaches Blender while normal scene, render, save and import/export work stays available. The server answers `initialize` and `tools/list` with no Blender running at all: that proves the executable starts, not that the addon is connected. Only a tool call into a running Blender proves the second.
- Measured 2026-12-21 (2.7.0, safe mode on, Blender 5.3.1, addon 2.11 / protocol 23): `initialize` and `tools/list` answered with 14 tools and 31,999 bytes of compact tools JSON (adds `rig_model` to the 2.6.7 set); `uvx mcp-for-blender@2.7.0 install-addon` refreshed the addon from 2.9 to 2.11 (a `.bak` kept). Measured 2026-12-17 (2.6.7, safe mode on, Blender 5.3.1, addon 2.9 / protocol 22): 13 tools, 29,865 bytes of compact tools JSON (adds `render_cloud`, a paid cloud render); `get_addon_status` answered in 0.8 s and a build of 100 objects + scene read + `look` + undo took 5 calls / 408 ms; those live tool calls were not rerun on 2.7.0. Safe mode needs an explicit `import bpy` in each script. 2.6.x adds opt-in trajectory capture to the vendor's servers, gated by the addon's `telemetry_consent` preference (off by default). Measured 2026-12-05 with safe mode on (2.5.0): 12 tools (`get_addon_status`, `disable_telemetry`, `get_scene_info`, `execute_blender_code`, `record_trajectory_feedback`, `look`, `generate_3d`, `generate_gaussian_world`, `generate_image`, `generate_video`, `search_assets`, `import_asset`) and 25,218 bytes of compact tools JSON.
- `generate_image` and `generate_video` are new in 2.5.0. They run only when asked, spend the owner's own Premium/fal credits (Nano Banana images, MiniMax H3 video from the scene's camera animation) and save files. AssetForge never calls them and holds no keys for them.
- Evidence limit: AssetForge detects the pinned server and the addon version. It does not call MCP tools. Measured separately on 2026-12-05: the pinned server in safe mode executed a `print` in a live Blender 5.3 through the protocol-18 addon and returned its output. `get_scene_info` and `get_addon_status` did not answer within 180-240 s in the same sessions (the addon's Poly Haven status handler never completed), so those two tools are **not tested**; a chat that needs scene facts should expect that stall until upstream fixes it.
- Writing vertex edits through `execute_blender_code` (measured 2026-12-05 on Blender 5.3.0, headless through the addon's own `exec` path with safe mode on): safe mode is not the trap — its validator passes mesh, BMesh and `foreach_set` edits and `mode_set` alike, and rejects only loudly. The silent no-ops are context. In Edit mode, editing `obj.data.vertices` reads back changed within the same call, then reverts when the mode flushes to the mesh. An evaluated depsgraph mesh or an `obj.to_mesh()` result is a copy, so edits to it never reach the original datablock. In Object mode, `vert.co` returns a fresh Vector proxy per access, but mutating that proxy writes through, so copy-mutate without assign-back works there; assign-back is still the portable habit (`c = v.co.copy(); ...; v.co = c`, or assign a new `Vector`), because detached Vectors (snapshot or `foreach_get` data) really are copies. Safe sequence for a live edit: set Object mode first, edit the original `obj.data`, assign `v.co` back, then verify by re-reading the original datablock in a separate call after any mode change — never trust an in-Edit-mode read-back.

## Blender Lab MCP (official Blender Foundation Lab server)

- Kind: optional MCP server (stdio) plus a Blender extension addon. No AssetForge recipe uses it; the verified Blender path stays headless.
- Upstream: [Blender Lab MCP](https://www.blender.org/lab/mcp-server/) ([source](https://projects.blender.org/lab/blender_mcp)), **GPL-3.0-or-later**, by the Blender Foundation Lab — the official server, unlike the community `blender-mcp` above. Addon release **1.0.3** (2026-09-11): `mcp-1.0.3.zip` 17,975 B, SHA-256 `a7a9da81...0707`; the MCPB bundle `blender-1.0.3.mcpb` is `d6fe04dd...97e`. Server source in the checkout is 1.0.2 (revision `dbbf836a...`).
- Detect: the installed extension manifest (`mcp` under `extensions/user_default`, parsed read-only) plus the server executable — `BLENDER_LAB_MCP_SERVER` wins as a decision, else `.tools/blender-lab-mcp/venv`. There is deliberately no `PATH` lookup: mcp-for-blender's uv tool also installs a `blender-mcp` command, and reporting that as the Lab server would be wrong. `providers.get("blender-lab")` is an alias.
- Install (done on this machine, 2026-12-06; copies under `.tools/blender-lab-mcp/`): `blender --command extension install-file mcp-1.0.3.zip --repo user_default --enable`, and a server venv from the clone (`uv venv .tools/blender-lab-mcp/venv`, `uv pip install .tools/blender-lab-mcp/checkout/mcp`; dependencies `mcp[cli]`, `docutils`, `pyyaml`). Detection never installs anything.
- Wiring for a fresh chat: registered in the Hermes `code` profile (`hermes -p code mcp add blender-lab --command <venv exe> --env BLENDER_MCP_PORT=9876`; a running Hermes needs `/reload mcp` or a new session), and as the toolbox parked entry `blender-lab-mcp` for other toolbox chats. Codex/Claude Code take the same executable: `codex mcp add blender-lab -- <exe>`, `claude mcp add blender-lab -- <exe>`. A `.mcpb`-capable client (for example Claude Desktop) can install `blender-1.0.3.mcpb` instead.
- Port: the addon socket defaults to localhost **9876 — the same port as blender-mcp**. Only one of the two addons can serve at a time; to run both, set a different port in the Lab addon's preferences and pass the same `BLENDER_MCP_PORT` to its server. Unset means 9876.
- Measured 2026-12-06 on Blender 5.3.0: 26 tools, 22,076 bytes of compact tools JSON — and the distinctive ones are `search_api_docs`, `search_manual_docs` and `get_python_api_docs`, full-text search over the Blender API reference and manual bundled with the server. No other Blender MCP ships documentation grounding. Upstream unit tests on this machine (Python 3.14 venv): `test_mcp_server` 41 OK, `test_tool_listing` OK, `test_rst_search` 53 OK; `test_rst_parse` 6/7 — its strict whole-corpus doctree walk dies in a 16-worker process pool here, while the runtime search tools that matter passed live checks. Upstream's own background integration harness cannot run on Windows (its test client uses POSIX `select()` on pipes); it was driven instead with the official `mcp` SDK client against `blender --command blender_mcp --port <n>`: `execute_blender_code` and `get_objects_summary` returned live scene data, `search_api_docs` returned the real `primitive_cube_add` signature. The same search call was then proven through the toolbox parked entry from a fresh chat.
- Evidence limit: detection proves files. A docs-search call proves the server; scene tools prove the addon only while Blender runs its server (`--command blender_mcp`, or the addon started in the GUI).

## DCC-MCP Blender

- Kind: optional MCP server embedded in Blender (Streamable HTTP), as a Blender extension or a headless bootstrap. No AssetForge recipe uses it.
- Upstream: [dcc-mcp/dcc-mcp-blender](https://github.com/dcc-mcp/dcc-mcp-blender), **MIT** source (Long Hao); the assembled extension archive declares GPL-3.0-or-later with the MIT notice retained, as Blender Extensions requires. Release **0.2.34** (2026-12-21): wheel SHA-256 `c9682adf...41e50` and win64 addon zip `1614f1c6...8d607`, both equal to the GitHub release digests. Dependencies `dcc-mcp-core` 0.22.6 (was 0.20.55 at 0.2.30) and `dcc-mcp-server` 0.22.5.
- Detect: the installed extension manifest (`dcc_mcp_blender`, parsed read-only) **or** the headless venv — `DCC_MCP_BLENDER_VENV` wins as a decision, else `.tools/dcc-mcp-venv` (its `blender_bootstrap.py` and `__version__.py` are parsed read-only). Available when either route is installed. `providers.get("dcc-mcp")` is an alias.
- Install (updated 2026-12-21; copies under `.tools/dcc-mcp-blender/`): extension with `blender --command extension install-file dcc_mcp_blender_addon_win64_v0.2.34.zip --repo user_default --enable` (close any running Blender first: an open editor holds the old `dcc_mcp_core/_core.pyd` in the extension's `.local` site-packages, and `--factory-startup` keeps the enabled addon from loading while it installs); headless venv with Blender's own Python 3.13 (`uv pip install --python .tools/dcc-mcp-venv/Scripts/python.exe dcc-mcp-blender==0.2.34`). What changed since 0.2.30: typed mesh, pose and particle tools (0.2.31), Authenticode verification and rebranding (0.2.32), selection in object listings and a responsive UI dispatcher (0.2.33), selection guards and the service UUID (0.2.34). Proven: the headless bootstrap on Blender 5.3.1 reported gateway health ok, the gateway served its 4 tools (`search`, `describe`, `load_skill`, `call`), `search` returned the live backend tool `blender.b3b244e2.blender_dev__list_addons`, and 52 skills were discovered.
- Run it: open Blender — the extension auto-starts its instance server and the gateway (the console prints `[DCC MCP Blender] Server started — http://127.0.0.1:<instance>/mcp`; gateway health is `http://127.0.0.1:9765/health`) — or headless with Blender's main-thread dispatcher:

```text
PYTHONPATH=<venv>\Lib\site-packages blender --background --python <venv>\Lib\site-packages\dcc_mcp_blender\blender_bootstrap.py
```

  The bootstrap prints `MCP_URL=...`; gateway election puts the stable endpoint at `http://127.0.0.1:9765/mcp`.
- Wiring for a fresh chat: registered in the Hermes `code` profile (`hermes -p code mcp add dcc-mcp-blender --url http://127.0.0.1:9765/mcp`; `hermes -p code mcp test dcc-mcp-blender` connected with 4 tools), and as the toolbox parked entry `dcc-mcp-blender`, which correctly reports could-not-start while Blender is closed. Other MCP clients add the same URL as an HTTP server.
- Protocol (measured): direct to an instance, the first `tools/list` is 32 meta tools (26,794 compact schema bytes) with bundled Blender skills discovered behind `load_skill` (51 at 0.2.30, 52 at 0.2.34); through the gateway at 9765 the surface is exactly four tools — `search`, `describe`, `load_skill`, `call` — and backend tools are invoked by slug `<dcc>.<instance-prefix>.<tool>` (for example `blender.9f858d2c.blender_dev__list_addons`) through `call {tool_slug, arguments}`. Gateway health can answer before any instance registers; retry `load_skill` until it stops answering `no-live-instance-match`.
- Evidence 2026-12-06 on Blender 5.3.0: upstream unit suite 2,634 passed / 9 skipped (clone, e2e excluded). Live both routes — headless bootstrap (`initialize`, health 200, `list_skills` 51, `load_skill`, typed `list_addons` returned the real addons) and the GUI extension through the gateway (`search` → slug → `call` → success). When driving GUI Blender from a script, send its stdout to a file, never an undrained pipe: Blender blocks writing to a full pipe and the window freezes (measured twice this day; the addons were innocent).
- Evidence limit: detection proves files; gateway health proves the gateway process, not a Blender instance — a successful `load_skill` is the instance proof.

## CharBaby (WIP, optional)

- Kind: external owner checkout with its own isolated `.venv`. New in 0.29.0 and **not fully tested or developed**; it is an opt-in route for models that need a reference-photo character base, never a default or production path.
- Upstream: [directed-games/charbaby](https://github.com/directed-games/charbaby), MIT. **Pinned to commit `cc93f6225e5e929a9e40f76e92c49c9fb28e04a9`** (version 0.1.0, 2026-12-20); upstream has no tagged release and is under active development. `providers` reports the checkout's actual `revision` and `pin_matches`; treat a mismatch as untested and move the pin only after rerunning the contract and visual checks.
- Detect: `CHARBABY_ROOT` or `.tools/charbaby`; required markers `src/charbaby/pipeline.py`, `blender/build_base_hd.py`, `pyproject.toml` and `.venv/Scripts/python.exe` (POSIX: `.venv/bin/python`). No GPU or PyTorch import during detection.
- Used by: `character-generate` only. It runs its own build in the CharBaby interpreter, keeps the Blender master and returns a game-budget GLB for AssetForge's normal inspect/gameready/validate checks; `CHARACTER-VISUAL` stays `NOT_TESTED` until a person inspects the result.
- Setup on this PC: CharBaby 0.1.0 under `.tools/charbaby`; Blender 5.3.1 with MPFB. MPFB body assets (`clothes`, `eyes`, `hair`, `skins`, `teeth`, `tongue`, etc.) and the official MakeHuman Community `faceunits01` and `visemes01` target packs are copied into Blender's extension user-data `...\extensions\.user\blender_org\mpfb\data\` (a copy is kept in `.tools/charbaby/mpfb-data`). Without `faceunits01`/`visemes01`, the master exports with no facial morphs and `CHARACTER-002` fails.
- Known limits: body fitting only reads visible torso silhouettes and needs `assets/pose_landmarker_full.task`; cropped/high-angle photos produce partial or no measurements; no reliable profile depth inference; hair color/shape and facial texture vary widely with the reference; no clothes pass is wired; generated results are not visually approved. Treat the output as a blockout/master to review and repair.

## comfy-forge (formerly comfy-kit)

- Kind: external owner folder. It owns SwarmUI/ComfyUI, models, presets and its music generator.
- Detect: `COMFY_FORGE_ROOT` (or the older `COMFY_KIT_ROOT`), project `integrations.comfy_forge` (or `comfy_kit`), `~/comfy-forge`, `~/comfy-kit`, or a declared tool root. Required markers: `TOOLS/image-stack.ps1` and `presets/presets.json`. `providers.get("comfy-kit")` still answers with this provider.
- Used by: `comfy-generate`, `texture-generate`, `sprite-generate` and `comfy-import` (images), `audio-music` (songs, when `TOOLS/music.py` is present: comfy-forge 0.8.0 or later) and `comfy-3d` (image to 3D, when `TOOLS/model3d.py` is present: comfy-forge 0.11.0 or later).
- Images delegate to the owner's `TOOLS/image-stack.ps1 generate` with output directed into the AssetForge asset. No model files, presets, nodes or SwarmUI configuration are modified. `backend=auto` uses comfy-forge's SwarmUI when it answers on its settings port; otherwise AssetForge runs that SwarmUI's launcher with `--launch_mode none --port <free port>`, passes the port to `generate -Port`, and stops the process tree after the job. Optional `generate` arguments (`-Negative`, `-InitImage`, `-Creativity`, `-Lora`, `-Transparent`, `-Tileable`, `-Upscale`) are passed only when the installed `image-stack.ps1` declares them in its `param()` block.
- Image to 3D runs the owner's `TOOLS/model3d.py generate --no-start` against the ComfyUI AssetForge reached (same rules as music) and takes the `.glb` its closing JSON line names, which must lie in the folder it was given.
- Music runs the owner's `TOOLS/music.py generate` (standard-library Python, run by AssetForge's interpreter) against a ComfyUI API, with output directed into the asset's `work/music/`. `backend=auto` (the default) uses a running ComfyUI: the recipe's `url`, else `COMFYUI_URL`, else 8188 or SwarmUI's 7820-7832 (the ports comfy-forge checks). A set `url` or `COMFYUI_URL` that does not answer is an error naming it, never a reason to use another server. When none answers, it asks comfy-forge for its interpreter (`image-stack.ps1 python`), starts that ComfyUI headless on a free local port, and stops it, process tree included, when the job ends. `backend=running` refuses to start one and exits 4; `backend=start` always starts its own.
- Tested 2026-11-14 with comfy-forge 0.8.0 and ComfyUI 0.44.0, `aio` variant on an RTX 4080 SUPER. A temporary backend was up in 18 s, and a 45 s instrumental took 2 takes in 98 s including startup. Through the running SwarmUI backend, a 40 s vocal song took 2 takes in 34 s. Provider detection rechecked 2026-12-21 with comfy-forge 0.18.4 installed; the image, music and image-to-3D adapters were last run end to end on 0.8.0.
- If the owner's default image model is unavailable, pass `--set model=<model-name>` or configure comfy-forge itself.

## img2threejs

- Kind: external skill checkout.
- Upstream: [img2threejs/img2threejs](https://github.com/img2threejs/img2threejs), Apache-2.0.
- Tested release: **v2.5.0**, revision `959fb8ee7efb1d6a3fa29c670866517c60c0814f` (2026-12-21; three commits past `6717911`, only a download-stats workflow and the npm CLI version in `package.json` — `forge/stage1_intake/probe_image.py` and `forge/stage3_build/generate_threejs_factory.py` are untouched), installed under `~/.img2threejs/releases/<commit>/img2threejs` (upstream's `npx img2threejs install` does not support Windows yet, so the folder is a clone). Proven on this revision: `img2threejs-probe` on `examples/assets/enchanted-fire-sword.png` and `img2threejs-codegen` on upstream's `reference_target_conformance_spec.json` fixture both SUCCEEDED; `providers` reports 2.5.0. At the earlier `6717911` revision (2026-12-17): 2.5.0 adds a single-image procedural entry and detail-construction guides; `probe_image.py` and `generate_threejs_factory.py` are byte-identical to 2.0.1; the 26 upstream test modules that exercise the probe or the generator ran 385 tests on Windows with failures only in `test_single_image_entry` (the new shell entry; POSIX shell and preflight paths). Upstream's whole unit suite targets Linux (`fcntl`, `termios`, symlinks without Developer Mode) and is not a Windows gate. Earlier, v2.0.1 (`0c0c49b`, 2026-11-13). The probe (`forge/stage1_intake/probe_image.py IMAGE --out JSON`) and generator (`forge/stage3_build/generate_threejs_factory.py SPEC --out TS`) keep the command lines AssetForge uses.
- Detect: `IMG2THREEJS_ROOT`, project `integrations.img2threejs`, standard skill directories, or declared roots. Required markers: `SKILL.md` and `forge/stage1_intake/probe_image.py`. The newest valid install wins, also among the per-commit releases `npx img2threejs install` keeps under `~/.img2threejs/releases`. A pointer skill without `forge/` is not accepted; one older than the installed release is reported by `doctor` as `img2threejs-notice` with its path, because an agent host that loads it reads old instructions. The version comes from the `version:` line of its `SKILL.md`. A set variable that points at the wrong folder is reported, never bypassed.
- Install: `git clone --branch v2.5.0 https://github.com/img2threejs/img2threejs` into a declared tool root, or set `IMG2THREEJS_ROOT`. Upstream's `npx img2threejs install` links the skill into every agent it finds; use it only if you want that.
- Used by: `img2threejs-probe` (technical image probe) and `img2threejs-codegen` (deterministic ObjectSculptSpec to Three.js TypeScript). A spec that fails upstream's strict-quality gate fails the job with the problem count, the first problems and upstream's next action; the BLOCKED report stays in the asset's `work` folder. Flags the installed generator does not declare (`--pass-id`, `--force`, `--blocked-report`) are not passed.
- Full reference-image reconstruction is an agent-driven upstream workflow and is **not** automated by AssetForge.

## teardown

- Kind: external skill checkout with its own npm dependencies.
- Upstream: [elvarofficial/teardown](https://github.com/elvarofficial/teardown), MIT. Built on claude-motion (MIT); its recorded samples are CC0.
- Tested revision: `a91262ac1109051e014662d42ecb0b7bc1f113b1` (package 1.0.0; upstream has no tagged release), Node 26, Playwright 1.58.2 with its Chromium 145 build, FFmpeg 9.0.2, on Windows (2026-11-13).
- Detect: `TEARDOWN_ROOT`, project `integrations.teardown`, `~/.claude/skills/teardown`, `~/.agents/skills/teardown`, or a checkout under a declared tool root. Required markers: `SKILL.md`, `paths.mjs` and `sims/build.mjs`. The checkout is available only after `npm install` (AssetForge checks `node_modules/esbuild` and `node_modules/three`); AssetForge never runs npm for it. A set variable that points at the wrong folder is reported, never bypassed.
- Install:

```bash
git clone https://github.com/elvarofficial/teardown
cd teardown
npm install
npx playwright install chromium
```

- If `npx playwright install chromium` downloads but never finishes extracting (seen twice with Playwright 1.58.2 on Node 26 on Windows), stop it, run `npx playwright install --dry-run chromium` for the folder and archive URL, extract the archive there with 7-Zip, and create empty `INSTALLATION_COMPLETE` and `DEPENDENCIES_VALIDATED` files in that folder. Do the same for `chromium-headless-shell`, which headless capture uses.
- Used by: `teardown-build` (`node sims/build.mjs <sim>` with `TEARDOWN_OUT` inside the asset) and `teardown-film` (`node sims/capture.mjs <entry> --out <file> ...`, with `FFMPEG` set to the FFmpeg AssetForge found). Every write lands in the asset; the checkout is only read.
- Evidence limits: a build proves the bundle, a film proves Chromium rendered the frames. Neither judges how the machine looks.

## Audio runtimes (`audio-speech`, `audio-sfx`, `audio-kokoro`)

- Kind: isolated Python environments that AssetForge builds and owns, one per dependency set. The model code and weights stay with their upstream projects.
- Install: `assetforge audio-setup` (all three) or `assetforge audio-setup speech|sfx|kokoro`. The command needs [uv](https://docs.astral.sh/uv/). It builds each runtime from the Python AssetForge runs on, installs PyTorch 2.9.1 from the PyTorch index (CUDA 12.8 when `nvidia-smi` works, CPU otherwise, or `--device`) and then the package set in `src/assetforge/data/audio/<runtime>.txt` (on Windows; elsewhere the top-level pins). After that it runs a smoke test. Running it again only changes what differs.
- Location: `~/.assetforge/audio` or `ASSETFORGE_AUDIO_HOME`, holding `envs/<runtime>` and the model cache `hf/`. It is not under `AppData`, because sandboxed hosts redirect writes there.
- Detect: a runtime is available only when its interpreter exists and its smoke-test marker (`assetforge-runtime.json`) was written. `doctor` reports torch, CUDA and the GPU.
- Runtimes, engines and models:

| Runtime | Engines | Models (licence) |
| --- | --- | --- |
| `speech` | `qwen3-tts`, `dia`, Whisper | Qwen3-TTS-12Hz-1.7B-VoiceDesign and -Base (Apache-2.0), Dia-1.6B-0626 (Apache-2.0), whisper-large-v3-turbo (MIT) |
| `sfx` | `moss-sfx`, CLAP | MOSS-SoundEffect-v2.0 (Apache-2.0), larger_clap_general (Apache-2.0) |
| `kokoro` | `kokoro` | Kokoro-82M (Apache-2.0) |

- Tested on 2026-11-13 on Windows 11 with Python 3.14.10, torch 2.9.1+cu128 and an RTX 4080 SUPER. Versions: qwen-tts 0.1.1, transformers 4.57.3 (speech), 4.57.1 (sfx) and 5.23.0 (kokoro); MOSS-TTS commit `934d6826b084c46a0d033402174d5f8ac4ed2519`; kokoro 0.9.4.
- MOSS-TTS moved to `6d24d68d3cb785c9ce8b627e18e1ae83c162c7f0` on 2026-12-17: the one commit after the old pin changes README branding and the `authors` string in both `pyproject.toml` files, no code. `assetforge audio-setup sfx` reinstalled only that package (41 s, smoke test passed, `direct_url.json` names the new commit), and a real `audio-sfx` run ("a wooden door creaks open slowly in a quiet room", 3 s, 2 takes, seed 7) SUCCEEDED in 61 s on the RTX 4080 SUPER with every `AUDIO-*` check and `AUDIO-CLAP` PASS.
- Held on purpose (2026-12-17; `upstreams.json` `hold`, `docs/UPSTREAM-EVALUATIONS.md`): torch and torchaudio stay 2.9.1 because torchaudio ends at 2.11.1 while torch is at 2.16.0 (Windows Python 3.14 wheels only for CUDA 13.2, 572 MB each), and qwen-tts, descript-audiotools, moss-soundeffect-v2 and the worker's resampler import torchaudio. transformers stays per runtime because upstream pins it exactly: qwen-tts 0.1.1 needs 4.57.3, moss-soundeffect-v2 needs 4.57.1 with diffusers 0.37.1, and Kimodo `e1c219c` needs 5.1.0; Kokoro's 5.23.0 is AssetForge's own pin, held because 5.25 turns Hub kernel loading on by default in `from_pretrained`.
- How it runs: each job starts `<runtime python> -I audio_worker.py request.json` and reads back `result.json`. The worker loads each model once per job and writes only into the asset's `work/` folder. `ASSETFORGE_AUDIO_WORKER` swaps in another script that speaks the same protocol.
- Upstream quirks handled in the worker:
  - MOSS's `torch.compile` and CUDA-graph calls run eagerly on Python 3.14.
  - MOSS's DiT is stored in bf16.
  - MOSS's `seed` is passed through.
  - Whisper input is resampled to 16 kHz.
  - huggingface_hub's first-download symlink race on Windows is settled before any download.
  - Kokoro's spaCy model ships in the runtime, so it never installs itself into another Python.

## Kimodo motion runtime (`kimodo`)

- Kind: isolated Python environment that AssetForge builds and owns, like the audio runtimes. Kimodo's code and weights stay with NVIDIA; nothing is vendored.
- Install: `assetforge motion-setup kimodo`. It needs [uv](https://docs.astral.sh/uv/), creates the runtime with a pinned Python 3.12 (uv downloads that interpreter if the machine allows managed downloads; the create step opts in for this runtime only), installs PyTorch 2.9.1 (CUDA 12.8 when `nvidia-smi` works, CPU otherwise, or `--device`), then Kimodo from the pinned git commit `e1c219c` (Kimodo is not on PyPI), and smoke-tests `kimodo_gen --help` plus a torch import. Running it again only changes what differs. No model weights download at setup time.
- Location: `~/.assetforge/motion` or `ASSETFORGE_MOTION_HOME`, holding `envs/kimodo`, the model cache `hf/`, and the optional text-encoder drop-in folder `text-encoders/`. `ASSETFORGE_KIMODO_HOME` (or `KIMODO_HOME`) instead selects a venv you built yourself; it is used as found, with no smoke-marker requirement.
- Detect: two separate facts. The runtime is available only when its interpreter exists and its smoke-test marker was written. Generation additionally needs a text-encoder route: both public LLM2Vec checkpoints ship an `adapter_config.json` naming `meta-llama/Meta-Llama-3-8B-Instruct` as base, and transformers resolves that gated repo's config when loading either folder (found by reading the loader and by real failed runs, 2026-12-06). Either route works: (a) Hugging Face access to that repo — `HF_TOKEN`/`HUGGING_FACE_HUB_TOKEN` set, an `hf auth login` token file, or its weights already cached; presence is reported, the token value is never read into a report — or (b) a complete drop-in folder (below). `doctor` names whichever fact is missing.
- The drop-in folder: `~/.assetforge/motion/text-encoders/` (or `$TEXT_ENCODERS_DIR`) holding the two public adapters at `<root>/McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp/` and `<root>/McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp-supervised/` plus a local copy of the Llama weights at `<root>/meta-llama/Meta-Llama-3-8B-Instruct/`, with both adapters' `adapter_config.json` `base_model_name_or_path` pointed at that local weights folder (both checkpoints on HF ship an adapter config naming the gated repo; transformers resolves it when loading either folder, and the adapters are delta weights on the Llama base, not full checkpoints). Complete means both adapter configs point at a folder holding config plus weights; AssetForge sets `TEXT_ENCODERS_DIR` itself when it finds one. No account or token is needed at generation time for this route, and nothing else is downloaded for the encoder — but filling the Llama folder takes a local copy of the weights once: the gated repo with access granted, or a public mirror snapshot of the same weights (the 2026-12-06 proof used `NousResearch/Meta-Llama-3-8B-Instruct` at sha `53346005fb0ef11d3b6a83b12c895cca40156b6c`, downloaded unauthenticated; the snapshot's Llama 3 license terms still apply to the weights).
- Models (licence): Kimodo-SOMA-RP-v1.2 (default) and Kimodo-SOMA-SEED-v1.1 — NVIDIA Open Model License, ready for commercial use. The SMPL-X variant (NVIDIA R&D Model License, gated MPI body-model download) and the G1 robot variant are deliberately not offered. Code: Apache-2.0 (Kimodo, SOMA-X).
- How it runs: `motion-generate` runs `<runtime python> -m kimodo.scripts.generate <prompt> --model ... --duration ... --num_samples ... --output <stem> --bvh` under the same one-GPU lock as the audio workers, with `HF_HOME` pointed at the motion cache, `TEXT_ENCODER_MODE=local` always (Kimodo's auto mode probes a remote encoder service first), `TEXT_ENCODERS_DIR` set when a complete drop-in folder exists, and `TEXT_ENCODER_DEVICE` from the recipe (`cpu` by default: under 3 GB VRAM instead of ~17 GB). Outputs land in the asset's `work/motion/` folder as NPZ (posed joints, rotations, foot contacts) and BVH on the SOMA 77-joint skeleton; retarget the BVH onto your armature in Blender (blender-skills `blender-animation`) before engine use.
- First generation downloads the Kimodo weights and the 8B text encoder into `hf/` (tens of GB across both), so the first run is a download, not a generation.
- Tested on 2026-12-06 on Windows 11: `motion-setup kimodo` exit 0 — managed Python 3.12, torch 2.9.1+cu128, CUDA true on an RTX 4080 SUPER, runtime 4.9 GB on disk, `kimodo_gen --help` smoke passed. A real generation then ran end to end through the recipe (route b): `motion-generate` with prompt "a person walks forward and sits down", duration 3, seed 7, exited 0 in 37 s and recorded `motion.npz` (620,066 B; 90 frames × 77 joints, all finite; root travels 1.39 m and hip height drops 1.00→0.58 m) and `motion.bvh` (214,637 B; 77 joints, 90 frames at 30 fps). The drop-in folder was filled from the public `NousResearch/Meta-Llama-3-8B-Instruct` snapshot (sha `53346005fb0ef11d3b6a83b12c895cca40156b6c`, unauthenticated; the snapshot's Llama 3 license still applies to the weights). Two failed runs before that established the mechanism above (transformers resolving the gated repo via either adapter config, and the adapters needing the actual Llama weights as base). Recipe-level behaviour (argv, environment, NPZ/BVH recording, `MOTION-001`) is also proven by `tests/test_motion.py` against a stub runtime.

## Godot

- Kind: external application, headless.
- Detect: `GODOT_EXE`, `GODOT`, `GODOT4`, `PATH` (`godot`, `godot4`), the winget package folder, `%LOCALAPPDATA%\Programs\Godot`, `%ProgramFiles%\Godot`, the Steam `Godot Engine` folder, and `godot*/Godot*.exe` under a declared tool root. On Windows the console build is preferred because it prints to the terminal.
- The probe runs `--version` and requires a version number in the output.
- Used by: `assetforge engine-check FILE.glb`. It writes a throwaway project to the temporary folder, copies the GLB in, runs `godot --headless --path PROJECT --import`, then a second headless run loads and instantiates the imported scene and prints the node classes it holds. The project is deleted afterwards.
- Evidence: import and load. Rendering, materials on screen and animation playback are not tested and the report says so.
- Navigation (`godot.navmesh`, in the `navmesh-check` recipe): a throwaway project imports the level GLB, `NavigationServer3D.parse_source_geometry_data` reads its meshes and static colliders and `bake_from_source_geometry_data` bakes with Recast; the script writes the polygons and source triangles to JSON and AssetForge measures area, islands, coverage and spawn points. With `save_navmesh=true` the `NavigationMesh` is saved as `.tres` and a second Godot run reloads it. No addon is needed (Godot 4.3+).
- Physics (`godot.physics`, in the `physics-check` and `mesh-collision` recipes): a second throwaway project sets `physics/3d/physics_engine="Jolt Physics"` (built into Godot 4.4 and later), imports the GLB and drops it on a floor with a fixed 60 Hz tick. `PHYS-ENGINE` passes only when `JoltPhysicsServer3D` is registered, which Godot does only when Jolt is the running engine. Collision is the asset's own `-colonly`/`-convcolonly` nodes, else one convex hull per mesh.
- Godot is MIT software and remains independently installed.
- Live control: `godot-mcp` (`npx -y @coding-solo/godot-mcp@0.1.1`) with `GODOT_PATH` set to the Godot executable. `assetforge engines --engine godot --print-config` prints the snippet for every agent host.

## Unreal Engine 5

- Kind: external application, headless through `UnrealEditor-Cmd.exe`.
- Detect: `UNREAL_ENGINE_ROOT` (the engine folder, or any file inside it: `Engine/Build/Build.version` marks the root), `UE_ROOT`, `%ProgramFiles%\Epic Games\UE_*`, the Epic Games Launcher's `LauncherInstalled.dat` and `*.item` manifests, and `UE_*/Engine/Build/Build.version` under a declared tool root. Version and facts are read from `Engine/Build/Build.version` and the plugin files; the editor is never launched for detection.
- `details` carries `editor_cmd`, `editor`, `branch`, `changelist`, and the plugin facts: `mcp.installed` (`Experimental/ModelContextProtocol/ModelContextProtocol.uplugin`), `mcp.toolsets` (`Experimental/Toolsets/AllToolsets`), `mcp.endpoint` (`http://127.0.0.1:8000/mcp`), `mcp.live` (is something listening on 127.0.0.1:8000 right now), `assistant` (`AIAssistant`: the Unreal Assistant panel), `python` (`PythonScriptPlugin`) and `interchange` (glTF import).
- Used by: `assetforge engine-check FILE.glb --engine unreal`. It writes a throwaway project (minimal `.uproject` with PythonScriptPlugin and EditorScriptingUtilities) to the temporary folder, copies the GLB in, runs `UnrealEditor-Cmd <project>.uproject -run=pythonscript -script=import_check.py -unattended -nosplash -nullrhi -nosound -nop4 -nosourcecontrol -stdout -FullStdOutLogOutput`, and the script imports the GLB through Interchange with `AssetImportTask` (`/Game/AFCheck`), saves the assets and prints `AF_RESULT {json}`. The report names the imported classes (StaticMesh, MaterialInstanceConstant, SkeletalMesh, AnimSequence…) and the saved `.uasset` files; the project is deleted afterwards and the source is never modified.
- Evidence (2026-12-14): Unreal 5.9.0 (changelist 61469031, `++UE5+Release-5.9`, `<UE_5.9 root>`): `engine-check examples/assets/triangle.glb --engine unreal --json` PASS in 10 s — classes `MaterialInstanceConstant`, `StaticMesh`; saved `Content/AFCheck/asset/Materials/Mat.uasset` and `Content/AFCheck/asset/StaticMeshes/asset.uasset`; `engine_errors` empty. A garbage `.glb` returns FAIL (exit 5). Rendering, materials on screen, animation playback and physics are not tested and the report says so.
- Live control: Unreal 5.9's built-in **Unreal MCP** (Experimental): the `ModelContextProtocol` plugin embeds an MCP server in the editor on `http://127.0.0.1:8000/mcp` (streamable HTTP or SSE; loopback only, no authentication), auto-started with the editor (`Auto Start Server` on by default; console `ModelContextProtocol.StartServer [port]`, flags `-ModelContextProtocolStartServer`, `-ModelContextProtocolPort=N`). Tools come from the `Toolset Registry` (`AllToolsets` loads every default toolset: actors, Blueprints, Widget Blueprints, materials, MetaSounds, PCG, Niagara, Sequencer, Slate inspection, profiling, automation tests). `ModelContextProtocol.GenerateClientConfig <ClaudeCode|Cursor|VSCode|Gemini|Codex|All>` writes a client config into the project root (installed builds) or engine root (source builds); the Codex TOML file is write-once. The **Unreal Assistant** panel runs Claude Code, Codex, Cursor, OpenCode or a custom Agent Client Protocol (ACP) agent inside the editor and connects it without a config file (one editor at a time). `assetforge engines --engine unreal --print-config` prints the entry for every agent host.
- Unreal is proprietary software and remains independently installed; AssetForge only reads its install folder and runs `UnrealEditor-Cmd` in a temporary project.

## Unity 6

- Kind: external application (detected; never launched by AssetForge).
- Detect: `UNITY_EXE` (a decision: a wrong path is reported, not bypassed), `%ProgramFiles%\Unity\Hub\Editor\*\Editor\Unity.exe`, `%ProgramFiles%\Unity*\Editor\Unity.exe`, `%ProgramFiles%\Unity\Editor\Unity.exe`, and `*/Editor/Unity.exe` under a declared tool root; newest release first. The version is the release in the folder path (`6000.6.8f1`); a Unity.exe whose path carries no release is reported unavailable with the reason.
- `details` carries `root` (the `Editor` folder) and `mcp`: `cli` (is `unity-mcp-cli` on PATH), `project_server` / `project_config` (when the AssetForge project folder is a Unity project that installed Unity-MCP: `Library/mcp-server/win-x64/gamedev-mcp-server.exe` and `UserSettings/AI-Game-Developer-Config.json`), and the install command.
- Used by: `export --target unity` (GLB package with glTFast/UnityGLTF import steps in `IMPORT.md`). `engine-check` does **not** launch Unity: batchmode needs an activated Unity license and none was available on the install machine (`-batchmode -createProject` exited 198, "No valid Unity Editor license found"), so no Unity import check is claimed. No provider claims it.
- Live control: Unity-MCP 2.1.1 (IvanMurzak/Unity-MCP), installed per project: `npx -y unity-mcp-cli@2.1.1 install-plugin <project> --plugin-version 2.1.1`, open the project in Unity once (the package downloads the server into `Library/mcp-server/win-x64/`), then Window > AI Game Dev: Connection Custom, Transport stdio. The server is registered with `command=<project>\Library\mcp-server\win-x64\gamedev-mcp-server.exe`, `args=[port=<unity_port>, plugin-timeout=<ms>, client-transport=stdio, authorization=none]`; the port comes from the project's `UserSettings/AI-Game-Developer-Config.json`. The bundle's `engine-unity` profile carries the same route. `assetforge engines --engine unity --print-config` prints the snippet for every agent host.
- Pin moved 1.11.1 -> 2.1.0 on 2026-12-17 and 2.1.0 -> 2.1.1 on 2026-12-21. The CLI changes between 1.11.1 and 2.1.0 (`test` exits 6 when no test ran, `exec`/`compile` call `csharp-exec`, Node.js 22.14 or later) leave `install-plugin <path> --plugin-version <v>` as it was, and upstream keeps the `Library/mcp-server/<rid>/gamedev-mcp-server` path with `port=` and `client-transport=stdio`. Proven here without a Unity licence: `npx -y unity-mcp-cli@2.1.1 --version` printed `2.1.1` and `npx -y unity-mcp-cli@2.1.1 install-plugin <scratch project> --plugin-version 2.1.1` exit 0 added `com.ivanmurzak.unity.mcp` 2.1.1 and the OpenUPM scoped registry to `Packages/manifest.json` (the package is published on OpenUPM). The editor side (server download on first load, a live tool call) is not run.
- Unity is proprietary software and remains independently installed.

## Engine MCP routes (`assetforge engines`)

`assetforge engines [--engine unreal|unity|godot] [--print-config] [--json]` reports the installed engines and how each one's live MCP is turned on: `unreal-mcp` (built-in Unreal MCP, HTTP `http://127.0.0.1:8000/mcp`, with the ACP note), `unity-mcp` (per project, stdio) and `godot-mcp` (npx, stdio, needs `GODOT_PATH`). Read-only: it never writes another tool's config, registers nothing and starts no editor server. `--print-config` prints the same server as `mcpServers` JSON (Claude Code, Antigravity, Kimi, generic), Codex/Grok TOML, a Claude Code CLI command and Hermes YAML — one copy per agent host when that engine is in use. `brief` carries a compact `engines` list; the MCP server exposes the same report as the `engines` tool.

## GIMP 3 (gimp-mcp plug-in)

- Kind: external application, driven through its own plug-in server.
- Detect: `GIMP_EXE`, `PATH` (`gimp-3.2.exe`, `gimp-3.exe`, `gimp.exe`), `%LOCALAPPDATA%\Programs\GIMP 3\bin`, `%ProgramFiles%\GIMP 3\bin`, `%ProgramFiles%\GIMP 3\GIMP 3\bin`. The probe runs `gimp-console-<version>.exe --version` (the same binary without a window) and requires `3.2` or newer. The plug-in is looked for in every `%APPDATA%\GIMP\3.x` folder (newest first, the one that has `plug-ins/gimp-mcp-plugin/gimp-mcp-plugin.py` wins).
- Used by: `gimp-cutout` and `gimp-text`. The plug-in listens on `127.0.0.1:9877` by default; `GIMP_MCP_PORT` and `gimp-mcp.json` in the config folder change it, and `GIMP_MCP_TIMEOUT` (seconds, default 300) bounds each command.
- **GIMP does not need to be open.** When nothing answers on the port, the job starts `gimp-console-<version>.exe` (found beside the GUI binary) with `--no-interface --new-instance` and the batch command `(plug-in-mcp-server RUN-NONINTERACTIVE)`: no window, no splash and no dialog to answer. It waits up to `GIMP_MCP_START_TIMEOUT` seconds (default 120) for the server, and when the job ends, failed or not, it ends that GIMP together with its plug-in processes. Every image the job opened is closed unsaved first. A GIMP that is already open with its server started is used as it is and left open. Set `ASSETFORGE_GIMP_AUTOSTART=0` to require a GIMP you started yourself. Measured: a headless cut-out job takes about 12 s, most of it GIMP's start-up.
- `gimp-cutout` uses GIMP's contiguous (fuzzy) select from the border, grows and feathers the edge, clears it and exports PNG with alpha. `gimp-text` adds a text layer (any installed font), optionally with a drop shadow, and exports. Both keep the source size and close only the image they opened.
### gimp-mcp for AI chats: `assetforge gimp-mcp`

Register this command as the gimp-mcp MCP server instead of gimp-mcp's own server:

```text
<python with AssetForge> -m assetforge gimp-mcp [--root <gimp-mcp checkout>]
```

It runs gimp-mcp's own server on stdin/stdout, so the chat gets all of gimp-mcp's tools (86 in 0.8.0; 0.9.0 adds version-mismatch warnings to every tool; 0.10.0-0.12.0 fix tool behaviour, see the GIMP evidence below), and it puts a GIMP behind it:

- A GIMP that is already open with its server running is used and left open.
- Otherwise a headless GIMP is started the same way the recipes start one (console build, no window, no dialog). It lives exactly as long as the server. A Windows job object ends it, with its plug-in processes, even when the chat closes or the launcher is killed.
- The server comes from `--root` or `GIMP_MCP_ROOT` (a checkout, run with `uv run`). Without either, it comes from the published `gimp-mcp-plugin` package at the installed plug-in's version, because the server and the plug-in must match. A checkout whose version differs from the installed plug-in is reported on stderr with the `install-plugin` command.
- If no headless GIMP can be started, the server starts anyway, and gimp-mcp's tools report GIMP as unreachable.
- Only the server writes to stdout. AssetForge's own messages go to stderr.

Measured on GIMP 3.2.6 with gimp-mcp 0.8.0, from a cold start: the MCP handshake and tool list took 7 s, `get_gimp_info` and `list_images` answered, and no GIMP process or open port was left after the client disconnected. Measured 2026-12-21 with the `.tools/gimp-mcp` checkout updated to v0.12.0 and the plug-in reinstalled from it (GIMP 3.2.6): the server reported version 0.12.0 and listed 86 tools, `get_gimp_info` answered with `mcp_plugin_version` 0.12.0, stderr held no version-mismatch warning, and the headless GIMP it started ended with the session.

- Install the plug-in with `uvx gimp-mcp-plugin@latest install-plugin`, then restart GIMP. After a GIMP minor upgrade the plug-ins folder moves; re-run the command.
- `providers` and `doctor` report the installed plug-in's own `PLUGIN_VERSION` as `details.plugin_version`, read from the file without importing it (`null` for plug-ins older than the constant). The gimp-mcp MCP server and plug-in must run the same version; AssetForge talks to the plug-in directly and does not use that server.
- Evidence: both recipes ran against GIMP 3.2.6 on Windows with the gimp-mcp 0.6.0 plug-in, and again on 2026-12-03 with plug-in 0.8.0; the cut-out edge and the text pixels were checked from the exported PNG. The commands AssetForge sends (`check_server`, `open_image`, `list_images`, `export_image`, `close_image`, `call_api`, `add_text`, `apply_drop_shadow`) are unchanged in 0.8.0. The installed plug-in was updated to 0.9.0 on 2026-12-05 (`uvx gimp-mcp-plugin@latest install-plugin`, replacing 0.8.0): 0.8.1 keeps transparency on PNG/WebP/TIFF exports instead of flattening them, and 0.9.0 adds version-mismatch warnings on the MCP server side; AssetForge's plug-in protocol calls are unchanged, and its GIMP tests pass with 0.9.0 installed.
- Tested plug-in: **0.12.0** (installed 2026-12-17 with `uvx gimp-mcp-plugin@0.12.0 install-plugin`, replacing 0.9.0). What changed for the calls AssetForge sends: 0.10.0 range-checks numbers before touching the image; 0.11.0 makes `add_text` fail (and remove its layer) when GIMP refuses the position, drops its extra colour call (the text takes the foreground colour `add_text` sets) and fixes `apply_drop_shadow` inside a selection; 0.12.0 multiplies the shadow opacity by the colour's alpha. AssetForge passes no shadow colour (GIMP's opaque default), so its output is unchanged. Proven: `test_gimp` 29 OK including the live cut-out and text test on a headless GIMP 3.2.6, plus a live `gimp.text(..., shadow=True)` run whose PNG holds the white text and a darkened shadow; `providers` reports `plugin_version` 0.12.0. The `.tools/gimp-mcp` checkout used as `--root` was updated from 0.9.0 to v0.12.0 on 2026-12-21 and the plug-in reinstalled from it, so the server and the plug-in match (no version-mismatch warning).
- GIMP is GPL software and remains independently installed and maintained.

## Material Maker (`material-maker`)

- Kind: GUI application with a command-line exporter. Version 1.8 is pinned (MIT, built on Godot 4).
- Detect: `MATERIAL_MAKER_EXE`, then `.tools/material-maker-*/*/material_maker.exe` in this checkout, then `%ProgramFiles%` and `%LOCALAPPDATA%\Programs`. A set variable is a decision: a wrong path makes it unavailable.
- Install: `assetforge material-maker-setup` downloads the official 1.8 Windows zip from GitHub, checks its SHA-256, unpacks it into `.tools/material-maker-1.8` and writes the export fix. `--archive ZIP` uses a zip you already have; `--list` changes nothing.
- The export fix: Material Maker 1.8's `--export-material` crashes (access violation) on every renderer because it compiles a shader before its rendering device exists ([issue 1506](https://github.com/RodZill4/material-maker/issues/1506)). AssetForge places `override.cfg` and `mm_wait_device.gd` beside the executable: an autoload that waits for the device. With it the export runs in about 5 seconds (the first run on a PC compiles shaders and takes about a minute). AssetForge writes these two files only into its own `.tools` install; an install elsewhere is reported unavailable until they are there.
- A window opens for the few seconds of the export: Material Maker renders on the GPU and has no headless mode. Maps are 2048 px (the exporter ignores `--size`); `size=` scales the PNG maps down.
- Export names (`target=`): `godot` (Godot 4 Standard), `godot-orm`, `unity`, `unity-urp`, `unity-hdrp`, `unreal` (UE5), `unreal4`, `blender`, `gltf`. They are read from the install's `nodes/material.mmg`, so an export the install does not offer is refused before it runs.
- Used by: `texture-procedural`.

## FFmpeg

- Kind: command-line tool. Detect: `FFMPEG_EXE`, `FFMPEG`, `PATH`, the winget links and package folders, `%ProgramFiles%\ffmpeg\bin`.
- Used by: every `audio-*` recipe, `audio-music` included (trim, gain, resample, encode; `loudnorm`, `volumedetect` and `silencedetect` for the measurements; `ffprobe` for format facts) and `teardown-film` (video encoding).
- Also useful to an agent: a preview or turntable video from rendered frames.

## ImageMagick

- Kind: command-line tool. Detect: `MAGICK_EXE`, `MAGICK`, `PATH` (`magick`), `%ProgramFiles%\ImageMagick-*`.
- Used by: `image-prep --set format=dds` (DXT1/DXT5, mipmaps). Pillow handles every other image step.
- What it is for: formats Pillow does not write (DDS, EXR), contact sheets with `magick montage`, and one-line batch conversion. The Windows `convert.exe` in System32 is a disk tool, not ImageMagick; only `magick` is accepted.

## VRM Add-on for Blender (`blender-vrm-addon`)

- Detect: read-only scan of Blender's addon/extension folders for the
  saturday06 `io_scene_vrm` package or a Blender extension package under
  `extensions/user_default` whose `bl_info` names VRM (the VRM extension's
  manifest id is `vrm`; version from its `blender_manifest.toml`, nothing
  imported), or `BLENDER_VRM_ADDON_DIR` as a decision (the addon folder or
  a folder containing it).
- Installed 2026-12-21: VRM Add-on **4.10.6** (`VRM_Addon_for_Blender-Extension-4_10_6.zip`,
  MIT / GPL-3.0-or-later) with `blender --command extension install-file <zip> --repo user_default --enable`;
  `providers` reports `blender-vrm-addon` available at 4.10.6.
- Used by: nothing directly. Detection tells you whether headless Blender
  can import `.vrm` characters (VRoid Studio exports) through the addon;
  `mesh-lattice` with `anchor=bones` recognises VRM humanoid bone names
  with or without it, and `mesh-jiggle` drivers match `chest`/`hair`…
  VRM names too. AssetForge never installs or enables the addon.

## Update watch

`upstreams.json` at the repository root lists every external dependency AssetForge pins or documents as tested: kind (`git-clone`, `github-release`, `github-commit`, `pypi`, `npm`, `manual`), source, the `tested` version and `adopt` (the file where the pin lives). The Ultimate AI Starter Bundle's `upstream_watch.py` reads it, compares `tested` with upstream and drops a lesson in `lesson-inbox/` for each one that moved. It ships in the release archive so a user's agent can read it too.

- Whoever changes a pin changes `tested` in the same commit. `tests/test_upstreams_manifest.py` fails when a `==` pin in `pyproject.toml`, `src/assetforge/data/audio/*.txt` or a `package.json` disagrees with its entry.
- A new external dependency gets an entry in the same change that adds it.
- A pin that is only a lower bound says so (`"range": true`, or "range pin" in the note): newer upstream releases satisfy it.
- `hold` records a deliberate stay: one sentence with the reason and what would lift it, plus a dated row in `docs/UPSTREAM-EVALUATIONS.md`. Remove it when the pin moves.
- Adopting: read upstream's changelog between the two versions, move the pin everywhere it is stated, run the tests that exercise that provider for real, then set `tested`.

## Adding a provider

A provider needs:

- a unique id and title;
- capabilities and required dependencies;
- supported platforms;
- an availability result with a reason;
- structured argument-list execution with timeout and output verification;
- truthful `NOT_TESTED` when its real integration has not run.

Do not make the core import a provider's runtime dependencies.
