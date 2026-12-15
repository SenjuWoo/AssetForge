# Quality assessment

How good the current version really is, scored from evidence. "Done" means the
tasks are finished; this file says whether the result is good. Re-assess after
every release or any change that touches what is scored here.

Version: 0.23.0
Commit: 0cf6440
Date: 2026-12-15
Assessor: owner session, from this version's command runs and inspected outputs, not from reading the code
Verdict: usable-with-gaps
Bar: glTF-Transform CLI and the Khronos validator for mesh checks; Substance/Blender bake workflows (selected-to-active, cage, map set) for baked maps; PrusaSlicer/Meshmixer-style printability analysis for print checks; Godot 4 and Unreal 5.9 import for meshes, morphs and clips; gh/uv for CLI contract, errors and reproducible verified releases

| Dimension | Score | Evidence |
|---|---|---|
| Works as asked (every requested feature, end to end) | 4 | cmd: full suite on the 0.23.0 source 754 OK / 2 skipped (694 s, `.venv` on the system Python 3.14.11, Blender/GIMP/FFmpeg/audio tests ran); the test modules edited after it re-run OK; `assetforge verify --json` (full) 20 checks, failures [] (1.5 s). run: `brief --json` 5.9 KB with 45 recipes and the engines list; `doctor --json` 5.1 KB (31 KB before), `--full` 23.6 KB; `capabilities` 4.8 KB, `providers` 3.5 KB, `recipes --json` 3.9 KB, `blender-skills` 6.0 KB; `run --json` without a recipe exits 2 with stderr empty and `next: assetforge run --help`. Engine evidence unchanged from 0.22.0 (Unreal 5.9 import PASS, Godot PASS). NOT_TESTED: rendering inside an engine, a live Unreal MCP handshake, Unity import (no licence). |
| Output quality (look, feel, sound, craft against the bar) | 3 | seen: (0.20.0 render, unchanged since) the baked organic GLB rendered in Cycles reads as a textured flesh tone with no black patches or seams; no asset built with `organic-hero` itself has been scored (PLAN Q1). Subsurface and sheen have no glTF map. |
| Robustness (errors, edge cases, bad input, other mods/apps) | 4 | cmd: every `--json` error is one envelope with `fix` and `next` and an empty stderr (tests for a missing argument, a mistyped command, a bad choice, a recipe error, a missing project); listings stay under 8 KB with every provider missing (mocked bare machine); `run(end_tree=True)` leaves no grandchild running (Windows job test), which fixes a teardown-film cleanup race seen once under load; `doctor`'s `install` check warns when the recorded Python or the `.venv` base is gone (unit tests). |
| Code and data health (structure, no dead or copied leftovers) | 4 | cmd: `ruff check --select F,E9 src tests scripts forge_mcp.py` clean; one output helper (`_emit`/`_dumps`) replaces 36 indented dumps; stale `VALIDATION.md`, `ROADMAP.md` and a committed Blender cache file removed; the full gate's log holds no stray job output. |
| Install, docs and packaging (a stranger can use it) | 4 | run: `Install.ps1` from Windows PowerShell 5.1 (PSModulePath cleared) rebuilt `.venv` from the base Python 3.14.11 instead of the Hermes-private one, Pillow/numpy and Node tools installed, PATH launcher reports 0.23.0; `-DryRun` with Hermes first on PATH skips it and picks the base Python; the built `AssetForge-0.23.0.zip` (180 files) holds every file AGENTS.md and README name and no STATE/PLAN/tests, and its `Install.ps1 -DryRun` runs. AGENTS.md is 5.8 KB with CLAUDE.md pointing at it. |
| Evidence (what was really run or seen, not assumed) | 4 | run: full suite, full verify, byte sizes of every listing, the installer under PowerShell 5.1 with and without a tool-private Python first on PATH, the release archive built and scanned; the full suite re-run on the release tree (754 OK / 2 skipped); hosted CI (11 jobs) and CodeQL green on `0cf6440`, alerts 0/0/0; the published zip byte-identical to the local rebuild, attestation verified, installed from the extracted zip and on this PC with `doctor` exit 0. NOT_TESTED: rendering in an engine, Unity import, a real MCP SDK client. |

Scores: 1 broken, 2 works in part, 3 works with clear gaps, 4 good with small
gaps, 5 matches the bar. A 4 or 5 needs evidence from running, seeing or
comparing the result, not from reading the code. The verdict can be no better
than the lowest score allows.

## Weakest points
- `organic-hero` packages the route that earned 8.5/10, but no asset made with it has been scored yet.
- SDF sculpts still need hand work for fine surface detail; noise and masks raise the floor, not the ceiling.
- Print checks are geometric: they do not slice, so overhangs and support needs are not judged.
- Generated pictures, audio, motion and 3D are not judged by the tool: a person must open each result, and `comfy-3d` has no live end-to-end proof.
- `engine-check --engine unreal` proves import, not rendering; the Unreal MCP route is not handshaken against a running editor; Unity cannot be batch-launched without an activated licence.

## Not checked
- Bakes at 4096 on production-size meshes; morph playback and baked materials rendered in an engine; a real MOSS stall on a busy GPU; Roblox/Unity import; a real MCP SDK client.

## Next to raise the score
- Build and score one organic hero end to end with `organic-hero`; render a baked GLB in Godot and Unreal and compare with Cycles; handshake a real Unreal MCP client against an open editor; compare print-qa against a slicer's report.
