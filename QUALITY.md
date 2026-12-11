# Quality assessment

How good the current version really is, scored from evidence. "Done" means the
tasks are finished; this file says whether the result is good. Re-assess after
every release or any change that touches what is scored here.

Version: 0.19.1
Commit: 2f38c1e
Date: 2026-12-11
Assessor: owner session, from this release's command runs and inspected outputs, not from reading the code
Verdict: usable-with-gaps
Bar: glTF-Transform CLI and the Khronos validator for mesh checks; PrusaSlicer/Meshmixer-style printability analysis (watertight, voids, islands, wall holes) for print checks; blender-skills retarget and Godot 4 import for motion; gh/uv for CLI contract, errors and reproducible verified releases

| Dimension | Score | Evidence |
|---|---|---|
| Works as asked (every requested feature, end to end) | 4 | cmd:python -m unittest discover -s tests on the 0.19.1 tree exit=0 (672 OK, 2 skipped, 569s, Blender tests ran; the three sealed-hollow causes re-run after the last test edit); run: `sdf-sculpt` open hollow bust through the CLI, every PRINT-* PASS, official glTF validator 0 errors; sealed twin exit 5 PRINT-VOIDS; `print-qa` on the sculpt `.blend` (wall holes PASS from stored rim) and STL (NOT_TESTED, no attribute); `blender-flatten` Mix cube base colour 0.625/0.1/0.275, name kept, source bytes unchanged; `blender-clay-sheet` with reference on OptiX; `validate` loose GLB mode=file PASS; Whisper large-v3-turbo transcribed a 35 s take in the speech runtime (raised before the fix). |
| Output quality (look, feel, sound, craft against the bar) | 3 | seen: clay renders after relighting (mean luminance ~120, no blown highlights), closeup framed on the geometry above the cut, field cross-sections show an even wall and a clean open rim. Surface detail is beyond a field (strand grooves, skin micro-detail); owner ratings of earlier procedural figures (8/10 and 7.3/10) named the same gaps; docs/SCULPT.md lists them as criteria, not as targets. *-VISUAL checks stay NOT_TESTED until a person looks. |
| Robustness (errors, edge cases, bad input, other mods/apps) | 4 | run: bad sculpt documents fail naming the node (`root.sphere.r`), unbounded cutters refused; bad voxel/views/closeup/decimate/profile exit 2 before Blender; sealed hollow detected instead of silently filled; a failing transcript check stays on its take (test); stalled audio worker ends with exit 3 and `stalled` in result.json (subprocess test); GPU-TENANTS recorded on failed steps too; `.gltf` and other types get a usage error naming the right command; verifier passes: 0.19.0 found `.gltf` claimed but unreadable, 0.19.1 found two stale doc lines; both fixed. A docs sample that did not open through its crop now has a test and the void message names the cause; `--json` GPU waits keep stderr empty (cross-process test). |
| Code and data health (structure, no dead or copied leftovers) | 4 | cmd:assetforge verify --json exit=0 (failures [], stderr empty); recipe/handler/schema/provider tables agree for the four new steps (self-check + test); shared `adapters.blender_script` and `meshkit` instead of per-script copies; pyflakes clean on changed files; full suite 0 ResourceWarnings. |
| Install, docs and packaging (a stranger can use it) | 4 | run: release archive built twice byte-identical @ 2f38c1e (sha256 e81da1ed…32a2f5, 3,484,548 B, SHA256SUMS 3/3), payload holds docs/SCULPT.md and the new scripts, no tests/STATE; docs: new SCULPT.md, RECIPES/AGENTS/README/AUDIO/LATTICE/CAPABILITIES updated, public wording neutral (lattice regions glutes/hourglass with old names as aliases). Hosted CI, published-zip install, doctor and attestation are recorded in STATE.md after the release. |
| Evidence (what was really run or seen, not assumed) | 4 | run: full suite, verify, live sculpt/print/clay/flatten runs, live GPU tenant reading (named a running ComfyUI and llama-server), real Whisper long take, independent verifier pass. NOT_TESTED: a real MOSS stall on a shared GPU (watchdog proven by a forced stall), print checks against a slicer's own report, flatten on large production scenes, retarget onto VRM/Rigify, Roblox/Unity import. |

Scores: 1 broken, 2 works in part, 3 works with clear gaps, 4 good with small
gaps, 5 matches the bar. A 4 or 5 needs evidence from running, seeing or
comparing the result, not from reading the code. The verdict can be no better
than the lowest score allows.

## Weakest points
- SDF sculpts get forms right but not surface detail; hand refinement or displacement is still needed for a finished figure.
- Print checks are geometric: they do not slice, so overhangs and support needs are not judged.
- Retarget is proven on two rig families; foot sliding is not corrected (no IK pass).
- Generated pictures, audio, motion and 3D are not judged by the tool: a person must open each result, and `comfy-3d` has no live end-to-end proof.

## Not checked
- A real MOSS stall on a busy GPU, live image/audio/3D generation this release (mocked tests + earlier live proofs), Roblox/Unity import, POSIX process-group kill (CI covers Linux through the suite).

## Next to raise the score
- Compare print-qa against a slicer's report on the same meshes; add an overhang check; retarget a Rigify and a VRM character; run `comfy-3d` live on an idle GPU.
