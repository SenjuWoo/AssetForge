# Quality assessment

How good the current version really is, scored from evidence. "Done" means the
tasks are finished; this file says whether the result is good. Re-assess after
every release or any change that touches what is scored here.

Version: 0.25.0
Commit: the v0.25.0 tag (release commit)
Date: 2026-12-17
Assessor: owner session, from this version's command runs and inspected outputs, not from reading the code
Verdict: usable-with-gaps
Bar: gltfpack's own CLI and three.js/Babylon loaders for web GLBs; Godot 4 NavigationServer3D (Recast) baking for navmeshes; Material Maker's own exporter for procedural PBR sets; Godot 4 + Jolt rigid-body behaviour for collision; glTF-Transform CLI and the Khronos validator for mesh checks; Substance/Blender bake workflows (selected-to-active, cage, map set) for baked maps; PrusaSlicer/Meshmixer-style printability analysis for print checks; Godot 4 and Unreal 5.9 import for meshes, morphs and clips; gh/uv for CLI contract, errors and reproducible verified releases

| Dimension | Score | Evidence |
|---|---|---|
| Works as asked (every requested feature, end to end) | 4 | cmd: full suite on the final 0.25.0 tree 810 OK / 2 skipped (Godot 4.8, Blender, Material Maker live tests ran); `assetforge verify --json` failures []; ruff clean. run: `tool-setup gltfpack` and `tool-setup terrain3d` real downloads with SHA-256 match; `glb-web` on the enchanted sword 830,584 -> 143,300 bytes with WEB-DECODE counting 21,856 drawn triangles as in the source (61 nodes, 12 materials kept), KTX2 and WebP texture runs on a textured scene; `navmesh-check` on one slab (361 m2, all NAV PASS, NAV-SAVED reloads), two slabs (NAV-CONNECTED WARNING, a stranded spawn FAIL, exit 5) and a pillar level; `probe` routes a level to navmesh-check by its transformed scene box; engine-check and physics-check unchanged on the shared Godot runner. NOT_TESTED: a browser loading the web GLB (GW2), Unity import (no licence), rendering inside an engine. |
| Output quality (look, feel, sound, craft against the bar) | 3 | seen: the navmesh island map (main island green, stray islands and the hollow-pillar interior coloured, spawn crosses) matches the level; the web GLB is gltfpack's own output, geometry proven by decode counts, but not looked at in a browser (WEB-RENDER NOT_TESTED) and Godot 4.8 refuses meshopt glTF (recorded, expected). Navmesh path quality (corridor widths, off-mesh links) is not judged. (0.24 unchanged) procedural materials not seen on a lit surface. |
| Robustness (errors, edge cases, bad input, other mods/apps) | 4 | cmd: verifier probes: bad textures/quality/simplify/slope/radius/cell values exit 6 with one envelope, a bad timeout exits 2, a wrong `GLTFPACK_EXE` or missing Godot exits 4 naming `tool-setup`, a wrong-hash `--archive` is refused even over an existing install; NaN spawns and non-JSON spawns files now fail with a clear message (verifier findings, fixed with tests); the source GLB's SHA-256 is unchanged after every run; listings stay under 8 KB with gltfpack missing. |
| Code and data health (structure, no dead or copied leftovers) | 4 | cmd: ruff clean; the four step registries agree (selfcheck); one shared `GodotProject` runner now carries import, physics and navmesh checks instead of three copies; `pins.py` replaces Material Maker's private download code. |
| Install, docs and packaging (a stranger can use it) | 4 | docs: RECIPES, PROVIDERS, CAPABILITIES, README (50 recipes, gltfpack row, `GLTFPACK_EXE`), THIRD-PARTY-NOTICES pinned-download table, UPSTREAM-EVALUATIONS rows for Recast, gltfpack, Terrain3D, FastNoiseLite. The release zip, its install and doctor on this PC are recorded in STATE.md after release. |
| Evidence (what was really run or seen, not assumed) | 4 | run: full suite and verify on the final tree; the live runs above with outputs inspected; an independent verifier pass (PASS, four low findings, all fixed and re-tested: NaN spawn, spawns-file message, direct `_scene_bbox` tests for rotation, matrix and parent chain, DECISIONS wording). NOT_TESTED: browser rendering of web GLBs, Unity import, a real MCP SDK client. |

Scores: 1 broken, 2 works in part, 3 works with clear gaps, 4 good with small
gaps, 5 matches the bar. A 4 or 5 needs evidence from running, seeing or
comparing the result, not from reading the code. The verdict can be no better
than the lowest score allows.

## Weakest points
- `glb-web` output is proven by decoding, not by a browser render (GW2 pending); Godot cannot import meshopt GLBs, so web outputs are for the web only.
- `navmesh-check` measures coverage, islands and spawn reachability, not path quality (narrow corridors, jump links, dynamic obstacles).
- `texture-procedural` opens a Material Maker window for a few seconds (no headless mode upstream) and always renders 2048 px; `TEX-VISUAL` stays NOT_TESTED until the material is seen on a surface.
- `physics-check` proves collision sanity in a drop test, not gameplay physics (joints, mass tuning, stacking).
- `organic-hero` packages the route that earned 8.5/10, but no asset made with it has been scored yet.
- Generated pictures, audio, motion and 3D are not judged by the tool: a person must open each result.
- `engine-check --engine unreal` proves import, not rendering; Unity cannot be batch-launched without an activated licence.

## Not checked
- Web GLBs in three.js/Babylon; navmesh agents walking a path; bakes at 4096 on production-size meshes; Roblox/Unity import; a real MCP SDK client.

## Next to raise the score
- GW2 browser proof for glb-web; NV2 navmesh over Terrain3D terrain; build and score one organic hero end to end; render a baked GLB in Godot and Unreal and compare with Cycles.
