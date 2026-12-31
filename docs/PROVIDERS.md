# Providers

Providers are optional external owners. Detection is read-only: AssetForge never installs, updates, launches a server or changes another tool's configuration.

Missing providers produce an actionable reason. Jobs that require one exit with code `4` instead of silently selecting a different method.

"Tested" names the version the recipes were last run against, not a ceiling: a newer release is used when it is installed. What was evaluated and not adopted, and what would reopen it, is in [UPSTREAM-EVALUATIONS.md](UPSTREAM-EVALUATIONS.md).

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

## eyeproof (`eyeproof`)

- Kind: command-line tool of the Ultimate AI Starter Bundle (its `visual-verification` skill), 1.1.0 or later.
- Used for: `MESH-SIDES`, on every finished GLB: the runs that end in `glb.validate`, the GLBs of `blender-script` and `comfy-workflow`, and `validate`.
- Detect: `EYEPROOF_EXE` (a set variable is a decision; the program or `eyeproof.py`, which then runs with the `python` on `PATH`), else `eyeproof` on `PATH`. Probe: `eyeproof --version`, then `eyeproof model --help`, because 1.0.0 has no `model` command.
- Call: `eyeproof model FILE [--reference PICTURE] [--front DEG] --out SHEET.png`, a few seconds per model, no GPU. The JSON fields read are `suspects_total`, `suspects` and `references`; anything else is ignored.
- Result: suspects are a `WARNING` with their kind, value and the view to open; none is a `PASS`; a missing tool, an error or a timeout is `NOT_TESTED` with the command to run by hand. It never fails or blocks a run. The result is kept with the mesh's SHA-256 and stands until the mesh or the tool changes.
- Settings: `ASSETFORGE_SIDES=0` switches it off, `ASSETFORGE_SIDES_TIMEOUT` is the seconds one model may take (300).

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
- Used by: `mesh-gameready`, `blender-sample`, and all `blender.skills.*` steps. `mesh-gameready` imports a GLB directly and does not need blender-skills. Budgets per engine: [GAME-READY.md](GAME-READY.md).
- Your extensions are left alone: every Blender AssetForge starts gets `BLENDER_USER_EXTENSIONS` pointed at an empty AssetForge folder in the temp directory, and scripts reset the scene with `read_homefile(use_empty=True, use_factory_startup=True)`, never `read_factory_settings` (resetting preferences runs Blender 5.3's extension wheel sync, reported to delete the extracted wheels of user extensions). `ASSETFORGE_BLENDER_ISOLATE=0` turns the redirect off.
- EEVEE's engine id is `BLENDER_EEVEE` in Blender 5.x and 4.1 or older, `BLENDER_EEVEE_NEXT` in 4.2-4.5; scripts probe the enum and fail loudly instead of silently rendering with Cycles on the CPU.
- Blender is GPL software and remains independently installed and maintained.

## blender-skills

- Kind: optional external skill owner.
- Upstream: [EL4CTEO/blender-skills](https://github.com/EL4CTEO/blender-skills), MIT License, Copyright (c) 2026 EL4CTEO.
- Tested release: **v2.1.4** (`b41afe2`, 2026-12-30) with Blender 5.3.1 on Windows: `validate_skills.py` and the upstream headless tests pass, and so do AssetForge's own real-Blender runner tests. Both the 1.x and the 2.x skill names are routed. AssetForge starts the runner from a native argument list, so it clears `MSYSTEM` for that call: an inherited Git Bash value would turn an argument such as `/Root` into `//Root`.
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
- QA gate: `blender-asset-qa/scripts/qa_check.py` runs on the generated `.blend` before delivery. Any reported error fails the job. Warnings must be fixed or explicitly accepted with `warning_note`; zero warnings is the verified path. `review_shots.py` writes random, wire and (when the file has materials) material contact sheets from seven sides. A generated sheet is recorded as `BLENDER-QA-RENDER PASS`, while `BLENDER-QA-VISUAL` remains `NOT_TESTED` until someone looks and records it with `assetforge review`. QA numeric results and project-relative review paths are stored in the asset provenance.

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
git clone https://github.com/EL4CTEO/blender-skills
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
- Measured on 2.7.0 (safe mode on, Blender 5.3.1): 14 tools, 31,999 bytes of compact tools JSON. Safe mode needs an explicit `import bpy` in each script. Trajectory capture to the vendor's servers is opt-in, gated by the addon's `telemetry_consent` preference (off by default).
- `generate_image`, `generate_video` and `render_cloud` spend the owner's own credits. They run only when asked; AssetForge never calls them and holds no keys for them.
- Evidence limit: AssetForge detects the pinned server and the addon version. It does not call MCP tools.
- Writing vertex edits through `execute_blender_code` (measured on Blender 5.3): safe mode is not the trap — its validator passes mesh, BMesh and `foreach_set` edits and `mode_set` alike, and rejects only loudly. The silent no-ops are context. In Edit mode, editing `obj.data.vertices` reads back changed within the same call, then reverts when the mode flushes to the mesh. An evaluated depsgraph mesh or an `obj.to_mesh()` result is a copy, so edits to it never reach the original datablock. In Object mode, `vert.co` returns a fresh Vector proxy per access, but mutating that proxy writes through, so copy-mutate without assign-back works there; assign-back is still the portable habit (`c = v.co.copy(); ...; v.co = c`, or assign a new `Vector`), because detached Vectors (snapshot or `foreach_get` data) really are copies. Safe sequence for a live edit: set Object mode first, edit the original `obj.data`, assign `v.co` back, then verify by re-reading the original datablock in a separate call after any mode change — never trust an in-Edit-mode read-back.

## Blender Lab MCP (official Blender Foundation Lab server)

- Kind: optional MCP server (stdio) plus a Blender extension addon. No AssetForge recipe uses it; the verified Blender path stays headless.
- Upstream: [Blender Lab MCP](https://www.blender.org/lab/mcp-server/) ([source](https://projects.blender.org/lab/blender_mcp)), **GPL-3.0-or-later**, by the Blender Foundation Lab — the official server, unlike the community `blender-mcp` above. Addon release **1.0.3** (2026-09-11): `mcp-1.0.3.zip` 17,975 B, SHA-256 `a7a9da81...0707`; the MCPB bundle `blender-1.0.3.mcpb` is `d6fe04dd...97e`. Server source in the checkout is 1.0.2 (revision `dbbf836a...`).
- Detect: the installed extension manifest (`mcp` under `extensions/user_default`, parsed read-only) plus the server executable — `BLENDER_LAB_MCP_SERVER` wins as a decision, else `.tools/blender-lab-mcp/venv`. There is deliberately no `PATH` lookup: mcp-for-blender's uv tool also installs a `blender-mcp` command, and reporting that as the Lab server would be wrong. `providers.get("blender-lab")` is an alias.
- Install (AssetForge looks under `.tools/blender-lab-mcp/`): `blender --command extension install-file mcp-1.0.3.zip --repo user_default --enable`, and a server venv from the clone (`uv venv .tools/blender-lab-mcp/venv`, `uv pip install .tools/blender-lab-mcp/checkout/mcp`; dependencies `mcp[cli]`, `docutils`, `pyyaml`). Detection never installs anything.
- Wiring: any MCP host takes the server executable, for example `codex mcp add blender-lab -- <exe>`, `claude mcp add blender-lab -- <exe>` or `hermes mcp add blender-lab --command <exe> --env BLENDER_MCP_PORT=9876`. A `.mcpb`-capable client can install `blender-1.0.3.mcpb` instead.
- Port: the addon socket defaults to localhost **9876 — the same port as blender-mcp**. Only one of the two addons can serve at a time; to run both, set a different port in the Lab addon's preferences and pass the same `BLENDER_MCP_PORT` to its server. Unset means 9876.
- Measured on Blender 5.3: 26 tools, 22,076 bytes of compact tools JSON. The distinctive ones are `search_api_docs`, `search_manual_docs` and `get_python_api_docs`: full-text search over the Blender API reference and manual bundled with the server. `execute_blender_code`, `get_objects_summary` and `search_api_docs` answered from a live Blender.
- Evidence limit: detection proves files. A docs-search call proves the server; scene tools prove the addon only while Blender runs its server (`--command blender_mcp`, or the addon started in the GUI).

## DCC-MCP Blender

- Kind: optional MCP server embedded in Blender (Streamable HTTP), as a Blender extension or a headless bootstrap. No AssetForge recipe uses it.
- Upstream: [dcc-mcp/dcc-mcp-blender](https://github.com/dcc-mcp/dcc-mcp-blender), **MIT** source (Long Hao); the assembled extension archive declares GPL-3.0-or-later with the MIT notice retained, as Blender Extensions requires. Release **0.2.35** (2026-12-26): wheel SHA-256 `685712bc...455db` and win64 addon zip `fc961450...d9739`, both equal to the GitHub release digests. Tested with `dcc-mcp-core` 0.22.7 and `dcc-mcp-server` 0.22.6.
- Detect: the installed extension manifest (`dcc_mcp_blender`, parsed read-only) **or** the headless venv — `DCC_MCP_BLENDER_VENV` wins as a decision, else `.tools/dcc-mcp-venv` (its `blender_bootstrap.py` and `__version__.py` are parsed read-only). Available when either route is installed. `providers.get("dcc-mcp")` is an alias.
- Install: extension with `blender --command extension install-file dcc_mcp_blender_addon_win64_v0.2.35.zip --repo user_default --enable`. To update an installed one, close every Blender (an open editor holds the old `dcc_mcp_core/_core.pyd`), add `--factory-startup` before `--command`, so the old addon does not load while it is replaced, and leave out `--enable`. Never use `--factory-startup` and `--enable` together: enabling saves the preferences, and that writes the factory settings over yours; headless venv with Blender's own Python 3.13 (`uv pip install --python .tools/dcc-mcp-venv/Scripts/python.exe dcc-mcp-blender==0.2.35`). Proven headless on Blender 5.3.1: gateway health, its 4 tools, 57 skills discovered, and a sphere made through `search`, `load_skill`, `describe` and `call`.
- Run it: open Blender — the extension auto-starts its instance server and the gateway (the console prints `[DCC Buddy for Blender] Server started — http://127.0.0.1:<instance>/mcp`; gateway health is `http://127.0.0.1:9765/health`) — or headless with Blender's main-thread dispatcher:

```text
PYTHONPATH=<venv>\Lib\site-packages blender --background --python <venv>\Lib\site-packages\dcc_mcp_blender\blender_bootstrap.py
```

  The bootstrap prints `MCP_URL=...`; gateway election puts the stable endpoint at `http://127.0.0.1:9765/mcp`.
- Wiring: add `http://127.0.0.1:9765/mcp` as an HTTP server in any MCP host. It answers only while Blender runs.
- Protocol (measured): direct to an instance, the first `tools/list` is 32 meta tools (25,915 compact schema bytes at 0.2.35) with bundled Blender skills discovered behind `load_skill` (52 at 0.2.34, 57 at 0.2.35); through the gateway at 9765 the surface is exactly four tools — `search`, `describe`, `load_skill`, `call` — and backend tools are invoked by slug `<dcc>.<instance-prefix>.<tool>` (for example `blender.9f858d2c.blender_dev__list_addons`) through `call {tool_slug, arguments}`. Gateway health can answer before any instance registers; retry `load_skill` until it stops answering `no-live-instance-match`.
- When driving a GUI Blender from a script, send its stdout to a file, never an undrained pipe: Blender blocks writing to a full pipe and the window freezes.
- Evidence limit: detection proves files; gateway health proves the gateway process, not a Blender instance — a successful `load_skill` is the instance proof.

## CharBaby (WIP, optional)

- Kind: external owner checkout with its own isolated `.venv`. **Work in progress:** an opt-in route for models that need a character base from reference photos. No full job has been proven end to end yet.
- Upstream: [directed-games/charbaby](https://github.com/directed-games/charbaby), MIT. **Pinned to commit `cc93f6225e5e929a9e40f76e92c49c9fb28e04a9`** (version 0.1.0, 2026-12-20); upstream has no tagged release and is under active development. `providers` reports the checkout's actual `revision` and `pin_matches`; treat a mismatch as untested and move the pin only after rerunning the contract and visual checks.
- Detect: `CHARBABY_ROOT` or `.tools/charbaby`; required markers `src/charbaby/pipeline.py`, `blender/build_base_hd.py`, `pyproject.toml` and `.venv/Scripts/python.exe` (POSIX: `.venv/bin/python`). No GPU or PyTorch import during detection.
- Used by: `character-generate` only. It runs its own build in the CharBaby interpreter, keeps the Blender master and returns a game-budget GLB for AssetForge's normal inspect/gameready/validate checks; `CHARACTER-VISUAL` stays `NOT_TESTED` until the result has been looked at and reviewed.
- Setup: the checkout under `.tools/charbaby` with its `.venv`, and Blender with MPFB. MPFB's body assets (`clothes`, `eyes`, `hair`, `skins`, `teeth`, `tongue`, etc.) and the official MakeHuman Community `faceunits01` and `visemes01` target packs go into Blender's extension user-data (`extensions/.user/blender_org/mpfb/data/`). Without the two target packs the master has no facial morphs and `CHARACTER-002` fails.
- Known limits: body fitting only reads visible torso silhouettes and needs `assets/pose_landmarker_full.task`; cropped/high-angle photos produce partial or no measurements; no reliable profile depth inference; hair color/shape and facial texture vary widely with the reference; no clothes pass is wired; treat the output as a blockout/master to review and repair.

## comfy-forge (formerly comfy-kit)

- Kind: external owner folder. It owns SwarmUI/ComfyUI, models, presets and its music generator.
- Detect: `COMFY_FORGE_ROOT` (or the older `COMFY_KIT_ROOT`), project `integrations.comfy_forge` (or `comfy_kit`), `~/comfy-forge`, `~/comfy-kit`, or a declared tool root. Required markers: `TOOLS/image-stack.ps1` and `presets/presets.json`. `providers.get("comfy-kit")` still answers with this provider.
- Used by: `comfy-generate`, `texture-generate`, `sprite-generate` and `comfy-import` (images), `audio-music` (songs, when `TOOLS/music.py` is present: comfy-forge 0.8.0 or later) `comfy-3d` (image to 3D, when `TOOLS/model3d.py` is present: comfy-forge 0.11.0 or later) and `comfy-workflow` (any ComfyUI workflow, when `TOOLS/workflow.py` is present: comfy-forge 0.20.0 or later).
- Images delegate to the owner's `TOOLS/image-stack.ps1 generate` with output directed into the AssetForge asset. No model files, presets, nodes or SwarmUI configuration are modified. `backend=auto` uses comfy-forge's SwarmUI when it answers on its settings port; otherwise AssetForge runs that SwarmUI's launcher with `--launch_mode none --port <free port>`, passes the port to `generate -Port`, and stops the process tree after the job. Optional `generate` arguments (`-Negative`, `-InitImage`, `-Creativity`, `-Lora`, `-Transparent`, `-Tileable`, `-Upscale`) are passed only when the installed `image-stack.ps1` declares them in its `param()` block.
- Image to 3D runs the owner's `TOOLS/model3d.py generate --no-start` against the ComfyUI AssetForge reached (same rules as music) and takes the `.glb` its closing JSON line names, which must lie in the folder it was given.
- Music runs the owner's `TOOLS/music.py generate` (standard-library Python, run by AssetForge's interpreter) against a ComfyUI API, with output directed into the asset's `work/music/`. `backend=auto` (the default) uses a running ComfyUI: the recipe's `url`, else `COMFYUI_URL`, else 8188 or SwarmUI's 7820-7832 (the ports comfy-forge checks). A set `url` or `COMFYUI_URL` that does not answer is an error naming it, never a reason to use another server. When none answers, it asks comfy-forge for its interpreter (`image-stack.ps1 python`), starts that ComfyUI headless on a free local port, and stops it, process tree included, when the job ends. `backend=running` refuses to start one and exits 4; `backend=start` always starts its own.
- Which variants exist is asked of the installed scripts (`TOOLS/music.py variants`, `TOOLS/model3d.py variants`) at run time, so a model comfy-forge gains works without a change here. An unknown name is answered with the list.
- Evidence: image, music and image-to-3D runs were last done end to end on comfy-forge 0.8.0; on 0.20.0 the variant lists are read and `comfy-workflow` ran a small graph live.
- If the owner's default image model is unavailable, pass `--set model=<model-name>` or configure comfy-forge itself.

## img2threejs

- Kind: external skill checkout.
- Upstream: [img2threejs/img2threejs](https://github.com/img2threejs/img2threejs), Apache-2.0.
- Tested revision: `6ea58e11068dcc4fd4bb57730e23b32e258f56d9` (`main` after v2.6.1, 2026-12-31): `img2threejs-probe` on the example picture and `img2threejs-codegen` on upstream's conformance fixture both succeed, with the same output as before apart from a new checksum line at the end of the TypeScript. AssetForge calls `forge/stage1_intake/probe_image.py IMAGE --out JSON` and `forge/stage3_build/generate_threejs_factory.py SPEC --out TS`. Upstream's own unit suite targets Linux and is not a Windows gate.
- Detect: `IMG2THREEJS_ROOT`, project `integrations.img2threejs`, standard skill directories, or declared roots. Required markers: `SKILL.md` and `forge/stage1_intake/probe_image.py`. The newest valid install wins, also among the per-commit releases `npx img2threejs install` keeps under `~/.img2threejs/releases`. A pointer skill without `forge/` is not accepted; one older than the installed release is reported by `doctor` as `img2threejs-notice` with its path, because an agent host that loads it reads old instructions. The version comes from the `version:` line of its `SKILL.md`. A set variable that points at the wrong folder is reported, never bypassed.
- Install: `git clone --branch v2.6.1 https://github.com/img2threejs/img2threejs` into a declared tool root, or set `IMG2THREEJS_ROOT`. Upstream's `npx img2threejs install` links the skill into every agent it finds; use it only if you want that.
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

- Tested on Windows 11 with Python 3.14, torch 2.9.1+cu128 and an RTX 4080 SUPER. Versions: qwen-tts 0.1.1, transformers 4.57.3 (speech), 4.57.1 (sfx) and 5.23.0 (kokoro); MOSS-TTS commit `6d24d68d3cb785c9ce8b627e18e1ae83c162c7f0`; kokoro 0.9.4.
- Held on purpose: torch and torchaudio stay at 2.9.1 because there is no torchaudio for the newest torch, and several packages import it. transformers stays per runtime because qwen-tts, moss-soundeffect-v2 and Kimodo pin it exactly; Kokoro's 5.23.0 is AssetForge's own pin, because 5.25 loads Hub kernels (code) by default. Each `hold` in `upstreams.json` says what lifts it.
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
- Detect: two separate facts. The runtime is available only when its interpreter exists and its smoke-test marker was written. Generation additionally needs a text-encoder route: both public LLM2Vec checkpoints ship an `adapter_config.json` naming `meta-llama/Meta-Llama-3-8B-Instruct` as base, and transformers resolves that gated repo's config when loading either folder. Either route works: (a) Hugging Face access to that repo — `HF_TOKEN`/`HUGGING_FACE_HUB_TOKEN` set, an `hf auth login` token file, or its weights already cached; presence is reported, the token value is never read into a report — or (b) a complete drop-in folder (below). `doctor` names whichever fact is missing.
- The drop-in folder: `~/.assetforge/motion/text-encoders/` (or `$TEXT_ENCODERS_DIR`) holding the two public adapters at `<root>/McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp/` and `<root>/McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp-supervised/` plus a local copy of the Llama weights at `<root>/meta-llama/Meta-Llama-3-8B-Instruct/`, with both adapters' `adapter_config.json` `base_model_name_or_path` pointed at that local weights folder (both checkpoints on HF ship an adapter config naming the gated repo; transformers resolves it when loading either folder, and the adapters are delta weights on the Llama base, not full checkpoints). Complete means both adapter configs point at a folder holding config plus weights; AssetForge sets `TEXT_ENCODERS_DIR` itself when it finds one. No account or token is needed at generation time for this route, and nothing else is downloaded for the encoder — but filling the Llama folder takes a local copy of the weights once: the gated repo with access granted, or a public mirror snapshot of the same weights (proven with `NousResearch/Meta-Llama-3-8B-Instruct` at `53346005fb0ef11d3b6a83b12c895cca40156b6c`, no account needed; the Llama 3 license still applies to the weights).
- Models (licence): Kimodo-SOMA-RP-v1.2 (default) and Kimodo-SOMA-SEED-v1.1 are under the NVIDIA Open Model License, ready for commercial use. Any other model name the installed Kimodo knows is passed through; the SMPL-X model has an R&D licence and a gated body download, the G1 model writes robot motion, and `motion-retarget` reads neither. Code: Apache-2.0 (Kimodo, SOMA-X).
- How it runs: `motion-generate` runs `<runtime python> -m kimodo.scripts.generate <prompt> --model ... --duration ... --num_samples ... --output <stem> --bvh` under the same one-GPU lock as the audio workers, with `HF_HOME` pointed at the motion cache, `TEXT_ENCODER_MODE=local` always (Kimodo's auto mode probes a remote encoder service first), `TEXT_ENCODERS_DIR` set when a complete drop-in folder exists, and `TEXT_ENCODER_DEVICE` from the recipe (`cpu` by default: under 3 GB VRAM instead of ~17 GB). Outputs land in the asset's `work/motion/` folder as NPZ (posed joints, rotations, foot contacts) and BVH on the SOMA 77-joint skeleton; `motion-retarget` puts the BVH on your character.
- First generation downloads the Kimodo weights and the 8B text encoder into `hf/` (tens of GB across both), so the first run is a download, not a generation.
- Tested on Windows 11 with torch 2.9.1+cu128 on an RTX 4080 SUPER: the runtime takes 4.9 GB on disk, and a 3 s prompt ("a person walks forward and sits down") took 37 s and gave 90 frames of 77 joints, all finite, travelling 1.39 m with the hips dropping from 1.00 to 0.58 m.

## MotionBricks (`motionbricks`)

- Kind: isolated Python environment that AssetForge builds and owns. NVIDIA's code and weights stay with NVIDIA; nothing is vendored.
- Install: `assetforge motion-setup motionbricks`. Needs [uv](https://docs.astral.sh/uv/), git, git-lfs and an NVIDIA card (the model runs in TensorRT). It fetches the pinned commit and the one model file it uses, builds upstream's locked environment on Python 3.12, and lets TensorRT prepare the model for this card, which took 8 minutes on an RTX 4080 SUPER and happens once. About 5 GB.
- Location: `~/.assetforge/motion/motionbricks`; the prepared model is in `plans/` and outlives an update. `MOTIONBRICKS_ROOT` selects a checkout you built yourself.
- Used by: `motion-inbetween`. Upstream has viewers and an agent demo but writes no motion file; AssetForge's worker drives its engine and writes the BVH. A job takes 4 to 7 s once the model is prepared.
- Licence: code Apache-2.0, SOMA weights under the NVIDIA Open Model Agreement (commercial use allowed). The BVH clips in upstream's repository are for evaluation only: use your own or `motion-generate`'s.

## ACE-Step 1.5 (`ace-step`)

- Kind: isolated Python environment that AssetForge builds and owns, started per job: no server and no port.
- Install: `assetforge audio-setup music-edit`. Needs uv and git. It fetches the pinned commit, builds upstream's locked environment on Python 3.12 (6 GB), and downloads the base model, its codec and its text encoder at pinned revisions (6 GB). Upstream's own start-up would fetch 10 GB, a language model included, which editing does not use.
- Location: `~/.assetforge/audio/ace-step`. `ACE_STEP_ROOT` selects a checkout you built yourself, `ACESTEP_CHECKPOINTS_DIR` (upstream's variable) a shared model folder. Any `acestep-*` model folder put there can be named with `model=`.
- Used by: `audio-music-edit`. Making a song from words stays with comfy-forge (`audio-music`); ComfyUI has none of the editing tasks.
- Cost on an RTX 4080 SUPER: 20 to 90 s to load, 7 to 25 s for a 40 s track, 8 GB of video memory.
- Licence: MIT, code and weights.

## Godot

- Kind: external application, headless.
- Detect: `GODOT_EXE`, `GODOT`, `GODOT4`, `PATH` (`godot`, `godot4`), the winget package folder, `%LOCALAPPDATA%\Programs\Godot`, `%ProgramFiles%\Godot`, the Steam `Godot Engine` folder, and `godot*/Godot*.exe` under a declared tool root. On Windows the console build is preferred because it prints to the terminal.
- The probe runs `--version` and requires a version number in the output.
- Used by: `assetforge engine-check FILE.glb`. It writes a throwaway project to the temporary folder, copies the GLB in, runs `godot --headless --path PROJECT --import`, then a second headless run loads and instantiates the imported scene and prints the node classes it holds. The project is deleted afterwards.
- Evidence: import and load, on Godot 4.8. Triangles and size are not compared with the GLB, unlike for Unreal and Unity, and the report lists them under `not_tested`. Rendering, materials on screen, animation playback and physics are not tested and the report says so.
- For every engine: `FAIL` (exit 5) means the file is at fault, `WARNING` that it was imported but something differs. An engine that gave no answer about the file is `NOT_TESTED` (exit 6) with its last words: it did not start, it crashed or ran out of memory, or it reached the time limit. `--timeout` changes the limit of each of the two starts: 300 seconds for Godot, 900 for Unreal, 1800 for Unity.
- For every engine: fewer animation clips than the GLB holds, a file without a mesh, and an engine that answered and then crashed are each a WARNING.
- For every engine: a check that was killed cannot remove its throwaway project. The next check removes those that are older than a day.
- Through MCP, `assetforge_run` gives an `engine-check` as long as its two starts may take. With `timeout_s` each start gets less than half of that time, so the check ends by itself and cleans up.
- Navigation (`godot.navmesh`, in the `navmesh-check` recipe): a throwaway project imports the level GLB, `NavigationServer3D.parse_source_geometry_data` reads its meshes and static colliders and `bake_from_source_geometry_data` bakes with Recast; the script writes the polygons and source triangles to JSON and AssetForge measures area, islands, coverage and spawn points. With `save_navmesh=true` the `NavigationMesh` is saved as `.tres` and a second Godot run reloads it. No addon is needed (Godot 4.3+).
- Physics (`godot.physics`, in the `physics-check` and `mesh-collision` recipes): a second throwaway project sets `physics/3d/physics_engine="Jolt Physics"` (built into Godot 4.4 and later), imports the GLB and drops it on a floor with a fixed 60 Hz tick. `PHYS-ENGINE` passes only when `JoltPhysicsServer3D` is registered, which Godot does only when Jolt is the running engine. Collision is the asset's own `-colonly`/`-convcolonly` nodes, else one convex hull per mesh.
- Godot is MIT software and remains independently installed.
- Live control: [godot-mcp](https://github.com/Coding-Solo/godot-mcp) with `GODOT_PATH` set to the Godot executable. Run `assetforge tool-setup godot-mcp` first: npm still serves 0.1.1, whose `add_node` runs any project script a caller names as a node type; the commit AssetForge builds accepts built-in classes only. Without that build the printed route falls back to npm's package and says so. A `.cmd` launcher is resolved to the real Godot program, which godot-mcp needs. `assetforge engines --engine godot --print-config` prints the snippet for every agent host.

## Unreal Engine 5

- Kind: external application, headless through `UnrealEditor-Cmd.exe`.
- Detect: `UNREAL_ENGINE_ROOT` (the engine folder, or any file inside it: `Engine/Build/Build.version` marks the root), `UE_ROOT`, `%ProgramFiles%\Epic Games\UE_*`, the Epic Games Launcher's `LauncherInstalled.dat` and `*.item` manifests, and `UE_*/Engine/Build/Build.version` under a declared tool root. Version and facts are read from `Engine/Build/Build.version` and the plugin files; the editor is never launched for detection.
- `details` carries `editor_cmd`, `editor`, `branch`, `changelist`, and the plugin facts: `mcp.installed` (`Experimental/ModelContextProtocol/ModelContextProtocol.uplugin`), `mcp.toolsets` (`Experimental/Toolsets/AllToolsets`), `mcp.endpoint` (`http://127.0.0.1:8000/mcp`), `mcp.live` (is something listening on 127.0.0.1:8000 right now), `assistant` (`AIAssistant`: the Unreal Assistant panel), `python` (`PythonScriptPlugin`) and `interchange` (glTF import).
- Used by: `assetforge engine-check FILE.glb --engine unreal`. It writes a throwaway project to the temporary folder, copies the GLB in and runs `UnrealEditor-Cmd <project>.uproject -run=pythonscript -script=<script> -unattended -nosplash -nullrhi -nosound -nop4 -nosourcecontrol -stdout -FullStdOutLogOutput -ForceUseProjectForEngineSavedDir` twice. The last option keeps the throwaway project out of the list of recent projects. The first process imports the GLB through Interchange with `AssetImportTask` (`/Game/AFCheck`) and saves the assets; the second loads what is on disk and reports each asset: triangles, material slots with the material in them, bounds, bones, clip length. AssetForge adds the triangles and boxes up, turns centimetres with Z up into metres with Y up, and compares both with the GLB. A difference, an empty material slot or an asset that did not load again is a WARNING; meshes without a single triangle are a FAIL. The project is deleted afterwards and the source is never modified. The project turns `AllToolsets` and `ModelContextProtocol` off, so a check opens no control server.
- What the comparison knows about Unreal: Interchange imports every scene of the file and bakes each placement of a mesh into its own static mesh, so placements add up; triangles are counted in the imported geometry, not in the reduced mesh Nanite falls back to; Unreal leaves out triangles that name one vertex twice, so up to that many (`degenerate_triangles`) may be missing; a skinned mesh is stored as it was bound, without the turn and place of its joints, and is compared with that; hulls that Unreal gives to a mesh by their name (`UCX_` and its siblings) are left out of the count, and a hull whose name fits no mesh counts as the visible mesh it becomes. Unreal drops clips that only move an empty node or a camera, and the check warns about it.
- Evidence on Unreal 5.9.0: a scene of three placed meshes (460 triangles), a skinned model with two clips, a posed rig, a mesh with a `UCX_` hull and the example sword (61 meshes, 21,856 triangles) load again from disk with the triangles, material slots and size of the GLB, in 25 to 100 seconds for both starts together. A character stored in centimetres under a bone scaled to a hundredth is 100 times too large in its bind pose, and the check says so. A GLB whose data lies outside the file imports as empty meshes and is a FAIL (exit 5). Placement of the parts in a level, rendering, materials on screen, animation playback and physics are not tested and the report says so.
- Live control: Unreal 5.9's built-in **Unreal MCP** (Experimental): the `ModelContextProtocol` plugin embeds an MCP server in the editor on `http://127.0.0.1:8000/mcp` (streamable HTTP or SSE; loopback only), auto-started with the editor (`Auto Start Server` on by default; console `ModelContextProtocol.StartServer [port]`, flags `-ModelContextProtocolStartServer`, `-ModelContextProtocolPort=N`). Tools come from the `Toolset Registry` (`AllToolsets` loads every default toolset: actors, Blueprints, Widget Blueprints, materials, MetaSounds, PCG, Niagara, Sequencer, Slate inspection, profiling, automation tests). `ModelContextProtocol.GenerateClientConfig <ClaudeCode|Cursor|VSCode|Gemini|Codex|All>` writes a client config into the project root (installed builds) or engine root (source builds); the Codex TOML file is write-once. The **Unreal Assistant** panel runs Claude Code, Codex, Cursor, OpenCode or a custom Agent Client Protocol (ACP) agent inside the editor and connects it without a config file (one editor at a time). `assetforge engines --engine unreal --print-config` prints the entry for every agent host.
- **What that server lets in.** It has no authentication: while the editor runs, any program on the machine can call it (a web page cannot: requests with a foreign `Origin` are refused). One of its toolsets, `ShellToolset`, runs programs and PowerShell commands. To take it away, put `+BlockedNames=ShellToolset` under `[/Script/ToolsetRegistry.ToolsetRegistrySettings]` in the project's `Config/DefaultGame.ini`. Tried on 5.9.0: without the line a call to `RunShellCommand` ran, with it the server answers "not found" and the other toolsets stay. `SlateInspectorToolset` can still click and type in the editor, its console included; block it the same way when nothing drives the editor's windows. Turning plugins off in the `.uproject` is the worse way: `ShellToolset` alone comes back because `AllToolsets` requires it, and without `AllToolsets` a project that has no code of its own needs a C++ compiler to package. `assetforge engines` prints the setting as a warning.
- For a project on Unreal 5.7, which has no built-in server, `engines` also prints a route to [UnrealClaude](https://github.com/Natfii/UnrealClaude) 1.5.1 (MIT): an editor plugin with a Node bridge that any MCP host can use. You build the plugin for your engine; its server on localhost has no authentication. Not tested by AssetForge.
- Unreal is proprietary software and remains independently installed; AssetForge only reads its install folder and runs `UnrealEditor-Cmd` in a temporary project.

## Unity 6

- Kind: external application, headless through `Unity.exe -batchmode -nographics`.
- Detect: `UNITY_EXE` (a decision: a wrong path is reported, not bypassed), `%ProgramFiles%\Unity\Hub\Editor\*\Editor\Unity.exe`, `%ProgramFiles%\Unity*\Editor\Unity.exe`, `%ProgramFiles%\Unity\Editor\Unity.exe`, and `*/Editor/Unity.exe` under a declared tool root; newest release first (`6000.7.0f1` before `6000.7.0b9`). The version is the release in the folder path (`6000.6.8f1`); a Unity.exe whose path carries no release is reported unavailable with the reason.
- `details` carries `root` (the `Editor` folder) and `mcp`: `cli` (Unity's own command line tool: `unity` on `PATH`, else `%LOCALAPPDATA%\Unity\bin\unity.exe`), `project_server` / `project_config` (when the AssetForge project folder is a Unity project that installed Unity-MCP: `Library/mcp-server/win-x64/gamedev-mcp-server.exe` and `UserSettings/AI-Game-Developer-Config.json`), and Unity-MCP's install command.
- Used by: `assetforge engine-check FILE.glb --engine unity`. It writes a throwaway project to the temporary folder with glTFast from Unity's registry (`com.unity.cloud.gltfast`, Unity's own glTF importer), the packages the file needs beside it, and the two built-in modules it needs for clips and embedded pictures. The first batch-mode editor resolves and compiles the packages and imports the GLB; a second one loads the imported asset, instantiates it and reports component counts, meshes, skeletons, clips, triangles, material slots, shaders and size. Triangles and size are compared with the GLB, as for Unreal; a posed rig is measured in the pose of its file, without its morph targets. The project is deleted afterwards; the packages stay in Unity's own cache, so only the first check downloads them. On Windows, Unity notes the project it opened last, and the folder that project was in, in the registry; the check puts the earlier notes back.
- The glTFast release follows the editor: 6.22.0 for Unity 6, 6.18.0 for 2022.3, 6.14.1 for 2021.3. Only the first pair has been run. `ASSETFORGE_GLTFAST` names another release to try.
- A GLB with Draco, meshopt or KTX2 data gets the package that unpacks it, and the report names it under `packages`: for Unity 6 Draco for Unity (`com.unity.cloud.draco`) 5.6.0, meshopt decompression (`com.unity.meshopt.decompress`) 0.3.0-exp.1 and KTX for Unity (`com.unity.cloud.ktx`) 3.8.0, for 2022.3 and 2021.3 older releases that have not been run. Your own project needs the same packages for such a file. When glTFast still misses one, the answer is `NOT_TESTED` with its name.
- When Unity cannot judge the file, the answer is `NOT_TESTED` with its reason and never a FAIL: no active licence (exit 4), and with exit 6 scripts that do not compile, a package that cannot be fetched, a project another Unity holds open, an editor that stops without a result, or the time limit. The licence answer and the stop without a result were only tested with stand-in output; the others came from the real editor.
- Evidence on Unity 6000.7.0f1 with glTFast 6.22.0: the same scene, skinned model, posed rig, centimetre rig and sword load with the triangles, material slots and size of the GLB, in 40 to 95 seconds for both starts together. A GLB whose data lies outside the file is a FAIL with the importer's own words (exit 5). Unity 6000.7.1f1 gave the same answers for a scene, the sword, a skinned model and a broken GLB; 6000.6.8f1 loaded the skinned model with the same numbers. glTFast loads a model without a picture whose data is damaged and says nothing: that warning is AssetForge's own. Rendering, materials on screen, shaders of URP and HDRP projects (the check project uses the Built-in Render Pipeline), animation playback and physics are not tested and the report says so.
- Also used by: `export --target unity` (GLB package with glTFast/UnityGLTF import steps in `IMPORT.md`).
- Live control: Unity's own command line tool (`unity`, tested 1.4.0) and its Pipeline package. `unity pipeline install --project-path <project>` adds `com.unity.pipeline` to a project, `unity mcp configure <client>` writes the MCP entry for an agent host (`--list` names the clients, `--dry-run` only shows the change, `--project-path` pins one project), and `unity mcp` is the server that entry starts. `--exclude-annotations destructive` hides the commands Unity marks as destructive. In a test project with Pipeline 1.2.0 the editor answered on 127.0.0.1:7800 and refused a call without its token, and `unity mcp --tool-groups` listed 44 tools; with that option the tools that run C# (`script_eval`, `script_run`) were gone. `assetforge engines --engine unity --print-config` prints the entry for every agent host.
- The alternative: Unity-MCP 2.4.1 (IvanMurzak/Unity-MCP), installed per project: `npx -y unity-mcp-cli@2.4.1 install-plugin <project> --plugin-version 2.4.1`, open the project in Unity once (the package downloads the server into `Library/mcp-server/win-x64/`), then Window > AI Game Dev: Connection Custom, Transport stdio. The server is registered with `command=<project>\Library\mcp-server\win-x64\gamedev-mcp-server.exe`, `args=[port=<unity_port>, plugin-timeout=<ms>, client-transport=stdio, authorization=none]`; the port comes from the project's `UserSettings/AI-Game-Developer-Config.json`. The bundle's `engine-unity` profile carries the same route. `engines` prints it below Unity's own entry. It comes from the OpenUPM registry: by Unity's documentation, 6000.7 only accepts packages signed by Unity, from the Asset Store or from your own organization until the project's package policy allows others (not tested).
- Proven for that alternative: `unity-mcp-cli@2.4.1 install-plugin` adds `com.ivanmurzak.unity.mcp` 2.4.1 and the OpenUPM registry to a scratch project's `Packages/manifest.json`. It needs Node.js 22.14 or later. The editor side (server download on first load, a live tool call) is not run.
- Unity is proprietary software and remains independently installed.

## Engine MCP routes (`assetforge engines`)

`assetforge engines [--engine unreal|unity|godot] [--print-config] [--json]` reports the installed engines and how each one's live MCP is turned on: `unreal-mcp` (built-in Unreal MCP, HTTP `http://127.0.0.1:8000/mcp`, with the ACP note and the warning about its toolsets), `unity` (Unity's own `unity mcp`, stdio; `unity-mcp` as the alternative) and `godot-mcp` (stdio, needs `GODOT_PATH`; the commit built by `tool-setup godot-mcp`, else npx). Read-only: it never writes another tool's config, registers nothing and starts no editor server. `--print-config` prints the same server as `mcpServers` JSON (Claude Code, Antigravity, Kimi, generic), Codex/Grok TOML, a Claude Code CLI command and Hermes YAML — one copy per agent host when that engine is in use. `brief` carries a compact `engines` list; the MCP server exposes the same report as the `engines` tool.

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

It runs gimp-mcp's own server on stdin/stdout, so the chat gets all of gimp-mcp's tools (86 in 0.12.0), and it puts a GIMP behind it:

- A GIMP that is already open with its server running is used and left open.
- Otherwise a headless GIMP is started the same way the recipes start one (console build, no window, no dialog). It lives exactly as long as the server. A Windows job object ends it, with its plug-in processes, even when the chat closes or the launcher is killed.
- The server comes from `--root` or `GIMP_MCP_ROOT` (a checkout, run with `uv run`). Without either, it comes from the published `gimp-mcp-plugin` package at the installed plug-in's version, because the server and the plug-in must match. A checkout whose version differs from the installed plug-in is reported on stderr with the `install-plugin` command.
- If no headless GIMP can be started, the server starts anyway, and gimp-mcp's tools report GIMP as unreachable.
- Only the server writes to stdout. AssetForge's own messages go to stderr.

Measured on GIMP 3.2.6 with gimp-mcp 0.12.0: the server lists 86 tools, `get_gimp_info` answers with the plug-in's version, and the headless GIMP it started ends with the session. A cold start takes about 7 s.

- Install the plug-in with `uvx gimp-mcp-plugin@latest install-plugin`, then restart GIMP. After a GIMP minor upgrade the plug-ins folder moves; re-run the command.
- `providers` and `doctor` report the installed plug-in's own `PLUGIN_VERSION` as `details.plugin_version`, read from the file without importing it (`null` for plug-ins older than the constant). The gimp-mcp MCP server and plug-in must run the same version; AssetForge talks to the plug-in directly and does not use that server.
- Tested plug-in: **0.12.0** on a headless GIMP 3.2.6: the live cut-out and text tests check the exported pixels, shadow included. A `.tools/gimp-mcp` checkout used as `--root` must be at the same version as the plug-in, or the server warns and a headless start can time out.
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
- Tested release: **4.10.8**, MIT / GPL-3.0-or-later. Install with `blender --command extension
  install-file <zip> --repo user_default --enable`. In Blender 5.2.3 or later use 4.10.8 or
  later: older ones export a VRM 0.x character without its textures and still report success. Run on
  Blender 5.3.1 with a small textured character, exported and imported again: 4.10.6 wrote no
  picture, 4.10.8 wrote it and read it back.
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
- `hold` records a deliberate stay: one sentence with the reason and what would lift it. Remove it when the pin moves.
- Adopting: read upstream's changelog between the two versions, move the pin everywhere it is stated, run the tests that exercise that provider for real, then set `tested`. Replace the old evidence here instead of adding to it.

## Adding a provider

A provider needs:

- a unique id and title;
- capabilities and required dependencies;
- supported platforms;
- an availability result with a reason;
- structured argument-list execution with timeout and output verification;
- truthful `NOT_TESTED` when its real integration has not run.

Do not make the core import a provider's runtime dependencies.
