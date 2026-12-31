# Upstream ledger

What was looked at, what came of it and what would change the answer. The pins themselves live in
`upstreams.json`; how each integrated tool is called is in [PROVIDERS.md](PROVIDERS.md); the full
evaluation text of earlier dates is in this file's Git history.

A verdict is a dated observation of one release on one machine, not a rule. Every "not used" row names
what would reopen it. When that has happened, or the row is simply old and the tool would help, try it
again and replace the row. Models and tools move faster than this file does.

AssetForge vendors no upstream source, binary or model weight.

## Used

| Project | Licence | Role |
| --- | --- | --- |
| [Blender](https://www.blender.org/) | GPL-2.0-or-later | External process behind every mesh, sculpt, sprite, look and script recipe |
| [blender-skills](https://github.com/EL4CTEO/blender-skills) | MIT | Asset QA, export, LODs, retopology, UVs, retarget scripts |
| [glTF-Transform](https://github.com/donmccurdy/glTF-Transform), [glTF-Validator](https://github.com/KhronosGroup/glTF-Validator) | MIT, Apache-2.0 | `glb-optimize`, conformance |
| [gltfpack](https://github.com/zeux/meshoptimizer) | MIT | `glb-web`: meshopt and KTX2 for browsers. Kept apart from `glb-optimize` because Godot refuses meshopt files |
| [Godot](https://godotengine.org/) | MIT | `engine-check`; its built-in Jolt, Recast and FastNoiseLite serve `physics-check`, `navmesh-check`, `terrain-generate` |
| [Terrain3D](https://github.com/TokisanGames/Terrain3D) | MIT | Region data for `terrain-generate --set target=godot`, reloaded as proof |
| [Material Maker](https://github.com/RodZill4/material-maker) | MIT | `texture-procedural`. No headless mode: a window shows for a few seconds |
| [comfy-forge](https://github.com/SenjuWoo/comfy-forge) | MIT | Owns image, music and image-to-3D models; AssetForge asks it which variants it has |
| [Kimodo](https://github.com/nv-tlabs/kimodo) | Apache-2.0, weights NVIDIA Open Model | `motion-generate` |
| [MotionBricks](https://github.com/NVlabs/motionbricks) 0.2.0 | Apache-2.0, weights NVIDIA Open Model Agreement | `motion-inbetween`. Rejected on 2026-12-06 because it wrote no motion file; AssetForge's worker now writes it |
| [ACE-Step 1.5](https://github.com/ACE-Music/ACE-Step-1.5) | MIT, weights MIT | `audio-music-edit`: the editing tasks ComfyUI lacks. Its server and web page are not used: the Python API runs once per job |
| [godot-mcp](https://github.com/Coding-Solo/godot-mcp) `1209744` | MIT | Live Godot for any MCP host. Built from the commit that fixed `add_node`; npm's 0.1.1 still runs arbitrary project scripts |
| [img2threejs](https://github.com/img2threejs/img2threejs) | Apache-2.0 | Picture probe and spec-to-Three.js code |
| [teardown](https://github.com/elvarofficial/teardown) | MIT | Simulator pages and films (brings Playwright and three.js) |
| [gimp-mcp](https://github.com/gimp-mcp/gimp-mcp) | GPL-3.0 | `gimp-cutout`, `gimp-text`, `assetforge gimp-mcp` |
| Qwen3-TTS, Dia 1.6B, Kokoro-82M, MOSS-SoundEffect v2 | Apache-2.0 | Voices and effects |
| Whisper large-v3-turbo, CLAP | MIT, Apache-2.0 | Word and prompt checks of takes |
| [CharBaby](https://github.com/directed-games/charbaby) | MIT | `character-generate`, optional and not proven end to end |
| [mcp-for-blender](https://github.com/ahujasid/mcp-for-blender), [Blender Lab MCP](https://www.blender.org/lab/mcp-server/), [dcc-mcp-blender](https://github.com/dcc-mcp/dcc-mcp-blender), [VRM Add-on](https://github.com/saturday06/VRM-Addon-for-Blender) | GPL-3.0 / MIT | Detected and reported for agents that drive a live Blender; no recipe calls them |
| [glTFast](https://docs.unity3d.com/Packages/com.unity.cloud.gltfast@latest) | Apache-2.0 | `engine-check --engine unity`: Unity's own glTF importer, resolved by the editor into the throwaway project |
| Unity CLI, [Unity-MCP](https://github.com/IvanMurzak/Unity-MCP), Unreal MCP (built into UE 5.9) | Unity terms, Apache-2.0 and others | Routes printed by `assetforge engines` |
| [UnrealClaude](https://github.com/Natfii/UnrealClaude) 1.5.1 | MIT | Printed as the route for Unreal 5.7 projects. Its chat panel is for Claude Code only, its MCP bridge serves any host. Read, not run: it needs a 5.7 engine and a plugin build |
| [claude-code-game-studios](https://github.com/donchitos/claude-code-game-studios) 1.3.0 | MIT | `probe` reads the asset specs its `/asset-spec` writes and routes each asset to a recipe, for any agent. The rest (49 agents, 75 skills, hooks) is a Claude Code project template for running a studio, outside this tool's job: use it beside AssetForge, not inside |

## Not used

| Project | Looked at | Why not then | Reopen when |
| --- | --- | --- | --- |
| [TRELLIS.2](https://github.com/microsoft/TRELLIS.2) directly | 2026-12-06 | Upstream asks for 24 GB of video memory; comfy-forge ships a smaller build as a variant | A machine with 24 GB, or a result comfy-forge's variants cannot match |
| [Hunyuan3D 2 / 2.1](https://github.com/Tencent-Hunyuan/Hunyuan3D-2.1), [TripoSR](https://github.com/VAST-AI-Research/TripoSR), [AssetFurnace](https://github.com/Bingeljell/image-to-3dlab) | 2026-12-06 | Image-to-3D models belong to comfy-forge; Hunyuan's licence limits use by region | comfy-forge adds them: they then appear here as variants with no change |
| [UniRig](https://github.com/VAST-AI-Research/UniRig) | 2026-11-08 | No auto-rigging recipe existed to serve | Someone wants automatic rigs; first candidate |
| [xatlas](https://github.com/jpcy/xatlas), [Manifold](https://github.com/elalish/manifold), [Trimesh](https://github.com/mikedh/trimesh), [Open3D](https://github.com/isl-org/Open3D), [CadQuery](https://github.com/CadQuery/cadquery) | 2026-11-08 | Blender covers UV packing, booleans and mesh repair | A job Blender does badly; `blender-script` can import any of them today |
| [Dia2](https://github.com/nari-labs/dia2) | 2026-11-13 | Voices varied per run without a prefix; streaming server unreleased | A stable release |
| MOSS-TTS 8B | 2026-11-13 | Heavy beside other work on one GPU | A smaller build, or more memory |
| Chatterbox | 2026-11-13 | Watermarks every output | The watermark becomes optional |
| Stable Audio Open / 3.0 | 2026-11-13 | Community licence with a revenue threshold | The licence suits the project |
| [ProtoMotions](https://github.com/NVlabs/ProtoMotions) | 2026-12-06 | An RL trainer that writes no motion file | It gains a file writer |
| [Effekseer](https://github.com/effekseer/Effekseer) | 2026-12-17 | `.efkefc` already holds the runtime data, so converting buys nothing | There is an effect to ship: dependency packaging (PLAN VX1) |
| [ozz-animation](https://github.com/guillaumeblanc/ozz-animation), [godot_voxel](https://github.com/Zylann/godot_voxel), [Wicked Engine](https://github.com/turanszkij/WickedEngine) | 2026-12-17 | No supported export target reads their output | One becomes a target (a project profile can add it) |
| [Rapier](https://github.com/dimforge/rapier) | 2026-12-05 | Physics is proven in the engine that will run it | Baked cloth or ragdoll without an engine |
| [rust-blender-mcp](https://github.com/EL4CTEO/rust-blender-mcp) 0.5.7 | 2026-12-17 | Same number of calls as mcp-for-blender on a real task, 2.6 times the schema size | 1.0, or a smaller tool list |
| [blender-mcp-ultra](https://github.com/carlosh7/blender-mcp) | 2026-12-06 | Same port as the installed addons, conflicting licences, frozen CI | A maintained release with its own port |
| [arjun988/blender-skills](https://github.com/arjun988/blender-skills) | 2026-12-17 | Prose notes, no script and no test | It gains runnable scripts |
| [spritecast](https://github.com/Sunghwan0112/spritecast) | 2026-11-17 | Needs paid image and 3D services; `sprite-render` does the camera part for free | A local backend |
| [Graphite](https://github.com/GraphiteEditor/Graphite) | 2026-11-08 | Alpha with no automation contract | A command line or a stable file API |
| [PyNifly](https://github.com/BadDogSkyrim/PyNifly) | 2026-11-08 | The Skyrim export profile was never built (PLAN E1) | E1 starts |
| [OpenImageIO](https://github.com/AcademySoftwareFoundation/OpenImageIO), [sharp](https://github.com/lovell/sharp), [image-js](https://github.com/image-js/image-js) | 2026-11-08 | Pillow and ImageMagick cover the current recipes | EXR or colour-managed input is needed |
| [CLI-Anything](https://github.com/HKUDS/CLI-Anything) | 2026-11-13 | A second path to programs already called directly | An app AssetForge does not cover |
| Vite, transformers.js, pmndrs/postprocessing | 2026-12-05 | No web front end here | A browser-side recipe |
| Editorial video tools | 2026-12-05 | Finishing clips for viewers lives in the sibling Video-Forge | - |

## Held pins

`hold` in `upstreams.json` gives each reason and what lifts it. In short: torch and torchaudio wait for a
matching torchaudio; three transformers pins and diffusers follow exact pins of MOSS, Qwen-TTS and Kimodo;
Kokoro's waits for a run with Hub kernels off; Playwright follows teardown; mcp-for-blender skips 2.7.1, which
adds only an affiliate link.

## Licensing notes

- Model weights carry their own licences, apart from the source that runs them.
- Hunyuan's community licences are not MIT-style. AssetForge never downloads or redistributes those weights.
- Aseprite cannot be redistributed and is not a dependency.
- Blender, its GPL add-ons and GIMP stay external programs, called through process boundaries.
