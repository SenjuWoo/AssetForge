# State

- **Version:** 0.10.0
- **Milestone:** 0.10.0: `assetforge video`, `assetforge audio`, `image-finish`, voice-batch transcript gate
- **Active task:** none
- **Current revision:** `v0.10.0` = `65e938d` on main (released)
- **Last known-good:** tag `v0.10.0`
- **Build/run:** `python -m unittest discover -s tests`; `assetforge doctor`; installer `Install.ps1`. Logs: each job's record under `<project>/.assetforge/jobs/`; SwarmUI/ComfyUI started for a job log to `<asset>/work/swarmui.log` or `comfyui.log`.

## Completed

- Lessons folded (0.10.0, 2026-12-03). Source: an agent's lessons inbox from finished image/video/audio projects (docs/lessons/, local, excluded) and a field report (cleared). Field report: a voice batch whose every line failed AUDIO-ASR (drones heard as 'Thank you' loops) finished SUCCEEDED; now audio.finish FAILs the job when every transcript-checked line fails, each item carries `usable` in audio.json, and AUDIO-ASR names a repeated phrase as a take with no speech. New `assetforge audio` (audioedit.py): info, trim to transient, equal-power crossfade loop, muffle presets (sand from the lesson; wall/underwater unjudged), fade. New recipe `image-finish` (Pillow unsharp + monotone tone curve, alpha kept) and docs/IMAGE-FINISHING.md (GIMP route via gimp-mcp live filters, repair techniques). AUDIO.md working practice. Public wording kept generic (no project subjects). Video lessons were already covered by the earlier 0.10.0 video commit. Gate 444: 442 OK; 2 errors fixed (recipe schema enum lacked image.finish; RealKokoro timed out waiting on the GPU lock held by another agent's audio-sfx job, now skips when the GPU is busy); affected suites rerun OK. CI 11/11 on `65e938d`; 0 alerts; asset SHA-256 `15cfec5d…6ccc16` = download = GitHub digest; zip has no lessons/STATE/field reports; zip install exit 0; PATH assetforge 0.10.0, doctor exit 0, `audio info` from PATH ok.
- Video editing (0.10.0, 2026-12-03, local). New `assetforge video` (src/assetforge/video.py, docs/VIDEO.md): info, edit (cut/crop/scale/speed/reverse/boomerang/fps), loop (tail crossfades into head), retime (exact frame count, minterpolate, looped source read twice), timecode / timecode-read (4-block strip, bottom 24 rows, ref-normalised decode), frames. Built from the techniques of a Wallpaper Engine hidden-form nebula (Wallpaper Forge lesson docs/lessons/hidden-form-nebula.md). Real runs on a 720x1280 8.59 s clip: loop 228 frames 7.6 s, seam 1.13 vs median adjacent 1.23; boomerang crop/scale 280x380 455 frames; retime 300/300 frames; timecode read frames 0/77/150/299 -> 0.0/77.01/150.0/299.02; frames 8. tests/test_video.py 4 OK (incl. FFmpeg end-to-end). Not pushed: release needs the user's go-ahead.

- gimp-mcp for every chat (0.9.8, 2026-12-03). A fresh Claude chat said no GIMP MCP was installed: gimp-mcp was registered only in Hermes profile `code`, and that agent opened GUI GIMP by hand. New `assetforge gimp-mcp [--root]`: runs gimp-mcp's server on stdio behind a headless GIMP (reuses a serving GIMP), Windows job object (KILL_ON_JOB_CLOSE) so GIMP + plug-in die with the launcher; also used by `gimp.session`. Registered: Hermes `code` profile gimp-mcp -> `.venv\Scripts\python.exe -m assetforge gimp-mcp --root <gimp-mcp-main>` (backup config.yaml.bak-before-assetforge-gimp-20261203; `hermes -p code mcp test gimp-mcp` connected, 86 tools) and a parked-mcp.json entry `gimp-mcp` for the UABS toolbox (backup .bak-before-assetforge-gimp-20261203; toolbox find 'edit an image in GIMP' -> gimp-mcp 86 tools, list_images answered). Bundle field report filed: catalog rule with keywords needed (parked entry has none and may be dropped by a reinstall). Cold start through the launcher 7.2 s, 86 tools, get_gimp_info/list_images ok, nothing left after disconnect; job-object kill verified on child + grandchild. Gate 429 OK. CI 11/11 on `7379f11`; 0 alerts; asset SHA-256 `cf05aa2e…c19a982` = download = GitHub digest; zip install exit 0; PATH and repo-venv assetforge 0.9.8, doctor exit 0.
- Headless GIMP and upstream recheck (0.9.7, 2026-12-03). gimp-mcp local copy (an unreleased 0.6.0 main snapshot) replaced with upstream v0.8.0 (STATE.md/.venv kept, backup zip in the Github folder's _backups); Hermes' running 0.6.0 server was stopped because it locked the venv (Hermes needs /reload-mcp); plug-in 0.8.0 installed. All 8 commands AssetForge sends are unchanged. New: `gimp.session()` starts gimp-console-3.2 `--no-interface --new-instance --batch-interpreter=plug-in-script-fu-eval --batch "(plug-in-mcp-server RUN-NONINTERACTIVE)"` when no server answers and ends it with taskkill /T (killing GIMP alone orphans the plug-in's pythonw, which keeps the port open). Verified with autostart on and off: cutout ~12 s, no GIMP process or open port left. `providers` reports `details.plugin_version`. LiveTests use the session, so they ran without anyone opening GIMP. awesome-gamedev-agent-skills copy updated v2.0.0 -> main `93d39af` (backup zip). blender-skills v1.4.0, img2threejs v2.0.1, awesome-opus5-5-videos already current. Fyrox MCP Free documented only (node tests 3/3 cases pass; bridge file fails on a post-test ECONNRESET under Node 26; Rust plug-in not built). Gate 420 OK (2 skipped). CI 11/11 success on `d64ddd9`; 0 alerts; asset SHA-256 `47f1a4fe…2ef36f` = download = GitHub digest; zip install exit 0; PATH `assetforge` 0.9.7, doctor exit 0, headless cutout via PATH SUCCEEDED.
- Audio disk sharing (0.9.6, 2026-12-01), from a field report (cleared). The report's 6.5 GB duplicate claim counted hardlinks: the runtimes were already uv-hardlinked (torch_cuda.dll link count 3; 14.39 GiB listed, 5.49 GiB on disk, 0 true duplicate content). Made it durable: setup runs uv with UV_LINK_MODE=hardlink and a cache inside the audio home when uv's cache is on another volume; `audio-setup --link` hardlinks byte-identical files >=64 KiB in envs and hf in place; `--list` shows on-disk vs listed. Found during the real sfx run: workers resolved `main` online and MOSS-SoundEffect re-downloaded an 11 GB snapshot for a README-only upstream change. Jobs whose runtime models are cached now run HF_HUB_OFFLINE=1 with one online retry for a missing file; Qwen3-TTS loads its local snapshot path (qwen_tts calls the Hub API even offline). Disk: audio home 43.74 -> 33.28 GiB on disk (10.46 GiB identical MOSS snapshot, 0.66 GiB shared Qwen speech tokenizer and others); runtimes 5.47 GiB on disk. Real runs from cache, 0 hf files changed: kokoro 26 s, moss-sfx 72 s (176 s when it went online), qwen3-tts 81 s ASR 100%, dia 41 s (that take said only 'Ow!': AUDIO-ASR FAIL, take quality). Gate 411: 410 OK + teardown failure from a stale session PATH after WinGet upgraded FFmpeg 9.0.2 -> 9.1; teardown 13/13 OK on the current PATH. CI 11/11 success on `6e4db00`; 0 alerts; asset SHA-256 `cd3cfa94…56b5a5` = download = GitHub digest; zip install exit 0, doctor exit 0; PATH `assetforge` 0.9.6, doctor exit 0 (only WARNING: no project in cwd). GPU-Forge reviewed for speed: tensor unlock not installed (experimental tier on this card), measured presets exist; not applied (system-level, GPU-Forge's owner decision).

- blender-skills 1.3.5/1.4.0 (0.9.5, 2026-12-01). Local checkout fast-forwarded 1.3.4 → `e21818b` (1.4.0 main; 1.3.5 = latest tag). 1.3.5's `run_in_blender.py` rewrites `/x` args when `MSYSTEM` is set; proven with real Blender that an inherited MSYSTEM turned `/Root` into `//Root`. `blender_skills_exec` now passes `MSYSTEM=""`; test `test_git_bash_path_unmangling_is_switched_off`. Upstream `validate_skills.py` OK, `run_tests.py` 80/80. AssetForge suite 394 run: one failure was VERSION bumped mid-run (import saw 0.9.4); schemas/blenderskills/img2threejs/providers rerun 32 OK. CI 11/11 success on `d55f31c`; 0 Dependabot / code-scanning / secret-scanning alerts; asset SHA-256 `20b144a4…215dfa11` re-downloaded and matched; zip install exit 0, `--version` 0.9.5, doctor exit 0; PATH `assetforge` 0.9.5, doctor exit 0, blender-skills 1.4.0 PASS.

- img2threejs 2.x maintenance (0.9.4, 2026-12-01). Installed img2threejs 2.0.1 = upstream latest release (`0c0c49b`). `img2threejs-codegen` summarises a strict-quality BLOCKED spec (count, first three causes, nextAction) and keeps `work/img2threejs-blocked.json`; new `pass` param → `--pass-id`; generator flags probed from the script, not pinned. Detection picks the newest valid install across host skill folders and `~/.img2threejs/releases`; a pointer skill older than the install is a doctor WARNING `img2threejs-notice`. The stale v1.5.1 pointer in `~/.agents/skills` was the bundle's; field report filed to the bundle, and the bundle removed the pointer the same day (doctor notice gone). Live: valid upstream fixture generated; failing fixture → 17 problems summarised; probe OK. Suite 393 OK / 3 skipped. CI 11/11 success on `ca24075`; 0 Dependabot / code-scanning / secret-scanning alerts; asset SHA-256 `ce738c7c…044a16` re-downloaded and matched; zip `Install.ps1` exit 0, `--version` 0.9.4, doctor exit 0; PATH `assetforge` 0.9.4, doctor exit 0.

- `mesh-gameready` UV-seam shatter (0.9.3, 2026-11-30), from a field report: a textured GLB (every glTF import splits vertices per UV seam) collapsed into a surface with open edges — 460 in the local reproduction, 9,186 in the report — because the collapse moved each side of a seam independently and the cracks rendered as shards. The Blender pass now welds coincident vertices at 1e-4 before the collapse (`_weld` in `data/blender/gameready.py`); Blender keeps UVs per loop, so the seam stays and the crack does not. Reproduction output went 460 → 0 open edges; new test `test_collapse_keeps_a_uv_seamed_mesh_closed` fails without the weld (460) and passes with it (0). Full suite 382 OK / 3 skipped. Field report cleared. Released 2026-11-30: tag `v0.9.3` → `85fff58`; CI 10/10 success on that SHA; 0 open Dependabot / code-scanning / secret-scanning alerts; asset SHA-256 `28ba0fc5…a70f57c` re-downloaded and matched; extracted, `Install.ps1`, `assetforge.cmd --version` 0.9.3, doctor exit 0.

- GIMP through gimp-mcp (0.9.2, 2026-11-29). New provider `gimp` (GIMP 3.2+; plug-in found in the newest `%APPDATA%\GIMP\3.x`; port and live-server state reported) and recipes `gimp-cutout` (contiguous fuzzy select sampled from the border, grow/feather, clear; keeps the source size) and `gimp-text` (text layer, any installed font, optional drop shadow). AssetForge speaks the plug-in's local JSON protocol directly, no MCP client. A closed GIMP names Tools > MCP > Start MCP Server; a missing plug-in names `install-plugin`. Checks `GIMP-CUT`/`GIMP-TEXT` PASS on the exported pixels; `GIMP-CUT-VISUAL`/`GIMP-TEXT-VISUAL` stay `NOT_TESTED`. Full suite 382 OK / 2 skipped with every provider present; real CLI runs against GIMP 3.2.6 + gimp-mcp 0.6.0, outputs inspected from the pixels and looked at. Docs updated: README, AGENTS, PROVIDERS, RECIPES, CAPABILITIES, CHANGELOG, RELEASE, RELEASE-NOTES. Released 2026-11-29: CI 11/11 success on `a053502` (7 CI jobs + 3 CodeQL analyses + Dependency Graph); 0 open Dependabot / code-scanning / secret-scanning alerts; release asset SHA-256 `8c88d1c5…fba6a1` re-downloaded and matched; extracted, `Install.ps1 -WithImages`, `assetforge.cmd --version` 0.9.2, doctor exit 0 with `gimp` PASS.

- Sound batches and presentation (0.9.1, 2026-11-25). Field reports cleared: repeated text in one `audio-voice`/`audio-sfx` run now gets its own seeds (`audio_worker.take_seeds`; non-repeating runs keep their seeds); audio workers queue on an OS file lock `<audio home>/gpu.lock` (`audio.gpu_lock`, `ASSETFORGE_AUDIO_GPU_WAIT`, default 4 h; smoke jobs skip it); the worker rewrites `result.json` after every take and a failed run names the saved takes and the `audio-process` command. Lock tested with stub workers only (two concurrent runs never overlap; zero wait fails with `GPU busy`); no live GPU contention run. README rewritten to the fleet presentation standard with real-run shots (`docs/presentation/`), new mark `docs/icon.svg`; capability/provider/workflow detail moved to `docs/CAPABILITIES.md`. Showcase claim corrected (21,856 triangles, over the 20,000 cap until `mesh-gameready`, 16,951 after). CI token read-only (code-scanning alerts 1-2 closed by `587c9d5`). Local suite 369 OK / 2 skipped with every provider present. Released 2026-11-25: CI 7/7 green on `0edfd8f` (CodeQL green); 0 open Dependabot / code-scanning / secret-scanning alerts; release asset SHA-256 `8f1867a9…8ea3` re-downloaded and matched; installed from the zip, `assetforge.cmd --version` 0.9.1, doctor exit 0.

- Textures, sprites and image to 3D (0.9.0, 2026-11-17). New recipes `texture-generate`, `texture-tileable`, `texture-pbr`, `sprite-generate`, `image-cutout`, `pixel-art`, `sprite-slice`, `sprite-render`, `comfy-3d`; comfy-forge images start SwarmUI for the job, pass newer `generate` options the installed script declares, record seeds, name files; DDS/TGA output. Fixes in CHANGELOG 0.9.0, including the `mesh-gameready` zero-tangent field report. spritecast evaluated: not a provider (paid OpenAI/Tripo keys, plugin not CLI); its 3D-guide idea is `sprite-render`. Released 2026-11-17: local suite 365 OK / 2 skipped with every provider present; CI 7/7 green on `809fa8d`; 0 open Dependabot/secret alerts (code scanning not set up); release asset SHA-256 `b471245e…efa9` re-downloaded and matched; installed from the zip, doctor exit 0; PATH `assetforge` (editable checkout) reports 0.9.0, doctor exit 0. Real runs in VALIDATION.md.

- Sound batch fix (0.8.2, 2026-11-16), from a field report: a 39-prompt `audio-sfx` run (117 takes, ~30 min) went FAILED in `audio.finish` because one best take was silent after trimming, keeping one output. Now each item falls back to its next take (`AUDIO-TAKE` WARNING), an item with no usable take is `AUDIO-FINISH` FAIL while the rest finish, near-silent takes (peak < -40 dBFS) never win over audible ones, `audio-process` finishes again from `audio-generation.json` / `music-generation.json`, the default worker timeout scales with the batch, JSON prompt entries with `"prompt"` are read instead of dropped, and a message-less FFmpeg failure names its exit code. The report's empty-stderr "could not prepare" was not reproduced locally (FFmpeg 9.0.2 wrote a header-only stage for every silent case tried); the fallback covers it either way. Released 2026-11-16: local suite 229 OK / 2 skipped with every provider present; real 3-prompt MOSS run reproduced the report (an item with only near-silent takes failed alone, the others finished); CI 7/7 green on `8d6a6c4`; 0 open Dependabot/secret alerts (code scanning not set up); release asset SHA-256 `b052ae8f…3dbb` re-downloaded and matched; installed from the zip, doctor exit 0; checkout `.venv` rebuilt, PATH `assetforge` reports 0.8.2, doctor exit 0.

- Audit (0.8.1, 2026-11-15): baseline 190 tests OK / 2 skipped with every provider present, doctor exit 0, CI green on `e434715`, 0 open Dependabot/secret alerts. 18 findings, each reproduced; fixes listed in CHANGELOG 0.8.1. New `tests/test_audit_regressions.py` (30 tests) failed before the fixes and passes after. Released 2026-11-15: local suite 220 OK / 2 skipped with every provider present; CI 7/7 green on `3167bfc` (the first push, `e5617b0`, failed on Windows/Python 3.12 because the clock ticks in ~15 ms steps there; fixed with a strictly increasing `created_ns`); 0 open Dependabot/secret alerts; release asset SHA-256 `17c03010…12dc` re-downloaded and matched; installed from the zip, doctor exit 0. Real runs: `blender-qa` on a `.blend` without `SM_Crate` now checks its mesh; `Install.ps1` twice in a copy under a path with spaces, `()` and `!`.
- Music (0.8.0, 2026-11-14):
  - `audio-music` renders ACE-Step 1.5 through comfy-forge 0.8.0's `TOOLS/music.py`, using a running ComfyUI or one started for the job and stopped afterwards (`comfybackend.py`).
  - Takes are ranked by length, then CLAP. `loop=true` builds bar-aligned seamless loops from the full-level bars. `AUDIO-LENGTH`, `AUDIO-LOOP` and `AUDIO-LYRICS` added.
  - Minecraft export streams music.
  - The provider id is now `comfy-forge`, with the old names still accepted.
  - Real instrumental, vocal and loop runs; evidence in `VALIDATION.md`.

- Audio (0.7.0, 2026-11-13):
  - Recipes `audio-voice` (Qwen3-TTS voice design and cloning, Dia nonverbals, Kokoro), `audio-sfx` (MOSS-SoundEffect v2) and `audio-process`.
  - `audio-setup`, which builds uv runtimes under `~/.assetforge/audio`.
  - Whisper and CLAP take checks, fixed-gain finishing, `AUDIO-001`–`006` checks, and the `minecraft` sound export target.
  - Real runs of every engine through the CLI on an RTX 4080 SUPER; evidence in `VALIDATION.md`.
  - Music (ACE-Step 1.5) is planned.
- teardown (0.6.0, 2026-11-13): `teardown-build` and `teardown-film` recipes, provider detection, `PAGE-001`/`VIDEO-001` validation. Upstream `a91262a` cloned beside the other provider clones with `npm ci`; the old candidate snapshots were retired. The upstream V8 example built and filmed through AssetForge on Windows.
- Provider recheck (0.5.1, 2026-11-13): blender-skills v1.3.0 and img2threejs v2.0.1 installed as clones in a declared tool root, each upstream suite run (69/69 on Blender 5.3.0; 1,416 img2threejs tests, 0 failures, 3 Windows symlink errors), AssetForge suite 144 OK / 2 skipped with every provider present, real pipeline/probe/codegen/engine-check runs. blender-skills is now found in tool roots and reports its release version; img2threejs reports its version; a wrong provider variable is reported instead of bypassed; pipeline `.blend1` backups removed; CI Actions v7 plus Dependabot. Companion tools evaluated in `docs/UPSTREAM-EVALUATIONS.md`.
- `engine-check` (0.5.0): Godot 4 headless imports a GLB, then loads and instantiates it. On 2026-11-12 Godot 4.7.2 passed the showcase sword (61 meshes) and the test triangle and failed a non-GLB file. Rendering is not tested.
- Godot, FFmpeg and ImageMagick detection (0.5.0) with a stated purpose each; FFmpeg and ImageMagick are not called by any recipe.
- Blender discovery (0.4.1): Steam libraries, uninstall registry, tool roots; a Hermes profile wrapper named `blender` is skipped. Proven on 2026-11-12 with Steam Blender 5.3 that was not on PATH.
- `probe` (0.4.0): read-only routing for a file or folder; prints the recipe commands that fit and the numbers behind them.
- `mesh-convert` (0.4.0): FBX/OBJ/STL/PLY/glTF/USD/Alembic/`.blend` to GLB through Blender. On 2026-11-12 a rigged, animated FBX (1 skin, 2 joints, 1 s animation) and an OBJ with `.mtl` converted with Blender 5.3.0 from a folder named with a space, `!`, parentheses and an accented letter; official glTF validator 0 errors.
- `GLB-013` rig/animation, `GLB-015` material/UV and `GLB-016` transform checks (0.4.0); embedded texture sizes decoded and budgeted.
- `.cmd`/`.bat` provider launch fixed for paths with spaces and `!`.
- `mesh-gameready` (0.3.1, local): default budget `game` fails a written GLB over 20,000 triangles. `hero` is 30,000. `accessory` is 4,000. A 700,000-triangle count is rejected. Guide: `docs/GAME-READY.md`. On 2026-11-12 a 699,878-triangle PBR GLB wrote 17,000 triangles, 21,186 vertices, 6,192,808 bytes, and three 1024 PNGs. Official glTF validator: 0 errors, 0 warnings. Engine import was not run.
- Standalone CLI: `doctor`, `capabilities`, `providers`, `init`, `recipes`, `run`, `status`, `inspect`, `validate`, `export`.
- Project/asset/job contracts with versioned JSON schemas.
- Inputs copied into the project; original locations kept only in job provenance.
- Relative artifact paths; absolute, `../`, missing and symlink escapes rejected.
- Explicit primary artifact selection for export.
- Job finalization on `AdapterError`, `GlbError`, `StoreError`, `OSError` and unexpected exceptions.
- Pillow image pipeline; GLB inspection and structural validation; optional Khronos validation.
- PBR channel packing (occlusion/roughness/metallic to RGB ORM) with explicit resize consent.
- Deterministic sprite atlases with project-owned frame copies, job provenance and bounded output size.
- Texture-only export packages for generic, Godot and Roblox profiles.
- img2threejs deterministic spec-to-Three.js codegen through the upstream generator; reconstruction remains agent-driven.
- Conservative glTF-Transform optimization with before/after comparison.
- Roblox/Godot/generic export packaging with engine import marked `NOT_TESTED`.
- External adapters: Blender headless export (verified), blender-skills catalog/QA/export (verified), comfy-kit generate/import (verified), img2threejs probe and codegen (verified).
- blender-skills 28-skill catalog, route CLI and Hermes external-dir documentation; tested upstream v1.3.1 (`b1b21df`), earlier v1.3.0 (`3e481ad`) and v1.2.0 (`389f28a`).
- `blender-pipeline` and `blender-qa`; mandatory upstream QA gate with numeric and random/wire review evidence.
- Whitelisted `blender-optimize` (`mesh-stats`, `make-lods`) and `blender-retopo-uv` (`auto-retopo`, `uv-pack`, `texel-density`); immutable input `.blend`, new project-owned outputs and upstream reports in provenance.
- Windows installer, updater, start script, local launcher; CI definition; examples; documentation.
- Project-owned `enchanted-fire-sword.glb` showcase: artisan-style low-poly GLB, preview PNG, reproducible generator, local GLB validation and third-party-free fixture.

- Release metadata, roadmap, release notes and publication checklist prepared for `0.1.0`.
- Clean install from committed source verified with and without optional providers.
- comfy-kit documented as the recommended free local texture-generation companion.

## Outstanding defects

None known. Open limits are evidence gaps, not known code defects:

- Engine imports (Roblox Studio, Godot editor) were not executed.
- A passing rig check proves consistent data, not a correct deformation.
- `mesh-gameready` drops animations (reported as a job warning).
- The symlink-escape regression test is skipped on Windows without symlink privilege; it runs on Linux CI.
- comfy-kit's built-in default model was rejected by the running SwarmUI; a valid `--set model=...` produced a successful render. The adapter reports the owner error correctly.
- blender-skills is optional; a machine without Blender or the skills still gets clean exit `4` and no changed core behavior.
- QA review sheets were inspected by the agent; no formal human art review was recorded.

## Exact commands

```text
python -m unittest discover -s tests -v
python -m unittest test_blender_skill_runner -v
python -m assetforge doctor --json
python -m assetforge probe examples/assets
python -m assetforge recipes list
python -m assetforge run glb-optimize --input examples/assets/textured-scene.glb
python -m assetforge run texture-pack --input occlusion=ao.png --input roughness=rough.png --input metallic=metal.png
python -m assetforge run sprite-atlas --input path/to/frames --set columns=4
```

Installer:

```text
powershell -NoProfile -ExecutionPolicy Bypass -File Install.ps1
assetforge.cmd doctor
```

## Next action

None queued. Open items:

- `comfy-3d` end to end is unproven live: four attempts on 2026-11-17/18 ran while another session's voice batch shared the 16 GB GPU; two hit comfy-forge's time limit (40 and 60 min), two were stopped (one stalled, one at the operator's request). Each failed cleanly and left no ComfyUI process. The per-job ComfyUI start and stop did run live. Rerun on an idle GPU: `assetforge run comfy-3d --input <picture>` (about 4 min expected).
- SwarmUI started by AssetForge for an image job (`backend=auto` with nothing running) is covered by mocked tests only; SwarmUI was already running for other sessions.
- Candidates: a matting route for busy backgrounds through comfy-forge `-Transparent`; KTX2/BC7 compression; Roblox Studio and Unity import evidence; rendered rig deformation preview.

## Integration status

- Ultimate AI Starter Bundle: proposal only; no bundle file modified.
- comfy-kit: recommended free local texture-generation companion; read-only delegation, verified generation and import; no owner files modified.
- blender-skills: recommended optional Blender skills provider; read-only catalog and delegation; tested v1.3.1 (`b1b21df`) on Blender 5.3.0; optimization/retopo/UV runner verified on the current Blender 5.3.0 installation; no upstream files modified.
- img2threejs and teardown: provider Git clones (v2.0.1, `a91262a`); the earlier candidate snapshots matched upstream and were retired to the Recycle Bin on 2026-11-13.
