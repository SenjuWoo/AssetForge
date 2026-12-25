<div align="center">

![AssetForge: an orange low-poly cube with an ember spark on a dark forge-glow background, with the tagline 'Source art in, engine-ready assets out: meshes, textures, sprites and audio, each checked before it ships.'](docs/presentation/hero.png)

[![CI](https://github.com/SenjuWoo/AssetForge/actions/workflows/ci.yml/badge.svg)](https://github.com/SenjuWoo/AssetForge/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/SenjuWoo/AssetForge?color=ff8a3d)](https://github.com/SenjuWoo/AssetForge/releases)
[![Python](https://img.shields.io/badge/python-3.11%2B-ffc857)](pyproject.toml)
[![Dependencies](https://img.shields.io/badge/runtime%20deps-none-ff5a36)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-a8968a)](LICENSE)

**[Install](#install)** · **[Tour](#a-short-tour)** · **[Recipes](#recipes)** · **[Commands](#commands)** · **[How it works](#how-it-works)** · **[Changelog](CHANGELOG.md)**

</div>

AssetForge is a command-line toolkit that turns source art into **validated, engine-ready game assets**: GLB meshes, PBR textures, sprites, voice lines, sound effects and music. It is built so an AI agent that can only write text and code can still ship a model, a material or a sound, and so a person can check every claim it makes. It orchestrates the tools that already do the work well (Blender, glTF-Transform, the Khronos validator, comfy-forge, img2threejs, teardown and local audio models) and owns what sits around them: one command per job, a manifest per asset, a validation report per claim and an export package per engine.

## What you get

- **Audio clip editing.** `assetforge audio` trims a hit to its transient, ends a one-shot before a stray second hit, makes a seamless crossfade loop, muffles a clip (sand, wall, water presets) and fades it. Details in [docs/AUDIO.md](docs/AUDIO.md).
- **Video editing.** `assetforge video` cuts, crops, scales, speeds up, reverses and boomerangs clips, makes seamless loops, stretches a loop to an exact length and frame count with motion interpolation, stamps a machine-readable timecode strip (so a shader or script can tell which frame a player shows), and pulls evenly spaced frames for texture atlases. Output is H.264 yuv420p, which every player and Media Foundation decode. No project needed; details in [docs/VIDEO.md](docs/VIDEO.md).
- **Ask before you act.** `probe` reads any file or folder with no project and no writes: triangles, textures, rig, animations, which export budgets it fits, and the exact recipe command to run next.
- **Game-ready meshes, at your budget.** `mesh-gameready` collapses a sculpt-density GLB in Blender without tearing its UV seams, keeps rigs, shape keys and animation, fits textures and validates the result. Budgets follow the engine: 20,000 triangles for one Roblox mesh by default, your own `tris` for Unity, Godot and Unreal, or `full` to keep every triangle for Nanite.
- **Proportion edits, by lattice.** `mesh-lattice` puts a real Blender lattice cage over a rigged `.blend` (body and clothing together, modifier before the Armature so the rig still poses it; Grease Pencil strokes included) and widens a named region — hips, thighs, chest, waist, belly, glutes, `hourglass` — with front/back-aware depth, saving a copy with the cage live. `image-lattice` does the same to a flat picture through a 2D B-spline cage. Both write front and three-quarter before/after comparisons. Details in [docs/LATTICE.md](docs/LATTICE.md).
- **Baked secondary motion.** `mesh-jiggle` adds secondary bones under chest/hair/skirt drivers, paints their weights, and bakes a spring simulation to rotation keys driven by the existing animation — follow-through motion with no addon at runtime. Band centres can follow the skeleton itself (`anchor=bones` on `mesh-lattice`, VRM/Daz/Rigify names recognised), which is what makes the presets survive VRoid proportions; the VRM Add-on (`blender-vrm-addon` provider) is detected read-only.
- **Motion from words, on your own rig.** `motion-generate` turns a prompt into a BVH clip (Kimodo-SOMA, local); `motion-retarget` puts any BVH on your rigged character and exports an animated GLB. The clip's rest pose is aligned to the character's first (Kimodo's SOMA rest, T-pose clips on A-pose rigs, clips facing another way), limbs are matched by skeleton structure where names mislead, and the motion is keyed back with its drift measured. `motion-inbetween` joins clips, closes loops and walks a gait along a path.
- **Sculpts from code, checked for printing.** `sdf-sculpt` builds a model from a JSON tree of signed-distance shapes (smooth unions, crease cutters, hollow shells with an open rim), rejects a broken field before meshing, and writes a `.blend`, an STL, a GLB and clay previews. `print-qa` checks any mesh for printing with no triangle cap: watertight, sealed voids, inverted parts, islands, holes through a hollow wall. `blender-clay-sheet` renders clay views beside the reference; `blender-flatten` exports procedural materials as flat glTF values. Details in [docs/SCULPT.md](docs/SCULPT.md).
- **Sprites from 3D.** `sprite-render` draws a GLB at your game's camera angle from as many sides as you ask for, every animation, one shared scale, with a sheet and per-frame anchors. `pixel-art`, `image-cutout` and `sprite-slice` finish the job.
- **Materials from words or pictures.** `texture-generate` turns a prompt into a tileable PBR set through comfy-forge; `texture-tileable` and `texture-pbr` do the same to a picture you already have, with no model at all; `texture-procedural` exports a Material Maker node graph (43 examples included) as engine-ready maps and a material file for Godot, Unity, Unreal, Blender or glTF.
- **Collision that is proven, not guessed.** `mesh-collision` adds convex hulls Godot imports as collision; `physics-check` drops the asset in headless Godot with Jolt Physics and checks it is stable, does not tunnel through the floor and comes to rest. `navmesh-check` bakes a Recast navmesh over a level and checks it is connected and every spawn point can reach the rest. `glb-web` packs a GLB for browsers (meshopt, KTX2/WebP) and proves it decodes.
- **Terrains for any engine.** `terrain-generate` samples Godot's FastNoiseLite into mountains, hills, plains or islands with thermal erosion, and writes a 16-bit heightmap, splat weights, a normal map and a preview laid out for Unreal (Landscape sizes, weightmaps, scale), Unity (an editor importer script) or Godot (Terrain3D regions and a scene, reloaded in Godot as proof).
- **Voice, sound effects and music, checked.** Local Apache-2.0 models design and clone voices, speak nonverbals and make effects; Whisper checks the words, CLAP checks the prompt, and the best take is trimmed, levelled and encoded. `audio-music-edit` changes a track you already have: a new stretch, a longer ending, a seamless loop, one instrument out or in.
- **See it, then judge it.** `look` turns any result into pictures: a model from ten sides with its wireframe and a strip per animation, a sound as waveform and spectrogram, a clip as timed frames. `review` records the verdict, who gave it and the exact files it was about, says which sides nobody looked at, and lapses when they change. A person or an AI model can do both.
- **Good from every side, not only the front.** A picture pasted over a simple shape matches its reference and falls apart when you walk around it. With [eyeproof](docs/PROVIDERS.md#eyeproof-eyeproof) installed, every finished model is measured from twelve sides for projected or smeared paint, flat or bare sides, holes and clipping parts, and the sheet is kept with the asset. A recipe that rebuilds a mesh leaves a look open instead of ending silently.
- **Your own Blender code, same guarantees.** `blender-script` runs Blender Python that you or your agent wrote as a normal job, with records, checks, previews and engine export, for everything no recipe covers.
- **No built-in ceiling.** Budgets, sizes, lengths and counts are defaults you can change. Model names and variants come from the tools you have installed, and `comfy-workflow` runs any ComfyUI workflow, so a new model works without an AssetForge update. Only format, engine and memory facts are refused, with the reason.
- **Honest evidence.** Structural validation, official glTF validation, export packaging and engine import are four separate claims. An export never says an engine loaded the file; `engine-check` actually launches Godot, Unreal or Unity to prove it.
- **JSON everywhere.** Every command takes `--json` (`mcp` and `gimp-mcp` are the exceptions: they are stdio servers). Success is one JSON document on stdout with stderr empty. A command that cannot do its job prints one `{"error": {...}, "fix": ..., "next": ...}` envelope on stdout, stderr empty, with the message, the exit code, what to do and the exact command to run next; a command whose job is a report (`doctor`, `verify`, `validate`, `export`, `probe`, `engine-check`) prints that report with its FAIL status and exits `5`. Exit codes are stable (`0` ok, `2` usage, `3` missing, `4` provider unavailable, `5` validation or budget failure, `6` run failure).
- **One command proves it works.** `assetforge verify` runs every self-check (payload, recipe tables, a real end-to-end run in a temporary project, each provider's probe) and ends with a `failures` list; `--quick` is the few-second version for iterating.

```text
$ assetforge probe enchanted-fire-sword.glb
  triangles    21856
  meshes       61
  materials    12
  validation   PASS
  fits generic  yes
  fits godot    yes
  fits roblox   yes      (20,000 is the limit for one mesh; the largest here has far fewer)
next: assetforge run glb-optimize --input "enchanted-fire-sword.glb"
```

## Install

**Windows:** download the source zip from the [latest release](https://github.com/SenjuWoo/AssetForge/releases/latest), extract it and run `START-HERE.bat`. It creates a repo-local `.venv`, installs Pillow for the image recipes and runs `doctor`. Each release carries `SHA256SUMS` and a build attestation ([verifying a download](SECURITY.md#verifying-a-download)). Or from a shell:

```powershell
git clone https://github.com/SenjuWoo/AssetForge
cd AssetForge
powershell -ExecutionPolicy Bypass -File Install.ps1 -WithImages -WithNodeTools
.\assetforge.cmd doctor
```

Add `-AddToPath` to put the checkout's `bin` folder on your user PATH: `assetforge` then works from cmd, PowerShell and Git Bash in new terminals. Later installs keep it; `-Uninstall` removes it.

**Linux / macOS (Python 3.11+):**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[images]"
assetforge doctor
npm ci --prefix node-tools && ln -s node-tools .tools   # optional: glTF-Transform and the Khronos validator, pinned
```

The installer needs Python 3.11 or newer (`python` or the `py` launcher) and writes only inside the AssetForge folder. `-WithNodeTools` installs the pinned glTF-Transform and Khronos validator into `.tools` with `npm ci`. It does not install Blender, ComfyUI or model weights: `doctor` finds what you have and names the variable that selects anything it cannot find (`BLENDER_EXE`, `GODOT_EXE`, `GLTFPACK_EXE`, `TERRAIN3D_ADDON`, `FFMPEG_EXE`, `MAGICK_EXE`, `COMFY_FORGE_ROOT`, `BLENDER_SKILLS_ROOT`). A missing optional provider is a `WARNING`, and only the recipes that need it exit with code `4`.

| Optional provider | Unlocks |
|---|---|
| Blender 5.2+ | `mesh-convert`, `mesh-gameready`, `mesh-lattice`, `sprite-render`, the `blender-*` recipes |
| [blender-skills](https://github.com/EL4CTEO/blender-skills) | the Blender QA gate, PBR presets, export pipelines, LODs, retopology and UV packing |
| Blender MCP 2.7.0 (`mcp-for-blender`, pinned, optional) | nothing in AssetForge — live-Blender control for an agent chat; `doctor` reports uvx and the addon protocol |
| Node.js (+ glTF-Transform, Khronos validator in `.tools`) | `glb-optimize`, official glTF conformance, the `glb-web` decode check |
| [gltfpack](https://github.com/zeux/meshoptimizer) 1.3 (`assetforge tool-setup gltfpack`) | `glb-web` |
| [Terrain3D](https://github.com/TokisanGames/Terrain3D) 1.1.0 (`assetforge tool-setup terrain3d`) | `terrain-generate --set target=godot` |
| comfy-forge | `texture-generate`, `sprite-generate`, `comfy-generate`, `comfy-3d`, `comfy-workflow`, `audio-music` |
| Godot 4 (4.4+ for Jolt) | `engine-check` (headless import and load), `physics-check` and `mesh-collision` (Jolt drop test), `navmesh-check` (Recast bake), `terrain-generate` (FastNoiseLite sampling) |
| [Material Maker](https://github.com/RodZill4/material-maker) 1.8 (`assetforge material-maker-setup`) | `texture-procedural` |
| Unreal Engine 5.9 | `engine-check --engine unreal` (headless Interchange import, saved assets loaded and measured in a second process); built-in Unreal MCP route reported by `engines` |
| Unity 6 | `engine-check --engine unity` (batch-mode import with glTFast, loaded and measured in a second process; needs an active licence); `export --target unity` package; Unity's own MCP route reported by `engines` |
| GIMP 3 + [gimp-mcp](https://github.com/gimp-mcp/gimp-mcp) plug-in | `gimp-cutout` (fuzzy-select background removal) and `gimp-text` (text layers with drop shadow) |
| FFmpeg | audio finishing and measurement, `teardown-film` video |
| ImageMagick | DDS output with mipmaps |
| uv + `assetforge audio-setup` | `audio-voice` and `audio-sfx` (about 35 GB: 5.5 GB of runtimes, the rest model weights) |
| uv + `assetforge audio-setup music-edit` | `audio-music-edit` (about 12 GB) |
| uv + `assetforge motion-setup [kimodo] [motionbricks]` | `motion-generate`, `motion-inbetween` (NVIDIA card) |

**Update:** `Update.ps1` updates a Git checkout fast-forward only (it refuses to run on uncommitted changes) and a release-zip install by downloading the latest release and checking its SHA-256; either way it then rebuilds `.venv`, keeps Pillow and the Node tools if you had them, and keeps the previous environment as `.venv.prev`. `Install.ps1 -Rollback` swaps back to it. **Uninstall:** `Install.ps1 -Uninstall` removes `.venv`, `.tools` and the install record; delete the AssetForge folder to remove the rest. The only thing written outside it is what you created on purpose: the audio runtimes and model cache under `~/.assetforge/audio` (or `ASSETFORGE_AUDIO_HOME`) and your own project folders.

## A short tour

```text
assetforge probe model.fbx                          # what is it, what fits, what to run next
assetforge init .                                   # once per project; every write goes under it
assetforge run mesh-convert --input model.fbx       # anything Blender reads, to one validated GLB
assetforge run mesh-gameready --input mesh=model.glb
assetforge run sprite-render --input model.glb --set directions=8 --set pitch=30
assetforge run texture-generate --set "prompt=worn oak floor planks" --set name=oak-planks
assetforge run audio-sfx --set "prompt=a steel sword swinging through the air" --set name=swing
assetforge look ASSET                               # pictures of the result, whatever it is
assetforge review ASSET --verdict pass --by me --note "clean silhouette, no seams"
assetforge validate ASSET --json                    # or a loose .glb path, no project needed
assetforge export ASSET --target godot --dry-run --json
assetforge engine-check model-gameready.glb          # Godot 4 imports and loads it
assetforge engine-check model-gameready.glb --engine unreal   # Unreal 5.9 imports it headlessly
assetforge engine-check model-gameready.glb --engine unity    # Unity 6 does the same with glTFast
assetforge engines --print-config                   # each engine's live-MCP snippet for every agent host
```

Add `--dry-run` to any `run` to see the steps and every provider it would call before anything happens. On a failure, `assetforge status --last --json` shows the failed step with the tool's own message.

Here the showcase sword goes through that loop for real: `mesh-gameready` collapses it, `probe` checks the result, `sprite-render` draws it.

![Terminal: assetforge run mesh-gameready collapses the sword from 21,856 to 16,951 triangles under the 20,000 cap with glTF validation PASS=14, FAIL=0; probe on the result now fits generic, Godot, Minecraft and Roblox; sprite-render writes 8 frames and one sheet](docs/presentation/screenshot-pipeline.png)

The same recipes on the same sword, from a separate run with larger frames, laid out side by side and labelled (the renders themselves are not retouched). Panels 1 and 2 are top-down `sprite-render` frames of the source and the game-ready GLB:

![Outputs of AssetForge recipes on the enchanted fire sword, rendered by Blender: the source GLB at 21,856 triangles beside the mesh-gameready result at 16,951 triangles, which looks the same; a 64-pixel pico8 pixel-art sprite made from the game-ready render; and the game-ready sword in 8 facings at a 30 degree camera from sprite-render](docs/presentation/asset-pipeline.png)

## Recipes

56 built-in recipes, all declarative JSON. The full table with every parameter is in [docs/RECIPES.md](docs/RECIPES.md); the evidence behind each one is in [docs/CAPABILITIES.md](docs/CAPABILITIES.md).

| Need | Recipe |
|---|---|
| Any mesh to one validated GLB | `mesh-convert` (FBX, OBJ, STL, PLY, glTF, USD, Alembic, `.blend`; rigs and animations kept) |
| Inspect, validate, optimize a GLB | `glb-inspect`, `glb-optimize` |
| To a triangle budget | `mesh-gameready` (`budget=game` 20,000, `hero` 30,000, `accessory` 4,000, `character` 100,000, `full` keeps all; or `tris=<yours>`) |
| Reshape a character's proportions | `mesh-lattice` (3D/Grease Pencil cage in Blender), `image-lattice` (2D cage on a picture): `region=hips\|thighs\|chest\|waist\|belly\|glutes\|hourglass` |
| Secondary motion for chest, hair, skirts | `mesh-jiggle` (secondary bones + baked spring keys, no addon at runtime) |
| Motion on your character | `motion-generate` (text to BVH, Kimodo), then `motion-retarget` (BVH onto your rig, animated GLB) |
| Join, loop or steer motion clips | `motion-inbetween` (MotionBricks) |
| A written asset list to recipe runs | `assetforge probe SPEC.md` ([claude-code-game-studios](https://github.com/donchitos/claude-code-game-studios) asset specs) |
| A printable model from shapes in JSON | `sdf-sculpt` (signed-distance tree, measured profiles, noise, region masks, hollow shells with an open rim; [docs/SCULPT.md](docs/SCULPT.md)) |
| An organic hero asset with baked maps | `organic-hero` (sculpt, layered material, Cycles bake to a lighter game GLB; [docs/ORGANIC-PROPS.md](docs/ORGANIC-PROPS.md)) |
| 3D-print checks, any triangle count | `print-qa`, `blender-qa --set profile=print` |
| Clay form review beside the reference | `blender-clay-sheet` |
| A `.blend` with procedural materials to GLB | `blender-flatten` (flat values, or `bake=2048` texture maps with shape keys kept) |
| Edit a picture by prompt | `image-edit` (comfy-forge/SwarmUI img2img at native size; chain after `image-lattice` to repaint stretched shading) |
| A 3D model from a picture | `comfy-3d` |
| A rigged character base from a portrait (WIP, optional) | `character-generate` |
| Anything else in Blender, in your own Python | `blender-script` ([docs/RECIPES.md](docs/RECIPES.md#blender-script)) |
| Sprites of a 3D model | `sprite-render` |
| A sprite from words | `sprite-generate`, then `pixel-art` for a pixel game |
| A sprite from a picture | `image-cutout`, `pixel-art`, `sprite-slice`, `sprite-atlas` |
| A material from words | `texture-generate` |
| A procedural material from a node graph | `texture-procedural` (Material Maker; 43 example graphs; Godot, Unity, Unreal, Blender, glTF) |
| Collision, proven in a physics engine | `mesh-collision` (convex hulls Godot imports as collision), `physics-check` (Jolt drop test in headless Godot) |
| Level walkability, proven by a navmesh bake | `navmesh-check` (Recast through headless Godot: islands, coverage, spawn reachability, saved `NavigationMesh`) |
| A seamless or PBR version of a picture | `texture-tileable`, `texture-pbr`, `texture-pack` (ORM) |
| A terrain heightmap with splat layers for Unreal, Unity or Godot | `terrain-generate` (presets, thermal erosion, 16-bit PNG/RAW, Terrain3D regions reloaded in Godot) |
| A small GLB for a web page | `glb-web` (gltfpack: meshopt geometry, KTX2 or WebP textures, three.js/Babylon loader code) |
| Resize, re-encode, DDS, TGA | `image-prep` |
| One finish over a picture from mixed sources | `image-finish` |
| Fuzzy-select cut-out or text in GIMP | `gimp-cutout`, `gimp-text` |
| Voice lines, effects, music | `audio-voice`, `audio-sfx`, `audio-music`, `audio-process` |
| Change music you have: new stretch, extend, loop, cover, stems | `audio-music-edit` |
| Blender skills pipeline and QA gate | `blender-pipeline`, `blender-qa`, `blender-optimize`, `blender-retopo-uv`, `blender-sample` |
| comfy-forge renders | `comfy-generate`, `comfy-import` |
| Any other ComfyUI workflow: video, speech, segmentation, a model released today | `comfy-workflow` |
| img2threejs and teardown | `img2threejs-probe`, `img2threejs-codegen`, `teardown-build`, `teardown-film` |

![Terminal (0.9.1, when there were 31 recipes): assetforge recipes lists them from audio-music to texture-tileable; assetforge run texture-pbr on a 256 px PNG succeeds with one material: base colour, normal (OpenGL), height, roughness, occlusion, metallic and ORM](docs/presentation/screenshot-recipes.png)

Guides: [game-ready meshes](docs/GAME-READY.md) · [textures and sprites](docs/TEXTURES-SPRITES.md) · [audio](docs/AUDIO.md) · [lattice reshaping](docs/LATTICE.md).

## Commands

```text
assetforge --version
assetforge brief [--refresh] [--json]          cold start: state, providers, every recipe in one line, next command
assetforge doctor [--full] [--json]
assetforge verify [--quick] [--json]
assetforge capabilities [--refresh] [--full] [--json]
assetforge providers [--refresh] [--full] [--json]
assetforge plan REQUEST...                      route a plain-language goal to recipes and commands (always JSON)
assetforge blender-skills [--route NAME] [--full] [--json]
assetforge probe PATH [--json]
assetforge audio info|trim|first-event|loop|muffle|fade SRC [OUT] [options] [--json]
assetforge video info|edit|loop|retime|timecode|timecode-read|frames SRC [OUT] [options] [--json]
assetforge init [path] [--name NAME] [--json]
assetforge recipes [list | RECIPE | show RECIPE] [--search WORDS] [--compact] [--full] [--json]
assetforge run RECIPE [--input PATH | NAME=PATH] [--set KEY=VALUE] [--asset NAME] [--dry-run] [--detach] [--json]
assetforge status [JOB_ID | --last] [--wait SECONDS] [--summary] [--tail N] [--json]
assetforge jobs [--active] [--limit N] [--json]
assetforge cancel JOB_ID [--json]
assetforge look [ASSET | JOB_ID | FILE ...] [--views LIST] [--reference PICTURE] [--animations LIST] [--size PX] [--out DIR] [--json]   pictures of any result
assetforge review [ASSET | JOB_ID] [--verdict pass|fail --by WHO --note TEXT] [--check ID] [--json]             record what the look found
assetforge inspect ASSET [--json]
assetforge validate ASSET|FILE.glb [--reference PICTURE] [--front DEG] [--flat] [--expect-genus N] [--json]
assetforge measure-profile PHOTO --scale M_PER_PX [--rows A:B] [--mode red|dark|light|alpha] [--out FILE] [--json]
assetforge fidelity FILE.glb --profile FILE [--overlay PNG] [--json]
assetforge export ASSET --target roblox|godot|unreal|unity|generic|minecraft [--namespace NS] [--dry-run] [--json]
assetforge audio-setup [speech|sfx|kokoro ...] [--list] [--link] [--device auto|cuda|cpu] [--json]
assetforge engine-check FILE.glb [--engine godot|unreal|unity] [--timeout S] [--json]
assetforge engines [--engine unreal|unity|godot] [--print-config] [--refresh] [--json]
assetforge mcp [--print-config]                 AssetForge's MCP server on stdio (print-config: host snippets)
assetforge gimp-mcp [--root GIMP_MCP_CHECKOUT]        # MCP server on stdio, headless GIMP behind it
```

Listings (`doctor`, `capabilities`, `providers`, `recipes --json`, `blender-skills`) stay under 8 KB by default and print everything with `--full`; JSON is compact when piped. Long runs detach: `run --detach` returns the job id at once, `status <id> --wait N` polls it (exiting with the job's own code), `cancel` stops it and its tools. The agent surface (brief, detached jobs, the MCP tools) is documented in [docs/AGENT-SURFACE.md](docs/AGENT-SURFACE.md); the runbook is [AGENTS.md](AGENTS.md).

`assetforge engines` reports the installed Unreal 5.9, Unity 6 and Godot 4 builds and their live-MCP routes — Unreal 5.9's built-in Unreal MCP (`http://127.0.0.1:8000/mcp`; the Unreal Assistant panel runs Claude Code, Codex, Cursor, OpenCode or a custom ACP agent), Unity's own `unity mcp` (Unity-MCP as the alternative) and godot-mcp (`assetforge tool-setup godot-mcp` builds its fixed version). `--print-config` prints the registration snippet for Claude Code, Codex, Antigravity, Hermes, Grok, Kimi and generic JSON. It is read-only: nothing is registered or started until that engine is in use.

On Windows without an activated environment and without `-AddToPath`, call `assetforge.cmd` from the AssetForge folder. `--set` values are typed by the recipe: a boolean takes `true/false`, `yes/no`, `on/off` or `1/0`, and anything else (such as `ture`) is a usage error, not `false`.

## How it works

```text
project/
  assetforge.json
  assets/<asset-id>/
    asset.json          manifest: inputs, artifacts, provenance, validation
    inputs/             copies of the sources; a source file is never modified
    outputs/  previews/  exports/
  .assetforge/jobs/<job-id>/
    job.json  run.log   per-step status, errors and tool versions
```

- **Recipes are data.** A recipe can only name implemented step kinds; the file cannot carry a shell string or code. `blender-script` runs the script you pass it, and `ASSETFORGE_ALLOW_SCRIPTS=0` switches that off. External tools are called with argument lists, explicit working directories and timeouts.
- **Paths stay inside the project.** Artifact paths are project-relative and rejected if absolute, missing or escaping the project (`..` and symlinks included).
- **Evidence is tiered.** Every check is `PASS`, `WARNING`, `FAIL` or `NOT_TESTED`, and a `NOT_TESTED` check is never reported as passed. Generated pictures and sounds carry `GEN-VISUAL` / `AUDIO-LISTEN` `NOT_TESTED` until someone looks or listens and `review` records it; `validate` names what is still open (`open_looks`) beside its result.
- **Nothing leaves the machine.** AssetForge never uploads to Roblox, Godot, Unreal, Unity or any account and stores no credentials. Audio models run locally; their weights download from Hugging Face on first use.

Architecture: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Capability status, providers, the recommended Blender (blender-skills) and comfy-forge workflows, and the security boundaries: [docs/CAPABILITIES.md](docs/CAPABILITIES.md).

## Showcase

![The enchanted fire sword: a low-poly blade with a glowing ember core, raised runes, a bat-wing crossguard, a wrapped hilt and floating sparks, rendered in Blender on black](examples/assets/enchanted-fire-sword.png)

A stylized prop built directly in Blender: `examples/assets/enchanted-fire-sword.glb`, with a reproducible generator (`examples/generate-enchanted-fire-sword.py`) for the faceted blade shell, ember layers, raised runes and scrollwork, bat-wing crossguard, wrapped hilt, finial and floating sparks. It is 21,856 triangles over 61 meshes and fits every export budget as shipped, Roblox's per-mesh limit included. Roblox Studio import was not run, so engine integration there stays `NOT_TESTED`. The concept exploration was generated locally through comfy-forge; the GLB itself is project-owned procedural geometry.

## Ultimate AI Starter Bundle

AssetForge stands alone. It can also be registered as a companion of the Ultimate AI Starter Bundle, which then routes asset work to it; AssetForge keeps ownership of its installation, updates, diagnostics and releases, and no bundle files are modified by this repository. Contract: [docs/UABS-INTEGRATION.md](docs/UABS-INTEGRATION.md) and `integration/COMPANIONS.asset-forge.json`.

## Documentation

- [Capabilities, providers and workflows](docs/CAPABILITIES.md) · [Architecture](docs/ARCHITECTURE.md) · [Providers](docs/PROVIDERS.md) · [Recipes](docs/RECIPES.md) · [Agent surface: brief, detached jobs, MCP](docs/AGENT-SURFACE.md)
- [Game-ready meshes](docs/GAME-READY.md) · [Textures and sprites](docs/TEXTURES-SPRITES.md) · [Audio](docs/AUDIO.md)
- [Upstream evaluations](docs/UPSTREAM-EVALUATIONS.md) · [Bundle integration](docs/UABS-INTEGRATION.md) · [Third-party notices](docs/THIRD-PARTY-NOTICES.md)
- [Changelog](CHANGELOG.md) · [Security](SECURITY.md) · [Decisions](DECISIONS.md) · [Quality](QUALITY.md) · [Release process](RELEASE.md) · [State](https://github.com/SenjuWoo/AssetForge/blob/main/STATE.md) · [Open work](https://github.com/SenjuWoo/AssetForge/blob/main/PLAN.md)

## License

MIT. See [LICENSE](LICENSE).
