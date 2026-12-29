# Recipes

Recipes are declarative JSON. They name step kinds implemented in `src/assetforge/runner.py`; a recipe file cannot introduce shell commands or code of its own. Project recipes in `<project>/recipes/` override built-ins by id. For work no recipe covers, write the Blender Python yourself and run it with [`blender-script`](#blender-script).

Numbers in the parameter tables are defaults, not advice from the engine. Where a value is refused, the message names the format, engine or memory reason and the setting that moves it.

## `image-prep`

Inspect, resize/re-encode and thumbnail a raster image.

| Parameter | Type | Default |
| --- | --- | --- |
| `format` | `png`, `jpeg`, `webp`, `tga`, `dds` | `png` |
| `dds_compression` | `auto`, `dxt1`, `dxt5`, `none` | `auto` |
| `mipmaps` | boolean (DDS) | `true` |
| `width` | integer | `0` (keep) |
| `height` | integer | `0` (keep) |
| `quality` | integer | `90` |
| `thumbnail` | integer | `256` |

```bash
assetforge run image-prep --input source.png --set width=512 --set format=webp
```

Alpha is preserved for PNG/WebP/TGA. JPEG output flattens alpha onto white and records a warning. DDS needs ImageMagick; `auto` picks DXT5 for a picture with alpha and DXT1 without. Width and height above 16384 px are refused.

## `texture-pack`

Combine three grayscale maps into one RGB texture: R=occlusion, G=roughness, B=metallic. Maps must share the occlusion map's dimensions; mismatches fail unless `resize` is explicitly enabled. The result is **linear data**, not sRGB color — keep base color and other color maps separate.

| Parameter | Type | Default |
| --- | --- | --- |
| `resize` | boolean | `false` |

```bash
assetforge run texture-pack \
  --input occlusion=ao.png \
  --input roughness=rough.png \
  --input metallic=metal.png
```

Use `--set resize=true` only when resampling every channel to the occlusion size is acceptable; the job records a warning.

## `sprite-atlas`

Pack every image in a folder (sorted by filename) into a grid. Frames are copied into the asset before the atlas is built, and `atlas.json` records the cell size, padding, columns and frame rectangles plus source hashes in the job record. Alpha is preserved. A sheet may be up to 16,384 px a side (the largest Direct3D 12 texture; many games target 4,096 or 8,192) and may use 6 GiB of memory while it is built (`ASSETFORGE_IMAGE_MEMORY_GB` changes that). The number of frames is not limited.

| Parameter | Type | Default |
| --- | --- | --- |
| `columns` | integer | `4` (`0` = a near-square sheet, for long animations) |
| `padding` | integer | `2` |

```bash
assetforge run sprite-atlas --input path/to/frames --set columns=4
```


## `glb-inspect`

Record geometry statistics and structural checks. The source mesh becomes the primary deliverable.

```bash
assetforge run glb-inspect --input model.glb
```

## `glb-optimize`

Run glTF-Transform with conservative flags, validate the result, compare both files and set the optimized mesh as the primary deliverable.

| Parameter | Type | Default |
| --- | --- | --- |
| `timeout` | integer | `300` |

```bash
assetforge run glb-optimize --input model.glb
```

Requires the glTF-Transform provider. Missing provider exits `4`. This recipe does not decimate. A 700,000-triangle GLB stays 700,000 triangles.

## `glb-web`

Packs a GLB for a web page with gltfpack (meshoptimizer): meshopt-compressed, quantized geometry and textures as KTX2/BasisU (`textures=ktx2`, default), WebP (`webp`) or untouched (`keep`). Node names, material names and extras are kept (`-kn -km -ke`); gltfpack drops mesh names, which engines and three.js do not address.

| Parameter | Type | Default |
| --- | --- | --- |
| `textures` | `ktx2`, `webp`, `keep` | `ktx2` |
| `texture_quality` | 1-10 | `8` |
| `texture_limit` | px a side, 0 = none | `0` |
| `simplify` | ratio, 1.0 = every triangle | `1.0` |
| `timeout` | integer | `300` |

```bash
assetforge tool-setup gltfpack            # once: pinned 1.3, SHA-256 checked, into .tools
assetforge run glb-web --input model.glb
assetforge run glb-web --input model.glb --set textures=webp --set texture_limit=1024
```

Checks: `WEB-PACK` (bytes before and after; a WARNING when the result is not smaller, as with a tiny file), `WEB-DECODE` (glTF-Transform reads the packed file back; at `simplify=1` it draws as many triangles as the source; node and material names kept), `WEB-EXT` (every required extension and the loader it needs), `WEB-TEXTURES` (every image is KTX2 or WebP as asked), `GLB-014` and `WEB-RENDER` `NOT_TESTED` (the glTF validators do not decode meshopt buffers; nothing renders the page). Writes `LOADER.md` with the three.js (`setMeshoptDecoder`, `KTX2Loader`) and Babylon.js setup. The 830 KB example sword packs to 143 KB with all 21,856 triangles.

This is the browser deliverable. Godot 4.8 and Unreal 5.9 refuse meshopt geometry, Unreal also KTX2 and WebP textures, and Unity's glTFast needs extra packages and reads no WebP, so engines take the `glb-optimize` output. `export` says so: it refuses the packed file, or names the package Unity needs ([what export changes](GAME-READY.md#what-export-changes-for-each-engine)). Missing gltfpack exits `4` and names `tool-setup gltfpack`.

## `mesh-convert`

Import a mesh in Blender and write one GLB, then inspect and validate it. Rigs, skin weights and animations are kept. The source is read where it lies, so an `.obj` finds its `.mtl` and a `.gltf` finds its `.bin` and textures; the project keeps a copy of the main file as provenance.

| Parameter | Type | Default |
| --- | --- | --- |
| `animations` | boolean | `true` |
| `timeout` | integer | `900` |

Formats: `.fbx`, `.obj`, `.stl`, `.ply`, `.gltf`, `.glb`, `.usd`, `.usda`, `.usdc`, `.usdz`, `.abc`, `.blend`, and `.dae` where the Blender build still has a Collada importer. The importer is looked up at run time; a format the build cannot read fails with exit `6` and the importer's own message.

```bash
assetforge probe model.fbx
assetforge run mesh-convert --input model.fbx
assetforge run mesh-convert --input model.fbx --set animations=false
```

Needs the Blender provider. Missing Blender exits `4`.

## `mesh-gameready`

Import a GLB in Blender, collapse it to a triangle budget, fit textures, validate, and compare. Which budget fits which engine: [GAME-READY.md](GAME-READY.md).

| Parameter | Type | Default |
| --- | --- | --- |
| `budget` | `game`, `hero`, `accessory`, `character`, `full` | `game` (20,000 triangles, Roblox's limit for one mesh; texture 2048) |
| `tris` | integer | `0` (use the budget; any other number is your own budget) |
| `texture` | integer px, 64-16384 | `0` (use the budget; any other number is used as given) |
| `bake` | `auto`, `off`, 512 to 8192 | `auto` (bake the source's detail into maps when more than half the triangles go; `MESH-DETAIL` measures the result) |
| `animations` | boolean | `true` (keep skeletal and morph animation; shape keys are rebuilt on the collapsed mesh) |
| `expect_genus` | string | empty (report only; a number fails `GLB-019` on another genus) |
| `timeout` | integer | `900` |

```bash
assetforge run mesh-gameready --input mesh=model.glb
assetforge run mesh-gameready --input mesh=model.glb --set budget=character
assetforge run mesh-gameready --input mesh=model.glb --set tris=250000 --set texture=4096
```

Needs the Blender provider. Missing Blender exits `4`. `glb-optimize` is a different, conservative pass and does not replace this recipe.

## `blender-sample`

Build a deterministic bevelled cube in headless Blender and export GLB. This is a small provider smoke test, not the QA-gated production pipeline.

| Parameter | Type | Default |
| --- | --- | --- |
| `timeout` | integer | `240` |

Requires Blender. Missing provider exits `4`.

## `blender-pipeline`

Build a procedural crate, apply an upstream `blender-pbr-materials` preset, run the mandatory `blender-asset-qa` gate, write random, wire and material review sheets from seven sides, export GLB through `blender-export-pipelines`, optimize with glTF-Transform and validate.

| Parameter | Type | Default |
| --- | --- | --- |
| `preset` | string | `wood` |
| `warning_note` | string | empty (warnings fail the gate) |
| `visual_review` | `pending`, `approved` | `pending` |
| `approval_note` | string | empty (required when approved) |
| `timeout` | integer | `600` |

```bash
assetforge run blender-pipeline
assetforge run blender-pipeline --set visual_review=approved --set "approval_note=Inspected every side on the three sheets"
assetforge export ASSET --target godot
```

Requires Blender, `blender-skills` and glTF-Transform. A QA error fails the job. Warnings fail unless `warning_note` records why each is acceptable. Review sheets are generated as `BLENDER-QA-RENDER`; `BLENDER-QA-VISUAL` is `NOT_TESTED` until plain visual review is explicitly approved. The pipeline exports 108 triangles in the tested revision and records QA numbers plus project-relative review paths in the asset.

## `blender-qa`

Run `blender-asset-qa` and review shots (random colours, wireframe and, when the file has materials, the materials; front, right, back, left, top, bottom and three-quarter) against an existing `.blend`. Use this as a gate for assets produced by other Blender workflows.

| Parameter | Type | Default |
| --- | --- | --- |
| `profile` | `game`, `render`, `print`, `roblox` | `game` |
| `object` | string, space-separated | empty (every mesh in the file) |
| `warning_note` | string | empty (warnings fail the gate) |
| `rim_below`, `rim_margin` | metres | empty (print profile: the open rim of a hollow shell) |
| `visual_review` | `pending`, `approved` | `pending` |
| `approval_note` | string | empty (required when approved) |
| `timeout` | integer | `300` |

```bash
assetforge run blender-qa --input blend=asset.blend --set object=SM_Crate
assetforge run blender-qa --input blend=asset.blend --set visual_review=approved --set "approval_note=..."
```

Any QA error fails the job. Warnings require `warning_note`. Review sheets are written even when QA fails, so the failure is inspectable. This recipe records reports and previews only; it does not export a mesh.

`profile=print` runs upstream's print profile with no triangle cap and then AssetForge's own print checks (`print-qa`), even when upstream already failed, so a sealed cavity that upstream calls "normals pointing inward" is named as a sealed void before the job fails. See [SCULPT.md](SCULPT.md).

## `blender-optimize`

Run a whitelisted `blender-game-optimization` operation on an existing `.blend`. Input is copied into the asset; mutating `make-lods` writes a new `blender-make-lods.blend` artifact and never overwrites the input.

| Parameter | Type | Default |
| --- | --- | --- |
| `operation` | `mesh-stats`, `make-lods` | `mesh-stats` |
| `objects` | string, space-separated | empty (all meshes) |
| `budget` | `mobile`, `roblox`, `web`, `vr`, `console`, `pc` | empty |
| `ratios` | string, space-separated | `0.5 0.25 0.125` |
| `symmetry` | boolean | `false` |
| `cleanup` | boolean | `false` |
| `rename` | boolean | `false` |
| `collection` | string | empty |
| `timeout` | integer | `300` |

```bash
assetforge run blender-optimize --input blend=asset.blend --set operation=mesh-stats --set budget=roblox
assetforge run blender-optimize --input blend=asset.blend --set operation=make-lods --set "ratios=0.5 0.25" --set cleanup=true
```

`mesh-stats` reports triangles, draw calls and textures against the selected budget. `make-lods` creates `*_LOD1`, `*_LOD2`, ... copies using upstream Decimate. The output is intermediate; run `blender-qa` and `blender-pipeline`/export after mutation.

## `blender-retopo-uv`

Run a whitelisted `blender-retopology-uv` operation on an existing `.blend`. Input is copied into the asset; mutating operations write a new `blender-<operation>.blend` artifact and never overwrite the input.

| Parameter | Type | Default |
| --- | --- | --- |
| `operation` | `auto-retopo`, `uv-pack`, `texel-density` | `uv-pack` |
| `objects` | string, space-separated | empty (all meshes) |
| `method` | `quadriflow`, `decimate`, `planar` for retopo; `smart`, `seams`, `min_stretch` for UVs | `decimate` for retopo, `smart` for UVs |
| `tris` | integer | `10000` |
| `voxel` | string | empty (auto) |
| `symmetry` | boolean | `false` |
| `angle` | string | `66.0` |
| `seams_from_sharp` | string | empty |
| `res` | integer | `2048` |
| `margin_px` | integer | `8` |
| `lightmap` | boolean | `false` |
| `shape` | `AABB`, `CONVEX`, `CONCAVE` | `AABB` |
| `target` | string, px/m | empty (report only) |
| `timeout` | integer | `300` |

```bash
assetforge run blender-retopo-uv --input blend=dense.blend --set operation=auto-retopo --set method=decimate --set tris=5000
assetforge run blender-retopo-uv --input blend=asset.blend --set operation=uv-pack --set method=smart --set res=2048
assetforge run blender-retopo-uv --input blend=asset.blend --set operation=texel-density --set res=2048
assetforge run blender-retopo-uv --input blend=asset.blend --set operation=texel-density --set target=512
```

`auto-retopo` creates `<name>_low` copies. `uv-pack` creates/packs UVs (and a lightmap UV2 when requested). `texel-density` reports density unless `target` is supplied, in which case it writes a scaled/repacked `.blend`. None of these recipes claims engine-import success or visual approval.

## `comfy-generate`

Delegate one render to an installed comfy-forge.

| Parameter | Type | Default |
| --- | --- | --- |
| `prompt` | string, required | — |
| `preset` | string | `Anima - Author Daily (Euler + SGM)` |
| `model` | string | empty (owner default) |
| `width` | integer | `1024` |
| `height` | integer | `1024` |
| `seed` | integer | `-1` |
| `count` | integer | `1` |
| `steps`, `cfg` | integer, number | `0`, empty (the preset's) |
| `name` | string | empty (the first words of the prompt name the files) |
| `negative`, `lora`, `upscale` | string | empty |
| `transparent`, `seamless` | boolean | `false` |
| `creativity` | 0-1, with `--input init=<picture>` | empty |
| `backend` | `auto`, `running`, `start` | `auto` |
| `timeout` | integer | `900` |

```bash
assetforge run comfy-generate --set "prompt=weathered steel texture, top-down"
```

Output is written inside the asset. The owner's presets and models are not changed. `backend=auto` uses a running SwarmUI or starts comfy-forge's own without a browser and stops it after the job. `negative`, `lora`, `upscale`, `transparent`, `seamless` and image to image are passed only to a comfy-forge whose `image-stack.ps1` declares them (0.11.0 or later); an older one is refused before anything renders. `image-generation.json` records the prompt, seed and settings.

**Recommended for free local texture work:** comfy-forge owns installation, models and presets; AssetForge delegates the render, then `texture-pack` can combine the generated maps into an ORM texture. AssetForge never installs or redistributes models.

## `comfy-import`

Copy the newest images from a comfy-forge output folder into an asset.

| Parameter | Type | Default |
| --- | --- | --- |
| `limit` | integer | `1` |
| `thumbnail` | integer | `256` |

```bash
assetforge run comfy-import --input path/to/comfy-forge/out
```

## `img2threejs-probe`

Run the upstream technical probe and store its JSON.

```bash
assetforge run img2threejs-probe --input reference.png
```

This is a probe, not reconstruction. It answers technical suitability questions and does not create a 3D model.

## `img2threejs-codegen`

Run the upstream deterministic ObjectSculptSpec-to-Three.js generator and store the editable TypeScript factory. This consumes a spec; it does not perform image reconstruction or visual review.

| Parameter | Type | Default |
| --- | --- | --- |
| `pass` | string | `""` (the spec's current unlocked build pass) |
| `timeout` | integer | `120` |

```bash
assetforge run img2threejs-codegen --input object-sculpt-spec.json
assetforge run img2threejs-codegen --input object-sculpt-spec.json --set pass=blockout-pass
```

Requires an installed img2threejs owner with `forge/stage3_build/generate_threejs_factory.py`. Missing provider exits `4`; a generator failure is a failed job, not a partial success. A spec that img2threejs 2.x refuses at its strict-quality gate fails with the number of problems, the first three and the next action; the full report is `work/img2threejs-blocked.json` in the asset.

## `teardown-build`

Bundles a teardown simulator into one offline HTML page through upstream [teardown](https://github.com/elvarofficial/teardown): three.js and fonts are inlined, so the file opens from disk. The page is a presentation deliverable (a machine you can take apart on screen), not a game-engine asset, and `export` does not package it.

```bash
assetforge run teardown-build --input my-machine            # a folder with main.js
assetforge run teardown-build --input sims --set entry=pump-live
```

- Input: a folder with `main.js`, or a folder of sims plus `entry=NAME` when the page imports sibling folders (upstream's own layout: `pump-live` imports `../pump-shared`). The whole input is copied into the asset with its layout; links are refused, and a folder over 512 MB is taken for a mistake (`ASSETFORGE_TEARDOWN_MAX_MB` raises that).
- Output: `outputs/teardown/dist/<entry>.html` (primary `page`), plus any files the build places beside it.
- Evidence: `TEARDOWN-BUILD PASS` with the page size; `TEARDOWN-RENDER NOT_TESTED` because the page was not opened. `validate` adds `PAGE-001`: one file with a script and no network loads.

## `teardown-film`

Builds the page, then renders it frame by frame in headless Chromium with upstream `sims/capture.mjs`: an MP4 encoded with FFmpeg, or a labelled review sheet.

```bash
assetforge run teardown-film --input sims --set entry=pump-film --set to=8 --set fps=30
assetforge run teardown-film --input my-machine --set stills=0,2,4,6
```

| Parameter | Default | Meaning |
| --- | --- | --- |
| `entry` | | sim folder inside the input, as for `teardown-build` |
| `to` | the sim's own duration | seconds to render |
| `fps` | `30` | 1 or more |
| `size` | `1080x1350` | layout in CSS px; each side 16-16384 |
| `stills` | | a comma list of seconds or `every:<step>`; writes `<entry>-sheet.png` instead of a video |

- The entry must be a film page: one built on the kit runtime that publishes `window.SIM` (upstream's `<machine>-film`). A `-live` page is driven by hand and fails with a message saying so.
- Needs teardown's Chromium (`npx playwright install chromium` in the teardown checkout) and, for video, FFmpeg.
- Evidence: `TEARDOWN-RENDER PASS` names the file and the GPU Chromium reported; `TEARDOWN-VISUAL NOT_TESTED` until someone has looked at it. `validate` adds `VIDEO-001` (a real MP4 container).

## `audio-voice`

Voice lines from text. Input: `--input lines=<file>` (`name: text` per line, or JSON) or `--set text=...` with an optional `name`.

| Param | Default | Meaning |
| --- | --- | --- |
| `engine` | `qwen3-tts` | `qwen3-tts`, `dia` or `kokoro` |
| `voice` | (empty) | qwen3-tts: a description of the voice to design. kokoro: a preset (`af_heart`) |
| `reference_text` | built-in sentence | what the designed reference voice says |
| `ref_text` | (empty) | exact words of `--input reference=<wav>`; required with a reference |
| `language` | `English` | qwen3-tts language; Whisper's language |
| `takes` | 0 (3, or 1 for kokoro) | attempts per line; Whisper picks the best |
| `seed` | 0 | base seed; takes use derived seeds |
| `speed` | 1.0 | kokoro speaking rate |
| `loudness` | -18 | LUFS target, or `peak` |
| `true_peak`, `format`, `sample_rate`, `channels`, `trim`, `highpass` | -1, ogg, 44100, 1, true, 0 | finishing (see `docs/AUDIO.md`) |
| `check` | true | run the Whisper transcript check |
| `timeout` | 3600 | seconds for the whole batch; left at 3600 it grows to 120 s per take |

Steps: `audio.voice` → `audio.finish` → `asset.record`. Outputs: one finished file per line (`audio`), every take (`audio-take`), the designed or supplied reference (`audio-reference`), `audio-generation.json` and `audio.json`. Validation: `AUDIO-001`–`006`, `AUDIO-ASR` per line, `AUDIO-LISTEN` `NOT_TESTED`.

## `audio-sfx`

Sound effects from prompts. Input: `--input prompts=<file>` or `--set prompt=...` with an optional `name`.

| Param | Default | Meaning |
| --- | --- | --- |
| `seconds` | 3 | length, 0.5–30 |
| `steps` | 100 | diffusion steps |
| `cfg` | 4.0 | prompt guidance |
| `takes` | 3 | attempts per prompt; the best verdict wins, then the CLAP score. When the kind and the prompt match disagree about two takes, see [AUDIO.md](AUDIO.md) |
| `loudness` | peak | `peak`, or a LUFS target |
| finishing params | as above | |
| `check` | true | run the CLAP check |
| `kind` | (empty) | the kind of sound to hear; empty = read from the prompt. Names from the list (`wood_break`, `metal_hit`, `whoosh`; a wrong name is answered with all of them), your own words, or `off` for the prompt match alone. An entry of a JSON prompts file can carry its own `kind` |
| `kind_top`, `kind_floor` | 3, 0.15 | a take passes when that kind is among the first `kind_top` (one more place for each further kind read from the prompt); under a score of `kind_floor` the place does not count by itself |
| `match_floor` | 0.1 | under this prompt match a place in the list never makes a take pass |
| `match_pass`, `match_warn` | 0.3, 0.2 | the prompt match that passes or warns when no kind is known |
| `break_seconds`, `break_high` | 0.1, 0.3 | for a break: least seconds within 20 dB of the peak, and least share of energy above 200 Hz, before it is a WARNING |
| `tail` | warn | a second hit after the sound has died away: `warn` flags it (`AUDIO-TAIL` WARNING), `trim` ends the one-shot at the quiet point before it with an 80 ms fade, `keep` skips the check |
| `timeout` | 3600 | seconds for the whole batch; left at 3600 it grows to 120 s per take |

Steps: `audio.sfx` → `audio.finish` → `asset.record`. Validation adds `AUDIO-CLAP` and `AUDIO-TAIL` per sound.

CLAP scores the whole clip, so it can keep a take in which the model filled the rest of the window with a second, unrelated hit after the main sound faded (a slam, then a stray thud 1.5 s later). `AUDIO-TAIL` flags that; for one-shot game sounds pass `--set tail=trim`. Leave it at `warn` for sounds that are meant to repeat (footsteps, knocks), which trimming would cut to the first event.

A take with no sound in it (loudest sample under -40 dBFS) is never chosen while another take has sound, even when it matched the prompt better; prompts that say "quiet" or "soft" are prone to this.

### When a take cannot be finished

For `audio-voice`, `audio-sfx` and `audio-music`: if the chosen take cannot be finished (silent after trimming, or FFmpeg refuses it), the next-best take of that item is finished instead and `AUDIO-TAKE` `WARNING` names it; the prompt-match or transcript check then reports that take's own score. If no take of an item can be finished, the item gets `AUDIO-FINISH` `FAIL` and the batch goes on with the others, so `validate` exits 5 until it is redone. Only when nothing at all can be finished does the run fail.

To finish again from the takes already made (other finishing settings, or after a failed run), pass the generation report to `audio-process`; no model runs:

```text
assetforge run audio-process --input source=assets/<asset>/outputs/audio-generation.json --set format=wav
```

`music-generation.json` works the same way. The report's take files must still exist in the original asset.

## `audio-music`

Songs and instrumentals from style tags, rendered by comfy-forge with the music model that release prefers (ACE-Step 1.5 or a later ACE Music model). Input: an optional lyrics file (`--input song.txt`, with `[Verse]` / `[Chorus]` tags) or `--set lyrics=...`. With neither, the track is instrumental.

| Param | Default | Meaning |
| --- | --- | --- |
| `tags` | (required) | genre, mood, instruments, production |
| `name` | track | names the file and the asset |
| `seconds` | 60 | length; comfy-forge and the model decide what is too long |
| `bpm`, `key`, `time_signature`, `language` | 120, C major, 4, en | musical settings passed to ACE-Step |
| `instrumental` | false | `true` makes an instrumental even when lyrics are given; with no lyrics the track is instrumental anyway |
| `loop` | false | make a seamless loop from the full-level bars, with the last bar crossfaded into the first (`AUDIO-LOOP`) |
| `variant` | (empty) | a music variant of the installed comfy-forge, whatever it offers; empty = comfy-forge's own default. A wrong name is answered with the list |
| `steps`, `cfg` | variant default | sampler overrides |
| `takes` | 2 | seeds tried; 3 to 4 give you a choice, since a take can miss the tempo or the metre. A take that fills the asked length beats one that stops early, with `loop=true` one at the asked tempo beats one that is off, and CLAP breaks ties |
| `tempo_tolerance` | 1 | percent a take may be off `bpm` before `AUDIO-TEMPO` warns |
| `notch` | false | take out the steady narrow tones measured from 9 to 20 kHz (`AUDIO-TONES`); needs numpy |
| `seed` | 0 | base seed |
| `backend` | auto | `auto` (running ComfyUI, else start one for the job), `running`, `start` |
| `url` | (empty) | a specific ComfyUI API |
| `loudness`, `sample_rate`, `channels` | -16, 48000, 2 | finishing for music |
| other finishing params, `check`, `timeout` | as for the other audio recipes | |

Steps: `comfyforge.music` → `audio.finish` → `asset.record`. Validation adds `AUDIO-CLAP` (needs the `sfx` runtime), `AUDIO-LENGTH` (WARNING when the take is under 90% of the asked length after trimming the trailing silence), `AUDIO-TEMPO` and `AUDIO-TONES` (need numpy; off with `check=false`) and, with lyrics, `AUDIO-LYRICS` `NOT_TESTED`. The metre is not measured: check it by ear.

## `audio-music-edit`

Changes a track you already have, with ACE-Step 1.5's own code (isolated runtime, `assetforge audio-setup music-edit`). Input: any sound or video FFmpeg reads, from `audio-music` or anywhere else; optional `--input reference=other.mp3` for its style. Every task except `extract` needs `tags`: the model reads the description together with the track. Without a `task` a named stretch is repainted, and otherwise the track is closed into a loop.

| `task` | What it does |
| --- | --- |
| `repaint` | makes the music from `start` to `end` anew; every other sample stays as it was |
| `extend` | goes on for `seconds` (15) from where the music stops or starts to fade, or from `start` |
| `loop` | makes `seconds` (4) of new music across the seam, so the end runs into the beginning; a quiet intro and a fading outro are left out, and with a `bpm` the loop is cut to whole bars |
| `cover` | plays the track in the style of the tags; a lower `strength` moves further from the source |
| `extract` | one instrument on its own (`tracks=drums`), played anew by the model rather than cut out of the mix |
| `lego` | writes one new instrument for the track; the result is that instrument alone |
| `complete` | arranges around an unfinished track with the instruments in `tracks` |

| Param | Default | Meaning |
| --- | --- | --- |
| `tags`, `lyrics`, `language` | (empty) | the wanted music; no lyrics = instrumental |
| `start`, `end`, `seconds` | (empty) | seconds, as above |
| `tracks` | (empty) | `woodwinds`, `brass`, `fx`, `synth`, `strings`, `percussion`, `keyboard`, `guitar`, `bass`, `drums`, `backing_vocals`, `vocals` |
| `bpm`, `key`, `time_signature` | 0, (empty), (empty) | say them when you know them; bars are counted as 4 beats unless `time_signature` says 2, 3 or 6 |
| `strength` | (empty) | `repaint`: how strongly the old music steers the new (0-1, 0.5). `cover`: how much of the source is kept (0-1, 0.8) |
| `takes`, `seed` | 1, 0 | CLAP ranks takes against the tags when the `sfx` runtime is installed |
| `steps`, `cfg`, `model`, `extra` | (empty) | 50 steps, guidance 7, `acestep-v15-base`; `model` names any other ACE-Step 1.5 folder in the checkpoints, `extra` is a JSON object of further ACE-Step parameters |
| `match_level` | true | sets the new stretch to the level of the music around it; the model writes every stretch at full level |
| `offload` | false | keeps idle model parts in RAM, for a card with under 8 GB free |
| `loudness` | keep | the level of the source; a LUFS number or `peak` also work |
| `trim` and the other finishing params | false | as for the other audio recipes; `repaint`, `extend` and `loop` leave their ends alone |

Steps: `acestep.edit` → `audio.finish` → `asset.record`. `MUSIC-KEPT` compares the finished sound with the source, before a lossy format is encoded, and fails unless everything outside the new music is the source's own. A source louder than `true_peak` is turned down as a whole, and the check says by how much. `MUSIC-LOOP` compares the step from the last sample to the first with the other steps around it. A stretch past the end of the track is refused. Encode loops as `ogg`, `wav` or `flac`: MP3 adds silence at the start.

```bash
assetforge run audio-music-edit --input theme.ogg --set task=loop --set "tags=tavern folk, lute, wooden flute, hand drums"
assetforge run audio-music-edit --input theme.ogg --set start=15 --set end=22 --set "tags=tavern folk, solo fiddle break"
```

## `motion-generate`

Human motion from a text prompt through Kimodo-SOMA (isolated runtime, `assetforge motion-setup kimodo`). No input file: describe the motion with `--set prompt="..."` (segments separated by periods play in sequence, each with its share of `duration`).

| Param | Default | Meaning |
| --- | --- | --- |
| `prompt` | (empty, required) | what the person does |
| `duration` | 5.0 | seconds; or one number per sentence of the prompt, for example `"3 2.5 4"` |
| `samples` | 1 | variants to generate in one run |
| `seed` | 0 | 0 lets Kimodo choose; a number makes the run reproducible |
| `model` | `Kimodo-SOMA-RP-v1.2` | any model name the installed Kimodo knows. `motion-retarget` reads SOMA output; the SMPL-X and G1 models have their own licences and output formats |
| `text_encoder_device` | `cpu` | the prompt encoder is an 8B model: on GPU Kimodo wants ~17 GB VRAM, on CPU generation stays under 3 GB |
| `timeout` | 3600 | seconds |

Steps: `motion.generate` → `asset.record`. Outputs: one NPZ per sample (`motion-npz`: posed joints, rotations, foot contacts) and the matching SOMA-77 BVH (`motion-bvh`), plus `motion-generation.json` with the exact argv. Each BVH also gets a picture (stick figures over time and its path on the ground). Validation: `MOTION-001` PASS names the model, prompt, duration and seed; `MOTION-VISUAL` stays `NOT_TESTED` until someone looks. The BVH is on the SOMA skeleton, not your character's: `motion-retarget` puts it on your rig and exports the animated GLB. Generation also needs a text-encoder route (see `docs/PROVIDERS.md`): Hugging Face access to the gated `meta-llama/Meta-Llama-3-8B-Instruct` config the adapter resolves, or a complete local drop-in folder under the motion home. `doctor` reports which route exists.

## `motion-inbetween`

The movement between poses you already have, through NVIDIA MotionBricks (isolated runtime, `assetforge motion-setup motionbricks`, NVIDIA card). Clips are SOMA BVH files, which `motion-generate` writes; the result is a SOMA BVH for `motion-retarget`. Input: the clip; a second one with `--input to=next.bvh`.

| `mode` | What it does |
| --- | --- |
| `loop` (one clip) | generates the way from the last pose back to the first, so the clip repeats; an idle keeps its place, a walk keeps its direction |
| `join` (with `to`) | source clip, generated transition, second clip |
| `path` | walks or runs the clip's gait along ground points: `--set "path=0,0 0,3 3,3"` (metres, x,z) |
| `keys` | meets any poses, anywhere, any time apart: a JSON list |

| Param | Default | Meaning |
| --- | --- | --- |
| `mode` | auto | `keys` or `path` when that is given, `join` when there is a second clip, else `loop` |
| `start`, `end`, `to_start`, `to_end` | whole clips | seconds that cut the part of each clip to use |
| `seconds` | (empty) | length of a generated gap, 0.57 to 1.9 (what the model was trained for); empty lets the model choose |
| `path`, `speed` | (empty) | ground points; metres per second (empty = the clip's own pace) |
| `keys` | (empty) | each pose: `clip` (`source` or `to`), `time`, `until` (let the clip run on to there), `at` `[x, z]`, `facing` in degrees, `seconds` (the gap before it), `poses` (1-4 frames to meet) |
| `name`, `timeout` | , 1800 | |

Steps: `motion.inbetween` → `asset.record`. `MOTION-SEAM` compares the largest jolt at a seam with the jolts the clips have themselves; `MOTION-FEET` measures how far planted feet slide in the generated part (warns above 25 cm/s); `MOTION-READBACK` reads the file back. The picture marks generated moments green, and `MOTION-VISUAL` stays `NOT_TESTED` until someone looks.

```bash
assetforge run motion-inbetween --input walk.bvh --input to=sit.bvh --set end=2.5
assetforge run motion-inbetween --input walk.bvh --set "path=0,0 0,4 4,4" --set name=corner
assetforge run motion-inbetween --input a.bvh --input to=b.bvh --set 'keys=[{"time":0.5},{"clip":"to","time":1.2,"at":[0,2],"facing":90}]'
```

## `motion-retarget`

A BVH clip (from `motion-generate`, `motion-inbetween`, mocap or any BVH) onto your rigged character, exported as an animated GLB. Inputs: `--input target=character.blend|.glb|.gltf|.vrm|.fbx` and `--input bvh=clip.bvh`. Needs Blender and blender-skills (its `blender-animation` retarget writes the keys: each mapped bone takes the source bone's world-space rotation change from rest; the hips also take the travel, scaled by the hip-height ratio).

| Param | Default | Meaning |
| --- | --- | --- |
| `name` | BVH file name | clip name in the GLB (an engine lists the animation under it) |
| `in_place` | false | keep the hips over the origin, for a game's own locomotion |
| `align_rest` | true | pose the clip's rest to match the character's rest first (see below) |
| `map` | `auto` | or a JSON file `{target_bone: source_bone}`; every run writes the map it used as `*-bonemap.json` |
| `frames` | clip range | `START-END` |
| `armature` | rig with most deform bones | target armature name |
| `bvh_scale` | 1.0 | import scale of the clip; the transfer scales travel by hip height either way |
| `preview_size`, `visual_review`, `approval_note`, `timeout` | 360, `pending`, , 900 | |

Rest alignment: the transfer copies rotation *changes from rest*, so both rests must agree. Kimodo's SOMA BVH has a degenerate rest (every chain laid along +X), a T-pose clip on an A-pose rig differs by the arm angle, and a clip can face another way. With `align_rest` the source is posed so each mapped bone points the way the character's rest points it (the hips also match the facing, from spine and thigh positions), that pose becomes the source rest, and every frame is keyed back from the recorded armature-space pose; the report gives the largest turn and the measured motion drift.

Limb repair: with `map=auto`, a limb whose upper and middle segments are not mapped to ancestors of the source hand or foot (SOMA calls the thigh `LeftLeg` and the shin `LeftShin`; Mixamo's `LeftLeg` is the shin) is remapped by structure: the topmost ancestor below the hips or shoulder, and the ancestor nearest the knee or elbow.

Steps: `blender.retarget` → `glb.validate` → `asset.record`. Outputs: the GLB (the character and the clip only; the source rig is removed), a `.blend` copy with the clip active, the bone map, four follow-camera frames and a strip. `RETARGET-001` fails without a skin, an animation or a mapped bone, warns when a key body part has no source bone or the solver error passes 5°, and states bones driven, frames, fps, hips travel, rest alignment drift and limb repairs. `RETARGET-VISUAL` stays `NOT_TESTED` until the strip is inspected.

```bash
assetforge run motion-generate --set "prompt=a person walks forward" --set duration=4
assetforge run motion-retarget --input target=hero.blend --input bvh=assets/<motion asset>/work/motion/motion.bvh --set name=Walk
assetforge engine-check assets/<asset>/outputs/hero-motion.glb
```

## `audio-process`

Finish existing audio: one file, every audio file directly in a folder (`.wav .ogg .mp3 .flac .m4a .aac .opus .aif .aiff`), or the takes listed in an `audio-generation.json` / `music-generation.json` report. No model runs. The params are the finishing params, with `loudness` defaulting to `peak` and `tail` to `keep` (set `warn` or `trim` for one-shot effects; voice pauses would read as tail hits). `notch=true` takes steady narrow tones above 9 kHz out first (see `audio-music`); it needs about 3 s of sound to find them. Steps: `audio.source` → `audio.finish` → `asset.record`.

## Textures and sprites

The full guide, with what each check means, is [TEXTURES-SPRITES.md](TEXTURES-SPRITES.md). Parameters here are the ones you are most likely to change; `assetforge recipes <id>` lists every one.

### `texture-generate`

A prompt becomes a tileable PBR material: comfy-forge render, `texture-tileable`, `texture-pbr`. Takes every `comfy-generate` parameter plus the `texture-tileable` and `texture-pbr` ones. `prompt_suffix` adds the flat top-down wording.

```bash
assetforge run texture-generate --set "prompt=mossy cobblestone" --set name=cobble --set convention=directx
```

### `texture-tileable`

| Parameter | Type | Default |
| --- | --- | --- |
| `blend` | number, share of the side | `0.15` |

Folds each edge over the opposite one and scales back to the source size; a picture that already tiles is copied unchanged. Writes a 2x2 tiled preview. `TEX-SEAM`: `PASS` up to a ratio of 1.3, `WARNING` up to 2.0.

### `texture-pbr`

| Parameter | Type | Default |
| --- | --- | --- |
| `tileable` | `auto`, `true`, `false` | `auto` (wrap when the picture tiles) |
| `convention` | `opengl`, `directx` | `opengl` |
| `strength` | number | `2.0` |
| `roughness`, `roughness_variation` | 0-1 | `0.7`, `0.3` |
| `metallic` | 0-1 | `0` |
| `ao_strength` | 0-4 | `1.0` |
| `height_invert` | boolean | `false` |
| `height_blur` | px, 0 or more | `1.0` |

Writes `<name>-basecolor/-normal/-height/-roughness/-occlusion/-metallic/-orm.png` and `<name>-material.json`.

### `sprite-generate`

A prompt becomes a cut-out sprite: comfy-forge render on a plain background, then `image-cutout`. Takes every `comfy-generate` and `image-cutout` parameter.

### `image-cutout`

| Parameter | Type | Default |
| --- | --- | --- |
| `key` | `auto` or `#rrggbb` | `auto` (read off the border) |
| `tolerance` | 0-200 | `24` |
| `feather` | 0-8 px | `1` |
| `mode` | `flood` (from the border), `key` (everywhere) | `flood` |
| `trim`, `padding` | boolean, px | `true`, `2` |

Writes `<name>-cutout.png` and `<name>-cutout.json` (size, anchor, offset in the source, background colour).

### `image-finish`

One shared finishing pass so pixels from different sources (painted, generated, repaired) read as one picture: an unsharp mask, then a tone curve on the colour channels. Alpha is kept.

| Parameter | Type | Default |
| --- | --- | --- |
| `sharpen` | `RADIUS:AMOUNT` (Gaussian radius in px, amount as a fraction); `0:0` turns it off | `1.1:0.32` |
| `curve` | `gentle-s`, `s`, `none` | `gentle-s` |

Writes `<name>-finished.png` and reports the mean change per channel. `FINISH-VISUAL` stays `NOT_TESTED`. A finishing pass unifies; it does not repair a bad region, which needs repainting. See [IMAGE-FINISHING.md](IMAGE-FINISHING.md) for the same pass in GIMP and for repair techniques.

### `gimp-cutout`

Removes a flat background with GIMP's contiguous (fuzzy) select instead of Pillow's flood fill: the colour is sampled along the border, selected inwards, grown and feathered, then cleared. Keeps the source size (no trim) and writes a PNG with alpha.

| Parameter | Type | Default |
| --- | --- | --- |
| `threshold` | 0-255 | `15` |
| `grow` | px | `2` |
| `feather` | px | `1` |

Needs GIMP 3 with the gimp-mcp plug-in. GIMP does not need to be open: a closed GIMP is started headless for the job and ended afterwards.

### `gimp-text`

Adds a text layer with GIMP's font handling and exports a PNG at the source size.

| Parameter | Type | Default |
| --- | --- | --- |
| `text` | string, required | - |
| `color` | CSS colour or `#rrggbb` | `#ffffff` |
| `size` | px | `48` |
| `x`, `y` | top-left of the text layer | `0`, `0` |
| `font` | installed font family | GIMP's `Sans-serif` |
| `shadow` | boolean (drop shadow) | `false` |

Needs GIMP 3 with the gimp-mcp plug-in; a closed GIMP is started headless, as for `gimp-cutout`.

### `pixel-art`

| Parameter | Type | Default |
| --- | --- | --- |
| `size` | longer side, 4-16384 px | `64` |
| `palette` | `pico8`, `db16`, `sweetie16`, `cga`, `gameboy`, `1bit`, or `--input palette=<file>` | empty (pick `colors`) |
| `colors` | 2-256 | `16` |
| `dither` | boolean (fixed palette only) | `false` |
| `preview_scale` | 1 or more | `8` |

### `sprite-slice`

| Parameter | Type | Default |
| --- | --- | --- |
| `mode` | `grid`, `auto` | `grid` |
| `columns`, `rows` or `cell_width`, `cell_height` | integer | `0` |
| `min_area` | px, `auto` only | `16` |
| `keep_empty` | boolean, `grid` only | `false` |

Writes `outputs/frames/<name>_000.png` ... and `frames.json`.

### `sprite-render`

| Parameter | Type | Default |
| --- | --- | --- |
| `directions` | facings, 1-360 (8 or 16 for most games) | `8` |
| `pitch` | degrees above the ground | `30` |
| `yaw` | degrees added to every facing | `0` |
| `size` | frame px, 8-16384 | `128` |
| `frames` | per animation | `8` |
| `animations` | `all`, `none`, or names | `all` |
| `engine` | `workbench`, `flat`, `eevee` | `workbench` |
| `antialias`, `outline` | boolean | `true`, `false` |
| `pivot` | `auto`, `origin`, `bounds` | `auto` |

Needs Blender. Writes the frames (evidence), `<name>-sheet.png` and `<name>-sheet.json` (the deliverables).

### `comfy-3d`

| Parameter | Type | Default |
| --- | --- | --- |
| `variant` | an image-to-3D variant of the installed comfy-forge; empty = its default | empty |
| `budget`, `tris`, `texture` | as `mesh-gameready` | `game` |
| `seed` | integer | `-1` (picked and recorded) |
| `backend`, `url` | as `audio-music` | `auto` |

Needs comfy-forge 0.11.0 or later with its 3D weights, and Blender.

### `character-generate` (WIP)

Optional, experimental portrait-to-character route; **not fully tested or developed**. Needs CharBaby with its isolated environment, Blender and MPFB (including `faceunits01` and `visemes01` for facial morphs).

| Parameter | Type | Default |
| --- | --- | --- |
| `body_fit` | boolean | `true` |
| `device` | `auto`, `cpu`, `cuda` | `auto` |
| `hair` | `auto`, `long`, `short`, `none` | `auto` |
| `timeout` | integer (seconds) | `3600` |
| `budget`, `tris`, `texture` | as `mesh-gameready` | `character` |
| `front` (input, required) | face/portrait image | - |
| `three_quarter`, `profile`, `back`, `body_front`, `body_profile` (inputs) | reference images | - |

It runs CharBaby in its own interpreter, fits visible torso proportions (hips and waist, width and depth) when silhouettes allow, merges the measured MPFB targets and reports warnings/uncertainty. It keeps `<work>/character.blend` as the master and sends `<work>/character.glb` through the normal inspect, game-ready, validate and control-preservation checks. Missing measurements fall back to the supplied defaults. Output quality and camera fit are not guaranteed: inspect the face, hair, body and deformations in Blender or the target engine.

## `mesh-lattice` and `image-lattice`

Reshape a character's proportions — wider or narrower hips, thighs, chest or waist — with a lattice cage. The full explanation, region table and limits are in [LATTICE.md](LATTICE.md). Both recipes share parameters; picture bands are fractions from the top, model bands fractions from the floor.

| Parameter | Type | Default |
| --- | --- | --- |
| `region` | `hips`, `thighs`, `chest`, `waist`, `belly`, `glutes`, `hourglass`, `custom` (two pre-0.19 names remain as aliases) | `hourglass` |
| `amount` | integer percent | `0` (region preset) |
| `depth` | integer percent | `0` (region preset ratio) |
| `falloff` | integer percent | `100` |
| `center` | fractions string | `` (preset/bounds centre; required for `custom`) |
| `front` | `auto`, `-y`, `+y` | `auto` (mesh only) |
| `objects` | comma names | `` (auto, mesh only) |
| `export_glb` | boolean | `false` (mesh only) |
| `preview_size` | integer | `640` (mesh only) |
| `visual_review`, `approval_note` | | `pending` (mesh only) |
| `timeout` | integer | `900` (mesh only) |

```bash
assetforge run mesh-lattice --input character.blend --set region=hourglass
assetforge run mesh-lattice --input character.blend --set region=chest --set amount=35 --set export_glb=true
assetforge run image-lattice --input character.png --set region=hips --set amount=20
assetforge run image-lattice --input character.png --set region=custom --set center=0.47,0.62
```

`mesh-lattice` needs Blender. It writes a copy `.blend` with the cage live (modifier before each target's Armature; `GREASE_PENCIL_LATTICE` on stroke objects), front and three-quarter before/after renders, a comparison picture, and a report measuring the named band before/after. The source file is never modified. `LATTICE-VISUAL` stays `NOT_TESTED` until the comparison is inspected and the run repeated with `visual_review=approved` plus an `approval_note`.

`image-lattice` needs Pillow only. It writes the warped picture (same size, alpha kept), a before/after comparison, and per-band subject extents as `LATTICE-2D`.

## `mesh-jiggle`

Add baked secondary motion (jiggle bones) to a rigged `.blend`/GLB. Secondary bones are inserted under the driver bones and a spring simulation (driven by the existing animation) is baked to rotation keys — no addon needed at runtime. See the jiggle section of [LATTICE.md](LATTICE.md) for how the bones, weights and spring work.

| Parameter | Type | Default |
| --- | --- | --- |
| `regions` | comma list of `chest`, `hair`, `skirt`, `custom`, `all` | `chest` |
| `bones` | comma-separated driver bone names | `` (overrides matching) |
| `stiffness` | integer 1/s² | `90` |
| `damping` | integer percent of critical | `25` |
| `amplitude` | integer percent | `65` |
| `gravity` | integer m/s² | `0` |
| `frames` | `start-end` | `` (action range) |
| `preview_size` | integer | `480` |
| `visual_review`, `approval_note` | | `pending` |
| `timeout` | integer | `900` |

```bash
assetforge run mesh-jiggle --input character.blend --set regions=chest
assetforge run mesh-jiggle --input character.blend --set regions=hair,skirt --set stiffness=45 --set damping=18
```

Needs Blender. Writes a copy `.blend` with the secondary bones keyed, motion-strip previews across the range, and a report (drivers, keys baked, largest applied angle). `JIGGLE-VISUAL` stays `NOT_TESTED` until the strip has been looked at (`assetforge review`).

## `image-edit`

Rework an existing picture with a text prompt through comfy-forge's SwarmUI. A plain instruction ("make the jacket red") goes to the installed instruction-edit model, which keeps the rest of the picture. With a mask, a preset, a model or `creativity=`, or when no edit model is installed, it is img2img: the source is repainted at its native size, and `creativity=` (0..1, 0.45 when empty) trades fidelity for change. A before/after comparison and a report are recorded. Chain it after `image-lattice` to repaint shading the warp stretched (`mode=img2img`), or use it alone for outfit, pose and background edits.

| Parameter | Type | Default |
| --- | --- | --- |
| `prompt` | string (required) | the edit instruction |
| `mode` | `auto`, `instruct`, `img2img` | `auto` |
| `creativity` | string 0..1 | `` (img2img: 0.45) |
| `mask_region` | lattice region name | `` (auto feathered inpaint mask; a `mask=` input wins) |
| `mask_falloff` | percent of the preset band, 5..1000 | `100` |
| `mask_center` | `x,y` fractions | `` (required for `mask_region=custom`) |
| `mask_feather` | pixels | `-1` (1.8% of the short side, at least 6; `0` = hard edge) |
| `mask_edge` | `inside`, `center` | `inside` (the feather stays inside the band) |
| `mask_paste` | boolean | `true` (pixels outside the mask are pasted back byte-exact) |
| `preset` | string | `` (the edit preset, or `Anima - Author Daily (Euler + SGM)` for img2img) |
| `model` | string | `` (preset's model) |
| `negative` | string | `` |
| `width`, `height` | integer | `0` = source size (img2img), the source's shape at the edit model's size (instruct) |
| `seed`, `steps`, `cfg` | | preset defaults / picked seed |
| `backend` | `auto`, `running`, `start` | `auto` |
| `visual_review`, `approval_note` | | `pending` |
| `timeout` | integer | `900` |

```bash
assetforge run image-edit --input char.png --set "prompt=make the jacket red leather, keep face, hair and pose unchanged"
assetforge run image-edit --input char.png --set "prompt=redraw shading naturally" --set creativity=0.4
```

Needs comfy-forge (SwarmUI started for the job when down). `EDIT-VISUAL` stays `NOT_TESTED` until the comparison is inspected and approved; img2img at high creativity can drift identity, hands and line work — compare before keeping. Passing `mask_region=hourglass` (or a `mask=` picture: white = edit here) confines the edit to that band: everything outside the feathered mask, face included, is left alone, so creativity can run higher where it is masked. The generated mask is recorded as an artifact and named in the report. An optional `protect=` picture (white = never change) is multiplied in, so protected pixels win over any mask. With `mask_paste` on, the final picture is the source outside the mask and the backend's result inside it; `EDIT-OUTSIDE` and `EDIT-PROTECT` measure that on the final pixels (the model's own drift outside the mask is in the detail, and its raw output is kept as `work/<name>-raw.png`).

## `sdf-sculpt`, `print-qa`, `blender-clay-sheet`, `blender-flatten`, `organic-hero`

Models built from code, checked for printing, judged in clay and exported with their colours. The full guide (document format, hollow shells, placement rules, what a field does well and what it leaves) is [SCULPT.md](SCULPT.md).

| Recipe | Input | Main parameters |
| --- | --- | --- |
| `sdf-sculpt` | a JSON sculpt document | `tier` `final` (`preview` = 2x voxel, cheap renders, no STL), `voxel` (`0` = the document's, default 2 mm), `scale`, `smooth_iters` 4, `keep_largest` true, `decimate_glb` 0.25, `export_stl` true, `previews` true, `views` `front,q34,side,back`, `samples` 32, `slices` 0, `front` |
| `print-qa` | `.blend`, STL, OBJ, PLY, GLB | `objects`, `rim_below`, `rim_margin` (read from the object when it came from `sdf-sculpt`) |
| `blender-clay-sheet` | a model; optional `reference=` picture | `views` `front,q34,side,back,closeup`, `samples` 48, `width` 600, `height` 800, `closeup` 0.82, `keep_materials` false, `front` |
| `blender-flatten` | a `.blend` | `decimate` 0.3, `decimate_over` 40000, `emission_cap` 5, `objects`; `bake` 0 (`1024`/`2048`/`4096` bakes maps), `bake_tris` 0, `bake_samples` 16, `bake_jpeg_quality` 92, `anim_mode` `actions` |
| `organic-hero` | a JSON sculpt document with a `material` block | the `sdf-sculpt` parameters plus `bake` 2048, `bake_tris` 100000, `export_stl` false |

```bash
assetforge run sdf-sculpt --input figure.json --set voxel=0.004
assetforge run print-qa --input figure.stl
assetforge run blender-clay-sheet --input figure.blend --input reference=concept.png
assetforge run blender-flatten --input figure.blend
assetforge run blender-flatten --input figure.blend --set bake=2048 --set bake_tris=100000
assetforge run organic-hero --input creature.json --set tier=preview --set expect_genus=0
```

All five need Blender. Every recipe that validates or prints a mesh takes `expect_genus` (handles per closed surface: 0 for a solid prop, 1 for a ring). `sdf-sculpt` writes a `.blend`, a GLB, an STL and clay previews, and fails on a broken field (`SDF-CLIFF`) or any print check FAIL (`PRINT-*`). `print-qa` has no triangle cap. `blender-clay-sheet` and `sdf-sculpt` previews carry `*-VISUAL` `NOT_TESTED` until the sheet has been looked at.

## `texture-procedural`

A procedural PBR material from a Material Maker node graph: your `.ptex` (`--input graph=bricks.ptex`) or one of the 43 examples that ship with it (`--set example=bricks`). The exporter writes the maps and material file the engine expects (Godot `.tres`, Unreal import script, ...). Needs `assetforge material-maker-setup` once.

| Parameter | Default | Meaning |
| --- | --- | --- |
| `target` | `godot` | `godot`, `godot-orm`, `unity`, `unity-urp`, `unity-hdrp`, `unreal`, `unreal4`, `blender`, `gltf` |
| `example` | | an example graph name, when no graph is given |
| `size` | `2048` | 256, 512, 1024 or 2048; PNG maps are scaled down from the 2048 render |

```bash
assetforge run texture-procedural --set example=bricks --set target=godot-orm
assetforge run texture-procedural --input graph=my-stone.ptex --set target=unreal --set size=1024
```

Checks: `MM-EXPORT` (exit 0; a crash after the files are written is a WARNING), one `TEX-MAP` per map (square power of two, not flat unless it is a metal/occlusion/ORM map, a normal map's blue channel points outwards), `TEX-VISUAL` `NOT_TESTED` until the material is looked at on a surface. A Material Maker window shows for a few seconds.

## `mesh-collision` and `physics-check`

`mesh-collision` adds collision to a GLB in Blender: one convex hull per mesh (`mode=single`: one for the whole asset), at most `max_points` points (default 64, up to 255), named `<mesh>-convcolonly`, which Godot's importer turns into a static body with a convex shape. Unreal reads `UCX_<mesh>` instead and Unity reads no name at all; `export` takes care of both ([what export changes](GAME-READY.md#what-export-changes-for-each-engine)). It then runs the same drop test as `physics-check`.

`physics-check` imports the GLB into a throwaway Godot project running Jolt Physics, drops it from `drop` metres (default 1, tilted by `tilt` degrees, default 7) onto a floor and simulates `seconds` (default 10) at 60 Hz, headless. Collision comes from the asset's collision nodes, else one convex hull per mesh.

```bash
assetforge run mesh-collision --input crate.glb
assetforge run physics-check --input crate-collision.glb --set drop=2
```

Checks: `COLLISION-HULL` (hull count and points; FAIL for a flat hull), `PHYS-ENGINE` (Jolt ran), `PHYS-STABLE` (no NaN, never faster than three times free fall), `PHYS-TUNNEL` (did not end below the floor), `PHYS-SETTLE` (at rest; a WARNING for a round shape that rolls on). This proves the collision is sane in a real physics engine, not how the asset looks. A box settles in about 1 s, a sphere in about 2 s.

## `navmesh-check`

Bakes a navigation mesh over a level GLB with Godot's own navigation baker (Recast, through `NavigationServer3D`) in a throwaway headless project, then measures it. The bake sees the level's meshes and static colliders, for an agent `agent_radius` wide (default 0.5 m) and `agent_height` tall (1.8 m) that walks slopes up to `max_slope` degrees (45) and steps up `max_climb` metres (0.25); voxels are `cell_size` by `cell_height` (0.25 m each, the same values go into the project's navigation map).

```bash
assetforge run navmesh-check --input level.glb --set "spawns=0,0,0;12,0,-4"
assetforge run navmesh-check --input level.glb --input spawns=spawns.json --set save_navmesh=true
```

Spawn points: `--set spawns="x,y,z;x,y,z"`, or `--input spawns=file.json` holding `[[x,y,z], ...]`, `[{"x":..,"y":..,"z":..}]` or `{"spawns": [...]}` (Godot axes, Y up, metres).

Checks: `NAV-BAKE` (at least one walkable polygon), `NAV-COVERAGE` (share of the upward floor no steeper than `max_slope` that the navmesh covers; the agent radius keeps it off walls and edges, so 70-90 % is normal; a WARNING below `min_coverage` when set), `NAV-CONNECTED` (the largest island holds at least `min_connected` % of the walkable area, default 95; every other island is named with its area and position), `NAV-SPAWN` per spawn (FAIL when it is off the mesh or on an island the main area cannot reach), `NAV-SAVED` with `save_navmesh=true` (the `NavigationMesh` `.tres` reloads in a second Godot run with the same polygon count).

Outputs: `<name>-navmesh.json` (report), `<name>-navmesh-polygons.json` (baked polygons and parsed source triangles), `<name>-navmesh-islands.svg` (top view, main island green, spawns as crosses), and the `.tres` when saved. A stray island is usually a gap wider than `max_climb`, a prop top, or the floor inside a closed mesh, which Recast walks unless it is removed. This proves walkability for one agent size, not path quality or looks.

## `terrain-generate`

A game terrain from nothing (or from a heightmap you have), laid out for one engine. Godot samples FastNoiseLite in world metres in one headless run (no window, about 0.5 s at 1024 px); numpy composes the preset, runs thermal erosion so noise cliffs settle into scree, and derives slope, splat weights, a normal map and a hillshade preview.

```bash
assetforge run terrain-generate --set target=unreal --set preset=mountains --set seed=7
assetforge run terrain-generate --set target=unity --set preset=islands --set size=2049
assetforge run terrain-generate --set target=godot --set size=1024 --set preset=hills     # after: assetforge tool-setup terrain3d
assetforge run terrain-generate --input heightmap=my-height.png --set target=generic      # finish an existing heightmap
```

Presets: `mountains` (ridged ranges masked by broad uplands, rock on steep faces, snow above half the relief), `hills`, `plains`, `islands` (a noise-shaped coast, sand below 4 % of the relief), `custom` (one layer you shape with `noise`, `fractal`, `frequency`, `octaves`, `lacunarity`, `gain`, `warp`; those keys are refused with any other preset). Noise frequencies are cycles across the map, so a preset reads the same at any `size_m`; `feature_scale` adds or removes landforms. `size_m` defaults to 1 m a sample and `height_m` to the preset's share of `size_m`; `exponent`, `erosion`, `slope_rock`, `snow_height`, `sand_height` (`off` disables) override the preset.

Sizes: `unreal` 127, 253, 505, 1009 (default), 2017, 4033, 8129; `unity` 33-4097 at 2^n+1 (default 1025); `godot` a multiple of `region_size` (64-2048, default 256), at most 32 regions a side (default 1024); `generic` 64-8192 (default 1024). An illegal size exits 2 before a job starts.

Outputs (every target): `<name>-height.png` (16-bit greyscale), `<name>-height.raw` (16-bit little-endian), `<name>-splat.png` (RGBA = grass, rock, snow, sand, summing to 255), `<name>-normal.png`, `<name>-preview.png`, `terrain.json`, `IMPORT.md`. Per target: `unreal` adds `<name>-weight-<layer>.png` (8-bit Landscape weightmaps) and the Landscape scale (Z = relief x 100 / 512) in IMPORT.md; `unity` adds `<name>-splat.raw` and `Editor/AssetForgeTerrain_<name>.cs`, an editor menu command that builds the TerrainData and four Terrain Layers and places every RAW row itself; `godot` adds the folder `<godot_folder>/` (default `terrain`) with Terrain3D region files in `data/` and `terrain.tscn`, which a project with Terrain3D 1.1.0 instances from `res://terrain/terrain.tscn`.

Checks: `TERRAIN-SIZE` (legal for the target), `TERRAIN-FINITE`, `TERRAIN-RANGE` (FAIL when flat, WARNING under 25 % of the 16-bit range), `TERRAIN-SLOPE` (mean, p95, share over 45 degrees), `TERRAIN-SPLAT` (sums and coverage per layer), `TERRAIN-SEED` (seed and SHA-256 of the 16-bit heights: the same settings give the same hash), `TERRAIN-T3D` for `godot` (region files written, then the scene loaded in a second Godot process: heights at 5 probes within 2/65535 of the relief and control ids match after import and after reload), `TERRAIN-ENGINE` NOT_TESTED for `unreal` and `unity` (no engine import here; which image corner Unreal puts at minimum X/Y is not stated in Epic's docs, so compare the first import with the preview), `TERRAIN-VISUAL` NOT_TESTED (open the preview).

## `comfy-workflow`

Any workflow the installed ComfyUI can run, as a recorded asset: a template from its library (image, video, audio, speech, 3D, segmentation, upscale, inpaint), a workflow or API graph saved as `.json`, or the graph inside a PNG. No model is built in, so a new one works the day ComfyUI has it. Needs comfy-forge 0.20.0 or later, which finds templates and names their inputs:

```bash
comfy-forge workflow templates "image to video"      # which ones exist; --ready: only those that can run now
comfy-forge workflow show NAME                       # what is missing, and every input `set` takes
assetforge run comfy-workflow --input photo.png --set workflow=NAME --set "prompt=she turns and smiles" --set "set={\"duration\": 5}" --json
```

| Parameter | Type | Default |
| --- | --- | --- |
| `media`, `media2`, `media3`, `media4` (inputs) | pictures, clips, sounds or models, each for the next loader of its kind | |
| `graph` (input) | a workflow file instead of a template name | |
| `workflow` | template name | empty |
| `prompt` | the text that describes the result | empty |
| `set` | JSON object of any other input | empty |
| `seed` | a number, `random` or `keep` | empty (random for a template, the saved seed for a graph) |
| `count` | runs, each with its own seed | `1` |
| `backend`, `url`, `timeout` | as `audio-music`; seconds for each run | `auto`, empty, `3600` |

Every saved file becomes an artifact by its type, with the graph that made it beside it. A GLB gets the structural checks; pictures and clips stay `GEN-VISUAL`, sounds `AUDIO-LISTEN` `NOT_TESTED` until reviewed. A missing model fails the job with its name: `comfy-forge workflow fetch NAME` lists the download. Workflows on a paid API are refused; run those with comfy-forge yourself. A GLB goes on to `mesh-gameready`, a sound to `audio-process`, a clip to `assetforge video`.

## `blender-script`

Your own Blender Python (`bpy`) as a tracked job: model, sculpt, rig, animate, simulate, bake, render or convert anything no other recipe covers. You get what every recipe gives: a project record, copies of the inputs, checks on the GLB, `look`, `review` and `export`.

| Parameter | Type | Default |
| --- | --- | --- |
| `script` (input, required) | a `.py` file | |
| `model` (input) | `.blend`, `.glb`, `.gltf`, `.fbx`, `.obj`, `.stl`, `.ply`, opened before the script runs | |
| `reference` (input) | any other file | |
| `args` | JSON object, handed over as `AF.params` | empty |
| `export` | `auto` (export the scene when the script wrote no GLB), `glb`, `none` | `auto` |
| `startup` | `factory`, or `user` for your own add-ons and preferences | `factory` |
| `gpu` | wait for AssetForge's GPU lock first (a Cycles render or bake) | `false` |
| `timeout` | seconds | `3600` |

The script runs in the output folder with one extra global, `AF`:

```python
import bpy, afblender                       # AssetForge's helpers import by name: afblender, meshkit, claykit, bakekit, sdf_field
AF.source, AF.params, AF.inputs             # the opened model, the args, the other inputs
AF.path("maps/base.png")                    # a path in the output folder
AF.role("maps/base.png", "texture")         # mesh, texture, image, preview, audio, video, data or source
AF.primary("hero.glb")                      # the file that is the result
AF.report["leaves"] = 412                   # numbers kept in the job's report
```

```bash
assetforge run blender-script --input script=tree.py --set "args={\"height\": 6}" --json
```

A script that raises fails the job and returns its traceback. The script is code with your rights, and Blender is not a sandbox: run only what you wrote or read. `ASSETFORGE_ALLOW_SCRIPTS=0` switches the recipe off. Over MCP use the `blender_script` tool, which takes the code as text.

## Custom recipes

```json
{
  "schema": 1,
  "id": "inspect-only",
  "title": "Inspect only",
  "input": {"name": "mesh", "kind": "mesh", "required": true},
  "params": {},
  "steps": ["glb.inspect", "asset.record"]
}
```

The recipe is rejected if any step is not in the implementation set.

## Judging a result: `look` and `review`

A recipe measures what can be measured. Whether the result looks or sounds right is left open as a `*-VISUAL` or `*-LISTEN` check with `NOT_TESTED`. Close it with two commands:

```bash
assetforge look <asset|job|file> --json                  # pictures: model views from every side, wireframe, animation strips, waveforms, clip frames
assetforge review <asset> --verdict pass --by "<who>" --note "what was seen" --json
```

The judge may be a person or a model that opened the pictures; the record names which. It holds the SHA-256 of the files that were judged, so changing one opens the check again. `--verdict fail` blocks the export. A measured check cannot be overruled. `review` without a verdict lists what is still open, and `validate` and `export` name it as `open_looks` beside their result.

**Every side of a model.** `--views` defaults to `round,wire`: front, front-right, right, back-right, back, back-left, left, front-left, top, bottom and the triangles, on two sheets so the tiles stay large. Name single views (`--views back-left,closeup`) or degrees (`--views 215:40`) to see one large. `--reference PICTURE` lays the picture a model was made after beside the side it shows (`--reference-view`, the front unless you say otherwise) and marks the sides it cannot speak for; a `comfy-3d` asset does this with its own input. `look` notes on the asset which file it drew and from where. `review` accepts any verdict and stores what that note does not cover as `warnings`: no look on record, a file changed since, `views not looked at: back, bottom`.

**`MESH-VISUAL`** is the look left open by recipes that rebuild a mesh (`mesh-gameready`, `mesh-convert`, `blender-flatten`, `glb-optimize`) when no other look check of the run covers it.

**`MESH-SIDES`** measures the same thing. [eyeproof](PROVIDERS.md#eyeproof-eyeproof) reads each finished model from twelve sides and names what looks wrong: a picture projected through the model, smeared or mirrored paint, a side without detail, holes, parts that cut into each other, a rig or clip that tears. A suspect is a `WARNING` with the view to open, never a `FAIL`; without eyeproof the check is `NOT_TESTED` and gives the command. The sheet is kept in the asset's previews. Something you meant, such as straps that sink into a hilt, stays a `WARNING` and does not stop an export; say why in the `--note` of your `review`. `validate --reference PICTURE` compares with a picture and `--front DEG` turns a model that does not face +Z.

**Flat on purpose?** `GLB-010` warns when a model is thinner than 2 % of its longest side. `validate --flat` records a card or a decal as meant that way (`--no-flat` takes it back).

The `visual_review=approved` and `approval_note` parameters of the older recipes still work and mean the same thing, but they are given before the picture exists; `review` comes after it.
