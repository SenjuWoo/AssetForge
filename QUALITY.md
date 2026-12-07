# Quality assessment

How good the current version really is, scored from evidence. "Done" means the
tasks are finished; this file says whether the result is good. Re-assess after
every release or any change that touches what is scored here.

Version: 0.15.0
Commit: 23e2560a98725823b6ae19f698029533fbfc73b4
Date: 2026-12-07
Assessor: tinsel-alpha (Hermes code profile), from this release's command runs (2026-12-07 jiggle bones + bone-anchored lattice), not from reading the code
Verdict: usable-with-gaps
Bar: glTF-Transform CLI and the Khronos validator for mesh checks; gh/uv for CLI contract, errors and reproducible verified releases

| Dimension | Score | Evidence |
|---|---|---|
| Works as asked (every requested feature, end to end) | 4 | cmd:.venv python -m unittest discover -s tests @ 23e2560 exit=0 (585 OK, 2 skipped, incl. 15 lattice + 7 jiggle tests); run: `mesh-jiggle` baked on an animated synthetic rig (evaluated secondary lag delta 0.28 mid-swing) and on a real 225 MB Rigify character with a sway scaffold (4→2 deduped chest secondaries after the DEF/Breast fix, 96 keys at shipped defaults, owner-approved clip); run: `mesh-lattice anchor=bones` on a VRM-named synthetic rig (report names the chest bone, band RMS widened); `image-lattice` evidence carried from 0.14.0. |
| Output quality (look, feel, sound, craft against the bar) | 3 | seen: the owner inspected lattice comparisons (0.14.0) and this release's jiggle clips (synthetic + real character) and approved them after three tuning rounds (relative-velocity damping, one driver system per side, driver-chain painting replacing proximity painting after clothing-layer clipping was reported and fixed). Other generated results still carry *-VISUAL NOT_TESTED checks; no art review beyond those previews. |
| Robustness (errors, edge cases, bad input, other mods/apps) | 4 | run: full suite green incl. the 0.11.0 audit regressions (hostile GLB, .cmd quoting, timeouts, atomic writes); lattice/jiggle parameters range-checked before any job (amount=999 / stiffness=9999 exit 2 in tests); per-object modifier failures isolated and reported; source files never modified (hash-checked in tests); real-rig headless traps (out-of-view-layer armatures, non-UTF-8 bone names, Rigify DEF constraints) handled and regression-tested where automatable. |
| Code and data health (structure, no dead or copied leftovers) | 4 | cmd:assetforge verify --json @ 619f7e6 exit=0 (failures []); table-sync tests keep recipes/handlers/schema/providers aligned for the two new steps and the blender-vrm-addon detector; the measured-and-rejected Pillow mesh sampler is kept only as a documented fallback, with the reason in DECISIONS.md and docs/LATTICE.md. |
| Install, docs and packaging (a stranger can use it) | 4 | run: local `scripts/build_release.py HEAD --out release` clean (AssetForge-0.15.0.zip built from 23e2560 and rebuilt from the tagged tip); docs updated (README, AGENTS, RECIPES, CAPABILITIES, DECISIONS, PROVIDERS, LATTICE guide with jiggle/anchor sections and stated limits). Hosted CI on the exact tagged commit, published-zip install and attestation verification follow the push/tag and are recorded in STATE.md. |
| Evidence (what was really run or seen, not assumed) | 4 | run: full suite and verify @ 23e2560 (above); real CLI runs on the owner's character (lattice thicc/chest with measured RMS, jiggle bake on a sway scaffold) and illustration (band extents), owner-approved clips; Blender 5.3 APIs proved live (lattice via DCC-MCP; jiggle edit-mode/view-layer behavior probed on the real rig). NOT_TESTED: engine import (Godot/Roblox), Grease Pencil stroke *art* following the cage (modifier presence proven, no painted-stroke fixture), hair/skirt jiggle on a real rig (synthetic + code path only), VRM addon import itself (detector proven with a fake addon; real addon not installed here), Lab MCP socket 9876 in GUI mode (server not started; DCC-MCP used instead). |

Scores: 1 broken, 2 works in part, 3 works with clear gaps, 4 good with small
gaps, 5 matches the bar. A 4 or 5 needs evidence from running, seeing or
comparing the result, not from reading the code. The verdict can be no better
than the lowest score allows.

## Weakest points
- Lattice bands are standing-figure height fractions: seated/bent poses and close crops need `custom`, and the cage will fold before it warns at extreme amounts — the before/after renders are the guard.
- Grease Pencil support is proven at the modifier level only; no painted-stroke art has been through `mesh-lattice` yet.
- Hair/skirt jiggle insertion is proven on synthetic rigs only; no real hair-chain rig has been baked yet.
- Lattice-bigger bodies can still intersect rigid armor at rest (owner-noted on the thicc/chest Juniper); jiggle painting no longer adds relative shear between layers, but rest-pose clearance is the artist's `amount=` call.
- Generated pictures, audio and 3D (outside lattice) are not judged by the tool: a user must open each result, and `comfy-3d` has no live end-to-end proof.

## Not checked
- Live image/audio/3D generation, Roblox/Godot editor import, rendered rig deformation after export, POSIX process-group kill: no idle GPU or target engine in this session; CI covers Linux only through the suite.

## Next to raise the score
- Run a painted Grease Pencil character through `mesh-lattice` and add it as a fixture; build the re-import + pose-a-bone export gate into `validate` for rigged meshes; run `comfy-3d` live on an idle GPU.
