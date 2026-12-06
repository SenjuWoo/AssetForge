# Plan

## Motion generation candidates (2026-12-06)

Goal: record the Kimodo / MotionBricks / ProtoMotions evaluation (full evidence in
`docs/UPSTREAM-EVALUATIONS.md`, 2026-12-06 section) and queue the one integration that belongs here.
No provider or recipe is added by this docs change: Kimodo cannot be verified on this machine until
the gated `meta-llama/Meta-Llama-3-8B-Instruct` text-encoder access exists.

| ID | Task | Status | Depends on | Verify | Evidence |
| --- | --- | --- | --- | --- | --- |
| M1 | `kimodo` provider detection (`ASSETFORGE_KIMODO_HOME`/`KIMODO_HOME`, isolated runtime dir like the audio runtimes): reports install, torch, and HF Llama access as separate facts; missing access is a WARNING naming the fix | complete | HF access granted | cmd:python -m unittest discover -s tests -p "test_motion.py" | cmd:python -m unittest discover -s tests -p "test_motion.py" @ working-tree exit=0 |
| M2 | `motion-setup kimodo`: build the isolated uv runtime (pinned Python 3.12 + CUDA torch; base Kimodo only, never the demo/G1/SMPL-X extras) and prove `kimodo_gen --help` plus its torch import | complete | M1 | cmd:assetforge doctor --json | cmd:assetforge motion-setup kimodo @ working-tree exit=0 (2026-12-06: Python 3.12 managed, torch 2.9.1+cu128, RTX 4080 SUPER CUDA true, runtime 4.9 GB) |
| M3 | `motion-generate` recipe: prompt/duration/seed/samples -> BVH (SOMA 77) + NPZ asset record under the one GPU lock. Recipe wired and stub-proven end to end; real generation proven 2026-12-06 via the drop-in route (NousResearch mirror snapshot, no HF account) | complete | Text-encoder route provided | cmd:assetforge run motion-generate (real prompt, BVH+NPZ on disk) | cmd:assetforge run motion-generate @ working-tree exit=0 (2026-12-06: "a person walks forward and sits down", 3 s seed 7, NPZ 90x77 root travels 1.39 m, BVH 77 joints/90 frames) |
| M5 | `motion-retarget` recipe: BVH onto a target GLB armature via Blender + blender-skills `blender-animation`, then GLB-013 and `engine-check` evidence (until then retargeting is the documented manual Blender step) | pending | M3 | cmd:python -m unittest discover -s tests | - |
| M4 | MotionBricks and ProtoMotions: rejected for AssetForge (runtime locomotion / RL training); revisit only as a sibling forge if in-engine runtime motion is ever wanted | complete | - | file:docs/UPSTREAM-EVALUATIONS.md | file:docs/UPSTREAM-EVALUATIONS.md 2026-12-06 section @ working tree |

## 0.12.1 - Blender MCP 2.5.0 sync (2026-12-05)

Goal: AssetForge reports the bundle-pinned Blender MCP (`mcp-for-blender@2.5.0`) like every other
provider — uvx presence, installed addon version/protocol, pinned refresh command — without ever
launching it; the verified Blender path stays headless.

| ID | Task | Status | Depends on | Verify | Evidence |
| --- | --- | --- | --- | --- | --- |
| B1 | `blender-mcp` provider in `providers.py`: pin constants, addon-dir discovery (env wins, newest version first), read-only addon parse, detector + aliases; doctor reports it as an optional WARNING-only provider | complete | - | cmd:python -m unittest discover -s tests -p "test_providers.py" | cmd:python -m unittest discover -s tests @ 4c34c25 exit=0 (545 OK, 2 skipped); ci run 47494978627 @ 4c34c25 success |
| B2 | Tests: current/outdated/missing addon, missing uvx, alias, env-dir precedence, non-addon file ignored | complete | B1 | cmd:python -m unittest discover -s tests -p "test_providers.py" | cmd:python -m unittest discover -s tests -p "test_providers.py" @ working tree exit=0 (12 OK incl. 4 new); full suite @ 4c34c25 exit=0 |
| B3 | Live measurement of the pinned server (safe mode, telemetry off): initialize + tools/list; addon refreshed 16 -> 18 via pinned install-addon (`.bak` kept) | complete | - | cmd:uvx mcp-for-blender@2.5.0 install-addon; MCP tools/list probe | tools/list: 12 tools, 25,218 compact schema bytes; safe-mode `execute_blender_code` print returned from live Blender 5.3 (2026-12-05); `get_scene_info`/`get_addon_status` timed out (180-240 s, Poly Haven status handler never completed) — NOT_TESTED |
| B4 | Docs/version: PROVIDERS, CAPABILITIES, THIRD-PARTY-NOTICES, UPSTREAM-EVALUATIONS, ROADMAP, CHANGELOG, VERSION mirrors | complete | B1 | file:CHANGELOG.md | file:CHANGELOG.md 0.12.1 @ 4c34c25; verify check version-mirrors PASS |
| B5 | Full local suite + `assetforge verify`, push, CI on exact SHA, alerts, tag v0.12.1, release asset verified, zip install + doctor | complete | B4 | cmd:python -m unittest discover -s tests | cmd:assetforge verify --json @ 4c34c25 exit=0 (17 checks); ci run 47494978627 success; release run 47495166601 success; sums 3/3; attestation exit=0; Windows rebuild equals asset (8a535ea4...f9ac); scratch zip install + PATH install 0.12.1, doctor exit=0 |

### Decisions

- Detection only, no launcher and no MCP client: the bundle's `engine-blender` profile owns registering
  the pinned uvx server in agent chats; AssetForge owns reporting whether it and its addon match.
- Available = uvx present AND addon protocol >= 18 (mirrors the gimp provider's exe + plug-in rule).
  "Server starts" versus "addon connected" stays explicit in the docs; detection makes no live call.

## 0.11.0 - owner upgrade audit (2026-12-03)

Goal: every audited defect fixed at its cause, the forge-standard gaps closed (`verify`, JSON errors,
doctor by cause, reproducible verified release), and the numbers in STATE.md improved or held.
Baseline @ `7b79202`: 444 tests OK / 2 skipped, 620 s; `--version` 395 ms; `doctor --json` 1.75 s;
`audio info` 1.59 s; wheel not reproducible; AGENTS.md 7,177 B. IDs: A = core engine audit,
B = providers/adapters/GLB audit, C = media/installer/docs audit, S = forge standard. Ranked by cost:
broken or untrue, fragile, slow, untidy. Verify for every code row is the full gate unless a row names
its own: `cmd:python -m unittest discover -s tests` (and `cmd:assetforge verify` once U-S1 lands).

### Broken or untrue

| ID | Task | Status | Depends on | Verify | Evidence |
| --- | --- | --- | --- | --- | --- |
| A1 | A FAILED job's output validates PASS and exports: record run checks on failure; `validate` FAILs a non-COMPLETE asset | complete | - | cmd:python -m unittest discover -s tests | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| A2 | `write_json`/`write_text`: retry `os.replace` on Windows sharing violation (1671/2000 failed under a reader) | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| A3 | `create_asset` claims the folder atomically (6 processes got one id) | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| A4 | Undeclared or misspelled `--input name=` is rejected with the declared names | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| A5 | Validation/budget failure inside a run exits 5, and `--json` prints the job + error | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| A6 | Required providers checked before any step runs | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| A7 | Input kind checked before an asset is created (exit 2, no junk asset) | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| A8 | Schemas accept what the code writes (`kind: audio`, null `artifact`); records validated in tests | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| A9 | `--json` on every command; errors as JSON on stdout with `--json`; no traceback exits | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| B1 | `util.run` timeout kills the whole process tree (timeout=2 took 12.1 s) | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| B2 | `.cmd`/`.bat` launch quotes every argument (`x&y` ran `y`; `%VAR%` expanded) | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| B3 | `validate_glb` never raises on hostile input (1e400 count, deep nesting, negative stride) | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| B4 | GLB-005 rejects negative offsets, strides and indices | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| B5 | External image URIs contained to the GLB folder (UNC/absolute/`..` refused, not opened) | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| B6 | `mesh-gameready` reports Blender's own error (payload checked before the file) | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| B7 | `mesh-gameready` works on instanced meshes (multi-user transform apply) | complete | B6 | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| B9 | Godot detection requires 4.x | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| B10 | Empty/UTF-16 VERSION or SKILL.md cannot crash detection | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| C1 | `video timecode` cannot hang when the encoder dies | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| C2 | 16-bit images scaled, not clipped to white | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| C3 | `image-finish` keeps palette transparency | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| C5 | One GPU lock around backend start + job for comfy images, music and 3D (field lesson: parallel generators) | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| C7 | `Update.ps1` keeps Pillow (`with_images` remembered) | complete | - | cmd:Install.ps1/Update.ps1 twice in a scratch copy | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| C8 | Update path for a release-zip install; companion file tells the truth | complete | C7 | same | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| C13 | No machine path in tracked text; guard test covers every tracked `.md` and backslash forms | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |

### Fragile

| ID | Task | Status | Depends on | Verify | Evidence |
| --- | --- | --- | --- | --- | --- |
| A10 | A bad project file in a parent folder does not break project-less commands | complete | A9 | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| A11 | `export --dry-run` writes nothing (and its test really asserts it) | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| A12 | `validate` judges the deliverable mesh; `source` meshes are informational | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| A13 | Export exit code by exception type, not message text | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| A14 | A run whose saved checks hold a FAIL exits 5 | complete | A5 | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| A20 | One broken project recipe does not block the others | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| B8 | A set `*_EXE` variable is probed alone and reported, never bypassed | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| B11 | GIMP: image id re-resolved before every indexed call and before close | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| B13 | Temporary SwarmUI/ComfyUI and audio workers die with AssetForge (job object) | complete | B1 | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| B15 | A found-but-failing tool reports its own output, not "not on PATH" | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| B16 | Node available only when `node --version` works | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| B19 | GIMP reply size capped; no quadratic re-parse | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| B20 | GIMP open/close inside the try; close failure does not hide the error | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| B21 | Subprocess output decoded as UTF-8 with replacement | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| B22 | `.dae` offered only when Blender has the importer | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| C4 | EXIF orientation applied on open | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| C10 | Zero duration, timeout and OSError in `video`/`audio` are errors with exit 6, not tracebacks | complete | A9 | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| C11 | `video frames` clears stale frames | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| C12 | Odd-sized video encodes (even-dimension scale) | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| C14 | `.ogg` from `assetforge audio` is Vorbis; export checks the codec | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| C15 | MOSS model freed before CLAP loads | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| C16 | Offline miss in Whisper/CLAP retried online once | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| C17 | `bar_levels` checks FFmpeg's exit and a missing ffprobe | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| C21 | Installer pins `Pillow>=10.3` | complete | - | scratch install | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| C22 | Installer finds Python through `py -3` and reports the probe output | complete | - | scratch install | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| C23 | POSIX launcher is executable (git mode) | complete | - | cmd:git ls-files -s assetforge | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| C34 | `--link` re-stats before replace and sweeps `.aflink` | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| D1 | `requires-python >=3.11` (3.10 EOL 2026-10); CI 3.11-3.15; SPDX `license = "MIT"`, setuptools >=77.0.3; Pillow `getdata` deprecation | complete | - | CI on the SHA | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |

### Slow or wasteful

| ID | Task | Status | Depends on | Verify | Evidence |
| --- | --- | --- | --- | --- | --- |
| A15/B14 | `providers.get(id)` probes one tool; full sweep runs in threads; GIMP port probe 0.1 s | complete | - | before/after ms | `detect()` 1320 -> 300 ms, `get("ffmpeg")` 1320 -> 55 ms; cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| S4 | Lazy imports in `cli.py` (195 ms import; exporters/runner/adapters/urllib eager) | complete | - | before/after ms | cli import 195 -> 26.5 ms, `--version` 282 -> 134 ms; cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| A16 | Manifest saved once per step, not per file; one hash per input | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| A17 | `export` reuses a validation whose artifact hashes still match | complete | A11 | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| B12 | `find_running` probes ports in parallel (28 s -> under 1 s) | complete | - | before/after s | `find_running` 28.15 -> 0.26 s; cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| B17/B18 | GLB: index decode bounded by the cap; one parse per validate | complete | - | gate | `validate_glb` 6M indices 0.83 -> 0.041 s; cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| C19 | `audio trim` scans a buffer, not a Python list of every sample | complete | - | gate | 10-min clip 15.3 s / 1337 MiB -> 1.85 s / 60 MiB; cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| C20 | Atlas budget checked before frames are decoded | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| S5 | AGENTS.md cut to what changes a decision; detail on demand in docs | complete | - | bytes before/after | 7,177 -> 6,368 B; cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |

### Untidy and standard gaps

| ID | Task | Status | Depends on | Verify | Evidence |
| --- | --- | --- | --- | --- | --- |
| S1 | `assetforge verify [--quick]`: every self-check, ends with a `failures` list | complete | A9 | cmd:assetforge verify --json | cmd:assetforge verify --json @ 866190b exit=0 (17 checks, 0 failures); cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| S2 | `doctor` grouped by cause (toolchain, providers, payload) with a fix per failure; exit 5 on FAIL (A22) | complete | A9 | cmd:assetforge doctor --json | cmd:assetforge doctor --json @ 2299d65 exit=0 (repo, PATH and scratch zip install); cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| S3 | Release workflow: zip built in CI from the tag, built twice, SHA256SUMS, manifest/receipt, attestation; installer run twice in CI (C26) | complete | - | CI on the SHA | release run 47209011665 @ 2299d65 success; `sha256sum -c` 3/3 OK; `gh attestation verify` exit=0; cmd:python scripts/build_release.py v0.11.0 @ 866190b exit=0, bytes equal the published asset; cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| S6 | `uabs-companion.json`, `SECURITY.md`, `DECISIONS.md`; `.tools` pinned with a lockfile and `npm ci` (C27) | complete | - | file | file:uabs-companion.json, SECURITY.md, DECISIONS.md, node-tools/package-lock.json; cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| A18/A19/A21 | Failing check named in the message; did-you-mean for recipe/param; `recipes show ID` | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| A23/A24 | Dead `--engine`, `default_profile`; `routes` shape; image step tables complete | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| A25/B26 | Table-sync test (HANDLERS / STEP_NAMES / schema enum); tests for untested adapters | complete | - | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| B23/B24/B25/B27 | Tool output in two error paths; validator version; one `stop_tree`/`console_exe`; DDS header read | complete | B1 | gate | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| C24/C25 | `INSTALLATION.json` without BOM; `Install.ps1 -Rollback` | complete | C7 | scratch install | scratch install from the published zip: Install.ps1 exit=0; ci `installer and updater` job @ 2299d65 success; cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| C28-C33 | README counts/table/synopsis, audio size, check-ID tables, undocumented params, `eol=lf`, dead links in the zip | complete | - | file:README.md, docs/ | cmd:python -m unittest discover -s tests @ 866190b exit=0 (539 OK, 2 skipped, 259 s); ci run 47208506703 @ 2299d65 success |
| W1 | Workspace: `prune_backups.py` report (0 items); `dist/` (0.9.2, 0.9.3), `build/`, egg-info (git-ignored build output) removed after the owner agreed | complete | owner's OK | cmd:prune_backups.py; folders absent | removed 2026-12-03; cmd:assetforge verify --quick --json @ 82c4b38 exit=0 afterwards |

### Decisions

- Findings with file:line, reproducer output and the proposed fix are the three audit reports of
  2026-12-03 (core 25, providers 27, media/installer/docs 34); the tables above carry each one.
  Reproducers live in the session scratch, not the repo; each broken-tier fix gets a regression test.
- **One GPU lock, reentrant in-process.** comfy images/music/3D and audio workers take the same
  `gpu.lock`; a nested entry in the holding process does not lock again (audio-music runs CLAP inside
  its own job). This answers the parallel-batches lesson: AssetForge never starts two generators in one
  invocation, the gap was two invocations racing the backend start.
- **Python floor 3.11.** 3.10 is end-of-life and was never in CI; Pillow 13 needs 3.11.
- **Exit codes stay 0/2/3/4/5/6.** `doctor` FAIL moves from 1 to 5; unexpected errors map to 6.
- **Release bytes come from CI.** `git archive` is reproducible on one machine but line endings
  depend on the checkout; `* text=auto eol=lf` plus a CI build removes the machine from the result.

## 0.9.2 - GIMP provider through gimp-mcp (2026-11-29)

Goal: AssetForge can delegate raster edits to GIMP 3 through the gimp-mcp plug-in's local
server, with two recipes (`gimp-cutout`, `gimp-text`), a detected provider, tests and a release.

| ID | Task | Status | Depends on | Verify | Evidence |
| --- | --- | --- | --- | --- | --- |
| G1 | `gimp.py`: TCP client for the plug-in protocol, config/port discovery, `cutout()` and `text()` op sequences, alpha stats | complete | - | cmd:python -m unittest tests.test_gimp | cmd:python -m unittest discover -s tests -p "test_gimp.py" (local 2026-11-29): 12 OK |
| G2 | `providers.py`: GIMP exe + version + plug-in + live-server detection | complete | G1 | cmd:assetforge doctor | cmd:assetforge doctor (local 2026-11-29): gimp PASS 3.2.6, plug-in found, server running |
| G3 | `runner.py`: `gimp.cutout`, `gimp.text` handlers, HANDLERS/STEP_PROVIDERS, GimpError in the failed-job tuple | complete | G1 | cmd:python -m unittest tests.test_gimp | same 12-test run; both recipes SUCCEEDED through the CLI |
| G4 | Recipes `gimp-cutout`, `gimp-text`; STEP_NAMES; recipe schema enum | complete | G3 | cmd:python -m unittest tests.test_recipes | cmd:python -m unittest discover -s tests -p "test_recipes.py" (local): 5 OK; test_schemas 4 OK |
| G5 | `tests/test_gimp.py`: stub plug-in server, wire format, detection, both recipes, live tests skipped without GIMP | complete | G1-G4 | cmd:python -m unittest tests.test_gimp | 12 OK, live tests ran against GIMP 3.2.6 |
| G6 | Docs, CHANGELOG, version 0.9.2 (VERSION, pyproject, `__init__`), STATE, VALIDATION | complete | G1-G5 | cmd:assetforge --version | cmd:assetforge --version (local): 0.9.2; wheel + sdist 0.9.2 built |
| G7 | Full local suite + live runs of both recipes against GIMP 3.2.6 | complete | G6 | cmd:python -m unittest discover -s tests | cmd:python -m unittest discover -s tests (local 2026-11-29): 382 OK, 2 skipped; gimp-cutout and gimp-text SUCCEEDED, outputs inspected from the pixels and looked at |
| G8 | Push, CI green on the exact SHA, alerts, tag v0.9.2, zip, publish, re-download and compare | complete | G7 | cmd:gh run list --commit <sha> | cmd:gh api commits/a053502/check-runs @ a053502: 11/11 success; 0 Dependabot / 0 code-scanning / 0 secret-scanning; asset SHA-256 `8c88d1c5…fba6a1` re-downloaded and matched; extracted, `Install.ps1 -WithImages`, `assetforge.cmd --version` 0.9.2, doctor exit 0 |

### Decisions

- Talk to the plug-in's TCP protocol directly instead of spawning the MCP stdio server: the
  protocol is documented in the plug-in itself and adds no MCP client dependency.
- `available` means GIMP + plug-in installed; the live server is a `details.server_running`
  flag, because a closed GIMP is a start-it message, not an install problem.
- Cutout keeps the source size (no trim) and always exports PNG with alpha (`flatten=false`).
- Never close images the recipe did not open.

## 0.9.1 - field reports and presentation (2026-11-25)

| ID | Task | Status | Depends on | Verify | Evidence |
| --- | --- | --- | --- | --- | --- |
| P1 | CI token read-only (code-scanning alerts 1-2) | complete | - | cmd:gh api code-scanning/alerts?state=open | cmd:gh api @ 587c9d5: 0 open |
| P2 | Repeated text gets its own seeds (`take_seeds`) | complete | - | cmd:python -m unittest tests.test_audio | cmd:python -m unittest discover -s tests @ 0edfd8f exit=0 (369 OK, 2 skipped) |
| P3 | GPU lock for audio workers (`gpu_lock`, `ASSETFORGE_AUDIO_GPU_WAIT`) | complete | - | cmd:python -m unittest tests.test_audio | same run; stub-tested only |
| P4 | Failed batch names its saved takes | complete | - | cmd:python -m unittest tests.test_audio | same run; `audio-process --input <folder>` ran on two WAVs |
| P5 | README presentation pass, `docs/CAPABILITIES.md`, real-run images | complete | - | read every PNG | images in `docs/presentation/` |
| P6 | Release 0.9.1 | complete | P1-P5 | cmd:gh run list --commit <sha> | CI 7/7 green on `0edfd8f`; asset SHA-256 `8f1867a9…8ea3` matched; zip install doctor exit 0 |

## 0.9.0 - cover what a text-and-code agent cannot make (2026-11-17)

Goal: an agent that can only write text and code gets every 2D asset it needs from AssetForge:
textures (through comfy-forge), PBR map sets, cut-out sprites, pixel art, sprite sheets, and
sprites rendered from a 3D model at the game's camera. Status: `pending` / `complete` / `blocked`.
A task is `complete` only when its Verify passed; Evidence records `cmd @ sha exit=n`.

| ID | Task | Status | Depends on | Verify | Evidence |
| --- | --- | --- | --- | --- | --- |
| T1 | `texture.py`: seamless tiling (`make_tileable`), seam metric (`TEX-SEAM`) | complete | - | cmd:python -m unittest discover -s tests -p "test_texture.py" | cmd:python -m unittest discover -s tests @ 809fa8d exit=0 (365 OK, 2 skipped) |
| T2 | `texture.py`: PBR set from a colour map (height, normal, roughness, AO, metallic, ORM, material.json) | complete | T1 | cmd:python -m unittest discover -s tests -p "test_texture.py" | cmd:python -m unittest discover -s tests @ 809fa8d exit=0 (365 OK, 2 skipped) |
| T3 | `sprites.py`: cut-out (background key + border flood fill, feather, decontaminate, trim, anchor) | complete | - | cmd:python -m unittest discover -s tests -p "test_sprites.py" | cmd:python -m unittest discover -s tests @ 809fa8d exit=0 (365 OK, 2 skipped) |
| T4 | `sprites.py`: pixel art (downscale, fixed palettes or `.hex`, dither, preview) | complete | T3 | cmd:python -m unittest discover -s tests -p "test_sprites.py" | cmd:python -m unittest discover -s tests @ 809fa8d exit=0 (365 OK, 2 skipped) |
| T5 | `sprites.py`: sheet slicing (grid and alpha islands) | complete | T3 | cmd:python -m unittest discover -s tests -p "test_sprites.py" | cmd:python -m unittest discover -s tests @ 809fa8d exit=0 (365 OK, 2 skipped) |
| T6 | `sprite-render`: Blender renders a GLB in N facings at a camera pitch, per animation, with anchor and sheet | complete | - | cmd:python -m unittest discover -s tests -p "test_sprite_render.py" | cmd:python -m unittest discover -s tests @ 809fa8d exit=0 (365 OK, 2 skipped) |
| T7 | comfy-forge images: `steps`/`cfg` pass-through, SwarmUI started for the job when none runs, messages say comfy-forge | complete | - | cmd:python -m unittest discover -s tests -p "test_*.py" | cmd:python -m unittest discover -s tests @ 809fa8d exit=0 (365 OK, 2 skipped) |
| T8 | Recipes `texture-tileable`, `texture-pbr`, `texture-generate`, `image-cutout`, `sprite-generate`, `pixel-art`, `sprite-slice`, `sprite-render`; runner handlers, STEP_PROVIDERS, schema | complete | T1-T7 | cmd:python -m unittest discover -s tests -p "test_*.py" | cmd:python -m unittest discover -s tests @ 809fa8d exit=0 (365 OK, 2 skipped) |
| T9 | Export: sidecar data (atlas.json, sprites.json, material.json) ships, stale files cleared, name collisions refused | complete | T8 | cmd:python -m unittest discover -s tests -p "test_exporters.py" | cmd:python -m unittest discover -s tests @ 809fa8d exit=0 (365 OK, 2 skipped) |
| T10 | Bugs found in the read: image size bounds, atlas frame cap, `name=path` input message (exit 2), probe routes for the new recipes | complete | T8 | cmd:python -m unittest discover -s tests -p "test_*.py" | cmd:python -m unittest discover -s tests @ 809fa8d exit=0 (365 OK, 2 skipped) |
| T11 | DDS and TGA output for `image-prep` (ImageMagick writes DDS) | complete | T10 | cmd:python -m unittest discover -s tests -p "test_images.py" | cmd:python -m unittest discover -s tests @ 809fa8d exit=0 (365 OK, 2 skipped) |
| T12 | Real runs: texture-generate through SwarmUI, texture-pbr, sprite-render on the showcase sword, sprite-generate | complete | T8 | file:VALIDATION.md | file:VALIDATION.md (0.9.0 section) @ 809fa8d |
| T13 | Docs (README, AGENTS, RECIPES, TEXTURES-SPRITES, UPSTREAM-EVALUATIONS, ROADMAP), version 0.9.0, changelog, STATE | complete | T12 | cmd:python -m unittest discover -s tests | cmd:python -m unittest discover -s tests @ 809fa8d exit=0 (365 OK, 2 skipped); docs and CHANGELOG in the commit |
| T15 | Field report: `mesh-gameready` output fails GLB-014 (zero tangents after the collapse); `repair_unit_vectors` | complete | - | cmd:python -m unittest discover -s tests -p "test_glb_repair.py" | cmd:python -m unittest discover -s tests @ 809fa8d exit=0 (365 OK, 2 skipped) |
| T16 | `comfy-3d` recipe over comfy-forge 0.11.0 `model3d.py`; optional `generate` flags probed from its `param()` block | complete | T8 | cmd:python -m unittest discover -s tests -p "test_comfy_forge.py" | cmd:python -m unittest discover -s tests @ 809fa8d exit=0 (365 OK, 2 skipped) |
| T14 | Push, CI green on the exact SHA, alerts checked, release asset verified, installed, doctor | complete | T13 | cmd:gh run list --commit <sha> | cmd:gh run view 44202681239 @ 809fa8d exit=0 (7/7 jobs success); release v0.9.0 asset SHA-256 b471245e…efa9 re-downloaded and matched; zip install doctor exit=0; 0 Dependabot / 0 secret-scanning alerts |

### Decisions

- **spritecast is not a provider.** Its drawing step is the OpenAI Images API and its characters need Tripo or Meshy keys; it is a Claude Code plugin, not a CLI contract. The idea worth having is the 3D guide rendered at the game's exact camera. `sprite-render` does that natively with Blender, and any redraw goes through comfy-forge.
- **Pillow only, no numpy.** `ImageChops.offset` wraps, so tiling-correct derivatives and seam checks need no array library. Core keeps zero hard dependencies.
- **Derived PBR maps are labelled as derived.** Height, normal, roughness and AO computed from a colour map are approximations; `TEX-DERIVED` is `NOT_TESTED` until someone looks.
- **comfy-forge keeps generation.** AssetForge calls `image-stack.ps1 generate`; it may start comfy-forge's SwarmUI for one job (as it already does with ComfyUI for music) and stops it afterwards. Flags comfy-forge does not expose (negative prompt, init image, tiling) are filed as a field report there, not patched from here.
- **Image to 3D stays in comfy-forge.** Its Pixal3D templates have no CLI; a UI-graph converter here would duplicate its ownership. Field report filed; `mesh-gameready` remains the hand-off.
- **Sidecar role `data`.** Files an engine needs beside a texture (frame rectangles, anchors, material maps) are artifacts with role `data` and are exported; reports stay evidence.

### Assumptions

- Blender 5.3 renders Workbench with a transparent film in background mode on this machine (checked by T6).
- SwarmUI accepts `--port` and `--launch_mode none` (checked by T12 before T7 is called complete).

### Risks

- SwarmUI start time and first model load can exceed a short timeout: default 900 s, raised by the caller.
- glTF animations import as NLA tracks; a file with unusual action layout renders its rest pose and says so (`SPRITE-ANIM` WARNING).

## History

Status values in the tables below are the older scheme: **VERIFIED** (executed with evidence), **IMPLEMENTED / UNVERIFIED** (code exists, real integration not exercised), **PLANNED**, **BLOCKED**.

## Phase 0 — foundation

| ID | Task | Depends | Status | Verification | Evidence |
| --- | --- | --- | --- | --- | --- |
| F0-01 | Repository foundation, CLI, project/asset/job storage | — | VERIFIED | `python -m assetforge --version`, `doctor`, `recipes`, `init` | CLI/navigation tests; installer doctor |
| F0-02 | Versioned JSON schemas for asset, recipe, job, validation, export | F0-01 | VERIFIED | schema tests with `jsonschema` | `tests/test_schemas.py` |
| F0-03 | Test suite and CI definition | F0-01 | VERIFIED locally / CI not executed remotely | `python -m unittest discover -s tests`; `.github/workflows/ci.yml` | final suite result in `VALIDATION.md` |
| F0-04 | Windows installer/update/start scripts with staged rollback | F0-01 | VERIFIED | `Install.ps1`; `assetforge.cmd doctor` | `.venv` created, doctor exit `0` |
| F0-05 | README, licensing, architecture, provider, recipe docs | F0-01 | VERIFIED | document review; public-path test | `README.md`, `docs/`, `LICENSE` |

## Phase 1 — real MVP

| ID | Task | Depends | Status | Verification | Evidence |
| --- | --- | --- | --- | --- | --- |
| P1-01 | Image inspection, resize, re-encode, alpha, thumbnail | F0-01 | VERIFIED | `image-prep` unit and CLI tests | `tests/test_images.py`, `tests/test_cli.py` |
| P1-02 | GLB inspection and structural validation | F0-01 | VERIFIED | valid/corrupt/degenerate fixtures | `tests/test_glb.py` |
| P1-03 | Optional Khronos glTF validation | P1-02 | VERIFIED when installed | official report on fixtures | `GLB-014` official `PASS` |
| P1-04 | Conservative GLB optimization | P1-02 | VERIFIED | single-node and textured multi-node E2E | `tests/test_cli.py`; structure preserved |
| P1-05 | Roblox, Godot, generic export packaging | P1-04 | VERIFIED packaging / engine import NOT_TESTED | export records and hashes | `tests/test_exporters.py`, CLI E2E |
| P1-06 | Blender background adapter | F0-01 | VERIFIED | real Blender 5.2.3 smoke and upstream pipeline | `blender-sample` job `SUCCEEDED`; `blender-pipeline` 108 tris |
| P1-07 | img2threejs technical probe | F0-01 | VERIFIED probe / reconstruction PLANNED | real external probe run | `img2threejs-probe` job `SUCCEEDED` |
| P1-08 | comfy-kit generation and import | F0-01 | VERIFIED | real generation and import | `comfy-generate` and `comfy-import` jobs `SUCCEEDED` |
| P1-09 | Bundle companion proposal | F0-05 | VERIFIED documentation / not applied | fragment + contract review | `integration/COMPANIONS.asset-forge.json` |
| P1-10 | Examples and standalone smoke | P1-01, P1-02 | VERIFIED | fresh project outside repo | `examples/`, `VALIDATION.md` |

## Review corrections

| ID | Finding | Status | Verification |
| --- | --- | --- | --- |
| R-01 | Jobs must finalize on adapter, GLB, storage, subprocess and unexpected errors | VERIFIED | failure-path tests in `tests/test_runner.py`; real comfy-kit model failure recorded as `FAILED` |
| R-02 | Execute against project-owned input copies; retain originals as provenance only | VERIFIED | copied-input test; `Context` refuses an unowned file |
| R-03 | Export must use an explicit primary artifact, not artifact order | VERIFIED | reversed-order primary test |
| R-04 | Reject absolute, `../`, missing and symlink artifact paths | VERIFIED | `tests/test_exporters.py`; symlink test skipped on Windows without symlink privilege |
| R-05 | Representative GLB with multiple nodes, materials and a texture | VERIFIED | `make_textured_glb`; optimization preserves counts |
| R-06 | Do not modify the bundle or comfy-kit; do not delete the candidate checkouts | VERIFIED | only documentation and external read-only execution |
| R-07 | Input-copy/setup failures must not leave orphaned assets or `RUNNING` jobs | VERIFIED | job is created before copying; copy failure marks job and asset `FAILED`; focused test |
| R-08 | Sprite atlas must not truncate frames; copy sources, record hashes, bound resources | VERIFIED | 65-frame rejection test; frame copies and job provenance asserted; side/pixel/padding/column limits tested |
| R-09 | Export image-only assets without a GLB | VERIFIED | Generic, Godot and Roblox texture packages; no engine import claimed |
| R-10 | ORM mismatch must be explicit, with channel/color guidance | VERIFIED | mismatch fails with `resize=true` guidance; opt-in resize warns; docs state linear-data mapping |

## Phase 2+ — planned

| ID | Task | Status |
| --- | --- | --- |
| P2-01 | Material Maker / PBR material interchange | PLANNED |
| P2-02 | Krita/Inkscape manual-editor workflows | PLANNED |
| P2-03 | Sprite sheets and texture atlases | VERIFIED (image pipeline; editor integration pending) |
| P2-04 | ORM material channel packing | VERIFIED |
| P2-05 | img2threejs deterministic spec-to-Three.js codegen | VERIFIED |
| P2-06 | blender-skills provider, catalog and routing | VERIFIED |
| P2-07 | Blender pipeline with mandatory QA gate and review evidence | VERIFIED |
| P2-08 | Imported `.blend` QA recipe | VERIFIED |
| P3-01 | TripoSR image-to-3D provider, isolated environment | PLANNED |
| P3-02 | Rigging validation interfaces and UniRig adapter | PLANNED |
| P3-03 | teardown simulation/presentation module | VERIFIED (0.6.0: `teardown-build`, `teardown-film`) |
| P3-04 | Audio: voice lines, sound effects, finishing, sound export | VERIFIED (0.7.0: `audio-voice`, `audio-sfx`, `audio-process`, `audio-setup`, `minecraft` target) |
| P3-05 | Music generation | VERIFIED (0.8.0: `audio-music` through comfy-forge, temporary or running ComfyUI) |
| P4-01 | Additional export profiles (Unity, Unreal, web, Skyrim) | PLANNED |
| P4-02 | MCP server over the same service layer | PLANNED |
| P4-03 | Remote GPU execution | PLANNED |

## Next executable task

Releases through `v0.8.2` are published from green commits. Before the next release, run the full local suite with real providers and hosted CI on the exact commit, and publish only after both pass. The next engineering priority is the reference-image-to-3D-to-engine workflow in `ROADMAP.md`, not another provider.
