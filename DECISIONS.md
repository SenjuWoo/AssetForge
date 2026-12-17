# Decisions

Policy choices that outlive one release. Newest first. Task-level decisions stay with their plan in
`PLAN.md`.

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
