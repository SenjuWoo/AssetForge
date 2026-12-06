# Quality assessment

How good the current version really is, scored from evidence. "Done" means the
tasks are finished; this file says whether the result is good. Re-assess after
every release or any change that touches what is scored here.

Version: 0.13.0
Commit: 5f9e761267ac
Date: 2026-12-06
Assessor: tinsel-alpha (Hermes code profile), from this release's command runs (2026-12-06 Kimodo text-to-motion), not from reading the code
Verdict: usable-with-gaps
Bar: glTF-Transform CLI and the Khronos validator for mesh checks; gh/uv for CLI contract, errors and reproducible verified releases

| Dimension | Score | Evidence |
|---|---|---|
| Works as asked (every requested feature, end to end) | 4 | cmd:.venv python -m unittest discover -s tests @ 439525f exit=0 (550 OK, 2 skipped); run: Blender Lab MCP live on Blender 5.3.0 (26 tools; execute_blender_code and get_objects_summary returned scene data; search_api_docs returned the real primitive_cube_add signature; same search proven through the toolbox parked entry in a fresh chat); run: dcc-mcp-blender live both routes (headless bootstrap: 51 skills, typed list_addons real data; GUI extension via gateway search→slug→call success); run: both new providers report available=true live (blender-lab-mcp 1.0.3, dcc-mcp-blender 0.2.30) and Hermes `mcp test` connects to both (26 and 4 tools). Live GPU generation (image, audio, 3D) not run this release; motion generation was: a real `motion-generate` run (Kimodo-SOMA-RP-v1.2, "a person walks forward and sits down", 3 s seed 7) exited 0 in 37 s via a local drop-in text-encoder folder filled from a public mirror snapshot — NPZ 90×77 finite, root travels 1.39 m, BVH 77 joints/90 frames. Retargeting a generated BVH onto a game armature is not yet a recipe (documented manual Blender step). |
| Output quality (look, feel, sound, craft against the bar) | 3 | seen: earlier showcase renders and QA sheets only; generated results carry a *-VISUAL NOT_TESTED check; no art review this release; the export re-import + pose-a-bone gate exists only as docs. |
| Robustness (errors, edge cases, bad input, other mods/apps) | 4 | run: verifier pass on 0.11.0 replayed 24 hostile .cmd args, process-tree kill and hostile GLBs; file: 0.11.0 audit, 86 findings fixed and verifier-checked (hostile GLB, .cmd quoting, timeouts, atomic writes); run: ~70 JSON error paths exit with the documented codes; provider parse rejects non-addon files and never executes the addon it reads — the two new detectors parse extension manifests read-only by exact id, treat a set env var as a decision, and their missing-addon/missing-server/missing-venv paths are unit-tested (test_providers 17 OK). |
| Code and data health (structure, no dead or copied leftovers) | 4 | cmd:assetforge verify --json @ 439525f exit=0 (17 checks, failures []); table-sync tests keep recipes/handlers/schema aligned; ten sweep candidates were tested and nine rejected with recorded reasons instead of being half-integrated (docs/UPSTREAM-EVALUATIONS.md), and the one test-driver defect found en route (undrained stdout pipe freezing GUI Blender) is documented in docs/PROVIDERS.md rather than shipped around. |
| Install, docs and packaging (a stranger can use it) | 4 | run: local `scripts/build_release.py HEAD --out release` clean @ 439525f (AssetForge-0.12.4.zip built); PATH install refreshed to 0.12.4 and reports it; docs examples dry-run. Hosted CI on the exact tagged commit, published-zip install and attestation verification follow the push/tag and are recorded in STATE.md. |
| Evidence (what was really run or seen, not assumed) | 4 | run: full suite and verify @ 439525f (above); live Blender Lab MCP + dcc-mcp-blender calls on Blender 5.3.0 by headless, GUI-gateway and toolbox routes (2026-12-06); upstream suites run on this machine (Lab unit tests, dcc 2,634 passed). NOT_TESTED: Lab screenshot/window tools in GUI mode (background mode only), dcc gateway `describe` object shapes beyond the proven search→slug→call path, engine import (Godot/Roblox) and rendered deformation never executed; blender-mcp get_scene_info/get_addon_status stall from 0.12.1 stands. |

Scores: 1 broken, 2 works in part, 3 works with clear gaps, 4 good with small
gaps, 5 matches the bar. A 4 or 5 needs evidence from running, seeing or
comparing the result, not from reading the code. The verdict can be no better
than the lowest score allows.

## Weakest points
- Generated pictures, audio and 3D are not judged by the tool: a user must open each result, and `comfy-3d` has no live end-to-end proof.

## Not checked
- Live image/audio/3D generation, Roblox/Godot editor import, rendered rig deformation, POSIX process-group kill: no idle GPU or target engine in this session; CI covers Linux only through the suite. (Motion generation is checked — see Works.)

## Next to raise the score
- Build the re-import + pose-a-bone export gate into `validate` for rigged meshes, and run `comfy-3d` live on an idle GPU.
