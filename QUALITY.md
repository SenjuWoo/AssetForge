# Quality assessment

How good the current version really is, scored from evidence. "Done" means the
tasks are finished; this file says whether the result is good. Re-assess after
every release or any change that touches what is scored here.

Version: 0.12.3
Commit: 2b8945115630
Date: 2026-12-05
Assessor: tinsel-alpha (Hermes code profile), from this release's command runs and the 0.11.0 audit/verifier record, not from reading the code
Verdict: usable-with-gaps
Bar: glTF-Transform CLI and the Khronos validator for mesh checks; gh/uv for CLI contract, errors and reproducible verified releases

| Dimension | Score | Evidence |
|---|---|---|
| Works as asked (every requested feature, end to end) | 4 | cmd:.venv python -m unittest discover -s tests @ 2b89451 exit=0 (545 OK, 2 skipped); run: Blender 5.3.0 headless probes through the addon's own exec path plus the 2.5.0 safe-mode validator battery root-caused the reported vert.co no-op to Edit mode and evaluated/to_mesh copies (Object-mode copy-mutate writes through; validator passes mesh/BMesh/foreach_set/mode_set); run: blender-mcp provider reports pin 2.5.0 + addon protocol 18 live, and safe-mode execute_blender_code returned output from a live Blender 5.3 (0.12.1 evidence). Live GPU generation (image, audio, 3D) not run this release. |
| Output quality (look, feel, sound, craft against the bar) | 3 | seen: earlier showcase renders and QA sheets only; generated results carry a *-VISUAL NOT_TESTED check; no art review this release; the export re-import + pose-a-bone gate exists only as docs. |
| Robustness (errors, edge cases, bad input, other mods/apps) | 4 | run: verifier pass on 0.11.0 replayed 24 hostile .cmd args, process-tree kill and hostile GLBs; file: 0.11.0 audit, 86 findings fixed and verifier-checked (hostile GLB, .cmd quoting, timeouts, atomic writes); run: ~70 JSON error paths exit with the documented codes; provider parse rejects non-addon files and never executes the addon it reads. |
| Code and data health (structure, no dead or copied leftovers) | 4 | cmd:assetforge verify --json @ 2b89451 exit=0 (17 checks, failures []); a Pillow-side DDS repair was measured unnecessary and dropped instead of shipped; table-sync tests keep recipes/handlers/schema aligned; the atomic-replace retry window widened 1s→5s after a Windows CI race (targeted test_upgrade_process 45 OK). |
| Install, docs and packaging (a stranger can use it) | 4 | run: CI wheel/archive build green on the exact release commit; local `scripts/build_release.py` runs clean; docs examples dry-run. Published-zip install/attestation verification follows the tag and is recorded in STATE.md. |
| Evidence (what was really run or seen, not assumed) | 4 | cmd: CI run 47582360472 + CodeQL 47582360440 green on 2b89451 (exact-SHA convergence); alerts 0/0/0 open; Blender vertex-edit probes and safe-mode validator battery run headless this release (live GUI edit not re-run; 0.12.1 live execute print stands); get_scene_info/get_addon_status NOT_TESTED (upstream Poly Haven status stall); engine import (Godot/Roblox) and rendered deformation never executed. |

Scores: 1 broken, 2 works in part, 3 works with clear gaps, 4 good with small
gaps, 5 matches the bar. A 4 or 5 needs evidence from running, seeing or
comparing the result, not from reading the code. The verdict can be no better
than the lowest score allows.

## Weakest points
- Generated pictures, audio and 3D are not judged by the tool: a user must open each result, and `comfy-3d` has no live end-to-end proof.

## Not checked
- Live GPU generation, Roblox/Godot editor import, rendered rig deformation, POSIX process-group kill: no idle GPU or target engine in this session; CI covers Linux only through the suite.

## Next to raise the score
- Build the re-import + pose-a-bone export gate into `validate` for rigged meshes, and run `comfy-3d` live on an idle GPU.
