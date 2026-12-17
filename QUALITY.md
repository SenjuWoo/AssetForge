# Quality assessment

How good the current version really is, scored from evidence. "Done" means the
tasks are finished; this file says whether the result is good. Re-assess after
every release or any change that touches what is scored here.

Version: 0.24.0
Commit: edf669d
Date: 2026-12-17
Assessor: owner session, from this version's command runs and inspected outputs, not from reading the code
Verdict: usable-with-gaps
Bar: Material Maker's own exporter for procedural PBR sets; Godot 4 + Jolt rigid-body behaviour for collision; glTF-Transform CLI and the Khronos validator for mesh checks; Substance/Blender bake workflows (selected-to-active, cage, map set) for baked maps; PrusaSlicer/Meshmixer-style printability analysis for print checks; Godot 4 and Unreal 5.9 import for meshes, morphs and clips; gh/uv for CLI contract, errors and reproducible verified releases

| Dimension | Score | Evidence |
|---|---|---|
| Works as asked (every requested feature, end to end) | 4 | cmd: full suite on the 0.24.0 tree 776 OK / 2 skipped (incl. a bare-machine listing-size regression test after CI caught doctor at 8,259 bytes) (Blender, Godot, Material Maker live tests ran); `assetforge verify --json` failures []. run: `texture-procedural` bricks/beehive for godot, godot-orm and unreal at 2048, 1024 and 512 px: `MM-EXPORT` PASS, every `TEX-MAP` PASS, about 5 s per export after a one-time 64 s shader warm-up; `mesh-collision` on the Blender sample (56-point hull, at rest 1.15 s), a 2048-vertex sphere (hull capped to 45 of 48 points, at rest 2.15 s), the enchanted sword in `mode=single` and per-mesh with `max_points=8` (61 hulls), all `PHYS-*` PASS with `JoltPhysicsServer3D` registered; `material-maker-setup --list` and the setup on an existing install. NOT_TESTED: the 110 MB download path of `material-maker-setup` (the same zip was fetched and SHA-checked by hand), rendering inside an engine, a live Unreal MCP handshake, Unity import (no licence). |
| Output quality (look, feel, sound, craft against the bar) | 3 | seen: the bricks (godot) and beehive (godot-orm) map sheets: real brick and hex albedo, matching height, a normal map with outward-blue base and consistent bevels, a plausible ORM; the maps are Material Maker's own, so they match its exporter by construction, but no material has been looked at on a lit surface (`TEX-VISUAL` NOT_TESTED). Drop tests settle like real props (box ~1 s, sphere rolls ~2 s). (0.20.0 render, unchanged since) the baked organic GLB reads as textured flesh; no `organic-hero` asset scored (PLAN Q1). |
| Robustness (errors, edge cases, bad input, other mods/apps) | 4 | cmd: every `--json` error is one envelope with `fix` and `next` and an empty stderr (tests for a missing argument, a mistyped command, a bad choice, a recipe error, a missing project); listings stay under 8 KB with every provider missing (mocked bare machine); `run(end_tree=True)` leaves no grandchild running (Windows job test), which fixes a teardown-film cleanup race seen once under load; `doctor`'s `install` check warns when the recorded Python or the `.venv` base is gone (unit tests). |
| Code and data health (structure, no dead or copied leftovers) | 4 | cmd: `ruff check --select F,E9 src tests scripts forge_mcp.py` clean; one output helper (`_emit`/`_dumps`) replaces 36 indented dumps; stale `VALIDATION.md`, `ROADMAP.md` and a committed Blender cache file removed; the full gate's log holds no stray job output. |
| Install, docs and packaging (a stranger can use it) | 4 | run: `Install.ps1` from Windows PowerShell 5.1 (PSModulePath cleared) rebuilt `.venv` from the base Python 3.14.11 instead of the Hermes-private one, Pillow/numpy and Node tools installed, PATH launcher reports 0.23.0; `-DryRun` with Hermes first on PATH skips it and picks the base Python; the built `AssetForge-0.23.0.zip` (180 files) holds every file AGENTS.md and README name and no STATE/PLAN/tests, and its `Install.ps1 -DryRun` runs. AGENTS.md is 5.8 KB with CLAUDE.md pointing at it. |
| Evidence (what was really run or seen, not assumed) | 4 | run: full suite and full verify on the final tree, `Install.ps1 -DryRun`, `build_release.py HEAD`; live Material Maker, Blender and Godot runs listed above with the map sheets looked at; Jolt proven by a probe (`JoltPhysicsServer3D` registered with the setting, absent without); an independent verifier pass (PASS; its five low findings fixed: zip containment, archive check on an existing install, stale override path, skipped and over-cap hulls reported). Hosted CI, the release zip and the install on this PC are recorded in STATE.md after release. NOT_TESTED: rendering in an engine, Unity import, a real MCP SDK client. |

Scores: 1 broken, 2 works in part, 3 works with clear gaps, 4 good with small
gaps, 5 matches the bar. A 4 or 5 needs evidence from running, seeing or
comparing the result, not from reading the code. The verdict can be no better
than the lowest score allows.

## Weakest points
- `texture-procedural` opens a Material Maker window for a few seconds (no headless mode upstream) and always renders 2048 px; `TEX-VISUAL` stays NOT_TESTED until the material is seen on a surface.
- `physics-check` proves collision sanity in a drop test, not gameplay physics (joints, mass tuning, stacking).
- `organic-hero` packages the route that earned 8.5/10, but no asset made with it has been scored yet.
- SDF sculpts still need hand work for fine surface detail; noise and masks raise the floor, not the ceiling.
- Print checks are geometric: they do not slice, so overhangs and support needs are not judged.
- Generated pictures, audio, motion and 3D are not judged by the tool: a person must open each result, and `comfy-3d` has no live end-to-end proof.
- `engine-check --engine unreal` proves import, not rendering; the Unreal MCP route is not handshaken against a running editor; Unity cannot be batch-launched without an activated licence.

## Not checked
- Bakes at 4096 on production-size meshes; morph playback and baked materials rendered in an engine; a real MOSS stall on a busy GPU; Roblox/Unity import; a real MCP SDK client.

## Next to raise the score
- Build and score one organic hero end to end with `organic-hero`; render a baked GLB in Godot and Unreal and compare with Cycles; handshake a real Unreal MCP client against an open editor; compare print-qa against a slicer's report.
