# Capabilities, providers and workflows

The detail behind the README: what each capability has proven, which external programs AssetForge drives, the recommended Blender and comfy-forge workflows, every built-in recipe, the project layout and the security boundaries. Recipe parameters are in [RECIPES.md](RECIPES.md); provider detection is in [PROVIDERS.md](PROVIDERS.md).

## Capability status

| Capability | Status | Boundary |
| --- | --- | --- |
| CLI, projects, jobs, manifests | VERIFIED | Full test suite |
| Image processing | VERIFIED | Pillow; alpha and JPEG-flatten behavior tested |
| PBR channel packing | VERIFIED | R=occlusion, G=roughness, B=metallic; mismatched sizes fail unless resize is explicitly enabled |
| Sprite atlases | VERIFIED | Deterministic grid, frames copied into the asset, JSON frame rectangles; the JSON ships with the export |
| Seamless textures and PBR sets | VERIFIED | `texture-generate` ran through a real SwarmUI render; seam measured; derived maps stay `TEX-DERIVED` `NOT_TESTED` |
| Cut-outs, pixel art, sheet slicing | VERIFIED | Unit and recipe tests; colour-key cut-out needs a plain background |
| GIMP raster edits | VERIFIED | `gimp-cutout` and `gimp-text` ran through a real GIMP 3.2.6 with the gimp-mcp 0.6.0, 0.8.0, 0.9.0 and (2026-12-17) 0.12.0 plug-ins; the exported pixels were inspected (transparent corners, opaque subject, rendered text) |
| Sprites from a GLB | VERIFIED | `sprite-render` on real Blender 5.3: facing directions, anchors, animations and one shared scale checked from the pixels |
| Image to 3D | IMPLEMENTED | `comfy-3d` drives comfy-forge 0.11.0's `model3d.py`; tested against a stand-in, the collapse step on a real Pixal3D mesh |
| Texture-only export | VERIFIED packaging | Generic/Godot/Roblox packages contain PNGs and no mesh; engine import `NOT_TESTED` |
| GLB inspection | VERIFIED | Standard-library container and accessor reader |
| Source probe | VERIFIED | `probe` on files and folders; read-only, no project needed |
| Video editing | VERIFIED | `assetforge video` ran on a real 720x1280 clip: loop seam below the clip's own frame-to-frame change, 300-frame retime exact, timecode read back within 0.02 frame |
| Audio clip editing | VERIFIED | `assetforge audio` on generated test clips: a hit with 0.5 s of lead silence trimmed to 40 ms before its onset; an 8 s bed looped with a 2 s crossfade to exactly 6 s, with the end-to-start jump no larger than the clip's own large sample steps. The muffle presets were not judged by ear |
| Image finishing | VERIFIED | `image-finish` sharpened and curved a test picture (mean change 2.9 of 255) with size and alpha kept; nobody compared it by eye |
| Structural GLB validation | VERIFIED | Container, accessors, materials, UV sets, node transforms; not a conformance claim |
| Rig and animation validation | VERIFIED | Joints, inverse bind matrices, skin weights and animation channels are consistent; deformation is not rendered |
| Embedded texture budgets | VERIFIED | Sizes read from PNG, JPEG, WebP and KTX2 headers inside the GLB |
| Mesh conversion | VERIFIED | Blender 5.3: rigged animated FBX and OBJ to GLB; other formats depend on the installed Blender build |
| Lattice character reshaping | VERIFIED deformation | `mesh-lattice` cage-before-Armature proven on a synthetic rigged capsule (band widening measured, modifier order checked) and on a real rigged character through the CLI; `image-lattice` cage warp measured per band. Looks: `look` and `review` ([LATTICE.md](LATTICE.md)) |
| Baked secondary motion (jiggle bones) | VERIFIED bake, gated visual | `mesh-jiggle` spring bake proven on an animated synthetic rig (secondary lag measured in evaluated vertices); real-character runs recorded per job. `JIGGLE-VISUAL` stays `NOT_TESTED` until the motion strip is inspected |
| Motion retarget | VERIFIED transfer and engine import, gated visual | `motion-retarget` proven on a synthetic SOMA-named T-pose clip onto an A-pose Mixamo rig (knee bend lands on the right bone, arms follow the clip, source rig removed) and on a real Kimodo walk onto a Blender rig, imported by Godot 4 with the clip named; a Kimodo walk joined to a wave went onto Rigify's human metarig, whose hips and head are found by structure. `RETARGET-VISUAL` stays `NOT_TESTED` until the strip is inspected |
| Motion between clips | VERIFIED, gated visual | `motion-inbetween` joined a walk to a wave, looped both, turned the walk around a corner and met free poses, with clips from `motion-generate` on an RTX 4080 SUPER: jolts at a seam 1.5 to 9.1 cm where the clips themselves reach 3.6 to 8.7 cm, planted feet sliding 4 to 18 cm/s (one loop at another length slid 32 and was flagged by `MOTION-FEET`), files read back within 0.0002 cm. `MOTION-VISUAL` stays `NOT_TESTED` until someone looks |
| Prompt picture editing | VERIFIED wiring, gated visual | `image-edit` drives comfy-forge img2img (`-InitImage`, source size, creativity) with before/after compare; stubbed-backend recipe test green. True instruction-edit models (Qwen-Image-Edit/FLUX Kontext) are not installed in the stack at release — pass one via `model=` once present. `EDIT-VISUAL` gated on inspection |
| Khronos glTF validation | VERIFIED when installed | Optional Node package in `.tools`; otherwise `NOT_TESTED` |
| Conservative GLB optimization | VERIFIED | glTF-Transform; source and optimized structure compared |
| Morph, animation and genus checks | VERIFIED | `GLB-017` morph targets (counts, rows, names, driven weights), `GLB-018` animations that never change, `GLB-019` handles per closed surface after welding seams (`--expect-genus`); synthetic fixtures plus real Blender exports |
| Shape keys through game-ready | VERIFIED | Blender 5.3.1: a 9,024-triangle sphere with two keys and an action collapsed to 1,200 triangles, both keys and the clip in the GLB (`GLB-017`/`GLB-018` PASS) |
| Procedural bake to maps | VERIFIED | `blender-flatten bake=`: OptiX bake of a noise/coat/emission graph to five maps in 5.6 s at 1024 px, shape key kept; `organic-hero` sculpt-to-baked-GLB render inspected (textured, no seams). Godot 4.8 imports and loads a GLB from each (`engine-check` PASS) |
| Silhouette fidelity | VERIFIED | `measure-profile` on a synthetic photo (widths exact), `fidelity` IoU 0.97+ on a matching cube, FAIL (exit 5) on a wrong outline, 0.83 on a noised profile sculpt |
| Game-ready mesh collapse | VERIFIED | `mesh-gameready` decimates a GLB in Blender to a named budget (default 20,000 triangles, Roblox's limit for one mesh; `character` 100,000), to your own `tris`, or not at all (`full`). Real Blender 5.3 runs: a 699,878-triangle GLB to 17,000 (official validator 0 errors) and the 21,856-triangle showcase sword to 16,951 (glTF checks PASS=14, FAIL=0). Engine import remains `NOT_TESTED` |
| Blender background export | VERIFIED | Real Blender 5.3.0 (earlier 5.2.3); `blender-sample` and upstream export pipeline executed |
| blender-skills catalog and routing | VERIFIED | 28 skills detected at upstream v2.1.2 (`04fbfe6`); CLI list/route tested on the 1.x and 2.x skill sets |
| SDF sculpt and print checks | VERIFIED geometry, gated visual | `sdf-sculpt` on an open hollow test shape passes every `PRINT-*` check and the official glTF validator; its sealed twin fails `PRINT-VOIDS`; `print-qa` reads the stored rim from the `.blend` (Blender 5.3.1) |
| Blender asset QA gate | VERIFIED | Upstream `blender-asset-qa`: 108 tris, 0 errors, 0 warnings; review sheets generated and explicitly approved after inspection. The seven views and the material sheet (0.33.0) use documented options of the upstream script; that call was not run live |
| Blender optimization and retopo/UV | VERIFIED | `blender-optimize` and `blender-retopo-uv` execute whitelisted `blender-game-optimization` and `blender-retopology-uv` scripts on real Blender; mutating operations create new `.blend` artifacts |
| comfy-forge image generation | VERIFIED | `comfy-generate` and `texture-generate` through comfy-forge's running SwarmUI; starting SwarmUI for a job is covered by tests, not by a live run |
| img2threejs probe | VERIFIED | Upstream v2.5.0 (`d4a6795`); technical probe only; reconstruction remains agent-driven |
| img2threejs spec-to-Three.js codegen | VERIFIED | Upstream deterministic generator; consumes an ObjectSculptSpec, not a raw image |
| Roblox Studio import | NOT TESTED | No Studio run is automated |
| img2threejs reconstruction | PLANNED | Image-to-spec review gates remain agent-driven |
| Roblox / Godot / generic export | VERIFIED packaging | Mesh and texture-only packages; the export itself runs no engine, so its engine import stays `NOT_TESTED` |
| Unreal / Unity export | VERIFIED packaging | Mesh, texture-only and audio packages with engine import steps (`IMPORT.md`); the export runs no engine, so engine import stays `NOT_TESTED` |
| Godot import check | VERIFIED | `engine-check`: Godot 4.8 headless imports the GLB, then loads and instantiates it, and lost clips are a warning; triangles and size are not compared with the GLB, rendering and playback are not tested |
| Collision and physics proof | VERIFIED | `mesh-collision` / `physics-check`: Blender convex hulls, then a Jolt Physics drop test in headless Godot 4.8 (engine, stable, no tunnelling, at rest); looks are not tested |
| Web packing | VERIFIED | `glb-web`: gltfpack 1.3 packs the example sword 830 KB -> 143 KB, glTF-Transform decodes all 21,856 triangles, KTX2 and WebP textures checked by MIME type; browser rendering is `NOT_TESTED`, Godot 4.8 refuses the output by design |
| Terrain generation | VERIFIED | `terrain-generate`: Godot 4.8 samples FastNoiseLite; 2017 px Unreal mountains in 23 s with a 16-bit PNG Pillow reads as I;16, the same seed gives the same SHA-256, a supplied heightmap reproduces it exactly; Godot target: 16 Terrain3D 1.1.0 regions at 1024 px reload in a second process and in a fresh project with matching heights and ids; the Unity importer compiles against Unity 6000.7's assemblies; Unreal and Unity import are `NOT_TESTED` |
| Navmesh check | VERIFIED | `navmesh-check`: Godot 4.8 bakes with Recast over a level GLB; one 20 m slab gives one island and passing spawns, two slabs warn and fail the stranded spawn, the saved `NavigationMesh` reloads; path quality is not tested |
| Unreal 5.9 import check | VERIFIED | `engine-check --engine unreal`: UnrealEditor-Cmd 5.9.0 imports the GLB through Interchange into a throwaway project, a second process loads the saved assets, compares triangles, size and number of clips with the GLB and looks for empty material slots (example sword: 21,856 triangles, 47 s); a file whose data cannot be read fails (exit 5), an engine that gave no answer is `NOT_TESTED` (exit 6); level placement, rendering and playback are not tested |
| Unity 6 import check | VERIFIED | `engine-check --engine unity`: Unity 6000.7 (6000.7.0f1, 6000.7.1f1) in batch mode imports the GLB with glTFast 6.22.0 into a throwaway project, a second process loads and instantiates it, and triangles, size and number of clips are compared with the GLB (example sword: 21,856 triangles, 95 s); Draco, meshopt and KTX2 files get the package that unpacks them; a file whose data cannot be read fails (exit 5); without an active licence the answer is `NOT_TESTED` (exit 4); URP and HDRP shaders, rendering and playback are not tested |
| Engine MCP routes | VERIFIED read-only | `engines`: Unreal 5.9's built-in Unreal MCP (`http://127.0.0.1:8000/mcp`, Unreal Assistant runs Claude Code/Codex/Cursor/OpenCode or a custom ACP agent), Unity's own `unity mcp` with Unity-MCP as the alternative, godot-mcp (built from its fixed commit) and UnrealClaude for 5.7, with snippets for Claude, Codex, Antigravity, Hermes, Grok, Kimi; nothing is registered or started |
| Live Godot control | VERIFIED | The godot-mcp build from `tool-setup godot-mcp` created a scene, added a node, ran the project and returned its output in Godot 4.8, and refused a script path as a node type (npm's 0.1.1 ran it) |
| teardown simulator page | VERIFIED | Upstream example bundled through `teardown-build`; page opens offline (`PAGE-001`) |
| teardown film | VERIFIED | Upstream example rendered to MP4 in headless Chromium through `teardown-film`; visual review stays `NOT_TESTED` |
| Voice lines | VERIFIED | Qwen3-TTS designed a voice and cloned it for 3 lines, 100% Whisper word match; Dia and Kokoro lines also passed. How they sound was not judged |
| Sound effects | VERIFIED | MOSS-SoundEffect v2 through `audio-sfx` with CLAP prompt scores; listening stays `NOT_TESTED`. The ranking against kinds of sound ran with the real models; the wait for GPU memory was tested with a stand-in card |
| Audio finishing and checks | VERIFIED | Trim, fixed-gain loudness/peak levelling, encode; decode, level, true-peak, loudness, edge-silence and format checks |
| Minecraft sound export | VERIFIED packaging | Ogg files plus `sounds.json` with numbered variants grouped; game load `NOT_TESTED` |
| Music generation | VERIFIED | `audio-music`: comfy-forge's music model, via a running SwarmUI backend and via a ComfyUI started for the job; instrumental and vocal takes passed CLAP and loudness checks. Tempo and steady tones are measured, tested on synthetic sound and tried on 25 finished takes. The metre is not measured; listening and sung words stay `NOT_TESTED` |
| Music editing | VERIFIED for `repaint`, `extend` and `loop`; the others run, listen before use | `audio-music-edit` on real tracks with ACE-Step 1.5: outside the new music the finished sound equals the source (no measurable difference, mono source included), and a 36 s loop of 15 whole bars closes with a smaller step than the music makes itself. `cover`, `extract`, `lego` and `complete` follow the source's beat (9 of 10 takes above 98 % of random shifts), but CLAP recognises the asked style or instrument weakly (0.01 to 0.21): make several takes. How anything sounds was not judged |
| FFmpeg | USED | Audio finishing and measurement; `teardown-film` encodes through it; `doctor` reports version and purpose |
| ImageMagick | USED | `image-prep format=dds` writes DXT1/DXT5 with mipmaps through it |
| Look | VERIFIED | `assetforge look` on models (GLB, `.blend`, STL, OBJ, FBX, PLY; rigged and animated), sounds, clips, textures and whole assets on real Blender and FFmpeg; the sheets were opened and inspected |
| Look from every side | VERIFIED wiring | `round` (ten sides on two sheets), the reference beside its side and the record of what was drawn are tested with a stand-in renderer; the renderer itself takes any angle and did not change. A full `round` on real Blender was not run |
| Review | VERIFIED | `assetforge review`: a verdict closes the open look and listen checks, lapses when a judged file changes, blocks the export on `fail`, and cannot touch a measured check |
| Every side measured (`MESH-SIDES`) | VERIFIED | eyeproof 1.1.0 through `assetforge validate` on six control models: the good one passes, and a projected picture, a picture baked into a clean atlas, a flat card and clipping parts are each named. `NOT_TESTED` without eyeproof |
| Any ComfyUI workflow | VERIFIED wiring | `comfy-workflow` ran a saved graph live through comfy-forge 0.20.0 (an input overridden, the saved pixels checked); file kinds, texts and refusals are tested against a stand-in. No generation model was run through it yet |
| Your own Blender script | VERIFIED | `blender-script` on real Blender: scene export, own GLB, roles and report, a traceback for a failing script, refusal when switched off |
| Project export profiles | VERIFIED | `<project>/profiles/<name>.json`, from nothing or `extends` a built-in one; used by `export`, `probe` and `brief` |
| MCP server | VERIFIED | `assetforge mcp`: 16 tools over stdio, pictures returned as image content |

`VERIFIED` means the behaviour was executed with recorded evidence. `IMPLEMENTED / UNVERIFIED` means code exists but the real integration was not exercised. A successful export is not proof that an asset works inside the target engine.

## External providers

AssetForge detects providers without installing or reconfiguring them.

| Provider | Used for | Missing behaviour |
| --- | --- | --- |
| Pillow | Image inspection and conversion | Image recipes fail with a clear message |
| glTF-Transform | GLB optimization | `glb-optimize` exits with code `4` |
| Khronos glTF Validator | Official conformance check | Recorded as `NOT_TESTED` |
| Blender | Background execution and export | `blender-sample` exits with code `4` |
| blender-skills | Recommended Blender skills catalog, QA and export | Blender steps exit with code `4` |
| comfy-forge (formerly comfy-kit) | Images, textures and sprites through SwarmUI; ACE-Step music and image to 3D through ComfyUI | The generating recipes exit with code `4` |
| img2threejs | Technical image probe and spec-to-Three.js codegen | `img2threejs-probe` / `img2threejs-codegen` exit with code `4` |
| teardown | Offline simulator pages and their films | `teardown-build` / `teardown-film` exit with code `4` |
| GIMP 3 + gimp-mcp plug-in | Fuzzy-select cut-outs and text layers through GIMP's own engine; `assetforge gimp-mcp` serves gimp-mcp's tools to AI chats with GIMP headless | The GIMP recipes exit with code `4`; a closed GIMP is started headless for the job and ended afterwards |
| audio-speech / audio-sfx / audio-kokoro | Local voice and sound-effect models, installed by `assetforge audio-setup` | `audio-voice` / `audio-sfx` exit with code `4` and name the setup command |
| kimodo | Text-to-motion generation, installed by `assetforge motion-setup`; generation also needs a text-encoder route (HF access to the gated Llama repo, or the local drop-in folder) | `motion-generate` exits with code `4` naming the missing fact (runtime, smoke test, or encoder route) |
| motionbricks | Motion between poses, installed by `assetforge motion-setup motionbricks` (NVIDIA card) | `motion-inbetween` exits with code `4` and names the setup command |
| ace-step | Changes to existing music, installed by `assetforge audio-setup music-edit` | `audio-music-edit` exits with code `4` and names the setup command |
| Terrain3D 1.1.0 | Godot terrain target: region files and a scene; installed by `assetforge tool-setup terrain3d` | `terrain-generate --set target=godot` exits with code `4` and names the setup command; other targets need only Godot |
| gltfpack 1.3 | Web packing: meshopt geometry, quantization, KTX2 or WebP textures; installed by `assetforge tool-setup gltfpack` | `glb-web` exits with code `4` and names the setup command |
| Material Maker 1.8 | Procedural PBR materials from node graphs, installed by `assetforge material-maker-setup` (adds the command-line export fix) | `texture-procedural` exits with code `4` and names the setup command |
| FFmpeg | Audio finishing and measurement, video encoding | Audio recipes exit with code `4` |
| ImageMagick | DDS output | `image-prep format=dds` exits with code `4` |

Detection paths and environment variables are documented in [PROVIDERS.md](PROVIDERS.md).

## Recommended texture workflow (comfy-forge)

For free local texture generation, the recommended companion is **comfy-forge** (formerly comfy-kit). It owns the SwarmUI/ComfyUI installation, models, presets and MCP configuration; AssetForge only delegates a render and keeps the result inside the asset.

```bat
assetforge.cmd run texture-generate --set "prompt=weathered steel plates" --set name=steel
assetforge.cmd export ASSET --target godot
```

A running SwarmUI is used as it is; otherwise comfy-forge's SwarmUI is started without a browser for the job and stopped afterwards. `seed=-1` picks a seed and records it. `comfy-import` also accepts an existing comfy-forge output folder. If comfy-forge is not installed, the generating recipes exit with code `4` and a clear provider message; AssetForge never installs models or changes comfy-forge configuration.

## Recommended Blender workflow (blender-skills)

For Blender work, the recommended provider is [EL4CTEO/blender-skills](https://github.com/EL4CTEO/blender-skills), an MIT-licensed set of 28 agent skills for modeling, UVs, PBR, baking, rigging, animation, optimization, QA and export. AssetForge exposes all 28 and executes six of them through explicit, whitelisted operations: core runner, PBR materials, asset QA, export pipelines, mesh optimization (`mesh-stats`, `make-lods`) and retopology/UV (`auto-retopo`, `uv-pack`, `texel-density`). AssetForge does not vendor upstream; point `BLENDER_SKILLS_ROOT` at a checkout or installed skills folder, then inspect the catalog:

```bat
assetforge.cmd blender-skills --json
assetforge.cmd blender-skills --route materials
assetforge.cmd run blender-pipeline
assetforge.cmd run blender-optimize --input input.blend --set operation=mesh-stats --set budget=roblox
assetforge.cmd run blender-retopo-uv --input sculpt.blend --set operation=uv-pack
assetforge.cmd export ASSET --target godot
```

`blender-pipeline` builds a procedural crate, applies an upstream PBR preset, runs the **mandatory** `blender-asset-qa` gate, writes random, wire and material review sheets from seven sides, exports GLB through upstream `blender-export-pipelines`, optimizes it and validates it. A QA error or unaccepted warning fails the job before delivery. Rendering the review sheets is not a judgement: `BLENDER-QA-VISUAL` stays `NOT_TESTED` until someone looks and records it with `assetforge review`. `blender-qa` applies the same gate to an existing `.blend`. `blender-optimize` and `blender-retopo-uv` expose the mesh-statistics, LOD generation, retopology, UV packing and texel-density scripts on an existing `.blend`; mutating operations write a new `.blend` artifact and leave the input untouched.

Blender 5.2+ is required. `BLENDER_EXE` selects the executable; detection also checks `PATH`, the Blender Foundation folders, the uninstall registry, every Steam library and a portable copy under a declared tool root. Blender MCP (pinned `mcp-for-blender` 2.7.0) is an optional live-editor route for agent chats: `providers` and `doctor` report whether `uvx` and a current addon (protocol 23) are present, and every AssetForge step still runs headless.

AssetForge finds a plain clone in a declared tool root, reports the detected release and revision, and never updates upstream automatically. The tested release, installation, Hermes `skills.external_dirs` setup and routing are in [PROVIDERS.md](PROVIDERS.md).

## Built-in recipes

| Recipe | Purpose |
| --- | --- |
| `image-prep` | Inspect, resize/re-encode (PNG, JPEG, WebP, TGA, DDS with mipmaps) and thumbnail a raster image. |
| `texture-pack` | Pack occlusion, roughness and metallic maps into an RGB ORM texture. |
| `sprite-atlas` | Pack images into a grid atlas with JSON frame metadata. |
| `texture-generate` | Prompt to a tileable PBR material through comfy-forge. |
| `texture-tileable` | Make a picture repeat without a seam; the seam is measured (`TEX-SEAM`). |
| `texture-pbr` | Normal (OpenGL or DirectX), height, roughness, occlusion, metallic and ORM from one colour map. |
| `sprite-generate` | Prompt to a transparent, trimmed sprite through comfy-forge. |
| `image-cutout` | Make a plain background transparent, trim, record the anchor. |
| `pixel-art` | Downscale onto a palette (built-in, file, or picked colours). |
| `sprite-slice` | Cut a sheet into frames by grid or by islands of pixels. |
| `sprite-render` | Render a GLB as sprites: any number of facings at a camera pitch, every animation, sheet and anchors. |
| `comfy-3d` | One picture to a game-ready GLB: comfy-forge image-to-3D, then the `mesh-gameready` collapse. |
| `character-generate` (WIP) | Optional portrait-to-character route through CharBaby: body fit, repeatable GLB, master kept; not fully tested, visual review required. |
| `mesh-convert` | FBX, OBJ, STL, PLY, glTF, USD, Alembic or `.blend` to one validated GLB through Blender; rigs and animations kept. |
| `glb-inspect` | Record geometry, rig, material and texture statistics and structural conformance. |
| `glb-optimize` | Conservative glTF-Transform pass: no simplification, compression, flattening or joining. |
| `mesh-gameready` | Collapse a generated GLB to a triangle budget: a named one (`game` 20,000 is Roblox's per-mesh limit), your own `tris`, or `full` for no collapse. |
| `mesh-lattice` | Reshape a rigged `.blend`/GLB character (and Grease Pencil strokes) with a live Blender lattice cage, modifier before the Armature; optional baked GLB. |
| `image-lattice` | Reshape a flat picture through a 2D B-spline lattice cage with the same region names. |
| `mesh-jiggle` | Add baked secondary-motion bones (chest/hair/skirt) with painted weights and spring keys from the existing animation. |
| `blender-script` | Your own Blender Python as a tracked job, for anything no recipe covers. |
| `image-edit` | Rework a picture by prompt through comfy-forge img2img at native size, with before/after comparison. |
| `blender-sample` | Headless Blender bevelled-cube export. Requires Blender. |
| `blender-pipeline` | Procedural crate → PBR material → upstream QA gate → GLB export → optimize → validate. |
| `blender-qa` | Run upstream `blender-asset-qa` and review sheets on an existing `.blend`; `profile=print` adds the print checks. |
| `sdf-sculpt` | Build a model from a JSON signed-distance tree (hollow shells, crease cutters, mirror); `.blend`, STL, GLB and clay previews. |
| `print-qa` | 3D-print checks on any mesh with no triangle cap: watertight, sealed voids, inverted parts, islands, wall holes. |
| `blender-clay-sheet` | Clay renders from several views beside a reference picture, for form review. |
| `blender-flatten` | Export a `.blend` with procedural materials as a GLB with flat material values. |
| `blender-optimize` | Run whitelisted `blender-game-optimization` operations (`mesh-stats`, `make-lods`). |
| `blender-retopo-uv` | Run whitelisted `blender-retopology-uv` operations (`auto-retopo`, `uv-pack`, `texel-density`). |
| `comfy-generate` | One render through comfy-forge (SwarmUI started for the job when it is down); image to image with `--input init=`. |
| `comfy-workflow` | Any workflow the installed ComfyUI can run (image, video, sound, 3D), as a recorded asset. |
| `comfy-import` | Copy newest images from a comfy-forge output folder. |
| `img2threejs-probe` | Run the external img2threejs technical image probe. |
| `img2threejs-codegen` | Generate an editable Three.js factory from an ObjectSculptSpec through upstream img2threejs. |
| `teardown-build` | Bundle a teardown machine simulator into one offline HTML page. |
| `teardown-film` | Render a teardown simulator to MP4, or to a labelled review sheet, in headless Chromium. |
| `audio-voice` | Voice lines from text: Qwen3-TTS voice design and cloning, Dia nonverbals, Kokoro presets; Whisper-checked takes. |
| `audio-sfx` | Sound effects from text prompts with MOSS-SoundEffect v2; each take ranked against kinds of sound with CLAP. |
| `audio-music` | Songs and instrumentals from style tags (and lyrics) through comfy-forge; CLAP-checked takes, tempo measured, optional notch for steady tones. |
| `audio-music-edit` | An existing track: repaint a stretch, extend, loop, cover, extract or add an instrument (ACE-Step 1.5). |
| `audio-process` | Trim, level, convert and measure existing audio files or a folder of them. |
| `motion-generate` | Human motion from a text prompt through Kimodo-SOMA: NPZ + SOMA-77 BVH for `motion-retarget`. |
| `motion-inbetween` | Join two motion clips, close a loop, walk a gait along a path, meet key poses (MotionBricks). |
| `motion-retarget` | A BVH clip onto a rigged character (rest aligned, limbs matched by structure), exported as an animated GLB. |

Every recipe writes a job record under `.assetforge/jobs/` with per-step status, errors and tool versions. Assets keep copied inputs, a JSON manifest, relative artifact paths and provenance. A manifest-defined primary artifact decides what gets exported.

`img2threejs-codegen` output is TypeScript source, not a mesh or texture. It remains an editable intermediate artifact: it is not compiled, rendered or exported by AssetForge. Compilation, visual fidelity and game-ready conversion are unverified and must be handled by the owning workflow.

## Project layout

```text
project/
  assetforge.json
  assets/<asset-id>/
    asset.json
    inputs/
    outputs/
    previews/
    exports/
  .assetforge/jobs/<job-id>/
    job.json
    run.log
```

Artifact paths in `asset.json` are project-relative and are validated against path escapes before use. Large binaries never live inside JSON. Original input locations are kept only in the job's provenance record.

## Security boundaries

- Recipes are declarative JSON. They can only name implemented step kinds; a recipe file cannot carry shell commands or code. The one recipe that runs code, `blender-script`, runs the file its caller passes, and `ASSETFORGE_ALLOW_SCRIPTS=0` switches it off.
- External tools run through structured argument lists with explicit working directories and timeouts. AssetForge does not install them silently.
- Asset inputs are copied into the project. Artifact paths are rejected if absolute, missing or outside the project, including `..` and symlink escapes.
- Validation and export never claim an engine import was tested. `engine_import` is always `NOT_TESTED` until a real editor run is recorded.
- AssetForge does not upload assets to Roblox, Godot or any account, and never stores credentials. Audio models run locally; their weights download from Hugging Face on first use.
