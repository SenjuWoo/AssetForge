# Quality assessment

How good the current version really is, scored from evidence. "Done" means the
tasks are finished; this file says whether the result is good. Re-assess after
every release or any change that touches what is scored here.

Version: 0.18.1
Commit: 4777aa9
Date: 2026-12-09
Assessor: owner session (0.18.1 housekeeping), from this release's command runs and inspected outputs, not from reading the code
Verdict: usable-with-gaps
Bar: glTF-Transform CLI and the Khronos validator for mesh checks; blender-skills retarget and Godot 4 import for motion; gh/uv for CLI contract, errors and reproducible verified releases

| Dimension | Score | Evidence |
|---|---|---|
| Works as asked (every requested feature, end to end) | 4 | cmd:python -m unittest discover -s tests @ 4777aa9 exit=0 (648 OK, 2 skipped, 479s); run: `motion-retarget` of a real Kimodo walk (120 frames, SOMA-77) onto an A-pose rig: RETARGET-001 PASS, 22/22 bones driven, hips travel 5.83 m, alignment drift 0.004 mm, both limbs repaired; cmd:assetforge engine-check on that GLB exit=0 (Godot 4.7.2 imports and loads it, clip `Walk`); run: `motion-generate` under a PYTHONPATH that shadows Pillow exit=0, stderr empty (failed before A1). |
| Output quality (look, feel, sound, craft against the bar) | 3 | seen: the retarget strip (four follow-cam frames) shows a correct alternating walk with arms down on the A-pose rig and no limb flips; seen: lattice/jiggle previews render on a temporary World. No owner review of a retargeted clip yet: RETARGET-VISUAL stays NOT_TESTED; other generated results still carry *-VISUAL NOT_TESTED checks. |
| Robustness (errors, edge cases, bad input, other mods/apps) | 4 | run: test_audit_0180 reproduces each audit defect (poisoned child env, cmd.exe `=`/`,` quoting, dead COMFYUI_URL, stale motion-setup marker, GIT_DIR leak, owner-walk budget, GLB repair retry) and passes; retarget rejects a bad target suffix, a non-BVH clip, bad frames and bvh_scale before Blender starts (test_retarget); timecode reader takes both strip layouts (test_video; real H.264 clips stamped by v0.17.0 and by this version read within 0.14 frame at every sampled frame, the last included); 2D lattice inverse within 0.05 px at amount 150 (was >1,000 px). |
| Code and data health (structure, no dead or copied leftovers) | 4 | cmd:assetforge verify --json @ 4777aa9 exit=0 (failures []); table-sync tests keep recipes/handlers/schema/providers aligned for `blender.retarget`; FFmpeg calls in audio/video go through the job-object runner (the timecode pipe pair in kill-on-close jobs); full suite under -W always::ResourceWarning: 0 warnings. |
| Install, docs and packaging (a stranger can use it) | 4 | run: scratch-zip `Install.ps1 -WithImages -WithNodeTools` @ 97ae6be exit=0 (Pillow 13.0.0 and numpy 2.5.5 owned by .venv, doctor and verify exit 0, `-Uninstall` left no .venv/.tools); docs re-checked for 0.18.1: AGENTS.md, the README hero and the shipped skill descriptions needed no wording changes (named-surface scan clean); the 0.18.0 docs updates stand (README 40 recipes, AGENTS, RECIPES motion-retarget + image-edit mask table, CAPABILITIES, VIDEO layout note). Release archive built twice byte-identical @ 4777aa9 (sha256 0747fa33…fd318, 3,428,900 B, SHA256SUMS 3/3). Hosted CI on the tagged commit, published-zip install and attestation are recorded in STATE.md after the release. |
| Evidence (what was really run or seen, not assumed) | 4 | run: full suite and verify (above), live Kimodo env run, live retarget + Godot import, scratch-zip install. NOT_TESTED: retarget onto VRM/FBX/Rigify targets (Mixamo-named and plain A-pose rigs only), mocap BVH from other sources (Kimodo and synthetic SOMA-named clips only), timecode stamping of a clip longer than 3,440 frames end to end (maths tested to 9,000 frames, FFmpeg run on short clips), live GPU image/audio/3D generation this release, Roblox/Unity import. |

Scores: 1 broken, 2 works in part, 3 works with clear gaps, 4 good with small
gaps, 5 matches the bar. A 4 or 5 needs evidence from running, seeing or
comparing the result, not from reading the code. The verdict can be no better
than the lowest score allows.

## Weakest points
- Retarget is proven on two rig families; a Rigify or VRM target with extra twist bones may map differently (the bone map is written so a person can correct it and pass it back with `map=`).
- Retarget preserves the clip's world motion scaled by hip height; foot sliding and ground contact are not corrected (no IK pass).
- Generated pictures, audio, motion and 3D are not judged by the tool: a person must open each result, and `comfy-3d` has no live end-to-end proof.
- Image edits drift inside the mask at high creativity; paste-back only guarantees the outside.

## Not checked
- Live image/audio/3D generation this release (mocked tests + earlier live proofs), Roblox/Unity import, POSIX process-group kill (CI covers Linux only through the suite).

## Next to raise the score
- Retarget a Rigify and a VRM character and an external mocap BVH; add foot-lock IK as an option; run `comfy-3d` live on an idle GPU.
