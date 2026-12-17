# Decisions

Policy choices that outlive one release. Newest first. Task-level decisions stay with their plan in
`PLAN.md`.

## 2026-12-17 - second review of the "10 GitHub repos" list

Supersedes "no new provider, recipe or pin" below for Terrain3D, FastNoiseLite, Recast and gltfpack. Work breakdown: `PLAN.md`, "Game-world wave".

- **The test for an engine-embedded library is "does a recipe with checks exist", not "is it file-in/file-out".** Jolt set the precedent the same day (`physics-check`): Godot ships the library, AssetForge runs it headless in a throwaway project and reports evidence. FastNoiseLite and Recast pass that test; they were dismissed too early. The standing rule is unchanged: a candidate earns a provider only with a named recipe it serves.
- **Accepted, reshaped: `terrain-generate`.** Seeded FastNoiseLite heights (or a supplied heightmap) become a 16-bit heightmap, slope/height splat weights, a CPU hillshade preview and per-target files. Godot is the one generator (required for every target); `generic`, `unreal` and `unity` targets need nothing else and ship first. The `godot` target writes Terrain3D region data through `Terrain3DData.import_images()` + `save_directory()` and proves it by reloading in a second headless process; it needs the new provider `terrain3d` (addon 1.1.0, MIT, "Supports Godot 4.5-4.8+", `Terrain3D_v1.1.0-stable.zip` 45,665,295 B, SHA-256 `51b78bc758f5759cbc8eaaab14e5cf4e8661717e265fdd760f5abf945f15b243`, [release](https://github.com/TokisanGames/Terrain3D/releases/tag/v1.1.0-stable)) and is gated on a spike (PLAN TR0), because headless use is reported working only by third-party PR test runs (Terrain3D #1065 loads on Godot 4.7.2 headless; #988: `terrain.data` is null right after `add_child` under `--headless`; #1072/#1077: 1.1.0 can crash with SIGFPE when `data_directory` is set on an in-tree terrain with collision, fixed after 1.1.0). If headless fails, a short window is accepted, as for Material Maker. Unreal and Unity imports stay `NOT_TESTED`: AssetForge checks legal sizes and file format, it does not create a Landscape. Looks stay `TERRAIN-VISUAL` `NOT_TESTED`.
- **Heights are computed per pixel, never from `Noise.get_image()`** (8-bit, would band), and the Terrain3D control map is built as raw `u32` bytes (`Image.create_from_data`, `FORMAT_RF`) from `Terrain3DUtil.enc_*` values, never through `set_pixel` floats, which do not preserve the packed bits. Python owns file formats (RAW, 16-bit PNG through Pillow); Godot owns noise, EXR and Terrain3D.
- **`terrain-generate` as built (0.26.0).** One step, `terrain.generate`, does sampling, maths and the per-target files; the planned `terrain.export` split bought nothing because no other recipe reuses either half. Presets layer two noises (ridged ranges masked by broad uplands for mountains; a noise-shaped coast for islands) with frequencies in cycles across the map, then run vectorized thermal erosion: a single noise looked bland in the preview. EXR input is dropped (Pillow cannot read float EXR without an extra library); 16-bit PNG, 8-bit pictures and RAW cover the route. Unity gets an editor C# importer instead of Import Raw because Unity's docs do not state which RAW row lands at z = 0. Terrain3D scenes write `data_directory` last: setting `region_size` or `vertex_spacing` after the data loads crashed Godot 4.8 with an access violation.
- **Accepted: `navmesh-check`.** A level GLB is imported into headless Godot, parsed on the main thread (`NavigationServer3D.parse_source_geometry_data`) and baked by Recast (`bake_from_source_geometry_data`) with agent radius, height, slope and climb. Checks `NAV-BAKE`, `NAV-COVERAGE`, `NAV-CONNECTED`, `NAV-SPAWN`; optional baked `.tres`. No new provider and no download. It proves walkability in Godot's Recast; Unreal and Unity bake with their own Recast builds and settings, so it is indicative there, not proof.
- **gltfpack is the one web-delivery backend; glTF-Transform stays the one engine-import optimizer.** `glb-web` (meshopt geometry + KTX2 or WebP textures) runs gltfpack v1.3 (MIT, `gltfpack-windows.zip` 1,482,895 B, SHA-256 `f6e9c09d66af23da3da71b86f0652d2413e81c734e0aecd1cd3d0e6e6e8645c0`, [release](https://github.com/zeux/meshoptimizer/releases/tag/v1.3)) with `-kn -km -ke` so names and extras survive. It wins over extending glTF-Transform because KTX2 there needs a second install (KTX-Software) while gltfpack carries Basis Universal in one 1.5 MB binary, and because a lossy web pass must not share a code path with the conservative `glb-optimize`. No duplication: `glb-optimize` never compresses, `glb-web` never claims an engine import. glTF-Transform's reader is the independent decode check on gltfpack's output. This resolves the compression half of PLAN T2 and no longer waits for E1. A browser load is `WEB-RENDER` `NOT_TESTED` until PLAN GW2.
- **Effekseer stays rejected, for a sharper reason.** The CLI is real (`-cui -in -o -e -m --materialcache`, [tool reference](https://effekseer.github.io/Help_Tool/en/ToolReference/index.html)), but an `.efkefc` already embeds the runtime binary (`BIN_` chunk, `EfkEfc.cs`), so converting to `.efk` buys an agent nothing, and a 96 MB editor would be pinned to do it. The only headless-real job is checking and packaging an effect's dependencies from the `INFO` chunk, which needs no Effekseer binary; it is parked as PLAN VX1 until the owner has an effect to ship. Authoring stays with the editor or the community MCP.
- **godot_voxel, Wicked Engine and ozz-animation stay rejected** (custom engine builds; own engine with no CLI; a runtime format no target engine reads).
- **One setup command for pinned archives.** `assetforge tool-setup <id>` (Material Maker, gltfpack, Terrain3D) downloads a pinned release, checks its SHA-256 and unpacks into `.tools`; `material-maker-setup` stays as an alias. Nothing is downloaded by a recipe, by `doctor` or by install.
- **Nothing here is always-loaded.** No line is added to `AGENTS.md`, the bundle or the MCP tool list. The new recipes are found through `plan`, `recipes --search` and `brief` (one row each); bounded listings stay under 8 KB with the wave's new providers missing (`gltfpack` in 0.25.0, `terrain3d` in 0.26.0; checked by the bare-machine listing test).

## 2026-12-17

- **No new provider, recipe or pin from the "10 GitHub repos for AAA games" list.** Engines, engine plugins and runtime libraries (Wicked Engine, Jolt, Terrain3D, godot_voxel, Recast, ozz-animation, FastNoiseLite) are not file-in/file-out steps. gltfpack conflicts with `glb-optimize` defaults (it quantizes, merges meshes and collapses nodes, which the recipe deliberately leaves off) and its `-cc` output needs `EXT_meshopt_compression`, which only web loaders name; it stays the candidate backend for T2 (KTX2 through its built-in Basis Universal) once E1 (web profile) exists and `engine-check` proves it. Material Maker stays T1, behind a spike (pinned 1.8, one `.ptex` exported with no window, maps checked). Evidence: `docs/UPSTREAM-EVALUATIONS.md`, 2026-12-17 sweep.
- **Superseded the same day (0.24.0): Material Maker integrated, physics proven through Godot's Jolt.** The spike ran: 1.8 exports after a device-wait autoload (upstream issue 1506), about 5 s, 2048 px maps, a short window (no headless mode). It became provider `material-maker` (pinned zip, SHA-256 checked, installed only by `material-maker-setup` into `.tools`; the fix files are written only into that owned install) and recipe `texture-procedural`. The window is accepted: the alternative was no procedural graphs at all. Jolt stays unlinked; Godot 4.4+ runs it, so `godot.physics` (drop test, `PHYS-*` checks, Jolt proven by `JoltPhysicsServer3D` being registered) and `blender.collision` (convex hulls named `-convcolonly`) became recipes `physics-check` and `mesh-collision`. These check collision sanity, never looks.

## 2026-12-06

- **Text-to-motion belongs; runtime motion systems and RL training do not.** Kimodo (Apache-2.0 code;
  Kimodo-SOMA weights under the NVIDIA Open Model License) is the planned `motion-generate` provider:
  it fills the one generation gap left in Priority 4 (no recipe creates animation today), outputs
  BVH/NPZ, and runs as an isolated optional runtime like the audio runtimes. It is gated on the user
  holding Hugging Face access to the gated Llama-3-8B text encoder, which this machine does not have
  yet: the provider, `motion-setup` and the `motion-generate` recipe shipped reporting that gate as
  their own doctor fact (exit 4 naming the fix), the Windows runtime install is proven, and a real
  generation gets verified as soon as that access exists — and was, on 2026-12-06, through the
  drop-in route filled from the public NousResearch mirror snapshot, no account needed. (Same-day correction after real runs: the
  gated fetch is the LLM2Vec adapters' base config resolving the Llama repo at load, and the Llama
  weights themselves are the base the adapters sit on — so the accepted routes are HF access to that
  repo, or a complete local drop-in folder: both public adapters plus a local Llama copy, with both
  adapter configs pointed at it. See `docs/PROVIDERS.md`.)
  The SMPL-X Kimodo variant (NVIDIA R&D license) is excluded. MotionBricks is a real-time
  pose-to-pose runtime that belongs inside the consuming game, not an offline asset producer, and
  ProtoMotions is RL policy training/sim-to-real, a downstream consumer of generated motion. Both are
  rejected for AssetForge with reasons in `docs/UPSTREAM-EVALUATIONS.md` (2026-12-06 section).

## 2026-12-05

- **Editorial video is not AssetForge's scope; asset-video stays.** `assetforge video` keeps the jobs whose output is a game/wallpaper *asset*: seamless loops, exact-length retimes, the timecode strip, and frames for atlases. Finishing a clip for people to watch — captions, reframing to platform shapes, loudness to a platform target, shorts extraction, HTML-to-MP4 motion graphics, downloading source footage — lives in the sibling **Video-Forge** (`Tools\Ai tools\Video-Forge`, local Git, not published). The two share providers (FFmpeg, the Whisper audio runtime) by detection, never by copying code or installs. Full candidate-by-candidate evidence: `docs/UPSTREAM-EVALUATIONS.md`, 2026-12-05 sweep.
- **No new dependency from the 2026-12-05 sweep.** meshoptimizer (via glTF-Transform) and Playwright (via teardown) were already integrated through their owners; Rapier, pmndrs/postprocessing, transformers.js and Vite were rejected for AssetForge with reasons recorded there. A candidate earns a provider only with a named recipe it serves.

## 2026-12-03 - 0.11.0

- **Python floor is 3.11.** 3.10 reached end of life in October 2026 and was never in CI; Pillow 13
  needs 3.11. CI covers 3.11 through 3.15 on Windows and Linux.
- **Exit codes are 0, 2, 3, 4, 5, 6 and nothing else.** `doctor` and `verify` failures are 5. An
  unexpected error is 6 with one line, not a traceback (`ASSETFORGE_DEBUG=1` shows it).
- **`--json` is a contract on every command.** Success: one JSON document on stdout, stderr empty.
  A command that cannot do its job: one `{"error": {...}}` object on stdout plus the plain line on
  stderr, same exit code. A report command that finds a problem prints its report (status FAIL) and
  exits 5; the exit code is the first thing to read.
- **One GPU lock for every generator.** Audio workers and comfy-forge backends (images, music, 3D)
  queue on the same OS file lock, reentrant inside one process. AssetForge never starts two
  generators in one invocation; the lock covers two invocations racing each other.
- **A set provider variable is a decision.** `BLENDER_EXE` and its siblings are probed alone and
  reported when wrong, never bypassed in favour of another install.
- **Release bytes come from the tag.** `scripts/build_release.py` archives tracked files with
  `git archive`, builds twice, and the release workflow publishes with checksums, a manifest, a
  receipt and an attestation. `.gitattributes` fixes line endings so the machine does not matter.
- **Node tools are pinned.** `node-tools/package-lock.json` holds exact versions with integrity
  hashes; `Install.ps1 -WithNodeTools` runs `npm ci`. A pin moves by regenerating that lock and
  running the suite, not because a newer tag exists.
- **Live-editor MCPs are detected, never called.** `blender-mcp`, `blender-lab-mcp` and
  `dcc-mcp-blender` are reported read-only (installed addon/extension manifests and server
  venvs); no recipe launches or calls them, and their code-execution tools stay behind the
  owning chat's own wiring. Detection proves files, never a live connection (0.12.4).
- **Release notes are the changelog entry.** There is no separate hand-kept release-notes file.
- **Lattice reshaping is one vocabulary in every medium (0.14.0).** Region presets (`hips`,
  `thighs`, `chest`, `waist`, `belly`, `glutes`, `hourglass`, `custom`; renamed in 0.19.0, old names kept as aliases) live in `assetforge/lattice.py`
  and drive both the Blender cage (`mesh-lattice`, modifier before the Armature, Grease Pencil
  included) and the flat-picture cage (`image-lattice` prefers the numpy bicubic sampler from
  the optional `images` extra and falls back to a supersampled Pillow mesh warp; core hard
  dependencies stay zero — the mesh path was measured combing hard ink edges and demoted). Depth pushes are front-biased by construction: a symmetric front-to-back scale grows
  a back hump where a chest was asked for. Visual approval stays a human gate (`LATTICE-VISUAL`),
  because band extents measure width, not whether the result looks right.
- **Jiggle is baked, not constrained (0.15.0).** `mesh-jiggle` simulates the spring itself and
  writes rotation keys, instead of depending on a physics addon (Wiggle/Jiggle Physics/SpringFX
  stay the user's choice for live tweaking; a baked file plays everywhere, including exports).
  Band centres may anchor to the skeleton (`anchor=bones`) so presets survive VRoid proportions;
  the saturday06 VRM addon is detected read-only (`blender-vrm-addon`), never installed or enabled
  by AssetForge.
- **Prompt edits ride the img2img path honestly (0.16.0).** `image-edit` wraps comfy-forge's
  `-InitImage` img2img at native size with before/after evidence, instead of pretending a
  Kontext/Qwen-Edit workflow exists in the stack (none installed at release; `model=` is the seam
  once one is). Generative drift is gated by `EDIT-VISUAL` inspection, same as every other visual.
- **Foreign interpreters start clean (0.18.0).** A child that runs another Python installation
  (the Kimodo runtime, GIMP's bundled Python, a ComfyUI/SwarmUI install) gets no PYTHONPATH,
  PYTHONHOME, VIRTUAL_ENV or similar (`util.child_env(isolate_python=True)`), and runtime
  interpreters start with `-I`. AssetForge's own `sys.executable` children and Blender keep the
  environment. Long-running children join their kill-on-close job before they run
  (`proc.popen_in_job`).
- **A set COMFYUI_URL is a decision (0.18.0).** When it does not answer the job fails naming the
  variable, as every executable variable does; it no longer falls back to the local ports.
- **Setup progress under --json goes into the document (0.18.0).** `audio-setup`/`motion-setup
  --json` collect progress lines into `progress` instead of stderr, so the one-document,
  empty-stderr contract holds for machines; a person watching a long install runs without --json.

## Earlier

- **Core has no hard dependency.** Pillow is optional; image math uses Pillow only, no numpy (0.9.0).
- **Providers are detected and called, never installed or modified** (0.1.0). A missing optional
  provider is a WARNING with the variable that selects it, not a failure.
- **Evidence tiers stay separate**: structural validation, official glTF validation, export
  packaging, engine import. `WARNING` and `NOT_TESTED` are never reported as passed (0.1.0).
- **Generation stays with comfy-forge.** AssetForge calls its scripts and may start its SwarmUI or
  ComfyUI for one job; it does not own models or workflows (0.9.0).
- **GIMP is driven through the plug-in's own protocol**, not an MCP client (0.9.2).
- **Repository rules**: `main` refuses force-pushes and deletion, and `v*` tags cannot be deleted or moved, because a release's attestation and checksums point at its tag. CI is not a required check on `main`: changes are pushed directly and the release workflow refuses a tag whose commit did not pass CI.
