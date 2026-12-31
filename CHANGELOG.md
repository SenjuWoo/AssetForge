# Changelog

## 0.36.1 — 2026-12-30

### Fixed

- The guide's command for installing DCC-MCP in Blender could reset your Blender preferences: with `--factory-startup` and `--enable` together, Blender saved the factory settings over yours. The guide now gives one command for a first install and one for an update.
- The install hint for DCC-MCP names the add-on as Blender shows it, "DCC Buddy for Blender".
- Security updates for packages the glTF-Transform command line uses (`glob`, `minimatch`). Run `Install.ps1` again to get them.

### Changed

- The Unity-MCP command that `assetforge engines` prints installs 2.4.1 (was 2.2.0). Unity-MCP no longer sends a project's token to a server given with `--url`: pass that server's own with `--token`.
- Tested with blender-skills 2.1.4, DCC-MCP Blender 0.2.35 and img2threejs `6ea58e1` (after 2.6.1). `blender-retopo-uv` and `blender-optimize` now also handle scaled and hidden meshes correctly when that blender-skills version is installed.
- `mcp-for-blender` stays on 2.7.0: 2.7.1 only adds an affiliate link to its panel.

## 0.36.0 — 2026-12-29

### Added

- **`mesh-gameready` keeps the look of the sculpt.** When more than half of the triangles go, it bakes the source's normal, colour, roughness, metal and occlusion into maps on the light mesh (`bake=auto`, `off` or a size), also in `comfy-3d` and `character-generate`. On a 700,000-triangle house cut to 17,000 the shading was 34 degrees off the source and is 4.4 now; windows and beams stay whole. `MESH-DETAIL` measures it on every run. Rigged, keyed and see-through meshes keep the old path, and the answer says why.
- `image-edit` sends a plain instruction ("make the jacket red") to the installed instruction-edit model through comfy-forge's `-Edit`. With a mask, preset, model or `creativity`, or without such a model, it stays img2img; `mode=` decides by hand.
- `assetforge guide <recipe or provider>` prints one section of the guides instead of 67 KB, and `run --summary` answers in under 1 KB.

### Fixed

- Metal is no longer black in baked textures (`blender-flatten bake=`, `organic-hero`).
- A `json.py` or `PIL.py` in the folder you work in is no longer loaded instead of the real module.
- `audio-sfx` tries the next good take when the best match is a click in silence that never reaches the asked loudness.
- An unknown option points to the help of its own command, and a parameter that is not a number is refused before a job starts.
- `audio-setup --list` and `motion-setup --list` answer at once; `--sizes` adds what they take on disk.
- `KHR_meshopt_compression` and `KHR_materials_diffuse_transmission` are known glTF extensions.

## 0.35.0 — 2026-12-25

Generated sounds are judged by what they are, and music takes by the tempo they really play.

### Added

- `audio-sfx` also ranks each take against a fixed list of plain kinds of sound. A take passes when the kind the prompt asks for is among the first three, so a correct soft sound no longer fails and a wrong one no longer passes on its prompt match alone. A prompt that names several kinds needs all of them, and one whose kind cannot be told is judged as before. `kind=` names it yourself, `kind=off` turns it off.
- For sounds that break, `audio-sfx` measures how long the take lasts near its peak and how much of it lies above 200 Hz, and warns about clicks and bass booms. The report holds kind, rank and both numbers, and every limit is a param. The limits come from one game's takes; they were not calibrated by listening.
- `audio-sfx` waits for GPU memory another program holds, up to `ASSETFORGE_GPU_MEMORY_WAIT` seconds (300), then fails before it loads the model and names the programs on the card. No other program is touched. A stall in the middle of a batch names them too.
- `audio-music` measures the tempo of each take beside the one asked (`AUDIO-TEMPO`, `tempo_tolerance=1` percent). It says "unknown" when no pulse stands out or half and double tempo are equally likely, and warns when the accents fit another tempo on the same grid better. With `loop=true` a take that holds the tempo is preferred.
- `audio-music` reports steady narrow tones from 9 to 20 kHz (`AUDIO-TONES`). `notch=true`, also in `audio-process`, removes the ones it found and measures again.

### Changed

- `audio-sfx` keeps the take with the best verdict and then the best score, where it kept the best score. When one take has the kind of sound and another has the better prompt match, it warns and names both.
- A program that Windows could not start (exit code 3221225794, before its own code ran) is started once more; when that fails too the job says so in words. A finished set of voice takes was lost to one such error in the last step.
- The audio guide has the wording that gives a break and not a boom, planning times for a 16 GB card, and the advice to make 3 to 4 music takes and to check the metre by ear.

## 0.34.2 — 2026-12-25

### Fixed

- A model with a damaged picture inside passed `validate`: only the place of the picture was checked. `GLB-012` reads every picture now, inside the GLB or beside it, and a cut-off or destroyed one is a `FAIL` that names it. Without Pillow only the header is judged. KTX2, DDS and AVIF are not decoded. A picture entry that names data the file does not hold fails as well.
- `engine-check` warns about such a picture for all three engines. Unity loads the model without it and says nothing.

### Changed

- Checked with Unity 6000.7.1f1: `engine-check` uses the newest installed editor by itself.

## 0.34.1 — 2026-12-25

### Fixed

- A picture whose name starts with `orm` and goes on with a long row of digits held an export up, for 5 seconds with 26 digits and twice as long for each one more. Such names are read at once now.

## 0.34.0 — 2026-12-25

A package fits the engine it is exported for, and all three engines prove the import. Run on Godot 4.8, Unity 6000.7 and Unreal Engine 5.9.

### Added

- `engine-check --engine unity`: Unity imports the GLB with glTFast in a throwaway project, and a second process loads it and reports meshes, skeletons, clips, triangles, material slots and size. A file with Draco, meshopt or KTX2 data gets the package that unpacks it. It needs an active Unity licence. `ASSETFORGE_GLTFAST` names another glTFast release.
- `engine-check --engine unreal` loads the saved assets in a second engine process and reports triangles, material slots and bounds.
- The Unity and Unreal checks compare triangles and size with the GLB and warn when they differ. A mesh import that yields no triangles is a `FAIL`. All three engines warn when animation clips are missing.
- Export for Unity packs occlusion, roughness and metallic into the one mask texture URP Lit and HDRP Lit read, with the slots and settings in `IMPORT.md`, and adds an editor script that turns collision hulls into Mesh Colliders. An ORM texture is also known by its file name (`crate_ORM.png`).
- `IMPORT.md` says how each engine makes levels of detail.
- A project profile can set `normal_map`, `packed_mask`, `collision` and `gltf`, for example for a newer engine version.

### Changed

- Export turns loose normal maps to what the engine reads: green down (DirectX) for Unreal, green up (OpenGL) for Godot and Unity. The packaged `material.json` says which one it is, and a map that does not record its direction, or whose records disagree, gives a warning with the fix. A turned file whose name said the old direction is renamed (`rock_normal_gl.png` becomes `rock_normal_dx.png`), and the JSON files that name it follow; one that an engine's own file points at by that name stays as it is, with a warning. An asset that already holds both directions keeps both. 16-bit PNG files stay 16-bit. A DDS is copied as it is, with a warning, because turning it would drop its compression and mipmaps. Your own files stay as they are.
- Export refuses a GLB that needs an extension the engine cannot read (meshopt, Draco, quantized geometry, KTX2, WebP) and says what to export instead; for Unity it names the package to add.
- Collision meshes are named `UCX_` for Unreal, which makes them collision there; names Unreal already matches stay as they are. One that would show up as a visible mesh beside the model is left out, with a warning; a file that holds nothing else keeps them, also with a warning.
- When an engine gives no answer about the file, `engine-check` says `NOT_TESTED` (exit 6) instead of `FAIL` (exit 5): it did not start, it crashed, or it reached its time limit, and then a longer `--timeout` is suggested. The default limits per engine start are 300 s for Godot, 900 s for Unreal and 1800 s for Unity.
- `engines` lists Unity's own `unity mcp` first, with Unity-MCP as the alternative.
- `engines` warns that Unreal's built-in MCP server has no authentication and can run PowerShell, and names the project setting that takes that tool away.

### Fixed

- `engine-check` works with Unreal when the temporary folder has a space in its path, leaves no trace in the recent projects of Unreal and Unity, and removes projects that a killed check left behind. Through MCP it gets as long as its two engine starts may take.
- A Material Maker material with an engine file beside its maps could not be exported.
- A normal map baked by `blender-flatten` records that its green points up.
- The example sword's blade, guard and pommel had walls that faced inwards, which an engine that hides back faces shows as holes. Its generator turns them out. The triangle count is the same, and those parts are a little slimmer: their bevels now cut into the outline instead of growing out of it.

## 0.33.1 — 2026-12-23

### Fixed

- `validate model.glb` with a path relative to the current folder measures the sides of that model. In 0.33.0 eyeproof was started in a folder of its own with the path as typed, did not find the file, and `MESH-SIDES` stayed `NOT_TESTED`. The same holds for `--reference` and for a relative `EYEPROOF_EXE`. Jobs and `validate ASSET` were affected only through those two.

## 0.33.0 — 2026-12-23

A finished model is judged from every side, not only from the one its picture shows.

### Added

- `MESH-SIDES`: with eyeproof 1.1.0 or later installed, every finished model is measured from twelve sides. It names projected or smeared paint, mirrored, bare or flat sides, holes, clipping parts and rigs that tear, and says which view to open. The sheet of the sides is kept with the asset. A suspect is a `WARNING`; without eyeproof the check is `NOT_TESTED` and gives the command. `ASSETFORGE_SIDES=0` switches it off.
- `MESH-VISUAL`: `mesh-gameready`, `mesh-convert`, `blender-flatten` and `glb-optimize` leave a look open for the mesh they made. Until now they ended without asking anyone to look at it.
- `look --reference PICTURE` lays the picture a model was made after beside the side it shows and marks the sides it cannot speak for. A `comfy-3d` asset does this with its own input.
- `look` notes on the asset which file it drew and from which sides. `review` answers with `warnings`: no look on record, a file changed since the look, or views nobody looked at. It never refuses a verdict.
- `validate` and `export` list the checks that wait for eyes or ears as `open_looks`; the text form ends with, for example, `PASS, 1 look open`.
- `validate --reference`, `--front` and `--flat`, and the same arguments for the MCP tools `validate` and `look`.

### Changed

- `look` shows a model from ten sides and as a wireframe (`--views round,wire`), on two sheets so the tiles stay as large as before. Until now the left side, the underside and three of the four corners were missing.
- `GLB-010` warns when a model is thinner than 2 % of its longest side. Until now a card without any depth passed. `validate --flat` records that a card or a decal is meant to be one.
- The review sheets of `blender-qa` and `blender-pipeline` show seven sides instead of four, and a third sheet shows the materials.
- A rig without a clip says so in `GLB-013` and in `look`: nothing there shows it in a pose.
- The Unity route installs Unity-MCP 2.2.0.

## 0.32.1 — 2026-12-23

### Fixed

- The MCP server makes the project folder an agent names when it does not exist yet, as it always said it does. Until now the call failed with "The directory name is invalid". A path whose parent folder is missing too gets a clear error.

## 0.32.0 — 2026-12-23

Change what you already have: motion clips, music, and a studio's written asset list.

### Added

- `motion-inbetween` recipe: joins two motion clips with a generated transition, closes one into a loop, walks a gait along a path, or meets poses you name, through NVIDIA MotionBricks. Seams, foot slide and the written file are measured. `assetforge motion-setup motionbricks` installs it (about 5 GB, NVIDIA card).
- `audio-music-edit` recipe: changes a track you have with ACE-Step 1.5. It makes a stretch anew, extends it, closes it into a loop, covers it in another style, takes an instrument out or writes one for it. Outside the new music the finished sound is compared with the source, and the new part takes the level of the music around it. With a `bpm`, a loop is cut to whole bars. `assetforge audio-setup music-edit` installs it (about 12 GB).
- `look` draws motion clips (`.bvh`): stick figures over time, front and side, and the path on the ground. `motion-generate` and `motion-inbetween` make that picture themselves and ask for a verdict (`MOTION-VISUAL`).
- `assetforge tool-setup godot-mcp` builds godot-mcp from the commit that stopped it from running any script a caller names. npm still serves the older version.
- `probe` reads a written asset list, such as the specs of claude-code-game-studios, and names the recipe and params for each asset.
- `engines` prints a route for Unreal 5.7 projects, which have no built-in MCP server (UnrealClaude).
- `loudness=keep` leaves a finished sound at the level it came with.

### Changed

- `engines --print-config` for Godot uses that build when it is installed, warns when it is not, passes the environment to Claude Code's command line, and writes a Codex table Codex accepts.
- `probe` and `plan` know the new recipes.
- A wrong `loudness` or `true_peak` is refused before an audio recipe makes anything.
- Two setups of the same tool started at once run one after the other, and a graphics card without room no longer undoes a finished install.

### Fixed

- `motion-retarget` works on Rigify's human metarig in Blender 5.3. Its hips and head carry no such name, so the run stopped with a type error; both are found by the skeleton's structure now.
- A finished sound keeps its level when its number of channels changes: FFmpeg made equal stereo channels 3 dB louder as mono, mono 3 dB quieter as stereo, and surround louder as stereo.
- `validate` no longer calls a finished motion clip a failed asset: it reads the clip back (`MOTION-FILE`), and `export` names `motion-retarget` as the next step.
- A job no longer stops when another program keeps reading its status file on a busy Windows PC: the write now gets a number of tries, not only a number of seconds.
- `engine-check` removes its temporary project when the engine ran into the time limit.
- `doctor --json` stays under 8 KB however many optional tools are missing.
- The Godot route named a `.cmd` launcher as `GODOT_PATH`, which godot-mcp cannot start. The real program is named now.

## 0.31.0 — 2026-12-23

Nothing an older version guessed about models holds a newer one back: inherited limits and fixed model lists are gone, agents can see and judge what they made, and two routes have no fixed scope.

### Added

- `assetforge look` makes pictures of any result, so whoever made it can judge it: a model from every side with a wireframe and a strip of each animation, frames of a clip, the waveform and spectrum of a sound, an image as it is. It takes an asset, a job or a file, and views such as `closeup` or `30:20` (azimuth:elevation).
- `assetforge review` records a judgement (`pass` or `fail`, by whom, what was seen) for the checks that wait for eyes or ears. It is tied to the file's bytes: change the file and the check is open again. Any person or model that opened the pictures may give it.
- `blender-script` recipe: your own Blender Python as a tracked job with the same record, checks, look and export as every other asset. A script that fails returns its traceback.
- `comfy-workflow` recipe: any workflow the installed ComfyUI can run (image, video, speech, 3D, segmentation), as a recorded asset. Needs comfy-forge 0.20.0 or later. Workflows on a paid API are refused.
- The MCP server has `look`, `review` and `blender_script` tools, and `look` returns the pictures themselves.
- A project can add its own export targets as `profiles/<name>.json`, from scratch or on top of a built-in one with `extends`.
- `plan` names the two open-ended recipes in every answer, whatever the request.
- `status` says what a waiting job is queued behind (`waiting`), and `ASSETFORGE_GPU_LOCK` names a separate queue, for a second graphics card.

### Changed

- **`blender-script` runs code.** Recipe files still cannot carry any; only a script you name yourself runs, with your rights. `ASSETFORGE_ALLOW_SCRIPTS=0` switches it off. The MCP tool is marked destructive, so a host can ask first.
- `comfy-3d`, `audio-music` and `motion-generate` take whatever model the installed tool has instead of a fixed list, and use that tool's own default when you name none.
- Limits without a technical reason are gone: sampling steps, cfg, picture count, takes, upscale factor, spoken lines per run and their length, sprite facings, frames and renders, noise octaves, voxel size. Sheets and textures go up to 16384 pixels a side.
- Guards against running out of memory remain as defaults you can raise: `ASSETFORGE_IMAGE_MEMORY_GB` (6), `ASSETFORGE_SDF_MAX_CELLS` (1.2 billion) and `ASSETFORGE_TEARDOWN_MAX_MB` (512); `inf` switches one off, and a value that is not a number is refused by name.
- The agent guide, provider notes, recipe guide and design records are rewritten and shorter: current facts and their reasons, without inherited scores or "do not try" lists.
- Tested with blender-skills 2.1.2, img2threejs `d4a6795` and comfy-forge 0.20.0.

### Fixed

- `probe` and `plan` know the project's own export targets, and `plan` no longer mistakes part of a word for one.
- `Install.ps1` no longer fails when a running AssetForge server holds the old environment open.

## 0.30.1 — 2026-12-22

### Fixed

- Pictures rendered through Blender no longer carry the full path of the open `.blend` in their PNG metadata, and the example sword picture is stripped of it.

## 0.30.0 — 2026-12-22

Budgets that follow the engine instead of holding you down, better routing, and wrong input answered in a moment instead of a minute.

### Added

- `mesh-gameready` budget `full`: every triangle and the source texture size are kept, for engines and renders that take dense meshes. `comfy-3d` and `character-generate` accept it too, and `comfy-3d` also accepts `character`.
- `plan --json` says for each recipe what it takes as input, whether it can run on this machine and what is missing, and which commands finish the job (export, engine-check) when the request names an engine.
- `sprite-atlas --set columns=0` lays the frames out as a near-square sheet.

### Changed

- `tris=<n>` and `texture=<n>` are used as given, over any named budget. `tris=250000` used to be refused.
- The default `game` budget keeps textures up to 2048 (was 1024), so a default `mesh-gameready` run can write a larger file; set `texture=1024` for the old size. The `character` budget keeps textures up to 4096 (was 2048).
- Roblox limits are the published ones: 20,000 triangles for one mesh (not for the whole file) and textures up to 4096. The old profile also failed exports on vertex, texture-count and 1024-pixel limits that Roblox does not publish.
- `sprite-atlas` takes up to 4,096 frames and an 8192 x 8192 sheet (was 256 frames).
- `plan` ranks recipes by how telling each word is and knows common synonyms, so ordinary requests land on the right recipe more often.
- A rejected `run` names `assetforge recipes show <recipe> --json` as the next step, for the recipe you meant when the name was mistyped.

### Fixed

- `brief` and `doctor` no longer report `DEGRADED` only because the current folder is not a project.
- `probe` no longer says a model does not fit Roblox because its meshes add up to more than 20,000 triangles, and no longer claims that `mesh-gameready` drops animations.
- `engine-check` answers at once when the file is not a readable GLB; it used to start the engine first, up to a minute for Unreal.
- `teardown-film` says at once that a page is not a film page; it used to wait 60 seconds in a browser.

## 0.29.1 — 2026-12-22

### Fixed
- Pin the WIP CharBaby provider to the tested upstream commit `cc93f6225e5e929a9e40f76e92c49c9fb28e04a9` (directed-games/charbaby 0.1.0, 2026-12-20) now that it is under active development. `providers` now reports `upstream`, `pinned_commit`, the checkout's `revision` and `pin_matches` without importing PyTorch or touching the GPU. `upstreams.json` and the provider docs carry the same pin.

## 0.29.0 — 2026-12-22

### Added (WIP)
- New optional `character-generate` recipe for rigged characters from portrait photos. It is **work in progress, not fully tested or developed**: it uses a separate CharBaby environment, fits visible body proportions when silhouettes allow, reports uncertainty and keeps the Blender master beside a game-budget GLB. It is an opt-in route for models that need it; do not treat it as production-ready. Requires MPFB body data plus the `faceunits01` and `visemes01` target packs for the 67 facial morphs; visual review is mandatory.

### Fixed
- `body_fit` failed on MediaPipe segmentation masks returned as HxWx1 instead of HxW; the mask is now squeezed before measuring.
- `schemas/recipe.schema.json` now lists the `charbaby.generate` and `charbaby.check` steps already present in `recipes.STEP_NAMES`.

## 0.28.0 — 2026-12-21

Character budget, current Blender/Unity/GIMP pins, the VRM add-on, and MCP wiring that starts on Windows.

### Added

- `mesh-gameready` budget `character`: 100,000 triangles and texture 2048 for a full character mesh on Unity, Godot or Unreal (not a Roblox mesh). `game` stays the default at 20,000; `hero` 30,000 and `accessory` 4,000 are unchanged. A request above the budget is still refused before Blender starts.
- `blender-vrm-addon` now finds a Blender 4.2+ extension install: the VRM add-on's extension id is `vrm`, not `io_scene_vrm`, so the scan checks extension package folders too. The add-on (4.10.6) was installed on the development machine and `doctor` reports it available.

### Changed

- Blender MCP (`mcp-for-blender`) pin 2.6.7 -> 2.7.0: addon 2.11, protocol 23 (the provider now requires 23), 14 tools (`rig_model` added).
- Unity-MCP CLI and plug-in pin 2.1.0 -> 2.1.1 (`engines.UNITY_MCP_VERSION`).
- img2threejs tested revision `6717911` -> `959fb8e` (v2.5.0; only a download-stats workflow and the npm CLI version changed; probe and codegen recipes rerun).
- `assetforge mcp --print-config` names a command a stdio host can spawn without a shell: on Windows the running interpreter (`python -m assetforge mcp`) instead of the `assetforge` command, which is a `.cmd` shim there and fails to start; the Claude Code line quotes a command path with spaces.
- `upstreams.json`: dcc-mcp-blender hold lifted and 0.2.30 -> 0.2.34 (core 0.22.6, extension and headless venv updated, live gateway search proved a backend tool and 52 skills); the `.tools/gimp-mcp` checkout updated from 0.9.0 to 0.12.0 to match the plug-in (the version-mismatch warning is gone); new `blender-vrm-addon` entry; comfy-forge (0.18.4) and FFmpeg (9.0.1-11) manual rows corrected to the installed versions.
- Docs updated to match (`PROVIDERS`, `GAME-READY`, `RECIPES`, `CAPABILITIES`, `UPSTREAM-EVALUATIONS`, `AGENT-SURFACE`, `README`).

## 0.27.0 — 2026-12-18

Sound effects: a stray second hit in a one-shot's tail is caught.

### Added

- `AUDIO-TAIL` check on `audio-sfx` (param `tail`, default `warn`): MOSS-SoundEffect fills a fixed window, so a take can end with a second, unrelated hit after the main sound has died away, and CLAP, which scores the whole clip, can still pick that take. A tail hit is a re-rise after the sound fell at least 35 dB under its peak, climbing at least 15 dB to within 30 dB of the peak. `tail=warn` flags it with the cut point, `tail=trim` ends the one-shot at the quiet point before the hit with an 80 ms fade (and reports where), `tail=keep` skips the check. Leave `warn` for sounds meant to repeat (footsteps, knocks). Calibrated on 15 finished takes from a real game batch: a stray hit found in 5 of the 9 a person had shortened by ear, none flagged among the 6 kept whole or the hand-cut files.
- `audio-process` takes the same `tail` param (default `keep`: voice pauses and music rests would read as tail hits).
- `assetforge audio first-event SRC OUT [--fade 0.08]`: the same cut for a clip that already exists; a clip with no tail hit is written whole, and the JSON names the hit and the cut.

### Fixed

- `status <id> --wait` could return the moment a detached job turned `SUCCEEDED`, before its worker recorded its own exit code: the view showed `exit_code: null` and the command exited 0 even when the worker was about to report 5 (a failed check). `wait` now holds a finished job until its live worker records the code, exits, or 10 s pass. Seen once on Windows CI (Python 3.15).

### Changed

- Takes are still ranked by CLAP alone: ranking a take down for a tail hit would trade prompt match for a clean end that `tail=trim` gives anyway.


Agent contract: the learning loop.

### Changed

- `AGENTS.md` (shipped in the release archive): before changing code, read `lesson-inbox/` and judge each lesson on its merits (reproduce a defect with a failing test and fix it, apply anything else that holds, close it with `lesson.py done`, or reject it with a reason). Anything learned about another owner's tool, forge or skill that the next agent should not have to rediscover goes to that owner with the bundle's `lesson.py drop <owner>`; defects are one case, not the scope. No code change.

## 0.26.1 — 2026-12-17

blender-skills 2.1.1: the routes follow upstream's consolidated skill set.

### Fixed

- `assetforge blender-skills --route texturing|lighting|recipes` answer on a 2.x checkout. Upstream 2.0 folded `blender-texturing` into `blender-pbr-materials`, `blender-time-of-day` into `blender-weather-fx` and `blender-workflow-recipes` into `blender-pipeline-automation`; `recipes` resolved to nothing and `texturing` led with a skill that no longer exists. The 1.x names stay as later fallbacks, so an older checkout still resolves.

### Added

- Routes `camera` (`blender-camera-framing`), `compositing` (`blender-compositing`) and `splats` (`blender-gaussian-splats`), the three skills new in 2.x; `rendering` also lists compositing.
- `upstreams.json`: every external dependency AssetForge pins or documents as tested (kind, source, `tested`, the file where the pin lives, and `hold` for a deliberate stay). The Ultimate AI Starter Bundle's update watch reads it; it ships in the release archive. `tests/test_upstreams_manifest.py` checks it offline and fails when `tested` disagrees with the real `==` pin. `docs/PROVIDERS.md` has an "Update watch" section.

### Changed

- Tested blender-skills release moves from 1.4.2 to 2.1.1 (`164b01d`): `validate_skills.py` OK, 146 of 146 upstream headless tests on Blender 5.3.1, 28 skills, the scripts AssetForge runs unchanged in path. `docs/UPSTREAM-EVALUATIONS.md` records it and the evaluation of `arjun988/blender-skills` (documented, not integrated).
- Pins the update watch found behind, adopted with a real run: gimp-mcp plug-in 0.9.0 -> 0.12.0 (GIMP tests and a live text-with-shadow run on headless GIMP 3.2.6), img2threejs v2.0.1 -> v2.5.0 `6717911` (probe and codegen recipes succeed; the two scripts AssetForge calls are unchanged), Unity-MCP CLI and plug-in 1.11.1 -> 2.1.0 (`install-plugin` run on a scratch project; one constant, `engines.UNITY_MCP_VERSION`, now feeds the install hint in `engines` and `providers`), MOSS-TTS `934d682` -> `6d24d68` (metadata-only commit; `audio-setup sfx` rebuilt it and a real `audio-sfx` run passed every check).
- Held with the reason recorded in `upstreams.json` and `docs/UPSTREAM-EVALUATIONS.md`: torch and torchaudio 2.9.1 (torchaudio ends at 2.11.1 and three audio packages import it; torch 2.16 for Python 3.14 on Windows is a CUDA 13.2 build only), transformers per runtime (exact upstream pins: 4.57.1 with diffusers 0.37.1 for MOSS, 4.57.3 for qwen-tts, 5.1.0 for Kimodo; Kokoro's 5.23.0 until a run proves 5.25's default Hub kernels are off), Playwright 1.58.2 (teardown's own pin) and dcc-mcp-blender 0.2.30 (0.2.31 needs a newer core and a live Blender proof). The three transformers runtimes the old note listed are now entries of their own.
- `docs/CAPABILITIES.md`: the GIMP row named only plug-ins 0.6.0 and 0.8.0, and the img2threejs row still said v2.0.1.

## 0.26.0 — 2026-12-17

Game terrains for Unreal, Unity and Godot: a heightmap with splat layers, laid out for the engine and, for Godot, proven by a Terrain3D reload.

### Added

- Recipe `terrain-generate` and step `terrain.generate`: Godot samples FastNoiseLite layers in world metres in one headless run (`data/godot/terrain_generate.gd`, settings passed as a file); `src/assetforge/terrain.py` composes a preset (`mountains`, `hills`, `plains`, `islands`, `custom`), runs thermal erosion, and derives slope, splat weights (grass, rock, snow, sand; sums of 255), a normal map and a hillshade preview. Targets: `unreal` (Landscape sizes, 8-bit weightmaps per layer, scale in IMPORT.md), `unity` (2^n+1 sizes, splat RAW, an editor C# importer that places every row itself, compiled against Unity 6000.7's assemblies), `godot` (Terrain3D region files and `terrain.tscn`, loaded in a second Godot process), `generic`. `--input heightmap=` (16-bit PNG, any picture Pillow reads, or RAW with `raw_size`) finishes an existing heightmap without noise. Checks `TERRAIN-SIZE`, `-FINITE`, `-RANGE`, `-SLOPE`, `-SPLAT`, `-SEED` (SHA-256 of the 16-bit heights), `-T3D` (godot), `-ENGINE` NOT_TESTED (unreal, unity), `-VISUAL` NOT_TESTED. An illegal size exits 2 before a job starts.
- Provider `terrain3d` (`TERRAIN3D_ADDON` or `.tools/terrain3d-1.1.0`; reads `plugin.cfg`, never loads the addon), installed by `assetforge tool-setup terrain3d`. Godot scripts `terrain3d_import.gd` and `terrain3d_load.gd`.
- 16-bit greyscale PNG writer and reader in the standard library (zlib), so heightmaps never depend on Pillow's 16-bit modes.
- `probe` routes a square 16-bit greyscale picture (or a greyscale one named height, heightmap, terrain, elevation or dem) to `terrain-generate`.
- Capabilities row and `tests/test_terrain.py` (maths and writers, plus live Godot and Terrain3D runs that skip when a tool is absent).

### Changed

- Bounded `doctor --json` leaves out `"detail": "not available"` on a missing provider (the WARNING and its `fix` say it; `--full` keeps it): a bare machine's listing was 8,250 bytes with one more provider and is now about 7,600.
- `docs/UPSTREAM-EVALUATIONS.md`: Terrain3D and FastNoiseLite marked built; the Terrain3D row records that a scene must set `data_directory` after `region_size` and `vertex_spacing`.

## 0.25.0 — 2026-12-17

Level walkability proven by a navmesh bake, a web-packed GLB proven to decode, and one pinned-download command for external tools.

### Added

- Recipe `navmesh-check` and step `godot.navmesh`: a headless Godot project imports a level GLB and bakes a navigation mesh with `NavigationServer3D` (Recast) over its meshes and static colliders, for an agent `agent_radius` 0.5 m wide and `agent_height` 1.8 m tall that walks `max_slope` 45° and steps `max_climb` 0.25 m. Checks `NAV-BAKE` (FAIL at 0 polygons), `NAV-COVERAGE` (share of the upward floor the navmesh covers; WARNING below `min_coverage`), `NAV-CONNECTED` (largest island at least `min_connected` 95 % of the walkable area; every stray island named with its area and position), `NAV-SPAWN` per spawn point (`--set spawns="x,y,z;..."` or `--input spawns=file.json`; FAIL off the mesh or stranded), `NAV-SAVED` with `save_navmesh=true` (the `NavigationMesh` `.tres` reloads in a second Godot run). Writes the report, the polygons and a top-view island map (SVG). `probe` recommends it for a level-sized GLB.
- Recipe `glb-web` and step `glb.web`: gltfpack 1.3 packs a GLB for browsers (meshopt geometry, quantization, `-cc`, names and extras kept) with KTX2/BasisU (`textures=ktx2`, default), WebP or untouched textures, `texture_quality`, `texture_limit`, `simplify`. Checks `WEB-PACK`, `WEB-DECODE` (glTF-Transform reads the file back; triangle counts match the source at `simplify=1`; node and material names kept), `WEB-EXT` (every required extension and the browser loader it needs), `WEB-TEXTURES`, `GLB-014` and `WEB-RENDER` `NOT_TESTED`. Writes `LOADER.md` (three.js `setMeshoptDecoder` + `KTX2Loader`, Babylon.js). The example sword packs 830 KB -> 143 KB with all 21,856 triangles. Godot 4.8 refuses meshopt glTF, so engines keep the `glb-optimize` output. `probe` recommends it for any GLB.
- Provider `gltfpack` (`GLTFPACK_EXE`, `PATH`, `.tools/gltfpack-1.3`).
- Command `assetforge tool-setup [TOOL] [--archive ZIP] [--list]` and `src/assetforge/pins.py`: one table of pinned downloads (id, version, URL, bytes, SHA-256, marker file) for `material-maker` 1.8, `gltfpack` 1.3 and `terrain3d` 1.1.0. The archive's SHA-256 is checked before anything is unpacked, an entry that would land outside the target is refused, the unpack is staged and moved into place, an existing install is kept, and a supplied archive is checked even then. `material-maker-setup` now uses it (same output).
- `inspect_glb` reports `scene_bbox`: the default scene's bounding box in world space (node translation, rotation, scale and matrices applied); `probe` shows it as `scene_size`. The existing `bbox` (accessor ranges) is unchanged.
- Shared headless-Godot runner `adapters.GodotProject` (temp project, settings, copied files, `--import`, `--script` with arguments, `AF_RESULT` line, `ERROR` lines, cleanup); `engine-check` and `physics-check` run on it with unchanged output.
- `tests/test_navmesh.py`, `tests/test_glb_web.py`, `tests/test_pins.py`, `tests/test_godot_runner.py`.

### Changed

- Godot checks verified on Godot 4.8 (was 4.7.2). `docs/CAPABILITIES.md` names Unity 6000.7.0f1 beside 6000.6.8f1.
- `docs/UPSTREAM-EVALUATIONS.md`: Recast (used through Godot), gltfpack (web target), Terrain3D (pinned, spike passed on Godot 4.8 headless) and FastNoiseLite (through Godot) move from rejected to used or planned; `docs/THIRD-PARTY-NOTICES.md` lists the pinned downloads.

## 0.24.0 — 2026-12-17

Procedural materials from Material Maker graphs, and collision proven in Godot's Jolt Physics.

### Added

- Recipe `texture-procedural` and step `material.export`: a Material Maker `.ptex` graph (yours, or `--set example=<name>` for one of the 43 shipped examples) exported as the maps and material file an engine expects: `target=godot|godot-orm|unity|unity-urp|unity-hdrp|unreal|unreal4|blender|gltf`. `size=` scales PNG maps down from the 2048 render. Checks: `MM-EXPORT`, one `TEX-MAP` per map (square power of two, not flat, a normal map points outwards), `TEX-VISUAL` `NOT_TESTED`. A Material Maker window shows for a few seconds (no headless mode).
- Provider `material-maker` and command `assetforge material-maker-setup [--archive ZIP] [--list]`: pinned 1.8 Windows zip from the official release, SHA-256 checked, unpacked into `.tools`; `MATERIAL_MAKER_EXE` selects another install. The setup writes `override.cfg` and `mm_wait_device.gd`, which fix 1.8's command-line export crash (upstream issue 1506: the shader compiled before the rendering device existed). An install AssetForge does not own is never written to; without the fix it is reported unavailable with the reason.
- Recipe `physics-check` and step `godot.physics`: a headless Godot project with `physics/3d/physics_engine="Jolt Physics"` imports the GLB and drops it on a floor at a fixed 60 Hz. Checks `PHYS-ENGINE` (Jolt proven: `JoltPhysicsServer3D` registered), `PHYS-STABLE`, `PHYS-TUNNEL`, `PHYS-SETTLE`. Collision is the asset's own `-colonly`/`-convcolonly` nodes, else a convex hull per mesh.
- Recipe `mesh-collision` and step `blender.collision`: Blender adds one convex hull per mesh (`mode=single` for one in total), capped at `max_points` (default 64, at most 255), named `<mesh>-convcolonly` for Godot's importer, then runs the drop test. Check `COLLISION-HULL`.
- Capabilities rows for the three recipes; `tests/test_procedural_physics.py` (unit tests plus live Material Maker, Blender and Godot runs that skip when a tool is absent).

### Changed

- `DECISIONS.md`, `docs/UPSTREAM-EVALUATIONS.md`, `PLAN.md`: plan item T1 (Material Maker) is done; Jolt is used through Godot, still not linked.
- Bounded `doctor --json` and `providers --json` clip each missing provider's fix/reason to 160 characters (the command or variable comes first; `--full` has the whole text), so a bare machine's listing stays under 8 KB however long the reasons are. One more provider row had tipped a bare-machine `doctor` to 8,259 bytes in CI. Regression test added.

## 0.23.1 — 2026-12-17

The Blender MCP pin matches the bundle catalog again.

### Changed

- Provider `blender-mcp`: pinned to `mcp-for-blender` 2.6.7 (was 2.5.0; the bundle catalog had already moved to 2.6.4 and now 2.6.7). The addon must speak protocol 22 (addon 2.9); an older addon is a `WARNING` naming `uvx mcp-for-blender@2.6.7 install-addon`. Measured live on Blender 5.3.1 in safe mode: 13 tools, 29,865 compact schema bytes, `get_addon_status` answers. `docs/PROVIDERS.md` and the README row follow.

### Evaluated

- rust-blender-mcp 0.5.7: not a provider. It coexists with the socket-9876 addons and is fast per call, but needs the same number of tool calls for a real task and advertises 78,350 schema bytes (2.6x mcp-for-blender). Record in `docs/UPSTREAM-EVALUATIONS.md`.

## 0.23.0 — 2026-12-15

The agent surface costs fewer tokens and says what to do next: listings stay under 8 KB unless asked for everything, JSON is compact when an agent reads it, and every `--json` error is one envelope naming the fix and the next command. The installer builds `.venv` from a base Python, never from another tool's private one.

### Changed

- JSON goes out compact when stdout is not a terminal and indented at a terminal; `ASSETFORGE_PRETTY=1` (or `0`) forces it.
- Listings are bounded by default and take `--full` for everything: `doctor --json` (checks plus provider ids; was 31 KB), `capabilities --json` (one row per capability plus command names), `providers --json` (id, version, path or reason), `recipes --json` (one row per recipe; `--full` is the old list of whole contracts), `blender-skills --json` (name, version, one-line summary). `brief` drops to about 6 KB: missing providers as ids (doctor names each fix), command names only, recipe rows without the input kind.
- Errors under `--json` keep stderr empty and add `fix` and `next` (the exact command to run next) beside `error`. A usage error's `next` is that sub-command's `--help`, or the closest command to a mistyped one. Without `--json` the plain `error:` line stays on stderr.
- `assetforge --help` ends with the agent entry (`brief --json`, `plan`, `probe`, `verify --quick`) and the exit codes.
- `doctor`: a missing provider's check reads `not available` with the reason as its fix (no duplicate text); a new `install` check reads `INSTALLATION.json` and warns when the recorded Python or the `.venv` base no longer exists.
- The MCP `capabilities` tool's `full=true` passes `--full`.
- The companion manifest advertises the MCP server (`capabilities.mcp: "assetforge mcp"`).
- The release zip also ships `CLAUDE.md`, `DECISIONS.md`, `QUALITY.md`, `RELEASE.md`, `WORKSPACE_OWNERSHIP.md` and `scripts/` (every file the agent runbook and README name; a test checks it). `ROADMAP.md` no longer ships.

### Fixed

- `Install.ps1` took the first `python` on PATH and built `.venv` on it; inside an agent session that was a tool's private venv (Hermes), which later disappeared. It now probes every candidate, builds from its base interpreter (`sys._base_executable`), skips tool-private Pythons (Hermes, conda, other venvs) while another 3.11+ exists, prints the choice and records `python_path` in `INSTALLATION.json`. New `-Python PATH` and `-DryRun`; CI runs the dry run under Windows PowerShell 5.1 and checks that `.venv` is built from the base Python.
- Public docs named the operator's engine drive; replaced with `<UE_5.9 root>`, and a test now rejects any non-C drive path in tracked docs and the local user name in tracked text.
- Test runs no longer print stray job output (the GPU wait notice, audio take logs, a provider error document).

### Removed

- `VALIDATION.md` (evidence frozen at 0.12.1; release evidence lives in `STATE.md`, `QUALITY.md` and this changelog) and `ROADMAP.md` (its open items are `PLAN.md` rows). A Blender cache file that had been committed by accident (`.cache/compat.dat`).

### Docs

- `AGENTS.md` is the one home of the agent contract (under 6 KB) and `CLAUDE.md` points at it; `STATE.md` is current truth only; `RELEASE.md` is the one release path and ends with the install and doctor on this PC.

## 0.22.0 — 2026-12-14

Unreal Engine 5.9, Unity 6 and Godot 4 as first-class engines: detection, a headless Unreal import check, `unreal` and `unity` export targets, and `assetforge engines` — the read-only map from each installed engine to its live MCP server, with the registration snippet for every agent host.

### Added

- Unreal Engine 5 provider (`unreal`): finds the engine through `UNREAL_ENGINE_ROOT`/`UE_ROOT`, `%ProgramFiles%\Epic Games\UE_*`, the Epic launcher's `LauncherInstalled.dat`/manifests and declared tool roots; reads version, branch and changelist from `Engine/Build/Build.version` and the plugin facts (`ModelContextProtocol`, `AllToolsets`, `AIAssistant`, `PythonScriptPlugin`, `Interchange`) without launching the editor; reports whether the built-in Unreal MCP port (127.0.0.1:8000) is live.
- Unity 6 provider (`unity`): finds the newest `Unity.exe` under Unity Hub or a Unity install (`UNITY_EXE` is a decision), reads the release from the versioned folder, and reports the Unity-MCP facts for the current project (`Library/mcp-server/win-x64/gamedev-mcp-server.exe`, `UserSettings/AI-Game-Developer-Config.json`).
- `assetforge engine-check FILE.glb --engine unreal`: writes a throwaway `.uproject` in the temporary folder, runs `UnrealEditor-Cmd -run=pythonscript` with `AssetImportTask` (Interchange glTF import), and reports the imported classes (StaticMesh, MaterialInstanceConstant, SkeletalMesh, AnimSequence) and saved `.uasset` files; the project is removed and the source is untouched. Proven on Unreal 5.9.0 (changelist 61469031) in 10 s; a garbage GLB fails with exit 5. Rendering is not tested and the report says so. Unity is not launched: batchmode needs an activated license (exit 198 on the install machine), so no Unity import check is claimed.
- `assetforge engines [--engine unreal|unity|godot] [--print-config] [--json]`: installed engines and their live-MCP routes — Unreal 5.9's built-in Unreal MCP (`http://127.0.0.1:8000/mcp`; the Unreal Assistant panel runs Claude Code, Codex, Cursor, OpenCode or a custom ACP agent; `ModelContextProtocol.StartServer` / `GenerateClientConfig`, `-ModelContextProtocolStartServer` / `-ModelContextProtocolPort=N`), Unity-MCP (per project, stdio) and godot-mcp (`npx @coding-solo/godot-mcp@0.1.1`, `GODOT_PATH`). `--print-config` emits `mcpServers` JSON (Claude Code, Antigravity, Kimi, generic), Codex/Grok TOML, a Claude Code CLI command and Hermes YAML. Read-only: nothing is registered or started.
- Export targets `unreal` and `unity` (mesh, texture-only and audio packages with engine import steps in `IMPORT.md`; engine import stays `NOT_TESTED`).
- MCP tool `engines` (server 1.2.0); `brief` carries a compact `engines` list; `mcp --print-config` also names Antigravity, Kimi and Grok; `capabilities` lists the new providers, checks and routes.

### Changed

- Godot provider reports its live-control route (godot-mcp, `GODOT_PATH`).
- Docs: `docs/PROVIDERS.md` (Unreal, Unity, Engine MCP routes), `docs/AGENT-SURFACE.md`, `docs/CAPABILITIES.md`, README, ROADMAP.

## 0.21.2 — 2026-12-12

Fixes a POSIX-only hang in the 0.21.0 cancel path, found by the Ubuntu CI jobs sitting in the test suite until cancelled. (The `v0.21.1` tag points at an intermediate commit whose CI was superseded before it could pass; repository rules do not allow moving it, so this release ships as 0.21.2.)

### Fixed

- `cancel` on POSIX signalled the worker's whole process group. When a job record's pid belongs to the caller's own group (a reused pid, or a test child), that killed the caller too: the detached-job cancel test took the Linux test suite down with it. `kill_tree` now signals the group only when the worker leads it (`pgid == pid`, true for detached workers, which start their own session) and otherwise kills just the pid. The test's child now also starts its own session, like a real worker.

## 0.21.1 — 2026-12-11

Agent contract: the shared conformance test now passes PYTHONPATH to the MCP bridge subprocess, and asserts the four core tools are present (richer servers may add more).

## 0.21.0 — 2026-12-12

The agent surface, rebuilt around how an AI session actually drives the tool: one small cold-start document instead of six discovery dumps, jobs that run in the background and can be waited on or cancelled instead of blocking a tool call for minutes, and AssetForge's own MCP server over the same CLI. The runner's step handlers moved into per-domain modules (behaviour unchanged).

### Added

- `assetforge brief --json`: state, ready/missing providers, every recipe in one line (ready or what it needs), every command, targets, exit codes, workflow and the next command — about 13 KB where the old cold start (doctor + capabilities + providers + recipes + probe) was about 183 KB.
- Detached jobs: `run --detach` preflights, writes a `QUEUED` record and returns the job id at once; the worker runs the recipe in its own process and keeps the job's `current` step, pid, host and final `exit_code` in the record. `status <id> --wait N` polls and exits with the job's code once finished (0 while running), `--summary` prints the compact job view (current step, step outcomes, validation counts, outputs, next commands), `--tail N` adds run-log lines; `jobs --active` lists running work; `cancel <id>` stops the worker and its whole tool tree. A record whose worker died unfinished is closed `FAILED` by `status`, with the reason named. The worker's own `--json` answer is kept at `.assetforge/jobs/<id>/result.json`. Foreground `run --json` keeps its shape and gains the same `summary`.
- `assetforge mcp`: AssetForge's own stdio MCP server (standard library only), also launched by the repo-root `forge_mcp.py`. Tools: `brief`, `plan`, `probe`, `recipe`, `run_recipe` (detached, bounded wait), `job`, `cancel`, `validate`, `export`, `doctor`, `capabilities`, and `run` as the generic escape hatch — all with an optional `project`. Both protocol eras are served: modern stateless clients (2026-07-28 `server/discover`) and legacy `initialize` clients. Requests run concurrently, so a long recipe does not block `ping`. `assetforge mcp --print-config` prints registration snippets for generic JSON, Codex, Claude Code and Hermes.
- `assetforge plan "<request>"`: routes a plain-language goal to the recipes and commands that fit (keyword ranking generated from the parser and the recipe table).
- `recipes --search WORDS` (every word must match) and `recipes --compact` (one line per recipe).
- Job records carry `pid`, `host`, `detached`, `command`, `current` and `exit_code` (schema updated; old records still read).

### Changed

- Discovery commands (`brief`, `capabilities`, `providers`) reuse provider detection for two minutes, keyed on the environment detection reads; `--refresh` re-detects. `doctor` and recipe runs always detect fresh.
- `runner.py` shrank from 3,245 lines to the dispatch tables, pre-run checks and `execute()`; every step handler now lives in `src/assetforge/steps/` (image, glb, blender, blender-skills, comfy, web, audio, motion, base), re-exported from `runner` so `runner.<name>` and patch targets like `assetforge.runner.comfybackend.swarm` resolve as before.

## 0.20.0 — 2026-12-11

Organic hero assets end to end: procedural looks baked into maps, shape keys and animation kept through every export, measured outlines and region masks in sculpts, and checks for morphs, flat animations and unintended tunnels. Blender runs no longer touch your extensions, and `assetforge` can go on the PATH.

### Added

- `blender-flatten --set bake=1024|2048|4096`: per mesh, a decimated (`bake_tris`), unwrapped copy of the evaluated model gets normal, base colour and roughness maps (plus metallic, coat and emission when a material uses them) baked with Cycles on the GPU, selected-to-active with cage and ray distance scaled to the model. Lossless PNGs beside the GLB, JPEG inside it (`bake_jpeg_quality`); shape keys and their action move to the copy. `anim_mode=scene` exports the timeline as one clip.
- `EXPORT-LOSS`: what the GLB drops per material (subsurface, coat, sheen, transmission, normal detail, a procedural graph).
- Recipe `organic-hero`: `sdf-sculpt` with the document's layered material, then the bake, in one run. Guide: `docs/ORGANIC-PROPS.md`.
- `sdf-sculpt` nodes `profile` (a measured outline extruded), `rings` (ridges that follow it) and `noise` (fbm displacement); a `mask` on any node becomes a 0..1 vertex attribute (`SDF-MASK`); an optional `material` block builds a Principled graph layered by masks; `tier=preview` doubles the voxel and cheapens the renders for iteration.
- `assetforge measure-profile` (a reference photo to half widths per height in metres) and `assetforge fidelity` (silhouette IoU and edge error of a GLB against that table, with an overlay; FAIL exits 5).
- `GLB-017` morph targets, `GLB-018` animations that never change a value, `GLB-019` genus per closed surface after welding seams. `validate --expect-genus N` and `expect_genus=` on every recipe that validates or print-checks a mesh turn genus into a gate (`PRINT-GENUS` too).
- `RENDER-EXPOSURE` on sculpt previews: lit median out of range or clipped pixels.
- `bin/assetforge` and `bin/assetforge.cmd`, and `Install.ps1 -AddToPath` to put them on the user PATH (kept by later installs, removed by `-Uninstall`).

### Changed

- `mesh-gameready` keeps shape keys (rebuilt on the collapsed mesh by nearest-vertex averaging, with their action) and animations (`animations=false` drops them); a morph mesh without UVs gets one so engines can build tangents.
- `mesh-jiggle` previews render the frames where the secondary bones swing furthest, not evenly spaced frames.
- Public docs use neutral wording for lattice region aliases and chest bone names.

### Fixed

- Blender children get `BLENDER_USER_EXTENSIONS` redirected to an empty AssetForge folder, and every script resets the scene with `read_homefile(use_empty=True, use_factory_startup=True)` instead of `read_factory_settings`, which runs Blender 5.3's extension wheel sync (reported to delete user extension wheels). `ASSETFORGE_BLENDER_ISOLATE=0` turns the redirect off.
- One EEVEE engine probe for every script (`BLENDER_EEVEE` on 5.x, `BLENDER_EEVEE_NEXT` on 4.2-4.5) that fails loudly instead of falling back to Cycles on the CPU.
- The POSIX launcher finds a Windows `.venv` from Git Bash and passes a Windows `PYTHONPATH` there.

## 0.19.1 — 2026-12-11

Sculpt guide and contract fixes: the guide no longer hands agents a finished design to copy, a hollow that fails to open says why, and a GPU wait no longer writes to stderr under `--json`.

### Changed

- `docs/SCULPT.md`: the sample document uses placeholder shapes and is marked as format only; the quality section lists what a field does well and what it leaves (surface detail, panelling, inflated forms, emission bloom) as criteria to judge against the brief, instead of describing earlier finished models and their scores.
- A sealed hollow now names its cause in `PRINT-VOIDS`: no opening set, `open_below` without an `intersect[body, crop]` root, or a crop that does not cut more than one wall off the body.

### Fixed

- `--json` runs that queue behind another AssetForge GPU job kept stderr non-empty ("waiting for the GPU"). The notice is now printed only without `--json`; the wait is recorded in the `GPU-TENANTS` check instead.
- The voice handler's per-take transcript lambda bound its loop variable late (no behaviour change today, a trap for edits); unused imports removed.

## 0.19.0 — 2026-12-10

Sculpts from code, checked for printing: a signed-distance sculpt recipe with hollow shells and an open rim, 3D-print checks with no triangle cap, clay review sheets and flat-material GLB export. GPU jobs now name the other programs on the card, a stalled audio model stops with a reason instead of hanging, and `validate` takes a loose GLB.

### Added

- Recipe `sdf-sculpt` (step `blender.sdf_sculpt`): a JSON tree of signed-distance primitives (sphere, ellipsoid, capsule, round cone, box, torus, V-wedge crease cutter, chain, bounded plane) and operations (smooth union, subtract, intersect, offset, shell, mirror, grooves), evaluated block-wise with per-primitive bounds and meshed with OpenVDB. Hollow shells are built in the field (`hollow: {wall, open_below}`; with no `inner`, a cropped body is hollowed from its uncropped shape so the cavity breaks through the cut with an even wall). Writes a `.blend`, STL, decimated GLB, clay previews, a contact sheet and optional field cross-sections. A bad document fails naming the node (`root.union[1].sphere.r`); an unbounded cutter is refused.
- `SDF-CLIFF`: a field that jumps by more than three voxels between neighbours (which meshes as cracks) fails before export, naming 30 mm cells.
- Recipe `print-qa` (step `blender.print_qa`) for `.blend`, STL, OBJ, PLY and GLB at any triangle count: `PRINT-WATERTIGHT`, `PRINT-VOIDS` (sealed cavities, by island volume and containment), `PRINT-NORMALS`, `PRINT-ISLANDS`, `PRINT-GENUS`, `PRINT-WALL-HOLES` (holes through a hollow wall, from the `inner_wall` attribute; the open rim is read from the object) and `PRINT-DEGENERATE`.
- `blender-qa --set profile=game|render|print|roblox`. The print profile drops the triangle cap and runs the print checks even when upstream already failed, so a sealed void reported upstream as inward normals is named as a void.
- Recipe `blender-clay-sheet` (step `blender.clay_sheet`): matte clay renders with Cycles on the GPU (OptiX, then CUDA, HIP, oneAPI, Metal, else CPU), denoised, lit to the model's size, from up to seven views including a closeup framed on the geometry above a height fraction; an optional `reference=` picture leads the sheet.
- Recipe `blender-flatten` (step `blender.flatten`): procedural materials become flat glTF values for the export only (custom `gl_*` properties, then graph constants including a Mix of two colours, then the viewport colour; emission capped; `gl_vcol` exports a colour attribute). Material names are kept and the `.blend` is never saved.
- `validate path/to/file.glb` checks a loose GLB with no project (`mode: "file"`); a text `.gltf` is pointed to `mesh-convert`, any other file type to `probe`.
- `GPU-TENANTS`: GPU jobs read the card once (`nvidia-smi`) and name other heavy programs on it (ComfyUI, llama-server and their scripts or models); WARNING when it is busy or short on memory. `ASSETFORGE_GPU_PREFLIGHT=0` turns it off.
- Audio worker watchdog: each stage (model load, each take, scoring) has a time limit; a stage with no progress ends the worker with exit 3 and `stalled` plus free VRAM in `result.json`, keeping saved takes (`ASSETFORGE_AUDIO_STALL_SECONDS`). MOSS checks free VRAM before loading: an `AUDIO-VRAM` WARNING below 10.5 GB, a clear stop below `ASSETFORGE_AUDIO_MIN_FREE_MIB` (default 6000).
- `probe` routes JSON sculpt documents to `sdf-sculpt` (warning on a sealed hollow), STL/OBJ/PLY/`.blend` to `print-qa`, `.blend` to `blender-flatten` and `blender-clay-sheet`, and GLBs to `blender-clay-sheet`.
- Recipe params may declare `aliases` (old spellings accepted without being listed in `choices`).
- `docs/SCULPT.md`.

### Changed

- Lattice regions are named `glutes` and `hourglass` (default); the two older names keep working as aliases in every recipe and in `mask_region`. Public docs and recipe descriptions use neutral wording.
- Blender still renders (jiggle, lattice, retarget and sprite previews) resolve an absolute path and fail when the file was not written, instead of reporting a picture that does not exist.
- Cycles render steps run Blender from the temp folder, so GPU driver helpers that outlive Blender no longer hold the project folder open.

### Fixed

- `audio-voice`: a take longer than 30 s (a TTS run that did not stop) made Whisper raise and ended the whole set, leaving later lines unmade. Long takes are now transcribed long-form, and any transcript failure is recorded on that take (`asr_error`, scored as unheard) while the next take and line continue.
- `docs/AUDIO.md`: prompt advice for short one-off sound effects (one clause, matching length, more takes), from runs where the longer phrasing failed CLAP.

### Proven

- Windows 11, Blender 5.3.1, RTX 4080 SUPER (2026-12-10): `sdf-sculpt` on an open hollow test shape (every `PRINT-*` PASS, official glTF validator 0 errors) and on its sealed twin (exit 5, `PRINT-VOIDS`); `print-qa` on the sculpt's `.blend` (wall holes PASS from the stored rim) and STL (`NOT_TESTED`, no attribute); `blender-flatten` on a Mix-node cube (base colour 0.625/0.1/0.275, name kept, source bytes unchanged); `blender-clay-sheet` with a reference on OptiX; `GPU-TENANTS` naming a running ComfyUI and llama-server; the watchdog ending a stalled worker with exit 3; Whisper large-v3-turbo transcribing a 35 s take in the speech runtime without error.

## 0.18.0 — 2026-12-08

Owner audit release: motion from words now lands on your own rig (`motion-retarget`), the 2D lattice inverse is exact at any strength, masked prompt edits are measured on the final picture, and foreign Python environments can no longer break the tools AssetForge starts.

### Added

- Recipe `motion-retarget` (new step `blender.retarget`): a BVH clip (from `motion-generate`, mocap or any BVH) onto a rigged `.blend`/GLB/glTF/VRM/FBX character, exported as an animated GLB with the clip named (`name=`), plus a `.blend` copy and the bone map used (`*-bonemap.json`, pass it back as `map=`). blender-skills' retarget writes the keys; AssetForge adds what real clips need first: rest alignment (`align_rest`, default on: the clip's rest is posed to match the character's rest and every frame is keyed back from the recorded armature-space pose, drift measured — Kimodo's SOMA rest lays every chain along +X, T-pose clips on A-pose rigs differ by the arm angle, clips can face another way) and structural limb repair (SOMA names the thigh `LeftLeg`, Mixamo names the shin `LeftLeg`; a limb whose segments are not ancestors of the hand/foot in order is remapped by skeleton structure). Four follow-camera frames and a strip; `RETARGET-001` (bones driven, frames, fps, hips travel, alignment drift, limb repairs; FAIL without skin/animation/mapped bone, WARNING on unmapped key parts) and `RETARGET-VISUAL` `NOT_TESTED` until inspected. Bad `frames`/`bvh_scale` values are usage errors (exit 2) before any job starts.
- `image-edit`: `protect` mask input (always kept), `mask_falloff`, `mask_center`, `mask_feather`, `mask_edge` (`inside` keeps the feather inside the band), `mask_paste` (default on: pixels outside the mask are pasted back byte-exact). `EDIT-OUTSIDE` and `EDIT-PROTECT` are measured on the final picture, with the model's raw drift in the detail; the raw output is kept as `work/<name>-raw.png`.
- `probe` routes: BVH clips (joints, frames, fps, SOMA detection) to `motion-retarget`; video files to `video info`/`frames`/`loop`; skinned GLBs and `.blend` scenes to `motion-retarget`, `mesh-jiggle`, `mesh-lattice`; every picture to `image-edit`.
- `verify` smokes for `image-cutout`, `image-finish` and `image-lattice` (the lattice smoke runs in the full `verify`; `--quick` skips it to stay under a second).
- `capabilities` lists every shipped recipe family (image-edit, image-finish, image-lattice, mesh-lattice, mesh-jiggle, gimp-text/cutout, gimp-mcp server, motion-generate, motion-retarget) and marks rig deformation previews implemented.

### Fixed

- Child interpreters start clean: `util.child_env` removes variables (None), `isolate_python` drops PYTHONPATH/PYTHONHOME/VIRTUAL_ENV and friends. Kimodo runs `-I`, isolated, in its output folder; headless GIMP, gimp-mcp, ComfyUI and SwarmUI get a clean environment. A poisoned PYTHONPATH no longer breaks them (proven with a real Kimodo generation under a PYTHONPATH that shadows Pillow).
- Kimodo sees the Hugging Face token and weights the detector counted (`HF_TOKEN_PATH`, `HF_HUB_CACHE` when the motion hub holds no models); an incomplete text-encoder drop-in is no longer passed on. A failed `motion-setup` re-run removes the old ready marker first.
- `image-lattice`: the cage inverse is a damped Newton solve to 0.05 px (it was 3.3 px off at amount 50 and over 1,000 px at 150); clamped-end parameter fix; warp time on 1000×1300 went from 3.5–3.8 s to 2.1–3.0 s. `LATTICE-2D` reads alpha for cut-out sprites, passes only when every band moved the way the region asked, and reports the inverse residual.
- `mesh-jiggle`: one side detector for dedupe and per-side splitting (Daz pectoral pairs and `_L`/`_R` chest pairs no longer lose a side), VRM chest secondary bones recognised, chest chains limited to the chest secondary bones (a torso fallback no longer paints jiggle onto the neck and arms), and only deform vertex groups make room for the secondary (masks keep their values).
- Blender previews: EEVEE is found under `BLENDER_EEVEE` or `BLENDER_EEVEE_NEXT` (4.2–4.5); `mesh-lattice` and `mesh-jiggle` render on a temporary World, so the saved copy keeps the user's World untouched; a stroke-only (Grease Pencil) `.blend` gets a cage instead of "no mesh targets".
- GIMP, ComfyUI and SwarmUI join the kill-on-close job before they run (`proc.popen_in_job`); a slow GIMP reply is reported as a timeout naming `GIMP_MCP_TIMEOUT`, not "open GIMP".
- cmd.exe shim quotes `=`, `,` and `;` (`--port=8080` reached a `.bat` as two arguments).
- A set but dead `COMFYUI_URL` is an error naming the variable instead of a silent fall-back to local ports; the comfy interpreter lookup is cached per root (it started PowerShell on every image job).
- Owner-folder search: each root gets its own budget (later roots were never searched), nested roots are walked once, and one shallowest-first walk serves every provider lookup in a sweep.
- `audio-setup --json` / `motion-setup --json` put progress into the JSON document; stderr stays empty on success.
- `blenderskills.revision` ignores `GIT_DIR`/`GIT_WORK_TREE` from a hook. GLB repair writes with the Windows retry; GLB-011 knows the ratified 2026 extensions.
- `Install.ps1 -WithImages` installs Pillow and numpy into `.venv` itself (the venv borrowed system copies); `-Uninstall` removes only what this installer put in `.tools`.
- Video: `--boomerang` no longer plays frame 0 twice per loop (2N-2 frames); an fps of `0/0` is a clear error instead of a crash; `--crf` must be 1..51. Image conversion handles CMYK/YCbCr/LAB/HSV and resizes palette pictures with real resampling. Audio batch line names that differ only by case are duplicates (NTFS). FFmpeg calls in `assetforge audio`/`video` go through the job-object runner; one ffprobe lookup. `AUDIO-005` works without ffprobe (FFmpeg's duration) and is `NOT_TESTED` with neither. `TEX-NORMAL` fails maps that are not unit outward vectors (flat, greyscale, inverted).

### Changed

- **Timecode strip layout:** `video timecode` now stamps five blocks in fifths (black, white, coarse p, frac(16p), frac(256p)) so clips up to 18,000 frames decode exactly (the four-block strip misread frames past about 3,440); longer clips are refused. `video timecode-read` reads both layouts. A shader written for the four-block strip must switch to fifths — see `docs/VIDEO.md`.
- `motion-generate` points at `motion-retarget` instead of manual Blender retargeting.
- `video timecode-read` reports the strip `layout` (4 or 5, told apart by where black turns white) and still reads clips stamped by 0.10-0.17, last frame included; the stamp's FFmpeg pair runs in kill-on-close jobs.

## 0.17.0 — 2026-12-07

Masked prompt edits: `image-edit` can now confine the edit to a lattice band so the face stays pixel-identical while the chosen body region gets repainted harder.

### Added

- `image-edit` gains `mask_region=` (any lattice region name) and an optional `mask=` input: a feathered inpaint mask (white = edit here) is built from the region bands at source size, recorded as an artifact, and passed to comfy-forge's `-Mask`. Everything outside the mask is left alone, so masked edits can run creativity 0.5+ where the unmasked pass drifted identity. An explicit `mask=` input wins over `mask_region=`; the report names which mask was used.
- Proven on Windows 11 (2026-12-07): stubbed-backend tests (auto-mask built at source size, explicit mask wins, report fields) and `region_mask` unit checks; real SwarmUI run on a lattice-warped illustration with `mask_region=hourglass` @ creativity 0.5 (recorded in STATE).

## 0.16.0 — 2026-12-07

Prompt picture editing joins the recipe list: rework an existing picture by text instruction through comfy-forge's SwarmUI, at native size, with before/after evidence.

### Added

- Recipe `image-edit` (new step `comfykit.edit`): the source picture goes in as the img2img init image at its own size (`width`/`height` 0), `creativity=` trades fidelity for change (default 0.45), and the result, a before/after comparison and a report (backend, prompt, preset/model, seed, creativity, source size) are recorded under an `EDIT-VISUAL` gate. With today's shipped presets this is prompt-guided img2img restyle; install a true instruction-edit model in SwarmUI (Qwen-Image-Edit, FLUX Kontext — none installed at release) and pass it as `model=` for instruction editing through the same path. Chains naturally after `image-lattice` to repaint shading the warp stretched; creativity above ~0.3 can drift identity, which the comparison exists to catch.
- Proven on Windows 11 (2026-12-07): stubbed-backend recipe test (source size preserved, init image passed through, `IMAGE-EDIT` PASS / `EDIT-VISUAL` NOT_TESTED, prompt required) and a real run through a temporary SwarmUI on a lattice-warped illustration (1002×1300 kept, Anima preset @ creativity 0.35 — completed, with visible face/expression drift at that strength, recorded in the comparison).

## 0.15.0 — 2026-12-07

Baked secondary-motion bones and skeleton-anchored lattice bands: follow-through for chest, hair and skirts with no runtime addon, and band centres that follow the bones so presets survive VRoid/VRM proportions.

### Added

- Recipe `mesh-jiggle` (new step `blender.jiggle`): secondary bones under chest/hair/skirt drivers (found by bone-name patterns — VRM, Rigify DEF- and Daz names recognised — or named with `bones=`), driver-chain-weighted painting for chest (existing weights scaled down to compensate), inserted link bones for hair/skirt strands, and a spring simulation baked to rotation keys over the armature's animation (stiffness/damping/amplitude/gravity tuned). No addon is needed at runtime; the keys travel with the file and export with the GLB. Motion-strip previews and a `JIGGLE-VISUAL` check gated on inspection are recorded. Headless details that matter on real rigs: armatures outside the view layer (Daz exports) are linked in for the edit session only; non-UTF-8 bone names are skipped instead of crashing the match; drivers are chain roots (a matched bone whose parent is not itself matched — Rigify parents DEF-breast to a mechanism bone, so name-based root tests exclude every root).
- `mesh-lattice` gains `anchor=bones`: band centres (and their height offsets) come from the skeleton's own `hips`/`chest`/`upperLeg`… bones instead of assumed height fractions, so VRoid-huge-head proportions still land on the right anatomy. The report names the bone used; a missing candidate bone fails naming what was tried.
- Provider `blender-vrm-addon`: read-only detection of the saturday06 VRM Add-on for Blender (`io_scene_vrm`) in Blender's addon/extension folders, or `BLENDER_VRM_ADDON_DIR` as a decision. AssetForge never installs or enables it; detection says whether headless Blender here could import `.vrm` characters. Not present on the install machine at release.
- Proven on Windows 11 with Blender 5.3.0 (2026-12-07): synthetic animated rig through the CLI (secondary lag measured in evaluated vertices: mid-swing delta 0.28 on a 2-unit body, ~0 at driver extremes), a painted-weights/source-invariance check, and a bone-anchor run on a VRM-named synthetic rig. Real-character jiggle runs are recorded per job; visual feel stays gated on the motion-strip previews.

## 0.14.0 — 2026-12-07

Lattice character reshaping joins the recipe list: make a rigged 3D character or a flat picture wider or narrower in a named region (hips, thighs, chest, waist, belly and more) through the same cage semantics Blender itself uses, with before/after evidence instead of a promise.

### Added

- Recipe `mesh-lattice` (new step `blender.lattice`): a real Blender lattice cage over a `.blend` or GLB — visible armature-deformed meshes (body and clothing together) plus Grease Pencil stroke objects (`GREASE_PENCIL_LATTICE`) — with smooth gaussian region bands in height fractions, depth pushed mostly toward the front of the body. The Lattice modifier is inserted before each target's Armature modifier so the rig still poses the reshaped body, and the shaped copy is saved with the cage live and editable; the source is never modified. `export_glb=true` also writes the cage baked into a GLB. Front-ortho and three-quarter before/after renders, a comparison picture, and a JSON report (targets, skipped objects with reasons, measured band spread) are recorded; `LATTICE-VISUAL` stays `NOT_TESTED` until a person approves the comparison. Blender 5.x API facts are coded from live probes, not tutorials: `points_u/v/w`, `co_deform` writes, `KEY_*` interpolation enums, cage built from data (no `lattice_add` operator).
- Recipe `image-lattice` (new step `image.lattice`): the flat-picture form — a cubic B-spline control cage displaced by the same region bands (image fractions), the picture inverse-mapped through the cage and resampled per-pixel with Catmull-Rom bicubic (numpy, now in the optional `images` extra; a supersampled Pillow mesh warp is the no-numpy fallback). Pillow's mesh transform was measured first and rejected as the primary sampler: its per-quad affine steps comb hard ink edges on real art. Size and alpha are preserved (premultiplied); per-band subject extents are measured before/after (`LATTICE-2D`). Core hard dependencies stay zero.
- Shared band math in `assetforge/lattice.py` (one preset table for both recipes), `probe` routes (`image-lattice` for a subject on a plain background, `mesh-lattice` for a `.blend`), and the guide `docs/LATTICE.md` (how Blender lattice, Grease Pencil lattice and the raster equivalent each work, parameters, and stated limits: standing-figure fractions, hair/particle systems, stroke thickness).
- Proven on Windows 11 with Blender 5.3.0 (2026-12-07): synthetic rigged capsule + Grease Pencil fixture through the CLI (band RMS widening measured, lattice-before-armature order verified in the saved file, source bytes unchanged); a real 225 MB rigged character (Genesis 8 body, 26 targets, 425 widgets/hidden objects skipped, 0 failures) through the CLI with `region=thicc` (now `hourglass`) — hip-band RMS width 0.286 → 0.322 (+12.6%); and `image-lattice` on a 1002×1300 illustration — hip band subject extent 780 → 840 px, thighs 897 → 960 px. Visual appearance of each remains gated on the recorded comparison preview.
- `probe` and docs updated (`README.md`, `AGENTS.md`, `docs/RECIPES.md`, `docs/CAPABILITIES.md`, `DECISIONS.md`).

## 0.13.0 — 2026-12-06

Text-to-motion generation joins the recipe list, behind the same isolated-runtime pattern as audio. The runtime install is proven on Windows; a real generation waits on a text-encoder route (Hugging Face access to the gated Llama repo, or a local drop-in folder), which the provider reports as its own fact instead of failing inside a download.

### Added

- Provider `kimodo` and `assetforge motion-setup kimodo`: builds an isolated uv runtime (pinned Python 3.12, PyTorch 2.9.1 CUDA 12.8, Kimodo from the pinned git commit `e1c219c` — Kimodo is not on PyPI) under `~/.assetforge/motion`, smoke-tests it, and records the proof in a marker. Detected like the audio runtimes, plus a separate fact: a text-encoder route. Both public LLM2Vec adapters ship a config naming the gated `meta-llama/Meta-Llama-3-8B-Instruct` as base and transformers resolves it at load, so generation needs either HF access to that repo (token present or weights cached) or a complete local drop-in folder with both adapters pointed at a local copy of the Llama weights. `doctor` names whichever fact is missing.
- Recipe `motion-generate`: a text prompt becomes Kimodo-SOMA motion — NPZ (posed joints, rotations, foot contacts) and a SOMA-77 BVH — recorded as `motion-npz` / `motion-bvh` artifacts with a `MOTION-001` validation entry, under the shared one-GPU lock. The text encoder defaults to CPU (generation stays under 3 GB VRAM instead of ~17 GB). Only the two SOMA models under the NVIDIA Open Model License are offered; the SMPL-X (R&D licence) and G1 (robot) variants are not. Retargeting the BVH onto a character armature remains the documented Blender step.
- Proven on Windows 11 (2026-12-06): `motion-setup kimodo` installs 4.9 GB, torch 2.9.1+cu128 reports CUDA on an RTX 4080 SUPER, and the `kimodo_gen --help` smoke passes. A real generation then ran end to end through the recipe via the drop-in route (public adapters plus a local Llama copy filled from the unauthenticated `NousResearch/Meta-Llama-3-8B-Instruct` mirror snapshot): prompt "a person walks forward and sits down", 3 s, seed 7, exit 0 in 37 s — NPZ (90 frames × 77 joints, root travels 1.39 m, hip height 1.00→0.58 m) and BVH recorded with `MOTION-001` PASS. No Hugging Face account or gated-repo access was needed.

### Fixed

- `motion-setup` creates its pinned Python 3.12 with `UV_PYTHON_DOWNLOADS=automatic` for that step only: on a machine whose uv forbids managed downloads, venv creation failed before anything installed (found by the first real install run here).

## 0.12.4 — 2026-12-06

Two more AI-live-Blender routes are installed, detected, and wired for fresh chats — and eight lookalikes were tested and turned away with reasons. No recipe changed.

### Added

- Provider `blender-lab-mcp`: the official Blender Foundation Lab MCP server (addon 1.0.3, GPL-3.0-or-later). Detected read-only from the installed extension manifest plus the server executable (`BLENDER_LAB_MCP_SERVER`, else `.tools/blender-lab-mcp/venv`; deliberately no `PATH` lookup, because mcp-for-blender also installs a `blender-mcp` command). Its distinction is documentation grounding: `search_api_docs` / `search_manual_docs` search the Blender Python API reference and manual bundled with the server. Measured on Blender 5.3.0: 26 tools, 22,076 compact schema bytes; live `execute_blender_code`, scene summary and docs-search calls returned real data. The addon shares localhost socket 9876 with `blender-mcp`, so only one of the two addons serves at a time (or move the Lab addon's port and set `BLENDER_MCP_PORT`).
- Provider `dcc-mcp-blender`: DCC-MCP Blender 0.2.30 (MIT source), typed Blender tools plus 51 bundled skills behind progressive loading. Detected from the extension manifest or the headless venv (`DCC_MCP_BLENDER_VENV`, else `.tools/dcc-mcp-venv`). Through its gateway at `127.0.0.1:9765/mcp` the surface is four tools (`search`, `describe`, `load_skill`, `call`) with `<dcc>.<instance>.<tool>` slugs; upstream's unit suite passed 2,634 tests here, and both the headless bootstrap and the GUI extension routes returned real scene data on Blender 5.3.0.
- On the install machine both are ready for a fresh chat: extensions enabled in the real Blender profile, server/headless venvs under `.tools/`, registrations in the Hermes `code` profile (`blender-lab`, `dcc-mcp-blender`), and toolbox parked entries. AssetForge still never launches or calls either server; detection proves files, and the docs state exactly what each live proof did and did not cover.

### Docs

- `docs/PROVIDERS.md`: install, wiring (Hermes, Codex, Claude Code, toolbox, MCPB), port and gateway protocol notes, measured evidence and evidence limits for both providers.
- `docs/UPSTREAM-EVALUATIONS.md`: the 2026-12-06 Blender-AI sweep — Blender Lab MCP and dcc-mcp-blender integrated; blender-mcp-ultra rejected (socket collision with both integrated addons, licence mismatch between repo and addon manifest, single author with CI frozen), PatrykIti's discontinued server, the stale BlenderLM / LLM-Blender-Agent, a copilot addon whose download link is still a placeholder, BlenderLore (a dataset, not a control tool), the paid Scenario MCP, AssetFurnace (an image-to-3D pipeline for comfy-forge to judge, not a Blender-control tool), and TRELLIS.2 (needs ≥24 GB VRAM; this machine has 16 GB). Same-day recheck: `mcp-for-blender` is still latest at the pinned 2.5.0 and the blender-skills clone is level with upstream.
- `docs/UABS-INTEGRATION.md`: the companion-registry verification commands now match the tool that exists (`--verify`, `--json`, `--print-doctor`); the `validate`/`status` spellings it carried were already gone.
- `DECISIONS.md`, `ROADMAP.md`, `AGENTS.md`: live-editor MCPs join the detected-never-called rule; the two new environment variables are named where the others are.

## 0.12.3 — 2026-12-05

Blender MCP vertex-edit guidance: the reported safe-mode write-back trap is measured, corrected, and written where an agent using the live editor will read it.

### Docs

- `docs/PROVIDERS.md` (Blender MCP): measured on Blender 5.3.0 through the addon's own `exec` path with safe mode on. Safe mode is not the trap — its validator passes mesh, BMesh and `foreach_set` edits and `mode_set` alike. The silent no-ops are Edit mode (vertex edits read back changed in the same call, then revert when the mode flushes to the mesh) and copies (an evaluated depsgraph mesh or `obj.to_mesh()` result never writes to the original datablock). In Object mode `vert.co` returns a fresh Vector proxy whose mutations write through, so the earlier "vert.co is a copy" diagnosis is wrong there; assign-back remains the portable habit for detached Vectors. The safe sequence is: Object mode first, edit the original `obj.data`, assign `v.co` back, then re-read the original after any mode change.
- The `blender-mcp` provider's `use` text (shown by `doctor`/`providers`) carries the same warning in one sentence.
- `docs/GAME-READY.md` (rigged characters): transplanted parts carry the donor's hidden per-vertex data (COL0 vertex colours driving outline width, AO and masks; extra UV sets) and donor ink lines in the albedo. Set the grafted vertices' hidden channels to the target region's dominant values, top-hat-clean the grafted region minus fine-detail zones, and judge the seam on a flat albedo-only render. Folds the 2026-12-04 kitbash lesson, measured on grafted feet and hands whose outline and pen strokes showed only there.

## 0.12.2 — 2026-12-05

Everything is back to level with upstream, and the candidate sweep is recorded: editorial video now has its own forge instead of bloating this one.

### Updated

- blender-skills checkout moved from v1.4.0 (`e21818b`) to v1.4.2 (`9e2c3aa`): 1.4.1 adds WSL2/Windows-Blender autodetect in the runner and 1.4.2 fixes the installer and batch processing. The command lines AssetForge passes are unchanged; its real-Blender runner tests pass against 1.4.2. `providers` reports 1.4.2 from the checkout's own version files.
- gimp-mcp plug-in updated from 0.8.0 to 0.9.0 (`uvx gimp-mcp-plugin@latest install-plugin`): 0.8.1 keeps transparency on PNG/WebP/TIFF exports instead of flattening them, and 0.9.0 makes every MCP tool report a plug-in/server version mismatch. AssetForge's own plug-in protocol calls are unchanged; `providers` reports plug-in 0.9.0.

### Docs

- `docs/UPSTREAM-EVALUATIONS.md`: 2026-12-05 candidate sweep (Rapier, pmndrs/postprocessing, transformers.js, meshoptimizer, Vite, Playwright, and the ten-item editorial-video list) plus a same-day provider recheck (glTF-Transform 4.5.1 and the Khronos validator are still the latest; img2threejs and teardown checkouts are level with upstream; meshoptimizer's npm 1.3.0 is not forced over the 1.2.0 glTF-Transform pins). No new dependency enters AssetForge: meshoptimizer, Playwright and Whisper were already integrated through glTF-Transform, teardown and the audio runtimes, and the editorial tools moved to the sibling Video-Forge.
- `DECISIONS.md`, `docs/VIDEO.md` and `ROADMAP.md` record the boundary: AssetForge keeps asset-video (loops, retimes, timecode, frames); Video-Forge finishes clips for viewers.

## 0.12.1 — 2026-12-05

Blender MCP is synced with the bundle's pin and reported like every other provider.

### New

- Provider `blender-mcp`: `providers` and `doctor` report the pinned live-editor server (`uvx mcp-for-blender@2.5.0`, the same pin the Ultimate AI Starter Bundle catalog carries), whether `uvx` exists, and the installed Blender addon's version and protocol, parsed read-only. Available requires the addon at protocol 18 or newer; a missing or outdated addon is a WARNING that names the pinned `install-addon` refresh, which keeps a `.bak`. `blender_mcp` and `mcp-for-blender` are accepted as aliases. Detection never downloads, installs or launches the server, and no recipe uses it: the verified Blender path stays headless.
- The bundle's 2.5.0 adoption measured live on 2026-12-05 (safe mode on, telemetry off): 12 tools including the new `generate_image` and `generate_video`, which run only when asked and spend the owner's own Premium/fal credits. AssetForge never calls them.

### Docs

- `docs/PROVIDERS.md` gains a Blender MCP section (pin, GPL-3.0-or-later licence change from MIT in 2.4.0, addon refresh, the executable-starts versus addon-connected distinction); `docs/CAPABILITIES.md`, `docs/THIRD-PARTY-NOTICES.md`, `docs/UPSTREAM-EVALUATIONS.md` and `ROADMAP.md` name the same pin.

## 0.12.0 — 2026-12-04

### New

- `.dds` is accepted as an input picture by `probe`, `image-prep` and the texture recipes. Pillow decodes it and ignores the header flags, so game textures that Blender and ImageMagick refuse (DX10/BC7 files without `DDSD_CAPS`/`DDSD_PIXELFORMAT`) still read. The source file is never changed.

### Docs

- `docs/GAME-READY.md`: rigged characters from game files (placing skinned vertices with the game's skinning formula, skinning rigid armour to its attach bone, proportions on fixed-length skeletons, an export gate that re-imports the file and poses a bone) and reviewing shape edits in the idle pose and in profile.
- `docs/TEXTURES-SPRITES.md`: DDS input, Blender's `image.save(filepath=...)` writing to the source file, and solving a model-space normal map's channel order before baking to tangent space.

## 0.11.2 — 2026-12-04

### Docs

- `docs/TEXTURES-SPRITES.md` explains how to get animation frames from `sprite-generate` without ControlNet: pass a flat mannequin pose sheet as `init` at `creativity=0.7` with the character in the prompt and a fixed seed. A tiled copy of the finished design as `init` keeps the design but never changes the pose.

## 0.11.1 — 2026-12-03

### Fixed

- The pinned Node tools no longer install packages with known advisories. glTF-Transform's command parser pulled in `glob` 10 with `minimatch` 9 and `cross-spawn` 7.0.6; `node-tools/package.json` now overrides `glob` to 15, which brings `minimatch` 11.0.10 and drops `cross-spawn`. `npm audit` reports 0. Run `Install.ps1 -WithNodeTools` again to pick it up. Node.js 20 or newer is needed for the Node tools.
- The release archive is byte-identical wherever it is built: `scripts/build_release.py` runs git in UTC, so zip entry times no longer follow the builder's time zone.

## 0.11.0 — 2026-12-03

A full audit of the tool: wrong results and silent failures fixed, the JSON and exit-code contract made true on every command, faster start and detection, and a release that can be verified. Needs Python 3.11 or newer.

### New

- `assetforge verify [--quick]`: every self-check in one command, ending with a `failures` list (check, file, cause). It checks the packaged data and recipe tables, dry-runs every recipe, runs real image and GLB recipes end to end in a temporary project, and (without `--quick`) probes each provider, the official glTF validator and FFmpeg. Quick mode takes under a second.
- `--json` on every command (`gimp-mcp` excepted: it is a stdio server). A command that cannot do its job prints one `{"error": {"message", "code", "kind", "hint"}}` object on stdout as well as the plain line on stderr; `run --json` adds the job record. Report commands (`doctor`, `verify`, `validate`, `export`, `probe`, `engine-check`) keep printing their report with its FAIL status. An unexpected error is exit 6 with one line (`ASSETFORGE_DEBUG=1` shows the traceback).
- `doctor` groups its checks by cause (`toolchain`, `payload`, `project`, `providers`) and gives a `fix` for each one that is not PASS. `capabilities --json` lists the commands, generated from the parser.
- `recipes show ID`; a wrong recipe or parameter name gets a suggestion and the valid names.
- `Install.ps1 -WithNodeTools` (pinned glTF-Transform and Khronos validator through `npm ci`), `-Rollback` and `-Uninstall`. `Update.ps1` now updates a release-zip install too, checking the download's SHA-256.
- Releases are built from the tag by a workflow: the archive is built twice and must match, and ships with `SHA256SUMS`, `MANIFEST.json`, `RECEIPT.json` and a build provenance attestation. `SECURITY.md` says how to verify a download and report a vulnerability.

### Changed behaviour

- **Exit codes.** A validation or budget failure inside a run is exit 5 (was 6). A run that succeeds but whose asset holds a FAIL check (a batch that lost an item) is also 5; the job stays SUCCEEDED and the JSON is printed. `doctor` failure is 5 (was 1).
- **A failed run cannot be exported.** Its checks are kept on the asset, and `validate` reports `ASSET-003` FAIL for an asset that is not COMPLETE. Before, a failed job's output validated PASS and exported.
- **Inputs are checked first.** An `--input` name the recipe does not declare, a file of the wrong kind, a parameter out of range (`mesh-gameready` `tris`, `teardown-film` `size`, `fps`, `to`, `stills`, `video --crop`, `--duration`) or a missing required provider stops the run before an asset or job is created (exit 2, or 4 for the provider). A GLB that cannot be read is a `GLB-001` FAIL (exit 5), not a run failure.
- **A set `BLENDER_EXE`, `FFMPEG_EXE`, `GODOT_EXE`, `MAGICK_EXE` or `GIMP_EXE` is a decision.** If it points at a missing or wrong file the provider is unavailable and says why; another install is no longer used silently. Godot must report version 4.
- **`.ogg` from `assetforge audio` is Vorbis** (what Godot and Minecraft read); `.opus` is Opus. Export to godot or minecraft fails an `.ogg` that is not Vorbis (`AUDIO-CODEC`).
- **Every GPU generator queues on one lock.** comfy-forge images, music and image-to-3D now take the same lock as the audio workers, around backend start and the job, so two runs cannot start two backends on one GPU.
- Photos are turned upright from their EXIF orientation. Odd-sized video loses its last row or column so H.264 can encode it. `video frames` clears old `frame_*.png` in the target folder. `export --dry-run` writes nothing. `export` reuses a validation whose files have not changed.
- Python 3.10 (end of life) is no longer supported.

### Fixed

- Wrong results: 16-bit and float images were clipped to white in ORM packs, PBR maps, JPEG output and thumbnails; `image-finish` dropped palette transparency; `mesh-gameready` failed on instanced meshes and hid Blender's error behind "no GLB was written"; `validate` judged the copied source mesh as well as the deliverable (now `ASSET-004`, informational).
- Hangs and leaks: a timeout now ends the whole process tree (a 2 s timeout used to take 10 to 30 s and leave the grandchild running); `video timecode` hung forever when the encoder failed; temporary SwarmUI/ComfyUI, audio workers and other child processes end with AssetForge; the sound-effect model is freed before CLAP loads.
- Hostile files: a GLB with a huge count, deep nesting or a negative stride crashed `validate` and `probe`; negative offsets and indices passed `GLB-005`; an image URI could make `validate` open a network path or a file outside the model's folder (now `GLB-012` FAIL, nothing opened).
- Windows: an argument containing `&`, `|`, `^` or `%` reached a `.cmd` tool as a separate command or an expanded variable; saving a job or asset failed whenever another process was reading the file; two runs started together could claim the same asset folder.
- Detection: an empty or UTF-16 VERSION or SKILL.md crashed every command; a tool that is installed but broken said "not on PATH"; `.dae` was offered for conversion on a Blender with no Collada importer.
- GIMP: an image opened by the user during a job could be edited and closed in place of the job's own; reply size is bounded.
- Audio: a Whisper or CLAP check that could not load offline is retried online once instead of silently becoming NOT_TESTED; `audio-setup --link` re-checks a file before replacing it; a missing ffprobe or failed FFmpeg in loop building says so.
- Installer: `Update.ps1` dropped Pillow; the installer accepted a Pillow older than the recipes need and could not find Python through the `py` launcher; the POSIX launcher was not executable.
- Schemas rejected AssetForge's own audio export and validation records. A broken project recipe blocked every recipe. A bad project file in a parent folder broke commands that need no project.

### Faster

| | 0.10.0 | 0.11.0 |
|---|---|---|
| import of the CLI | 195 ms | 30 ms |
| `providers.detect()` | 1.32 s | 0.30 s |
| one tool lookup (`audio`, `video`, `engine-check`) | 1.32 s | 0.055 s |
| `assetforge audio info` | 1.59 s | 0.28 s |
| looking for a running ComfyUI/SwarmUI | 28 s | 0.26 s |
| `validate` on a 6 M-index GLB | 0.83 s | 0.04 s |
| `audio trim`, 10-minute clip | 15.3 s, 1.3 GiB | 1.9 s, 60 MiB |

Manifests are written once per step instead of once per file.

## 0.10.0 — 2026-12-03

Video and audio clip editing, an image finishing pass, and voice batches that fail when no line is spoken.

- New `assetforge video` (FFmpeg, no project needed, one JSON object out): `info` (with `--count-frames` for an exact count), `edit` (cut, crop, scale, speed, reverse, boomerang, frame rate), `loop` (seamless crossfade of the tail into the head), `retime` (exact length and frame count, motion-interpolated, a looped source read twice so the last frames blend back), `timecode` / `timecode-read` (a four-block strip in the bottom 24 rows: black and white references, coarse and fine phase; decoding normalises by the references so the colour range does not matter), and `frames` (evenly spaced PNGs for atlases).
- Output is H.264 yuv420p mp4 with faststart; `info` reports `media_foundation_safe`.
- Capability `video-edit`; docs `docs/VIDEO.md`.
- New `assetforge audio` (FFmpeg, no project needed): `info`, `trim` (start just before the transient), `loop` (equal-power crossfade of the tail into the head), `muffle` (sand, wall, underwater presets), `fade`. Capability `audio-edit`.
- New recipe `image-finish`: one unsharp mask and tone curve over a picture made from mixed sources; alpha kept. `docs/IMAGE-FINISHING.md` gives the same pass in GIMP and repair techniques.
- A voice batch in which every line fails its transcript check now fails the job (it reported success while a model produced drones). Each finished item carries `usable` in `audio.json`, and AUDIO-ASR names a phrase heard over and over as a take with no speech.

## 0.9.8 — 2026-12-03

gimp-mcp's tools reach every AI chat with GIMP running headless.

- New `assetforge gimp-mcp`: run it as the gimp-mcp MCP server. It runs gimp-mcp's own server on stdio, with all of its tools, and puts a GIMP behind it. A GIMP already serving is used and left open. Otherwise a headless GIMP is started (console build, no window, no dialog) and lives exactly as long as the server. `--root` or `GIMP_MCP_ROOT` selects a checkout; without one, the published package at the installed plug-in's version is used. A version mismatch between checkout and plug-in is reported.
- A headless GIMP that AssetForge starts, for a recipe or for the MCP server, sits in a Windows job object, so it and its plug-in processes end even when AssetForge itself is killed or a chat closes. Before, killing GIMP alone left the plug-in process holding the port.
- The `gimp` provider names the launcher in `mcp`.

## 0.9.7 — 2026-12-03

GIMP recipes no longer need GIMP open, gimp-mcp 0.8.0 is verified, and the companion tools are rechecked against upstream.

- `gimp-cutout` and `gimp-text` start GIMP themselves when its server is not running. They run `gimp-console` headless with `--no-interface`, so no window opens and no dialog waits for an answer. The plug-in starts its server non-interactively, so autostart does not need to be on. When the job ends, failed or not, that GIMP and its plug-in processes are ended. A GIMP already open with its server running is used and left open. `ASSETFORGE_GIMP_AUTOSTART=0` turns this off, and `GIMP_MCP_START_TIMEOUT` (default 120 s) bounds the start. The live GIMP test uses the same path, so it runs without anyone opening GIMP.
- `providers` and `doctor` report the installed gimp-mcp plug-in's version (`details.plugin_version`), read from the plug-in file's `PLUGIN_VERSION` without importing it. Plug-ins older than that constant report `null`.
- `gimp-cutout` and `gimp-text` ran again against the gimp-mcp 0.8.0 plug-in in GIMP 3.2.6, with the exported pixels checked. Every command AssetForge sends is unchanged in 0.8.0.
- `docs/UPSTREAM-EVALUATIONS.md` has a 2026-12-03 recheck. blender-skills v1.4.0 and img2threejs v2.0.1 are level with upstream. gimp-mcp 0.7.0 and 0.8.0 add live filters and MCP SDK 2.x. awesome-gamedev-agent-skills main and awesome-opus5-5-videos are documented companions. Fyrox MCP Free, a live editor bridge, is documented and not integrated.

## 0.9.6 — 2026-12-01

Audio runtimes share one copy of PyTorch for certain, and a cached model is never downloaded again.

- `audio-setup` runs uv with `UV_LINK_MODE=hardlink`. When uv's cache is on another volume than the audio home, which would make uv copy every wheel, setup gives uv a cache inside the audio home. After setup, any runtime files that are still separate identical copies are hardlinked.
- `audio-setup --link`: byte-identical files of 64 KB or more in the runtimes and the model cache become hardlinks to one copy, in place, with no reinstall and no download. On the reference machine, the Qwen3-TTS VoiceDesign and Base snapshots share a 651 MB speech tokenizer. A second MOSS-SoundEffect snapshot, fetched because upstream edited its README, is 10.5 GB of identical weights.
- `audio-setup --list` shows the size on disk next to the total that counts each hardlink again. The runtimes were already hardlinked by uv on that machine: 14.4 GB listed, 5.5 GB on disk.
- Audio jobs whose models are all cached run with `HF_HUB_OFFLINE=1` and use the cached revision. Before, every load asked the hub for `main`, and a moved `main` meant a full new snapshot. A file the cache lacks is fetched by one online retry, and `HF_HUB_OFFLINE` set by the user is respected. Qwen3-TTS loads from its local snapshot folder offline, because `qwen_tts` queries the Hub API for a repository id even with offline mode set.

## 0.9.5 — 2026-12-01

blender-skills 1.3.5 and 1.4.0.

- blender-skills 1.3.5 makes its headless runner undo Git Bash path conversion whenever `MSYSTEM` is set. AssetForge calls the runner with a native argument list, which Git Bash never converted, so when AssetForge itself was started from Git Bash an argument beginning with `/` reached Blender with an extra slash (`/Root` became `//Root`, checked with real Blender). AssetForge now clears `MSYSTEM` for that call.
- Tested against blender-skills 1.4.0 (`main`) and 1.3.5 (latest tag); `docs/PROVIDERS.md` names the new npm installer.

## 0.9.4 — 2026-12-01

img2threejs 2.x: a spec its quality gate refuses now says why, and `doctor` finds the current install and the stale skill folders beside it.

- `img2threejs-codegen`: img2threejs 2.x refuses an ObjectSculptSpec that fails its strict-quality gate. The job used to fail with the cut-off tail of a JSON dump; it now names the number of problems, the first three, upstream's next action, and the BLOCKED report it keeps in the asset's `work` folder.
- `img2threejs-codegen` takes `pass` (a build pass id such as `blockout-pass`); empty generates the spec's current unlocked pass. The generator is asked which flags it declares, so an older img2threejs is called without the ones it lacks and `pass` is refused there with a message.
- Detection takes the newest valid img2threejs among the agent-host skill folders and the releases `npx img2threejs install` keeps under `~/.img2threejs/releases`, instead of the first folder in a fixed order.
- A pointer skill (a `SKILL.md` without the tool) older than the installed img2threejs, in any agent host's skill folder, is a `doctor` WARNING `img2threejs-notice` with its path: an agent that loads it reads old instructions. `providers --json` lists every pointer under `details.pointers`.

## 0.9.3 — 2026-11-30

`mesh-gameready` no longer tears a UV-seamed mesh into shards when it collapses it.

Fixes:

- A textured GLB whose vertices are split along UV seams (every glTF import) collapsed into a surface with open edges — 460 in the reproduction, 9,186 in the field report — because the collapse moved each side of a seam independently and the cracks rendered as shattered shards. The recipe now welds coincident vertices (1e-4, the distance the source is closed at) before the collapse. Blender keeps UVs per loop, so every loop keeps its own UV and the seam stays while the crack does not. The reproduction's output went from 460 open edges to 0; the new test `test_collapse_keeps_a_uv_seamed_mesh_closed` fails without the weld and passes with it. Field report cleared.

## 0.9.2 — 2026-11-29

GIMP 3 through the gimp-mcp plug-in: the two edits Pillow does not do well, text with real fonts and a fuzzy-select cut-out.

New recipes:

- `gimp-cutout`: a subject on a flat background is cut out with GIMP's contiguous (fuzzy) select — the colour is sampled along the border, selected inwards, grown and feathered, then cleared. Unlike `image-cutout`, which flood-fills in Pillow, the selection runs in GIMP's engine; the source size is kept (no trim) and the result is a PNG with alpha.
- `gimp-text`: a text layer in any installed font, size, colour and position, optionally with a drop shadow, exported as PNG.

Provider:

- `gimp` (GIMP 3.2 or newer with the gimp-mcp plug-in): detection reads `gimp-console-<version>.exe --version`, finds the plug-in in the newest `%APPDATA%\GIMP\3.x` folder, and reports the port and whether the server is listening. AssetForge talks to the plug-in's local JSON protocol directly, so no MCP client is needed.
- A closed GIMP is reported with the command that starts the server (Tools > MCP > Start MCP Server, or the autostart setting); a missing plug-in names `uvx gimp-mcp-plugin@latest install-plugin`. The recipes exit with code `4` when GIMP or the plug-in is absent.
- New checks `GIMP-CUT`, `GIMP-CUT-VISUAL`, `GIMP-TEXT`, `GIMP-TEXT-VISUAL`; the visual ones stay `NOT_TESTED` until someone looks.

Verified: both recipes ran through the CLI against GIMP 3.2.6 and gimp-mcp 0.6.0 on Windows; the exported PNGs were inspected from the pixels (transparent corners, opaque subject, rendered text) and looked at.

## 0.9.1 — 2026-11-25

Two field reports from long sound batches, plus a new README.

Fixes:

- Lines with the same text in one `audio-voice` or `audio-sfx` run came out identical: every line seeded take k with the same number, so four variants of one prompt were four copies (correlation 1.000) and every check passed them. A line that repeats an earlier line's text is now shifted to its own seeds. Runs without repeated text keep their seeds and therefore their audio.
- Two audio jobs started at once (two projects, two sessions) shared the GPU with no coordination: two MOSS workers filled a 16 GB card and stalled, and a third job ran a live batch out of memory. Audio workers now queue on an operating-system file lock in the audio home (`gpu.lock`, released when the holder exits or dies). A waiting job prints `waiting for the GPU` and waits up to `ASSETFORGE_AUDIO_GPU_WAIT` seconds (default four hours; `0` fails at once with `GPU busy`). The lock orders AssetForge's own audio workers only, not ComfyUI or other programs. Tested with stub workers (two concurrent runs never overlap); not exercised on a live GPU contention.
- A batch that died part-way left `result.json` with no items, so its saved takes looked lost. The worker now records each take as it is written, and the error names how many takes were saved, where, and the `audio-process` command that finishes them.

Also:

- README rewritten around real runs: a doctor and probe shot, the showcase sword through `mesh-gameready` and `sprite-render`, and the images that run produced. The capability table, provider table, Blender and comfy-forge workflows, recipe list and security boundaries moved to `docs/CAPABILITIES.md` unchanged.
- The README called the showcase sword low-poly and a reference for Roblox-style games; as shipped it is 21,856 triangles, over the 20,000 game cap and over the Roblox budget. It now says so, and that `mesh-gameready` brings it to 16,951 triangles, after which it fits every budget.
- `AGENTS.md` listed the export targets without `minecraft`.
- CI runs with a read-only token (code scanning: missing workflow permissions).

## 0.9.0 — 2026-11-17

Textures, sprites and image-to-3D for an agent that can only write text and code. Eleven new recipes; every one of them is a single command.

New recipes:

- `texture-generate`: a prompt becomes a tileable PBR material. comfy-forge renders the surface, the picture is made to repeat, the seam is measured, and base colour, normal, height, roughness, occlusion, metallic, the packed ORM texture and `material.json` are written.
- `texture-tileable`: any picture is made to repeat without a seam. Each edge is folded over the opposite one: broad tones fade across the fold, and detail switches along the line where the two sides differ least, so bricks and planks do not ghost. `TEX-SEAM` measures the wrap-around edge against the inside of the picture; a picture that already tiles is kept as it is. A 2x2 tiled preview is written.
- `texture-pbr`: a colour map becomes a map set. The normal map is `opengl` (glTF, Godot, Blender, Unity) or `directx` (Unreal, the Bethesda engines); `tileable=auto` wraps the maps when the picture tiles. The maps are estimates from brightness and are recorded as such (`TEX-DERIVED` stays `NOT_TESTED`).
- `image-cutout`: a subject on a plain background becomes a sprite with real transparency. The background colour is read off the border and removed from the border inwards, so the same colour inside the subject stays. Edge pixels get their coverage as alpha and lose the background's tint; transparent pixels take the subject's edge colour so a filtered texture does not show a rim. The result is trimmed and its anchor recorded.
- `sprite-generate`: a prompt becomes a cut-out sprite (comfy-forge render, then `image-cutout`).
- `pixel-art`: a picture is scaled down onto a palette (`pico8`, `db16`, `sweetie16`, `cga`, `gameboy`, `1bit`, a `.hex`/`.gpl`/image palette file, or colours picked from the picture), with on-or-off alpha and an enlarged preview.
- `sprite-slice`: a sheet is cut into frames, by grid or by finding each separate island of pixels.
- `sprite-render`: Blender renders a GLB as sprites: 1, 4, 8 or 16 facings at a fixed camera pitch (30 for 2:1 isometric), every animation in the file or the ones named, all frames at one scale. It writes the frames, one sheet and a JSON with each frame's rectangle and anchor. The facings turn about the model's origin when the model stands on it. Engines: `workbench` (shaded), `flat` (base colour only), `eevee` (lit).
- `comfy-3d`: one picture becomes a game-ready GLB: comfy-forge's image-to-3D (its `TOOLS/model3d.py`, comfy-forge 0.11.0 or later), then the same collapse and validation as `mesh-gameready`. The sculpt is kept as the source mesh.

comfy-forge images:

- `comfy-generate` (and the two recipes built on it) no longer needs SwarmUI started by hand. A running SwarmUI is used as it is; when none answers, comfy-forge's SwarmUI is started without a browser on a free port for the job and stopped afterwards (`backend=auto`; `running` never starts one, `start` always does).
- `steps` and `cfg` are passed through. `seed=-1` picks a seed and records it, so every render can be repeated.
- `negative`, `lora`, `transparent`, `upscale`, `seamless` and image to image (`--input init=<picture>` with `creativity`) are passed to a comfy-forge that has them. The installed script is asked which options it declares; an older one is refused with that message before anything renders.
- Generated files are named after `name`, or the first words of the prompt, instead of SwarmUI's prompt-and-model file name.
- Messages say comfy-forge, not comfy-kit.

Fixes:

- `mesh-gameready` output passes the official validator on meshes whose collapse leaves a triangle without UV area. Blender wrote a zero-length tangent there and `GLB-014` failed the run (found on a Pixal3D mesh). Normals and tangents that are not unit length are rewritten in the exported file and the step says how many.
- `export` ships the records an engine needs beside a picture: `atlas.json` was left out of every atlas export, so a packed atlas arrived without its frame rectangles. Sheets, cut-outs, pixel sprites and materials ship theirs too (artifact role `data`), and `validate` checks that each record is readable and names a picture the asset holds (`DATA-001`).
- A second `export` of a mesh or texture asset no longer leaves the first export's files in the folder beside a record that does not list them.
- `export` refuses two pictures with the same file name instead of letting one overwrite the other.
- `image-prep`: a negative `width` or `height`, a size above 16384 px or a `quality` outside 1-100 is an error, not a Pillow traceback or a multi-gigabyte allocation; a one-sided resize never rounds the other side to zero.
- `sprite-atlas` takes up to 256 frames (was 64); the 8192 px side limit still holds.
- `run --input name=path` with a path that does not exist says which input and which path, and exits 2. It used to report the input as not given at all, and a missing input exited 6 (run failure) instead of 2 (usage).

Also:

- `image-prep --set format=dds` writes DXT1 or DXT5 with mipmaps through ImageMagick, which now has a job; `format=tga` writes RLE TGA.
- `probe` routes pictures: a subject on a plain background to `image-cutout` and `comfy-3d`, a surface to `texture-tileable` and `texture-pbr` (with its measured seam), a cut-out sprite to `pixel-art` and `sprite-slice`; a GLB is offered `sprite-render`.
- Provider detection reads glTF-Transform's version from its package instead of starting Node: every command is about 0.7 s faster.
- Pillow 10.3 or later is needed for the new image recipes.

## 0.8.2 — 2026-11-16

One bad take no longer fails a whole batch of generated sounds.

- `audio-voice`, `audio-sfx` and `audio-music`: when the chosen take cannot be finished (silent after trimming, or refused by FFmpeg), the next-best take of that item is finished instead and `AUDIO-TAKE` `WARNING` names it, with that take's own CLAP or transcript evidence. An item with no finishable take gets `AUDIO-FINISH` `FAIL` and the rest of the batch is still finished; the run fails only when nothing could be finished. A single unfinishable take used to fail the whole asset after the generation had run, keeping one output.
- A take whose loudest sample is under -40 dBFS is never chosen while another take of the item has sound (speech, sfx and voice-design auditions). Prompts such as "a quiet sigh" made MOSS write near-silent takes that still won on CLAP score.
- `audio-process --input source=<asset>/outputs/audio-generation.json` (or `music-generation.json`) finishes the takes already made again, with their evidence, without running a model.
- The audio worker's timeout, when left at its 3600 s default, grows to 120 s per take, so a long prompt list is not killed at the hour mark. A timeout you set is kept.
- A JSON prompt list entry with `"prompt"` instead of `"text"` is read; an entry with neither, or a non-string value, is an error. Such entries used to be dropped without a word.
- An FFmpeg failure that prints nothing now names its exit code instead of ending the message with an empty reason; a take trimmed to nothing is reported as silent.

## 0.8.1 — 2026-11-15

Audit release: wrong results and silent failures fixed, nothing removed.

- `blender-qa` checks every mesh when `object` is empty, as documented. It used to look for `SM_Crate` (the pipeline's crate) in any `.blend` and fail with "objects not found". `object` also takes several names.
- `validate` and `export` keep the evidence only the run can make (`BLENDER-QA*`, `TEARDOWN-*`, `AUDIO-ASR/CLAP/LENGTH/LOOP/LYRICS/LISTEN`). They used to drop most of it, so an asset with a pending visual review or a song that ended early read as a plain `PASS`. Checks recomputed from the files (`GLB-*`, `IMG-*`, `AUDIO-001`–`006`, `PAGE-001`, `VIDEO-001`) are replaced, not duplicated.
- The structural GLB validator reports `GLB-001 FAIL` for JSON that parses but is not shaped like glTF, instead of crashing with a Python traceback (`validate`, `probe`, `glb-inspect`).
- Percent-encoded external image URIs (`my%20tex.png`) resolve; `GLB-012` no longer fails them.
- Triangle strips and fans are counted (n − 2 triangles). They counted as 0, so a strip mesh passed every triangle budget.
- A boolean `--set` value that is not `true/false/yes/no/on/off/1/0` is a usage error. `loop=ture` used to mean `false` silently.
- `--dry-run` lists the providers of every step: teardown recipes listed none, and the Khronos validator, Pillow and CLAP were missing.
- `audio-music --set url=...` uses only that ComfyUI. A dead explicit URL is an error (exit 4) instead of quietly sending the job to another server on a default port.
- A global npm `gltf-transform.cmd` on Windows is detected; it was reported as not installed.
- `true_peak=0` is honoured by `validate` instead of being read as unset.
- Ctrl+C during a run ends the job `CANCELLED` (the reserved state) instead of leaving it `RUNNING`.
- `status --last` returns the job started last even when several start within one second (`created_ns` in the job record, strictly increasing even where the system clock ticks in 15 ms steps).
- `inspect` and `status` refuse an id that is a path (`../x`, an absolute path) instead of reading outside the project.
- Providers are detected once per command or recipe run instead of on every lookup (about 1.3 s each); a `glb-inspect` run went from about 4 s to about 1.6 s.
- `probe` on a folder stops reading at its 5,000-file cap instead of listing and sorting the whole tree first.
- `Install.ps1` points the activate scripts and `pyvenv.cfg` at `.venv`, not the `.venv.new` staging folder, and no longer leaves a `pip.exe` that names a deleted path.
- `Update.ps1` stops on uncommitted changes, as its header always said.
- Removed unused helpers (`util.sha256_bytes`, `util.clamp_int`, `util.which`, `images.write_report`, `cli._print`, `providers._tree_size_files`).
- README: update and uninstall notes; typed `--set` values.

## 0.8.0 — 2026-11-14

- Add `audio-music`: songs and instrumentals from style tags, with optional lyrics, rendered by ACE-Step 1.5 through comfy-forge 0.8.0's `TOOLS/music.py`.
  - Each take gets its own seed. A take that fills the asked length beats one that stops early, CLAP breaks ties (when the sfx runtime is installed), and the kept take is finished to -16 LUFS stereo at 48 kHz.
  - New checks: `AUDIO-LENGTH` warns when the model ended the song early, and `AUDIO-LYRICS` stays `NOT_TESTED`.
- `loop=true` makes game-ready loops. It uses `bpm` and `time_signature` to cut the track to whole bars, keeps the first through the last full-level bar (dropping a quiet intro or fading outro), and crossfades the last bar into the first. `AUDIO-LOOP` reports the bars kept and warns about quiet bars inside the loop.
- Music needs no manual server start. `backend=auto` uses a running ComfyUI (`COMFYUI_URL`, 8188, or SwarmUI's 7820-7832). Otherwise it starts comfy-forge's own ComfyUI headless on a free local port for the job and stops it, process tree included, afterwards. `backend=running` and `backend=start` force either path.
- The comfy provider is now `comfy-forge` (the project renamed itself from comfy-kit):
  - `COMFY_FORGE_ROOT` and `integrations.comfy_forge` select it, and the old `COMFY_KIT_ROOT` / `comfy_kit` still work.
  - `providers.get("comfy-kit")` answers with it.
  - It reports `music.generate.delegated` when comfy-forge has its music generator.
  - The capability `comfy-kit-generation` is now `comfy-forge-images`.
- Minecraft export marks music and anything over 10 seconds `"stream": true` in `sounds.json`, and treats stereo music as correct rather than as a positional-sound warning.
- A recipe run with `--set name=...` names its asset after that name, instead of after the input file or the recipe.

## 0.7.1 — 2026-11-13

- blender-skills provider re-verified at **v1.3.1** (`b1b21df`): upstream validation and 72/72 headless tests pass on Blender 5.3.0, and AssetForge's real-Blender runner tests (LODs, auto-retopo, UV pack, texel density, mesh stats) pass against it. v1.3.1 tries voxel remesh first in auto-retopo, adds a review grid to QA shots and warns about UV seams; the command lines AssetForge passes did not change.

## 0.7.0 — 2026-11-13

- Add audio. `audio-voice` makes voice lines from one line or a lines file, `audio-sfx` makes sound effects from text prompts, and `audio-process` trims, levels, converts and measures audio you already have. Details: `docs/AUDIO.md`.
- `audio-voice` engines:
  - **Qwen3-TTS** (default): designs a voice from a description, auditions it and clones the best audition for every line, so a set keeps one voice. It also clones a supplied recording (`--input reference=` with `ref_text`).
  - **Dia 1.6B**: nonverbals such as `(laughs)` and `(gasps)`, and it takes the same reference voice.
  - **Kokoro**: fast preset voices.
- Every take is transcribed by Whisper, and the closest match to the text is kept (`AUDIO-ASR`).
- `audio-sfx` uses MOSS-SoundEffect v2 (48 kHz, up to 30 s). CLAP scores every take against its prompt and the best is kept (`AUDIO-CLAP`, calibrated on matching and mismatched prompts).
- Finishing trims edge silence, applies one fixed gain to a loudness target (voice -18 LUFS) or peak level under a -1 dBTP ceiling, and encodes to ogg, wav, mp3 or flac. Checks `AUDIO-001` to `AUDIO-006` cover decoding, silence, true peak, loudness, edge silence and format. `AUDIO-LISTEN` stays `NOT_TESTED`.
- `assetforge audio-setup [speech|sfx|kokoro]` builds one isolated uv runtime per dependency set under `~/.assetforge/audio` (or `ASSETFORGE_AUDIO_HOME`). It reuses AssetForge's own Python, installs the package set proven together on Windows, and smoke-tests each runtime. `--list` shows the state. The home avoids `AppData`, which sandboxed hosts redirect. Models download from Hugging Face on first use. All weights are Apache-2.0 or MIT.
- `doctor` and `providers` report `audio-speech`, `audio-sfx` and `audio-kokoro`, each with its engines, models and licences. A missing runtime names the setup command, and a recipe that needs it exits `4`.
- New export target `minecraft` packages finished sounds as `assets/<namespace>/sounds/<asset>/*.ogg` plus a `sounds.json` that groups numbered variants into one event. `--namespace` names the mod or pack. Stereo files get a positional-sound warning.
- `godot`, `roblox` and `generic` now export audio, with format, length, size and sample-rate rules from each engine's documentation.
- `validate` re-measures audio deliverables. `probe` reads audio files and folders and recommends `audio-process`.
- Engine fixes made inside the worker, without patching upstream:
  - MOSS's float32 DiT is stored in bf16. Under autocast it overflowed a 16 GB card at its native 30 s window; it now peaks near 10 GB.
  - MOSS's `seed` is passed through, so takes differ.
  - MOSS's compile and CUDA-graph calls run eagerly on Python 3.14.
  - Whisper input is resampled to 16 kHz first. transformers 4.57 otherwise returned dots for 44.1 kHz audio.
  - huggingface_hub's per-folder symlink race on Windows is settled before any download.

## 0.6.0 — 2026-11-13

- Add `teardown-build`: a teardown simulator folder (main.js and its imports) becomes one offline HTML page through upstream [teardown](https://github.com/elvarofficial/teardown), with three.js and fonts inlined. The folder is copied into the asset with its layout; links are refused and the copy is capped at 2,000 files / 512 MiB. A folder of sims takes `--set entry=NAME`, which is how upstream's own pages import their shared parts.
- Add `teardown-film`: the page rendered frame by frame in headless Chromium to an MP4 (encoded with the FFmpeg AssetForge found) or, with `stills`, to a labelled review sheet. `to`, `fps`, `size` and `stills` are checked before anything runs. `TEARDOWN-RENDER` passes only when frames were rendered; `TEARDOWN-VISUAL` stays `NOT_TESTED` until someone looks.
- teardown is a detected provider (`TEARDOWN_ROOT`, standard skill folders, declared tool roots). It is available only after `npm install` in its checkout, and a missing Chromium is reported with the command that installs it.
- `validate` checks pages and videos: `PAGE-001` (one file, has a script, loads nothing from the network) and `VIDEO-001` (a real MP4 container). A page-only asset no longer fails `ASSET-001`.
- `capabilities` lists `teardown-build` and `teardown-film` instead of the planned `teardown-simulation`; FFmpeg is now used by a recipe.

## 0.5.1 — 2026-11-13

- Providers brought up to date and re-verified: blender-skills **v1.3.0** (Blender 5.3 support; upstream validation and 69/69 headless tests pass on Blender 5.3.0) and img2threejs **v2.0.1** (upstream suite has no assertion failures; probe and codegen recipes succeed). glTF-Transform 4.5.1 and gltf-validator 2.0.0-dev.3.10 are already the latest releases.
- blender-skills is found in a declared tool root (`ASSETFORGE_ROOTS`, the profile's tool roots, a project's integration roots) like comfy-kit and img2threejs. Before this a plain clone beside other tools was reported missing unless `BLENDER_SKILLS_ROOT` was set.
- blender-skills reports its release from the upstream plugin manifest; v1.3.0 shipped with 1.2.0 per-skill metadata and was shown as 1.2.0. The per-skill value is kept as `details.skill_version`.
- img2threejs reports its version from its `SKILL.md`; it was always shown as unknown.
- A set `COMFY_KIT_ROOT` or `IMG2THREEJS_ROOT` that points at the wrong folder is now reported with the markers it lacks. Before this, detection quietly used another copy it found elsewhere.
- Fix: `blender-pipeline` left Blender's save backup `blender-asset-material.blend1` in the asset's outputs. Backups from saving over a project-owned `.blend` are removed; the pre-step file is already its own artifact.
- CI uses `actions/checkout@v7` and `actions/setup-python@v7`; Dependabot proposes Action updates monthly.
- `docs/UPSTREAM-EVALUATIONS.md` records the 2026-11-13 recheck and decisions for new companion tools (CLI-Anything, MCP for Unity, Unity-MCP, awesome-gamedev-agent-skills, OBS MCP and others). None is vendored.

## 0.5.0 — 2026-11-12

- Add `assetforge engine-check FILE.glb`: a real engine import. Godot 4 runs headless against a throwaway project, imports the GLB, then loads and instantiates the imported scene and reports the node classes, meshes, skeletons and animation names it found. `PASS` needs at least one mesh and no engine error line; a file Godot cannot import fails with exit 5. Rendering, on-screen materials, animation playback and physics are listed as not tested. The source file is copied, never modified, and the temporary project is removed.
- Godot, FFmpeg and ImageMagick are detected providers. `doctor`, `providers` and `capabilities` report each with its version, path and what it is for. Godot is found through `GODOT_EXE`, PATH, the winget package folder, the Godot install folders, Steam and declared tool roots; FFmpeg and ImageMagick through `FFMPEG_EXE` / `MAGICK_EXE`, PATH and their usual install folders. A program is accepted only when its own version output names it.
- FFmpeg and ImageMagick are reported as detected only: no recipe calls them yet. `AGENTS.md` and `docs/PROVIDERS.md` say what an agent uses each for and give the commands.
- `AGENTS.md` gains the tool map: which external program does which job, and what to ask the user to install when one is missing.

## 0.4.1 — 2026-11-12

- Blender is found wherever it was installed: every Steam library (not only the default one), the folder the Windows uninstall registry records, the Blender Foundation folders under any `ProgramFiles`, and a portable copy under a declared tool root (`ASSETFORGE_ROOTS`, the profile's tool roots, a project's integration roots). `BLENDER_EXE` still wins.
- A `blender.bat` that starts a Hermes profile is no longer probed as Blender. Hermes writes one wrapper per profile, named after the profile, into a folder on PATH; a profile called `blender` made the doctor start a chat client and wait out the timeout before it tried the real program.
- When Blender is missing the doctor says where it looked and names `BLENDER_EXE`, instead of "not installed or not on PATH".

## 0.4.0 — 2026-11-12

- Add `assetforge probe PATH`: inspect a file or a folder before any project exists. It reports the facts that decide a pipeline (triangles, vertices, texture sizes, rig, animations, how the mesh sits against each export budget) and prints the exact recipe commands that fit. It writes nothing.
- Add `mesh-convert`: FBX, OBJ, STL, PLY, glTF, USD, Alembic and `.blend` become one validated GLB through Blender. Rigs, skin weights and animations are kept. The importer is looked up in the installed Blender at run time, so a format a build cannot read fails with that importer's message.
- Rig and animation validation (`GLB-013`) is now a real check instead of a notice: joint lists, inverse bind matrices, skinned primitives without weights, weights that name a joint past the skin, weights that do not sum to 1, animation channels that name a missing node or sampler, and key/value count mismatches. A rig that passes is consistent data; the deformation is still not rendered.
- Add `GLB-015` (materials, textures and images resolve; a textured surface has the UV set its material asks for) and `GLB-016` (non-finite, zero-scale and mirrored node transforms).
- Texture budgets now apply to textures embedded in a GLB. Their size is read from the PNG, JPEG, WebP or KTX2 header; before this an export reported the check as not tested and an oversized embedded texture passed.
- `inspect` and comparison reports carry per-image sizes, the largest texture, UV set count, vertex colours, morph targets, joint counts, animation names and duration.
- Export profiles may set a `joints` budget.
- `mesh-gameready` now reports a warning when the source had animations, because the collapse does not carry them over.
- Assets are named after their input file (`crate-mesh-convert-...`) instead of the recipe alone.
- Fix: a provider launched through a `.cmd` or `.bat` file failed when its path or an argument contained a space, and a `!` in the path could be eaten by delayed expansion.
- Add `AGENTS.md`: the short runbook for an agent that has never seen the repository.

## 0.3.1 — 2026-11-12

- Add `mesh-gameready`: import a GLB in Blender, collapse it under a hard triangle cap, shrink textures, then validate and compare. The written file is deleted if it is over the cap.
- Default budget `game` is 20,000 triangles and a 1024 texture. That is the Roblox MeshPart ceiling and the handheld-prop ceiling used here. `hero` is 30,000 / 2048 and is not a Roblox mesh. `accessory` is 4,000 / 1024 for a worn Roblox accessory.
- A 700,000-triangle sculpt does not pass. An explicit triangle override above the budget is rejected. There is no 50,000 `pc` budget on this recipe.
- Measured once: a 699,878-triangle PBR GLB (61.5 MB) collapsed to 17,000 triangles, 21,186 vertices, and 6.2 MB, with three textures brought down to 1024. The official glTF validator reported 0 errors and 0 warnings. Engine import was not run.
- `glb-optimize` is unchanged: it still does not simplify. Game-ready reduction is the new recipe, not a silent change to the conservative pass.
- blender-skills operations still require a `.blend`. They are not a second GLB importer.

## 0.3.0 — 2026-11-12

- Add `blender-optimize` and `blender-retopo-uv` recipes for whitelisted blender-skills operations on existing `.blend` files.
- Add the generic `blender.skills.run` step, restricted to documented operations: `mesh-stats`, `make-lods`, `auto-retopo`, `uv-pack` and `texel-density`. No arbitrary skill names, script paths or shell commands are accepted.
- Preserve immutable `.blend` inputs; mutating operations write new project-owned artifacts and record upstream reports in asset provenance.
- Add the project-generated `enchanted-fire-sword.glb` showcase fixture, reproducible Blender generator and low-poly preview render to `examples/`.
- Inspect the committed showcase GLB in the Windows/Linux CI smoke test.

## 0.2.0 — 2026-11-08

- Add optional `blender-skills` provider detection with `BLENDER_SKILLS_ROOT`, project integration config and standard skill directories.
- Add `assetforge blender-skills` catalog and route command for all 28 upstream skills.
- Detect Blender through `BLENDER_EXE`, PATH, Blender Foundation folders and the Steam install; continue past broken shims.
- Add `blender-pipeline`: procedural crate, upstream PBR material, mandatory `blender-asset-qa` gate, random/wire review sheets, upstream GLB export, glTF-Transform optimization and validation.
- Add `blender-qa` for gating an existing `.blend` with the same upstream QA and review evidence.
- Record tested blender-skills revision, QA numbers and review paths in asset provenance.
- Exclude QA preview images from exported texture packages.
- Document Hermes `skills.external_dirs` exposure for blender-skills.

## 0.1.0 — 2026-11-07

Initial standalone release candidate.

- Python CLI with stable exit codes and JSON output for doctor, capabilities, providers, jobs, assets, validation and export.
- Versioned contracts for assets, recipes, jobs, validation and export records.
- Project-local assets with copied inputs, provenance, relative artifact paths and path-escape rejection.
- Explicit primary deliverable, so export never depends on artifact order.
- Image inspection, resize, re-encode, alpha handling and thumbnails through Pillow.
- PBR channel packing: occlusion/roughness/metallic into one RGB ORM texture; mismatches require explicit resizing.
- Sprite atlas generation with project-owned frame copies, job provenance, and bounded output dimensions.
- Texture-only export packaging for generic, Godot and Roblox profiles.
- GLB inspection and structural validation using the standard library.
- Optional Khronos glTF Validator bridge with a clear `NOT_TESTED` result when absent.
- Conservative glTF-Transform optimization with structure comparison.
- Blender background adapter (implemented, unverified without Blender).
- comfy-kit generation and import adapters; generation is delegated and never installs models.
- img2threejs technical probe adapter; full reconstruction remains a planned agent workflow.
- img2threejs deterministic spec-to-Three.js code generation, preserving the editable TypeScript factory.
- Roblox, Godot and generic export packaging with configurable budgets and explicit `NOT_TESTED` engine-import status.
- Windows installer with staged environment and rollback; update and start scripts.
- Unit, contract, failure-path and end-to-end tests, including a textured multi-node GLB fixture.
- CI for Windows and Linux.
