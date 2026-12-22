# Upstream evaluations

Checked against upstream repository metadata on **2026-11-08**; integrated providers and companion tools rechecked on **2026-11-13**, **2026-12-03** and **2026-12-17** (see the last sections; the machine-readable list is `upstreams.json`). Licenses marked *not auto-detected* returned SPDX `NOASSERTION`; their LICENSE files must be reviewed before any redistribution. AssetForge does not vendor upstream source, binaries or model weights.

| Project | License | Status | Decision |
| --- | --- | --- | --- |
| [img2threejs](https://github.com/img2threejs/img2threejs) | Apache-2.0 | v2.5.0, revision `959fb8e`, tested 2026-12-21 (earlier `6717911` 2026-12-17, v2.0.1 `0c0c49b`) | Optional **technical probe** and **deterministic spec-to-Three.js codegen** adapters. Its core produces procedural Three.js source under an agent workflow; that is not a portable game-ready mesh. Image-to-spec reconstruction and review gates remain agent-driven. |
| [teardown](https://github.com/elvarofficial/teardown) | MIT | head `a91262a` (2026-10-31), no tagged release; tested 2026-11-13 | **Integrated (0.6.0)** as `teardown-build` and `teardown-film`: simulator pages and films, kept separate from engine meshes. Previously planned. |
| [image-js](https://github.com/image-js/image-js) | MIT | Active | Not integrated. Pillow covers the MVP image operations; image-js remains a Node-side option. |
| [Graphite](https://github.com/GraphiteEditor/Graphite) | Apache-2.0 | Alpha, active | **Planned** manual/interchange integration. No verified headless automation contract; no invented CLI. |
| [Blender](https://www.blender.org/) | GPL-2.0-or-later (Blender Foundation) | Optional external | **Integrated and executed** with Blender 5.2.3 LTS and again with 5.3.0 (2026-11-13): background smoke, procedural build, material, QA, export, conversion and game-ready collapse. Runs as an external process; AssetForge does not link or redistribute Blender. |
| [blender-skills](https://github.com/EL4CTEO/blender-skills) | MIT (Copyright (c) 2026 EL4CTEO) | v2.1.1, revision `164b01d` (earlier v1.4.2 `9e2c3aa`, v1.3.1 `b1b21df`, v1.3.0 `3e481ad`, v1.2.0 `389f28a`) | **Recommended Blender skills provider.** 28 skills validated, 146 of 146 upstream headless tests passed on Blender 5.3.1, catalog/routing, optimization, retopology/UV and QA gate integrated. Never vendored or auto-updated. |
| [glTF-Transform](https://github.com/donmccurdy/glTF-Transform) | MIT | CLI 4.5.1 = npm latest (2026-11-13) | **Integrated** for conservative GLB optimization. |
| [meshoptimizer](https://github.com/zeux/meshoptimizer) | MIT | Active | Used through glTF-Transform; no separate integration. |
| [glTF-Validator](https://github.com/KhronosGroup/glTF-Validator) | Apache-2.0 | npm 2.0.0-dev.3.10 = latest (2026-11-13) | **Integrated** as an optional Khronos conformance check. |
| [Trimesh](https://github.com/mikedh/trimesh) | MIT | Active | Not integrated for the MVP; optional future geometry backend. |
| [sharp](https://github.com/lovell/sharp) | Apache-2.0 | Active | Not integrated; Pillow covers current image work. |
| [xatlas](https://github.com/jpcy/xatlas) | MIT | Stable, low activity | **Planned** UV atlas step. |
| [Manifold](https://github.com/elalish/manifold) | Apache-2.0 | Active | **Planned** boolean/manifold checks. |
| [CadQuery](https://github.com/CadQuery/cadquery) | *not auto-detected* | Active | Deferred; license review required before packaging. |
| [Open3D](https://github.com/isl-org/Open3D) | *not auto-detected* | Active | Deferred; heavyweight for the MVP. |
| [Material Maker](https://github.com/RodZill4/material-maker) | MIT | Active | **Integrated 0.24.0**: `texture-procedural`, pinned 1.8 via `material-maker-setup`. |
| [ArmorPaint](https://github.com/armory3d/armorpaint) | *not auto-detected* | Active | Deferred; optional external editor. |
| [OpenImageIO](https://github.com/AcademySoftwareFoundation/OpenImageIO) | Apache-2.0 | Active | Not needed for the MVP. |
| [ImageMagick](https://imagemagick.org/) | ImageMagick license, *not auto-detected* | Active | Deferred; Pillow is the current image backend. |
| [Basis Universal](https://github.com/BinomialLLC/basis_universal) | Apache-2.0 | Active | **Planned** texture compression. |
| [Krita](https://krita.org/) | GPL-3.0 | Active | Optional manual editor only. |
| [Inkscape](https://inkscape.org/) | GPL-3.0 | Active (GitHub mirror stale) | Optional manual editor only. |
| [LibreSprite](https://github.com/LibreSprite/LibreSprite) | GPL-2.0 | Active | Optional manual sprite editor. |
| [Aseprite](https://github.com/aseprite/aseprite) | Proprietary EULA / source-available | Active | Never bundled. Users must own a licensed copy. |
| [TripoSR](https://github.com/VAST-AI-Research/TripoSR) | MIT (code; model weights separate) | Active | **Planned** first local image-to-3D candidate. |
| [TRELLIS.2](https://github.com/microsoft/TRELLIS.2) | MIT | Active | **Planned**, but original requirements exceed 16 GB VRAM; not claimed as locally verified. |
| [Hunyuan3D-2](https://github.com/Tencent-Hunyuan/Hunyuan3D-2) | Tencent community license *not auto-detected* | Active | Optional, separately acknowledged; community-license restrictions apply. |
| [Hunyuan3D-2.1](https://github.com/Tencent-Hunyuan/Hunyuan3D-2.1) | Tencent community license *not auto-detected* | Active | Not an unrestricted dependency. Optional only, with geographic/use restrictions acknowledged. |
| [UniRig](https://github.com/VAST-AI-Research/UniRig) | MIT | Active | **Planned** rigging provider after core rig validation exists. |
| [PyNifly](https://github.com/BadDogSkyrim/PyNifly) | GPL-3.0 | Active | **Planned** Skyrim/Fallout export path through Blender; separate GPL addon. |
| [comfy-kit](https://github.com/SenjuWoo/comfy-kit) | MIT | Active owner | Optional generation/import adapter. AssetForge never owns its models, presets, nodes or configuration. |

## 2026-12-17: "10 free GitHub repos for AAA games" list

Checked against the GitHub API and each project's documentation on 2026-12-17. These are engines, engine plugins and C++ libraries a programmer links, not tools an agent drives: three are already inside Godot (Jolt, FastNoiseLite, Recast), only three expose a CLI (gltfpack, Material Maker export, Effekseer export), and none supplies the art, design or QA that makes a game AAA. Nothing is vendored. A second review the same day (game-world wave, `DECISIONS.md`) turned four of them into asset evidence through tools already installed: Recast and FastNoiseLite through headless Godot, gltfpack and Terrain3D as pinned downloads (`assetforge tool-setup`, SHA-256 checked, fetched only on request).

| Project | Licence | Upstream 2026-12-17 | Decision for AssetForge |
| --- | --- | --- | --- |
| [Wicked Engine](https://github.com/turanszkij/WickedEngine) | MIT | v0.72.156 (2026-12-02) | **Rejected.** Its own C++ engine, not an AssetForge target; no headless asset CLI. |
| [Effekseer](https://github.com/effekseer/Effekseer) | MIT | 1.80.8 (2026-10-30) | **Rejected for now.** `-cui -in/-o/-e` exports `.efk` effects; no recipe serves them and no validator checks them. Engine plugins (UE, Unity, EffekseerForGodot4) and a community MCP (`laodeng000/effekseer-ai`, verified against 1.80.6) are the agent's route, not AssetForge's. |
| [Jolt Physics](https://github.com/jrouwe/JoltPhysics) | MIT | v5.7.0 (2026-11-14) | **Used through Godot, 0.24.0.** The library itself is engine-side (same reason as Rapier, 2026-12-05) and is not linked; Godot 4.4+ ships it built in, so `physics-check` and `mesh-collision` run a headless Jolt drop test as asset evidence. |
| [Terrain3D](https://github.com/TokisanGames/Terrain3D) | MIT | v1.1.0 (2026-10-30) | **Pinned for 0.26.0 (`terrain-generate --set target=godot`).** Second review: as a terrain *target* it is a format, not an editor step. `assetforge tool-setup terrain3d` fetches the 1.1.0 zip (45.7 MB, SHA-256 checked). Spike on Godot 4.8 headless passed: `import_images` at 1024 px wrote 16 region files and a second process read back the same heights and control ids; setting `data_directory` after the node enters the tree crashes (integer divide by zero, upstream issue 1072), so it is set before or `data.load_directory()` is used. Built in 0.26.0: a scene must set `data_directory` after `region_size` and `vertex_spacing` (the other order crashed the engine with an access violation once the data had loaded), so AssetForge writes it last; the output loads in a fresh project with no ERROR line. |
| [godot_voxel](https://github.com/Zylann/godot_voxel) | MIT | v1.7 (2026-08-20) | **Rejected.** Godot module shipped as custom editor builds. |
| [Material Maker](https://github.com/RodZill4/material-maker) | MIT | 1.8 (2026-10-25) | **Documented, T1.** `material_maker --export-material --target <target> -o <dir> <files.ptex>` (targets Blender, Godot, Unity, Unreal) ([manual](https://rodzill4.github.io/material-maker/doc/command_line.html)); **Spike done and integrated in 0.24.0 (`texture-procedural`).** Findings: the export crashes (access violation) on every renderer because the shader compiles before the rendering device exists (upstream issue 1506); an autoload that waits for the device fixes it (about 5 s per export after a one-time shader warm-up). No headless mode (a window shows during the export); `--size` is ignored (maps are 2048 px); export names are the `nodes/material.mmg` keys (`Godot/Godot 4 Standard`, ...), not the manual's short names. |
| [Recast Navigation](https://github.com/recastnavigation/recastnavigation) | Zlib | v1.6.0 (2023-05-21) | **Used through Godot, 0.25.0 (`navmesh-check`).** No CLI or bindings of its own, but Godot 4.3+ bakes with it headless (`NavigationServer3D.bake_from_source_geometry_data`), so a level GLB gets a navmesh, island and spawn-reachability report without linking anything. |
| [ozz-animation](https://github.com/guillaumeblanc/ozz-animation) | MIT (README) | 0.17.0 (2026-08-01) | **Rejected.** `gltf2ozz`/`fbx2ozz` write ozz runtime binaries that no AssetForge target engine reads. |
| [meshoptimizer / gltfpack](https://github.com/zeux/meshoptimizer) | MIT | v1.3 (2026-09-25) | **gltfpack added in 0.25.0 as a separate web target (`glb-web`); `glb-optimize` unchanged.** Its quantize/meshopt output needs `EXT_meshopt_compression`, which three.js and Babylon read and Godot 4.8 refuses (checked with `engine-check`), so it is the browser deliverable, never the engine one. The 1.3 Windows release binary carries BasisU (`-tc` writes KTX2) and WebP (`-tw`); pinned through `assetforge tool-setup gltfpack` (SHA-256 checked). |
| [FastNoiseLite](https://github.com/Auburn/FastNoiseLite) | MIT | v1.1.1 (2024-03-05) | **Used through Godot for 0.26.0 (`terrain-generate`).** Built into Godot as `FastNoiseLite`; a headless script samples it into heightmaps, so nothing is linked or pinned. Built in 0.26.0: one run samples every preset layer (1009 px in about 0.5 s); `get_image` is 8-bit, so the script reads `get_noise_2d` per sample into float32. |

## 2026-12-17: Blender MCP pin and rust-blender-mcp

| Tool | Verdict | Evidence |
|---|---|---|
| [mcp-for-blender](https://github.com/ahujasid/mcp-for-blender) 2.6.7 | **Pin moved 2.5.0 -> 2.6.7** (same as the bundle catalog) | PyPI wheel SHA-256 `9c44fa23...6f810e`; addon 2.9, protocol 22 read from the wheel's bundled `addon.py` and `addon_manager.EXPECTED_ADDON_PROTOCOL_VERSION`; this PC's addon refreshed from protocol 18 with `install-addon` (a `.bak` kept). Live on Blender 5.3.1, safe mode on: `get_addon_status` 0.8 s, 100 objects + 100 materials, scene read, `look`, undo in 5 calls / 408 ms. Still detected, never called. |
| [rust-blender-mcp](https://github.com/EL4CTEO/rust-blender-mcp) 0.5.7 (Apache-2.0, 14 days old) | **Not a provider; documented** | SHA256SUMS verified; run through its `launch` command (no extension installed). Coexists with mcp-for-blender in one Blender (its own named pipe; the other addon on 9876). Same task: 5 calls, 269 ms; server start 18 ms vs 1.5-3.7 s. `tools/list`: 21 tools, 78,350 compact schema bytes against 29,865. Its micro-latency does not change agent wall time, its schema costs about 12k tokens per request while registered, and Windows is not in its e2e CI. Revisit at 1.0. Download removed after the test. |

## 2026-11-13: audio

| Candidate | Licence | Decision |
| --- | --- | --- |
| Qwen3-TTS 1.7B VoiceDesign + Base (`qwen-tts` 0.1.1) | Apache-2.0 | **Integrated (0.7.0)** as the default voice engine: voice design from text, then cloning for consistent line sets, 10 languages. |
| Dia 1.6B (nari-labs, through transformers) | Apache-2.0 | **Integrated (0.7.0)** for nonverbals and dialogue; takes the Qwen-designed reference voice. |
| Dia2 1B/2B | Apache-2.0 | Not adopted yet: voices vary per generation without a prefix, and its streaming server is still listed as upcoming. Recheck when it ships a stable API. |
| Kokoro-82M | Apache-2.0 | **Integrated (0.7.0)** for fast preset voices. |
| MOSS-SoundEffect v2.0 (OpenMOSS, 1.3B DiT) | Apache-2.0 | **Integrated (0.7.0)** for sound effects; installed at pinned commit `934d682` without upstream's numpy 1.26 and gradio pins. |
| Whisper large-v3-turbo; CLAP (laion/larger_clap_general) | MIT; Apache-2.0 | **Integrated (0.7.0)** as take checks. |
| Chatterbox (Resemble AI) | MIT, outputs watermarked | Not adopted: every output carries the PerTh watermark; Qwen3-TTS covers cloning. |
| MOSS-TTS 8B family | Apache-2.0 | Not adopted: 8B is heavy on one GPU; only the 1.3B sound-effect model is used. |
| Stable Audio Open / Stable Audio 3.0 SFX | Stability AI Community | Not adopted: free only under a revenue threshold. |
| soundbox (desktop app with an MCP server) | MIT app, mixed model licences | Not adopted: unsigned Windows installer, unauthenticated local API, young project. |
| ACE-Step 1.5 | MIT | **Integrated (0.8.0)** through comfy-forge, which owns the model and its ComfyUI; AssetForge adds take ranking, loops, finishing and export. |

## 2026-11-17: 2D sprites and textures

| Candidate | Licence | Decision |
| --- | --- | --- |
| [spritecast](https://github.com/Sunghwan0112/spritecast) 0.17.0 | MIT | **Not integrated as a provider.** A Claude Code plugin (a skill and Python scripts, not a CLI contract). Its drawing step calls the paid OpenAI Images API (about $0.07 a prop, $2.2 a walking character) and its characters need Tripo or Meshy keys for the model and rig. The idea worth keeping is a 3D guide rendered at the game's exact camera, which the image model then redraws. AssetForge 0.9.0 does the render natively and for free (`sprite-render`, Blender, every facing and animation at one scale, with anchors); a redraw goes through comfy-forge's image to image. Its palettes are the published lospec lists; the ones AssetForge ships are typed from those lists, not copied files. |
| numpy / scipy for texture maps | BSD | Not added. Pillow's wrapping `ImageChops.offset` and `ImageMath` give seam measurement, Sobel normals and blurs without a new core dependency. |
| A matting model (BiRefNet, rembg) for cut-outs | MIT / various | Not added to AssetForge. comfy-forge owns models; its `generate -Transparent` is passed through. `image-cutout` stays a deterministic colour key. |

## Licensing notes

- **Model weights are separate from source licenses.** TripoSR, TRELLIS and Hunyuan weights must be reviewed and acknowledged independently.
- **Hunyuan community licenses are not MIT-style.** They remain optional and are never downloaded or redistributed by AssetForge.
- **Aseprite cannot be redistributed.** It is not a dependency.
- **Blender and PyNifly are GPL.** They stay external programs/addons; AssetForge invokes them through process boundaries.
- **Graphite is alpha.** No stable automation contract is assumed.
- **No third-party binary is committed to this repository.** The local `.tools` folder is development-only and git-ignored.

## Candidate checkout status

The external `img2threejs` and `teardown` candidate snapshots were compared with upstream on 2026-11-13: both matched (img2threejs = v2.0.1, teardown = `a91262a`) and were replaced by the Git clones AssetForge now uses as providers. Before that they were inspected, not copied. Their capabilities and limits are documented above. They are not vendored, modified or deleted by AssetForge. The img2threejs probe and deterministic code generator are wired through external-path adapters; image-to-spec reconstruction remains agent-driven. Teardown and Graphite remain planned.

## 2026-11-13 recheck: providers and new companion tools

Integrated providers were compared with their upstream releases and each update was run before it was accepted:

| Provider | Was | Now | Evidence | Decision |
| --- | --- | --- | --- | --- |
| blender-skills | v1.3.0 `3e481ad` | **v1.3.1** `b1b21df` | `validate_skills.py` OK; 72/72 upstream headless tests on Blender 5.3.0; AssetForge full suite and real-Blender runner tests pass | **Updated (0.7.1).** Voxel-first auto-retopo, review grid, UV seam warning; same command lines. |
| blender-skills | v1.2.0 `389f28a` | v1.3.0 `3e481ad` | `validate_skills.py` OK; 69/69 upstream headless tests on Blender 5.3.0 and on 5.2.4 LTS; AssetForge pipeline, QA and runner tests pass | **Updated.** Blender 5.3 notes and KTX2 export guidance; the scripts AssetForge runs only changed in their docstrings. |
| img2threejs | v1.5.1 era | **v2.0.1** `0c0c49b` | upstream 1,416 tests, no assertion failures (3 Windows symlink-privilege fixture errors, 64 skipped); `img2threejs-probe` and `img2threejs-codegen` recipes succeed | **Updated.** Probe and generator keep the command lines the adapters call. |
| glTF-Transform CLI | 4.5.1 | 4.5.1 | npm latest | No change. |
| gltf-validator | 2.0.0-dev.3.10 | 2.0.0-dev.3.10 | npm latest | No change. |
| teardown | candidate snapshot | `a91262a` (no tagged release) | `npm ci`; upstream examples built and filmed through AssetForge; review sheet inspected | **Integrated in 0.6.0** as `teardown-build` / `teardown-film`. |
| GitHub Actions | checkout v4, setup-python v5 | checkout v7, setup-python v7 | release notes reviewed; the removed `pip-install` input is not used | **Updated**; Dependabot now proposes Actions updates monthly. |

Companion tools reviewed for AssetForge. Upstream versions were read from each project's own repository on 2026-11-13. None is vendored.

| Project | License | Version checked | What it is | Decision for AssetForge |
| --- | --- | --- | --- | --- |
| [CLI-Anything](https://github.com/HKUDS/CLI-Anything) | Apache-2.0 | v0.4.0 (head 2026-09-22) | Agent CLIs per desktop app (Blender, GIMP, Audacity, ComfyUI, ...) | **Not integrated.** AssetForge already calls Blender, ImageMagick and FFmpeg directly with argument lists; a harness would add a second path to the same programs. Agents may use a harness for apps AssetForge does not cover. |
| [MCP for Unity](https://github.com/CoplayDev/unity-mcp) | MIT | v10.3.0 | Live Unity Editor control over MCP | **Documented.** Candidate for a future Unity import check alongside `engine-check` (Godot). AssetForge has no Unity export target yet, so nothing is wired. |
| [AI Game Developer / Unity-MCP](https://github.com/IvanMurzak/Unity-MCP) | Apache-2.0 | server 9.3.2, CLI release 1.11.1 | One MCP server for Unity, Unreal and Godot editors | **Documented.** Same future role as above; editor sessions are live state, which AssetForge's headless recipes deliberately avoid. |
| [awesome-gamedev-agent-skills](https://github.com/gamedev-skills/awesome-gamedev-agent-skills) | Apache-2.0 | v2.0.0; main `93d39af` on 2026-12-03 | 79 engine skills for 12 engines | **Documented companion.** Engine-side skills; AssetForge hands them validated assets and does not vendor skills. |
| [OBS MCP](https://github.com/Tom-R-Main/OBS-MCP) | MIT (package) | 1.1.1 | OBS Studio scene and recording control | **Not integrated.** Turntable and preview video come from rendered frames through FFmpeg; screen capture adds nothing to an asset. |
| [context-mode](https://github.com/mksglu/context-mode) | Elastic-2.0 (package) | v2.1.10 | Agent context-window management plugin | **Out of scope.** Agent tooling, not asset production. |
| [REA](https://github.com/morluto/rea) | MIT | 6.9.0 | Reverse-engineering MCP | **Out of scope.** |
| Blender portable 5.2.3 | GPL-2.0-or-later | 5.2.3 | A second Blender | **Not needed.** Detection prefers the installed Blender; blender-skills v1.3.0 recommends 5.3. |

## 2026-12-03 recheck: providers and companion tools

Each project was compared with its upstream repository on 2026-12-03.

| Project | License | Was | Now | Evidence | Decision |
| --- | --- | --- | --- | --- | --- |
| [blender-skills](https://github.com/EL4CTEO/blender-skills) | MIT | v1.4.0 `e21818b` | v1.4.0 `e21818b` | clone is level with upstream | **Up to date.** Integrated; 0.9.5 turned off Git Bash path unmangling for the headless runner. |
| [img2threejs](https://github.com/img2threejs/img2threejs) | Apache-2.0 | v2.0.1 `0c0c49b` | v2.0.1 `0c0c49b` | clone is level with upstream | **Up to date.** Integrated; 0.9.4 added `--pass-id` and the strict-quality BLOCKED report. Upstream's Windows CLI install still fails at its symlink step without Developer Mode; that is upstream's to fix. |
| [gimp-mcp](https://github.com/gimp-mcp/gimp-mcp) | GPL-3.0 | 0.6.0 (unreleased main snapshot) | **v0.8.0** | plug-in 0.8.0 installed into GIMP 3.2.6; AssetForge GIMP tests and real `gimp-cutout` and `gimp-text` runs pass, exported pixels checked | **Updated; integrated.** 0.7.0 adds live (non-destructive) filters: `add_filter`, `edit_filter`, `remove_filter`, `merge_filters`, `list_filters`, `describe_filter`. 0.8.0 moves the server to MCP SDK 2.x and reports its version. AssetForge's recipes keep destructive edits on a copy, so live filters are not wired; agents can call them through the gimp-mcp server. `providers` now reports the plug-in version. |
| [awesome-gamedev-agent-skills](https://github.com/gamedev-skills/awesome-gamedev-agent-skills) | Apache-2.0 | v2.0.0 | main `93d39af` (2026-11-30) | 126 files changed upstream, no local-only files; still 79 skills | **Updated reference copy; documented companion.** Version baselines rechecked upstream (Godot 4.8 RC, Unity 6.3 LTS, PixiJS 8.23). Engine-side skills; nothing to wire into AssetForge. |
| [awesome-opus5-5-videos](https://github.com/yihui-dev/awesome-opus5-5-videos) | MIT | 703 prompts | 703 prompts (last push 2026-10-13) | local copy matches upstream | **Up to date; documented.** A gallery of prompts for videos animated in code (HTML/Canvas/Three.js). Useful to an agent writing a showcase or a teardown film, not an asset step. |
| Fyrox MCP Free | MIT | 0.1.0 | 0.1.0 (local source package; no public upstream found) | Node server tests: 3 of 3 cases pass, and the bridge test file is still marked failed because a socket closes after the test ends (`ECONNRESET`, Node 26). The Rust editor plug-in was not built. | **Documented, not integrated.** Live Fyrox editor control over MCP (scenes, nodes, build and run). Like the Unity and Godot editor bridges above, it is live editor state, not a headless asset step; a Fyrox project would take AssetForge's `generic` glTF export; that import was not tested. |

Not reviewed as asset tooling: ClibDT 6.0.0 (a GPL-3.0 Skyrim mod-development toolkit; no public repository was found to compare its version against). General web build tools were reviewed on 2026-12-05 below.

## 2026-12-05: Blender MCP 2.5.0 sync

The bundle catalog adopted `mcp-for-blender` 2.5.0 on 2026-12-05 (its `engine-blender` profile). AssetForge previously named Blender MCP only as optional with no version, and the machine's installed addon was still the 2.2.9-era build (addon 2.0, protocol 16) — the pinned server alone does not refresh it.

| Project | License | Was | Now | Evidence | Decision |
| --- | --- | --- | --- | --- | --- |
| [mcp-for-blender](https://github.com/ahujasid/mcp-for-blender) (formerly blender-mcp) | GPL-3.0-or-later (MIT before 2.4.0) | docs only, no pin; addon protocol 16 | **2.5.0 pinned**; addon 2.2 / protocol 18 | PyPI wheel SHA-256 matches the PyPI digest; live `initialize` + `tools/list` in safe mode: 12 tools, 25,218 compact schema bytes; `uvx mcp-for-blender@2.5.0 install-addon` refreshed the addon keeping a `.bak`; the pinned server in safe mode then executed a `print` in a live Blender 5.3 and returned its output, while `get_scene_info`/`get_addon_status` did not answer within 180-240 s (the addon's Poly Haven status handler never completed — not tested); `providers`/`doctor` report the pin, uvx and the addon protocol | **Synced; detected, not integrated.** The bundle profile owns running the server in agent chats. AssetForge never calls its tools — including the new `generate_image`/`generate_video`, which spend the owner's own Premium/fal credits when asked. Recipes stay headless. |

## 2026-12-05: candidate sweep — physics, web rendering, browser ML, mesh optimisation, build/browser test tooling, and editorial video

Checked against upstream repository metadata on 2026-12-05 (GitHub API: licence, last push, stars) and against this machine (`assetforge providers --json`, `node-tools/package-lock.json`, the teardown checkout). Nothing below is vendored. AssetForge's contract is unchanged: it turns source art into validated, engine-ready assets and detects/calls external owners; it does not simulate, render web pages for end users, or edit editorial video.

### Direct candidates

| Project | Licence | Upstream state 2026-12-05 | Already here? | Decision for AssetForge |
| --- | --- | --- | --- | --- |
| [meshoptimizer](https://github.com/zeux/meshoptimizer) | MIT | v1.3 (2026-09-25), very active | **Yes, through glTF-Transform.** `node-tools/package-lock.json` pins `meshoptimizer` ~1.2.0 as glTF-Transform's dependency; the installed `.tools` copy is present. | **No separate integration.** The conservative `glb-optimize` deliberately runs with simplification/compression/flattening off to preserve hierarchy and textures. A meshopt-simplification step belongs in `mesh-gameready`-style budgets (Blender path), not as a second Node tool doing the same job worse. Recheck when the glTF-Transform pin moves. |
| [Playwright](https://github.com/microsoft/playwright) | Apache-2.0 | v1.65.2 (2026-12-01), very active | **Yes, through teardown.** The teardown checkout pins `playwright` 1.58.2 with its Chromium 145 build; `teardown-film` already renders simulator pages to MP4 through it. This machine's Hermes browser tool is a separate, already-registered path. | **No separate AssetForge provider.** A second Playwright install (hundreds of MB per browser build) to screenshot what teardown-film already films would be pure bloat. If a future recipe needs headless-Chromium capture, it should call the teardown provider's browser, not install its own. |
| [Rapier](https://github.com/dimforge/rapier) | Apache-2.0 | Rust 2D/3D physics; JS/Python/C bindings; last push 2026-11-01 | No | **Not integrated.** Physics simulation is engine-side (Godot/Unity/Bevy) or a dedicated physics-check tool, not an asset-conversion step. AssetForge validates that a mesh *could* collide (rig/material checks); it does not simulate it. Adding a Rust/WASM physics engine to simulate what the target engine will simulate again buys nothing. Revisit only for a named job (e.g. baked cloth/ragdoll animation export), in its own forge. |
| [postprocessing](https://github.com/pmndrs/postprocessing) | Zlib | three.js post-processing library, v6.39.6 (2026-11-01) | No (teardown uses three 0.186.1 directly) | **Not integrated.** It is a rendering effect library for three.js scenes an agent authors (img2threejs/teardown previews). AssetForge emits the scene/assets; effects are authored in that preview project, where `postprocessing` is one `npm install` away if wanted. |
| [transformers.js](https://github.com/huggingface/transformers.js) | Apache-2.0 | v4.3.2 (2026-10-28), in-browser ONNX inference | No — and not needed: the Python `transformers` already runs in the `audio-speech`/`audio-sfx`/`audio-kokoro` runtimes (Whisper, CLAP, Dia checks) and comfy-forge owns image/music/3D generation | **Not integrated.** Browser-side ML would be a weaker, second inference stack next to the installed GPU runtimes. It belongs only in a browser-only demo, which AssetForge is not. |
| [Vite](https://github.com/vitejs/vite) | MIT | v8.4.1 (2026-12-02) frontend build tool | No (teardown bundles with esbuild) | **Not integrated.** AssetForge is a Python CLI with no frontend to build. Vite is a dev-only convenience for an agent's own three.js preview project (img2threejs output), not a runtime dependency of a forge. |

### Editorial video (the "10 GitHub Repos" list)

The list mixes three kinds: engines AssetForge already uses, editorial tools whose output is a finished social/platform video rather than a game asset, and research code. Editorial finishing (captions, reframing to 9:16, loudness to a platform target, shorts extraction, HTML-to-MP4 motion graphics, downloading source footage) is a different product with different inputs, checks and vocabulary. That work now lives in the sibling **Video-Forge** (local repo `Tools\Ai tools\Video-Forge`, `videoforge`); AssetForge keeps only asset-video — seamless loops, exact-length retimes, the timecode strip, and frames for atlases (`docs/VIDEO.md`).

| Project | Licence | Verdict |
| --- | --- | --- |
| [Whisper](https://github.com/openai/whisper) | MIT | **Already integrated.** `whisper-large-v3-turbo` runs in the `audio-speech` runtime as the take/transcript check. Video-Forge reuses that same runtime read-only for caption timings; no second copy. |
| [FFmpeg Skill](https://github.com/kajisho5/ffmpeg-skill) | MIT | **Video-Forge reference, not vendored.** 41 local FFmpeg tools with a machine-readable contract (captions, reframe, loudness, platform exports) — the closest prior art for Video-Forge's command shape. AssetForge's own `video` module stays asset-scoped; the editorial tools are built natively in Video-Forge against the same FFmpeg provider. |
| [HyperFrames](https://github.com/heygen-com/hyperframes) | Apache-2.0 | **Video-Forge candidate, not yet integrated.** HTML/CSS/JS → deterministic MP4 (Node ≥22.19). Overlaps teardown-film's page→MP4 path but is a full editorial/motion-graphics stack; it gets a smoke render in Video-Forge before any adoption claim. Nothing installed from here. |
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) | Unlicense | **Video-Forge optional provider.** Not installed on this machine at the check (2026-12-05). It is an ingest tool (download source footage), which AssetForge deliberately never does with source art. Video-Forge detects it and fails cleanly (exit 4) when absent. |
| [Claude Shorts](https://github.com/AgriciDaniel/claude-shorts) | MIT | **Video-Forge recipe reference.** Longform→vertical shorts (faster-whisper, Remotion captions, cursor tracking). Interactive Claude-Code pipeline, Windows via WSL per its README; not an AssetForge recipe shape. |
| [Ghost Editor](https://github.com/kurbaitaev/ghost-editor) | MIT | **Video-Forge reference.** Talking-head → styled reels (19 styles), Mac-first. Style library worth porting ideas from, not a dependency. |
| [Motion Skills](https://github.com/iart-ai/motion-skills) | MIT | **Documented companion.** 56 agent skills for motion graphics/kinetic type. Agent instructions, like blender-skills: read by the agent in a Video-Forge session, never vendored into either forge's runtime. |
| [Awesome Claude Video Skills](https://github.com/zhuyansen/awesome-claude-video-skills) | NOASSERTION (list) | **Reference only.** A curated, security-graded list of ~180 repos. A list with no detected licence is never vendored or redistributed; individual repos are judged on their own terms. |
| [Three.js Skills](https://github.com/CloudAI-X/threejs-skills) | MIT | **Documented companion.** Targets three r186 — exactly teardown's three 0.186.1 — so it is the right agent reference for img2threejs/teardown preview code. Agent instructions only; AssetForge does not copy skills into its runtime (same rule as blender-skills detection). |
| [MotionClone](https://github.com/LPengYang/MotionClone) | none detected | **Rejected.** ICLR-2025 research code (AnimateDiff-era, last push 2025-06), no licence detected upstream. No licence means no redistribution and no vendoring; a training-free motion-clone inference stack is also far outside an asset forge's scope. |

### Net effect on AssetForge

Six direct candidates evaluated: two were already integrated through existing providers (meshoptimizer via glTF-Transform, Playwright via teardown), four rejected with reasons above. Ten editorial-video candidates: one already integrated (Whisper), one optional provider and the rest reference/companion material for Video-Forge, one rejected (MotionClone). **No new dependency, provider or recipe was added to AssetForge.** The only changes are this record, the boundary decision in `DECISIONS.md`, and the scope note in `docs/VIDEO.md`.

## 2026-12-05 recheck: pins brought back to level

Same day, after the sweep: every existing pin was compared with upstream again.

| Project | Was | Now | Evidence | Decision |
| --- | --- | --- | --- | --- |
| [blender-skills](https://github.com/EL4CTEO/blender-skills) | v1.4.0 `e21818b` | **v1.4.2 `9e2c3aa`** | clone was 5 commits behind; fast-forward pull (installers, WSL2/Windows-Blender autodetect in `run_in_blender.py`, `batch_process.py` fixes; no skill count change); AssetForge `test_blenderskills` (9) and real-Blender `test_blender_skill_runner` (6) pass against 1.4.2; `providers` reports 1.4.2 | **Updated; integrated.** Tested release in `docs/PROVIDERS.md` moves to 1.4.2. |
| [gimp-mcp](https://github.com/gimp-mcp/gimp-mcp) | plug-in 0.8.0 | **plug-in 0.9.0** | `uvx gimp-mcp-plugin@latest install-plugin` replaced 0.8.0 in the GIMP 3.2 profile; 0.8.1 keeps PNG/WebP/TIFF transparency on export (the `export_image` path `gimp-cutout` uses), 0.9.0 adds server-side version-mismatch warnings; AssetForge `test_gimp` (29) passes; `providers` reports `plugin_version` 0.9.0 | **Updated.** AssetForge's own protocol calls are unchanged; no code change. |
| [@gltf-transform/cli](https://github.com/donmccurdy/glTF-Transform) | 4.5.1 pinned | 4.5.1 | `npm view` still returns 4.5.1 as latest | **Level; no pin move.** |
| [gltf-validator](https://github.com/KhronosGroup/gltf-validator) | 2.0.0-dev.3.10 pinned | same | `npm view` still returns the same dev build as latest | **Level; no pin move.** |
| [meshoptimizer](https://github.com/zeux/meshoptimizer) | 1.2.0 (transitive via glTF-Transform) | npm 1.3.0 exists | glTF-Transform 4.5.1 still pins ~1.2.0; forcing 1.3.0 with an npm override would diverge from the tested glTF-Transform combination for no AssetForge benefit | **Not forced.** Recheck when the glTF-Transform pin moves. |
| [img2threejs](https://github.com/img2threejs/img2threejs) | v2.0.1 `0c0c49b` | same | clone is level with upstream main (0 commits behind) | **Up to date.** |
| [teardown](https://github.com/elvarofficial/teardown) | `a91262a` | same | clone is level with upstream (0 commits behind) | **Up to date.** |

## 2026-12-06 sweep: more AI help for Blender

Prompt: check for recent AI tools that help an agent work in Blender; test, validate, and integrate what is good; install what is adopted so fresh chats can use it.

| Candidate | Licence / state | Evidence | Decision |
| --- | --- | --- | --- |
| [Blender Lab MCP](https://www.blender.org/lab/mcp-server/) (official) | GPL-3.0-or-later; addon 1.0.3 (2026-09-11), ~892k addon downloads | Upstream unit tests on this machine: server/metadata 41 OK, tool listing OK, RST search 53 OK; the strict doctree-walk test dies in its process pool under Python 3.14 here. Live on Blender 5.3.0 via the official MCP SDK client: 26 tools / 22,076 compact schema bytes, `execute_blender_code` and `get_objects_summary` returned live scene data, `search_api_docs` returned the real `primitive_cube_add` signature. Installed into the real Blender profile, enabled, and re-proven; docs search also proven through the toolbox parked entry in a fresh chat. | **Integrated as the detected provider `blender-lab-mcp` (0.12.4).** The bundled API/manual search is unique among Blender MCPs. Its addon shares socket 9876 with `blender-mcp` (one at a time). |
| [dcc-mcp-blender](https://github.com/dcc-mcp/dcc-mcp-blender) | MIT source (extension archive GPL-3.0-or-later); 0.2.30 (2026-11-20), 75 stars, very active | Upstream unit suite 2,634 passed / 9 skipped. Wheel and win64 zip SHA-256 equal the GitHub release digests; `dcc-mcp-core`/`dcc-mcp-server` PyPI digests rechecked. Live on Blender 5.3.0 by both routes: headless bootstrap (51 skills discovered, typed `list_addons` returned real addons) and GUI extension through the 9765 gateway (`search` → slug → `call` → success). | **Integrated as the detected provider `dcc-mcp-blender` (0.12.4).** Typed tools with progressive loading keep the initial surface at 32 meta tools / 26,794 bytes. |
| [blender-mcp-ultra](https://github.com/carlosh7/blender-mcp) | Repo licence MIT, but its addon manifest declares GPL-3.0-or-later; single author; CI frozen by the owner (2026-11-19); tested on Blender 5.2 | Clone-only unit subset: 12 passed / 6 skipped. Binds the same localhost socket 9876 as both integrated addons; its 248-tool surface duplicates `execute_blender_code` plus blender-skills. | **Rejected (`reject-install` in the machine's SAFE-TOOLS record).** Socket collision, licence mismatch, one-person maintenance with CI off; never installed into Blender. |
| [PatrykIti/blender-ai-mcp](https://github.com/PatrykIti/blender-ai-mcp) | Apache-2.0 | Self-described discontinued; last push 2026-10-12. | **Rejected.** Dead upstream. |
| [victordibia/blenderlm](https://github.com/victordibia/blenderlm) | MIT | Last push 2025-06-05; 16 stars; an OpenAI-key agent framework. | **Rejected.** Stale, keyed, and duplicates the MCP path. |
| [saofund/LLM-Blender-Agent](https://github.com/saofund/LLM-Blender-Agent) | Apache-2.0 | Last push 2025-03-27; a wrapper over the old BlenderMCP plugin. | **Rejected.** Stale. |
| snake393/blender-ai-copilot | MIT | 0 stars; its README download link is still a placeholder (`puthereusername/puthererepository`). | **Rejected.** No trustworthy distribution. |
| [FreedomIntelligence/BlenderLore](https://github.com/FreedomIntelligence/BlenderLore) | Apache-2.0 | A dataset and tutorial-reconstruction pipeline (~22K instances), 104 stars. | **Rejected for integration.** A knowledge corpus, not a Blender control tool; blender-skills already covers agent guidance with a tested headless runner. Reference only. |
| scenario-labs/skills (Scenario MCP) | Paid API service | Needs an account and credits. | **Rejected.** The pack default is free, local and keyless (the same reason the cloud profile was withdrawn). |
| [Bingeljell/image-to-3dlab](https://github.com/Bingeljell/image-to-3dlab) (AssetFurnace) | Apache-2.0; 1,375 stars; very active | Prompt/picture → textured, rigged, animated character locally (Pixal3D, TRELLIS.2, Hunyuan3D, SF3D). TRELLIS.2 wants a ≥24 GB-class GPU; this machine has 16 GB. | **Not integrated here.** It is an image-to-3D pipeline — comfy-forge territory, which already owns `comfy-3d` — not a Blender-control tool. Recorded as the next candidate for a comfy-forge session; no models were downloaded in this sweep. |
| TRELLIS.2 (self-hosted) | MIT | Upstream requires a compatible NVIDIA GPU with at least 24 GB memory. | **Rejected on this machine** (16 GB). `comfy-3d` remains the local image-to-3D route. |

Same-day recheck of the existing Blender pins: `mcp-for-blender` is still at 2.5.0 on PyPI (no pin move), and the blender-skills clone is level with upstream HEAD (`9e2c3aa`).

### Net effect on AssetForge

Two providers added, both detected-not-called like `blender-mcp`: `blender-lab-mcp` and `dcc-mcp-blender` (19 providers total), with tests, docs in `docs/PROVIDERS.md`, and this record. On the install machine both are installed (Blender extensions enabled in the real profile, server venvs under `.tools/`, Hermes `code` profile registrations, toolbox parked entries), so a fresh agent chat can use them today; a bundle catalog entry for both was filed to the bundle owner instead of editing bundle files from here. No recipe changed.

## 2026-12-06: motion generation (Kimodo, MotionBricks, ProtoMotions)

Checked against the local checkouts (`Tools\Github\kimodo-main`, `motionbricks-main`,
`ProtoMotions-main`, all Git-LFS pointer stubs — model payloads not pulled) and upstream metadata on
2026-12-06. AssetForge today preserves animations (`mesh-convert`), renders them (`sprite-render`)
and validates rigs (`GLB-013`), but no recipe creates animation; Priority 4 has that gap open. None
of the three was run on this machine (no install, no weights, no HF access — see Kimodo below), so
every effectiveness claim here is upstream-documented, not locally verified.

| Candidate | Licence (code / weights / data) | What it actually is | Decision |
| --- | --- | --- | --- |
| [Kimodo](https://github.com/nv-tlabs/kimodo) 1.0.0 | Apache-2.0 / NVIDIA Open Model (SOMA models, "ready for commercial use" on the HF card) / Bones Rigplay 1 training data is commercially friendly per NVIDIA | Text-to-motion diffusion: prompt (+ pose/effector/path constraints) -> NPZ, SOMA-77 BVH, AMASS NPZ (SMPL-X model only) or G1 CSV. CLI `kimodo_gen`, foot-contact post-processing, multi-prompt timelines. SOMA-X itself is Apache-2.0. | **Planned provider (PLAN M1–M3), not yet integrated.** The only one of the three that is an offline asset generator. Two gates: (1) its text encoder is the gated `meta-llama/Meta-Llama-3-8B-Instruct` — generation needs an HF token with access granted to that repo, which this machine does not have (no `HF_TOKEN`, no token file, checked 2026-12-06); a shipped recipe must report that as its own doctor fact, never fail with a raw download error. (2) ~17 GB VRAM all-GPU vs this machine's 16 GB RTX 4080 SUPER: `TEXT_ENCODER_DEVICE=cpu` drops it under 3 GB, so the recipe defaults the text encoder to CPU. Excluded variants: SMPL-X (NVIDIA R&D Model license + gated MPI body-model download) and G1 (robot, not a game asset). Real cost is the retarget: SOMA-77 BVH onto the user's armature (Blender + blender-skills `blender-animation` retarget/bake/loop-check already in the catalog), then GLB-013/engine-check as usual. Install shape follows `audio-setup`: an isolated uv runtime outside the repo, base package only (no demo/viser extra), CUDA torch pinned by AssetForge since Kimodo's own pyproject deliberately does not declare torch. Pins to watch: `transformers==5.1.0`, Python tested 3.10+ upstream (AssetForge's 3.14 venv is not a Kimodo target — the isolated runtime pins its own interpreter). Windows is "should work" upstream, developed on Linux: unverified here until M2 runs it. |
| [MotionBricks](https://github.com/NVlabs/motionbricks) | Apache-2.0 code (+ CC-BY-4.0 docs) / NVIDIA Open Model Agreement for the ONNX/checkpoints / bundled sample BVH+CSV clips under the NVIDIA Sample Data Evaluation License (evaluation/testing only — not shippable, not redistributable) | Real-time pose-to-pose inbetweening/locomotion runtime: 4 context poses + 1–4 target poses -> 0.6–1.9 s of motion at 30 Hz, chained per frame by the consuming app; TensorRT engines (~200M params, SOMA-30 or Unitree G1), editor demos, ONNX export. Loads BVH/CSV/USD; **no motion-file writer** — generated motion lives in memory buffers for the host app. | **Rejected for AssetForge.** It is an in-engine runtime system, not an offline producer: an AssetForge recipe would mean inventing the chaining recorder, BVH writer and pose-source plumbing ourselves to save short transitions, against a TensorRT/Newton/Warp dependency stack (Python ≥3.12, `tensorrt-cu12` under NVIDIA's own TensorRT license, plan-building minutes per precision) that breaks AssetForge's zero-runtime-dependency core and its Python floor. Its bundled clips also cannot be used as fixtures or shipped. If in-engine runtime locomotion is ever wanted, that is a sibling forge (the Video-Forge split precedent), fed poses, not an AssetForge provider. |
| [ProtoMotions](https://github.com/NVlabs/ProtoMotions) 3.1.0 | Apache-2.0 code / NVIDIA Open Model for NVIDIA pretrained weights / SMPL+SMPL-H assets carved out of the wheel under MPI terms; Unitree BSD-3-Clause, BeyondMimic MIT, Isaac Lab utility BSD-3-Clause in `legal/` | GPU RL framework: train physics policies that track reference motion in IsaacLab/Newton/MuJoCo/IsaacGym, export deployable ONNX policies for humanoid robots (sim-to-real). Kimodo NPZ feeds its training loaders (`data/scripts/convert_*_to_proto.py`); one-command PyRoki retargeting targets robot MJCF models. | **Rejected for AssetForge.** The output is a trained control policy, not a game animation asset; AssetForge has no training, simulator or robot-deployment scope. It is a downstream consumer: motions generated through a future `motion-generate` can feed ProtoMotions in a robotics project, in its own environment (its simulator extras are mutually exclusive by design, IsaacLab is Linux-only, and it expects wandb). No AssetForge code, provider or fixture comes from it; its conversion scripts run the opposite direction (into its private `.pt` motionlib format). |

### Net effect on AssetForge

No provider, recipe or dependency added. Kimodo is recorded as the planned Priority-4 motion
provider (PLAN M1–M3) behind one user-held gate — Hugging Face access to
`meta-llama/Meta-Llama-3-8B-Instruct` — after which `motion-setup`, a real generation on this
machine's GPU, and the BVH→GLB retarget path get verified before any recipe ships. MotionBricks
and ProtoMotions are rejected here; both stay available as standalone checkouts for runtime/RL work
outside AssetForge.

**Correction (2026-12-06, same day, after implementation):** the gate above is real but its mechanism
is narrower than stated. Kimodo's encoder is the gated Llama weights plus two *public* LLM2Vec
adapters; both adapters' `adapter_config.json` name the gated repo as base, and transformers resolves
it when loading either folder (proven by two real failed runs with full tracebacks). That gives a
second route around the account: a local drop-in folder (`TEXT_ENCODERS_DIR`, upstream-supported)
with both adapters and a local Llama copy, both adapter configs pointed at it. The provider shipped
with both routes detected separately, the Windows `motion-setup` install proven, and a real
generation verified the same day through the drop-in route filled from the public
`NousResearch/Meta-Llama-3-8B-Instruct` mirror snapshot (sha `53346005fb0ef11d3b6a83b12c895cca40156b6c`,
unauthenticated) — no Meta request or HF account needed. A Qwen-class encoder swap is not a viable
shorthand: Kimodo ships exactly one encoder preset (LLM2Vec), and its diffusion conditioning was
trained on that encoder's embedding space, so another encoder family would need retraining, not a
config change. Details in `docs/PROVIDERS.md`.

## 2026-12-17: blender-skills 2.1.1 and a second Blender skill pack

| Candidate | Was | Now / facts | Verified here | Decision |
|---|---|---|---|---|
| [blender-skills](https://github.com/EL4CTEO/blender-skills) | v1.4.2 `9e2c3aa` | **v2.1.1 `164b01d`** (2026-12-16; 2.0.0 2026-12-11, 2.1.0 2026-12-15) | Clone was 19 commits behind; fast-forward pull (250 files). 28 skills before and after: `blender-texturing`, `blender-time-of-day` and `blender-workflow-recipes` were folded into `blender-pbr-materials`, `blender-weather-fx` and `blender-pipeline-automation`; `blender-camera-framing`, `blender-compositing` and `blender-gaussian-splats` are new; the runner picks the right Blender and fails fast on empty inputs; export refuses `use_selection=false`. `validate_skills.py` OK; **146 of 146** upstream headless tests on Blender 5.3.1 (72 at 1.3.1); every script path AssetForge passes still exists; `assetforge blender-skills --json` reports 2.1.1; AssetForge suite and real-Blender runner tests pass. | **Updated; integrated (0.26.1).** Three routes named skills that no longer exist; fixed with the 1.x names kept as fallbacks, and three routes added for the new skills. |
| [arjun988/blender-skills](https://github.com/arjun988/blender-skills) | not evaluated | MIT; 95 skills shipped twice (`.claude/skills` and `.cursor/skills`, 190 `SKILL.md`); `version.json` 1.3.0 dated 2026-07-10, no GitHub release; last push 2026-12-10 | Read at HEAD through the GitHub API, not installed. 581 files: 549 Markdown, **no Python script and no test**. Half of the `SKILL.md` files are under 1 KB (median 1,056 bytes) and the 350 reference files have a median of 183 bytes: art-direction notes (style, mood, genre, world themes) and settings tables, driven through a Blender MCP. Its `.mcp.json` starts an unpinned `uvx blender-mcp` on port 9876, the port the integrated `mcp-for-blender` addon already uses. Skill names are generic (`animation`, `materials`, `export-pipeline`, `qa-review`) and would sit beside other packs' names in an agent's skill list. | **Documented, not integrated.** Nothing in it can be run or gated: no scripts for AssetForge's recipes and no tests to measure against, where EL4CTEO's pack has a headless runner and 146 tests. Adding 95 skill descriptions to every agent's index costs context on every session for prose a frontier model already knows. The one distinct part is the style and mood cheat sheets (chibi, low-poly, horror sub-genres, biomes); worth reading for an art-direction brief, by link, not as an installed pack. Revisit if it ships runnable scripts or tests. |

## 2026-12-17: pins rechecked by the update watch

The bundle's `upstream_watch.py` compared every `upstreams.json` entry with upstream. Each pin that had moved was adopted with a real run, or held with the reason and what would lift it (the same sentence is the entry's `hold`). The range pins (`pillow`, `numpy`, `jsonschema`) are floors and are not listed.

| Project | Was | Now | Verified here | Decision |
|---|---|---|---|---|
| [gimp-mcp](https://github.com/gimp-mcp/gimp-mcp) | plug-in 0.9.0 | **plug-in 0.12.0** (0.10.0 2026-12-06, 0.11.0 2026-12-10, 0.12.0 2026-12-16) | Release notes read 0.10.0-0.12.0: number range checks before any change; `add_text` fails and removes its layer when GIMP refuses the position, and drops its extra colour call; `apply_drop_shadow` fixed inside a selection; 0.12.0 multiplies shadow opacity by the colour's alpha (AssetForge passes no colour, so GIMP's opaque default applies). `uvx gimp-mcp-plugin@0.12.0 install-plugin` replaced 0.9.0 in the GIMP 3.2 profile; `test_gimp` 29 OK with the live cut-out and text test on headless GIMP 3.2.6; a live `gimp.text(shadow=True)` PNG holds the text and its shadow; `providers` reports `plugin_version` 0.12.0. | **Updated.** No code change. |
| [img2threejs](https://github.com/img2threejs/img2threejs) | v2.0.1 `0c0c49b` | **v2.5.0 `6717911`** (= main) | Changelog 2.0.1-2.5.0: single-image procedural entry, detail-construction guides, textured profile and routing work; `probe_image.py` and `generate_threejs_factory.py` unchanged byte for byte. Tag cloned to `~/.img2threejs/releases/6717911…/img2threejs` (upstream's installer has no Windows support); `providers` reports 2.5.0; `img2threejs-probe` and `img2threejs-codegen` recipes SUCCEEDED (63.1 KiB TypeScript from upstream's conformance fixture). The 26 upstream test modules that use the probe or generator: 385 tests, failures only in the new `test_single_image_entry` (POSIX shell paths). The full upstream suite (2,048 tests) is Linux-only (`fcntl`, `termios`, symlinks) and is not a Windows gate. | **Updated.** Command lines unchanged. |
| [Unity-MCP CLI](https://github.com/IvanMurzak/Unity-MCP) | `unity-mcp-cli` 1.11.1 | **2.1.0** (2.0.0 2026-12-01, 2.1.0 2026-12-15) | CLI changelog between the two: `test` exits 6 when no test ran, `exec`/`compile` call `csharp-exec`, Node.js 22.14 or later (this PC: 26.15); `install-plugin [path] --plugin-version` unchanged; upstream's 2.1.0 install guide keeps `Library/mcp-server/<rid>/gamedev-mcp-server port=<port> client-transport=stdio`. `npx -y unity-mcp-cli@2.1.0 install-plugin <scratch project> --plugin-version 2.1.0` exit 0 wrote `com.ivanmurzak.unity.mcp` 2.1.0 (published on OpenUPM) into `Packages/manifest.json`. No Unity licence, so the editor side is not run. | **Updated.** `engines.UNITY_MCP_VERSION` is the one place the version lives. |
| [MOSS-TTS](https://github.com/OpenMOSS/MOSS-TTS) | `934d682` | **`6d24d68`** (= main, 2026-11-28) | One commit: README branding and the `authors` string in two `pyproject.toml` files. `audio-setup sfx` reinstalled the package in 41 s (smoke passed, `direct_url.json` names the commit); a real `audio-sfx` run made a 3 s door creak in 61 s, every `AUDIO-*` check and `AUDIO-CLAP` PASS. | **Updated.** |
| [PyTorch](https://github.com/pytorch/pytorch) | torch 2.9.1 (cu128) | 2.16.0 | Windows Python 3.14 wheels of 2.16.0 exist only for CUDA 13.2 (572,232,371 B; the Kimodo runtime's cp312 wheel is 569,707,858 B), about 1.1 GB to download. torchaudio's newest release is 2.11.1 and the cu132 index has none for Python 3.14, while qwen-tts, descript-audiotools, moss-soundeffect-v2 and AssetForge's worker resampler import torchaudio. | **Held.** Lifts when the audio stack runs without torchaudio (or a matching torchaudio exists) and the owner clears the download and end-to-end reruns of speech, sfx, kokoro and Kimodo. |
| [torchaudio](https://github.com/pytorch/audio) | 2.9.1 | 2.11.1 | Built per torch release; 2.11.1 needs torch 2.11. | **Held** with torch. |
| [transformers](https://github.com/huggingface/transformers) (sfx runtime) | 4.57.1 | 5.27.1 | moss-soundeffect-v2 at `6d24d68` requires `transformers==4.57.1` and `diffusers==0.37.1`. | **Held** until MOSS moves its pin. |
| [diffusers](https://github.com/huggingface/diffusers) (sfx runtime) | 0.37.1 | 0.43.0 | Same exact upstream pin as above. | **Held** until MOSS moves its pin. |
| transformers (speech runtime) | 4.57.3 | 5.27.1 | qwen-tts 0.1.1, still its newest release, requires `transformers==4.57.3`. | **Held** until qwen-tts moves its pin. |
| transformers (kokoro runtime) | 5.23.0 | 5.27.1 | Kokoro leaves transformers unpinned; the dry run adds only `kernels` 0.19.3 and `tomlkit`. But 5.25.0 made `kernels` a base dependency and turned Hub kernel loading on by default in `from_pretrained` (compiled code fetched at load). | **Held.** Lifts after a run proves the runtime with Hub kernels off (`use_kernels=False` or the equivalent setting) and a real Kokoro generation. |
| transformers (Kimodo runtime) | 5.1.0 | 5.27.1 | Kimodo `e1c219c` (= main) requires `transformers==5.1.0`. | **Held** until Kimodo moves its pin. |
| [Playwright](https://github.com/microsoft/playwright) | 1.58.2 | 1.66.1 | Pinned by teardown's own `package.json` at `a91262a`, which is still teardown's main; AssetForge never runs npm in that checkout. | **Held**; moves when teardown moves its pin. |
| [dcc-mcp-blender](https://github.com/dcc-mcp/dcc-mcp-blender) | 0.2.30 | v0.2.32 | 0.2.31 adds typed mesh, pose and particle tools and requires dcc-mcp-core 0.22.2 (installed: 0.20.55); 0.2.32 verifies Authenticode signatures and rebrands. No AssetForge recipe calls it; adopting means reinstalling the extension in the Blender user profile and the headless venv, then the live gateway proof with Blender open. | **Held.** Lifts in a session cleared to change the Blender profile and run that proof. |

## 2026-12-21: pins rechecked, Blender MCP 2.7.0, DCC-MCP 0.2.34, VRM add-on

The bundle's `upstream_watch.py` compared every `upstreams.json` entry with upstream. Adopted with a real run; the held audio/Playwright pins are unchanged.

| Project | Was | Now | Verified here | Decision |
|---|---|---|---|---|
| [mcp-for-blender](https://github.com/ahujasid/mcp-for-blender) | 2.6.7 (addon 2.9, protocol 22) | **2.7.0** (2026-12-21; addon 2.11, protocol 23) | PyPI wheel SHA-256 `be4f62f6...270236c`. `initialize` + `tools/list` in safe mode: 14 tools (adds `rig_model`), 31,999 compact schema bytes. `uvx mcp-for-blender@2.7.0 install-addon` refreshed the Blender 5.3 addon to 2.11 / protocol 23; `providers` reports it available at 2.7.0. Live Blender tool calls measured on 2.6.7 were not rerun. | **Updated.** `providers.BLENDER_MCP_VERSION` and `BLENDER_MCP_ADDON_PROTOCOL` are the one place the pin and protocol live. |
| [Unity-MCP CLI](https://github.com/IvanMurzak/Unity-MCP) | `unity-mcp-cli` 2.1.0 | **2.1.1** | `npx -y unity-mcp-cli@2.1.1 --version` printed `2.1.1`; `install-plugin <scratch project> --plugin-version 2.1.1` exit 0 wrote `com.ivanmurzak.unity.mcp` 2.1.1 and the OpenUPM scoped registry into `Packages/manifest.json`. No Unity licence, so the editor side is not run. | **Updated.** `engines.UNITY_MCP_VERSION` is the one place the version lives. |
| [img2threejs](https://github.com/img2threejs/img2threejs) | `6717911` | **`959fb8e`** (v2.5.0, 3 commits) | Diff is a download-stats workflow and the npm CLI version only; `probe_image.py` and `generate_threejs_factory.py` untouched. Cloned to `~/.img2threejs/releases/959fb8ee…/img2threejs` (old release removed, skill pointer updated); `img2threejs-probe` and `img2threejs-codegen` both SUCCEEDED; `providers` reports 2.5.0. | **Updated.** No code change. |
| [dcc-mcp-blender](https://github.com/dcc-mcp/dcc-mcp-blender) | 0.2.30 (core 0.20.55, hold) | **0.2.34** (core 0.22.6, 2026-12-21) | Wheel SHA-256 `c9682adf...41e50`, win64 addon zip `1614f1c6...8d607` equal to the GitHub release digests. Extension reinstalled with `--factory-startup` (an open Blender holds the old core file) and the headless venv updated with `uv pip install dcc-mcp-blender==0.2.34`. Headless bootstrap on Blender 5.3.1: gateway health ok, 4 gateway tools (`search`, `describe`, `load_skill`, `call`), `search` returned the live backend tool `blender.b3b244e2.blender_dev__list_addons`, 52 skills discovered. Changes: typed mesh/pose/particle tools (0.2.31), Authenticode checks and rebranding (0.2.32), selection listings and UI dispatcher (0.2.33), selection guards and service UUID (0.2.34). | **Updated; hold lifted.** No AssetForge recipe calls it. |
| [VRM Add-on for Blender](https://github.com/saturday06/VRM-Addon-for-Blender) | not installed | **4.10.6** (2026-12-21) | Extension zip `VRM_Addon_for_Blender-Extension-4_10_6.zip` (manifest id `vrm`, MIT / GPL-3.0-or-later), installed with `blender --command extension install-file <zip> --repo user_default --enable`. Detection now scans extension package folders (the id is `vrm`, not `io_scene_vrm`); `providers` reports `blender-vrm-addon` available at 4.10.6. | **Installed; detected.** Detection stays read-only. |
| [gimp-mcp](https://github.com/gimp-mcp/gimp-mcp) | server checkout 0.9.0 vs plug-in 0.12.0 | **both 0.12.0** | `.tools/gimp-mcp` replaced from the v0.12.0 tag and the plug-in reinstalled from it; `assetforge gimp-mcp --root .tools/gimp-mcp` reported server 0.12.0, listed 86 tools, `get_gimp_info` returned `mcp_plugin_version` 0.12.0 on GIMP 3.2.6 with no version-mismatch warning, and the headless GIMP ended with the session. | **Fixed.** The server comes from `--root`, so it has to match the plug-in. |
| [comfy-forge](https://github.com/SenjuWoo/comfy-forge) | manifest said 0.8.0 | **0.18.4 installed** | `doctor` detects 0.18.4 PASS; the image, music and image-to-3D adapters were last run end to end on 0.8.0. | **Manifest corrected.** |
| [FFmpeg](https://ffmpeg.org/) | manifest said 9.0.2 | **9.0.1-11-ge47273f4d9-20260831 installed** | `doctor` reports this build PASS. | **Manifest corrected.** |

## 2026-12-22: CharBaby pin

| Project | Licence | Upstream state 2026-12-22 | Decision for AssetForge |
|---|---|---|---|
| [CharBaby](https://github.com/directed-games/charbaby) | MIT | commit `cc93f6225e5e929a9e40f76e92c49c9fb28e04a9` (2026-12-20), version 0.1.0, no tagged release | **Pinned as a WIP optional provider** for `character-generate` only. Upstream is under active development; `providers.CHARBABY_PIN` records the tested commit, and `providers` reports the checkout's `revision` and `pin_matches` so drift is visible. Re-run the contract and visual checks before moving the pin. Nothing is vendored; the checkout and its isolated `.venv` stay in `.tools/charbaby/`. |
