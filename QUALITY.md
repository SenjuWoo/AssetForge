# Quality assessment

How good the current version really is, scored from evidence. "Done" means the
tasks are finished; this file says whether the result is good. Re-assess after
every release or any change that touches what is scored here.

Version: 0.14.0
Commit: 619f7e62eef1f5516fbaf8383895744f07d7345a
Date: 2026-12-07
Assessor: tinsel-alpha (Hermes code profile), from this release's command runs (2026-12-07 lattice reshaping), not from reading the code
Verdict: usable-with-gaps
Bar: glTF-Transform CLI and the Khronos validator for mesh checks; gh/uv for CLI contract, errors and reproducible verified releases

| Dimension | Score | Evidence |
|---|---|---|
| Works as asked (every requested feature, end to end) | 4 | cmd:.venv python -m unittest discover -s tests @ 619f7e6 exit=0 (577 OK, 2 skipped, incl. 15 new test_lattice tests); run: `mesh-lattice` on a real 225 MB rigged Genesis 8 character through the CLI (region=thicc SUCCEEDED, 26 targets, hip-band RMS 0.286 → 0.322; chained region=chest SUCCEEDED); run: `image-lattice` on a 1002×1300 illustration (hips extent 780 → 840 px); Blender integration test proves lattice-before-Armature order, Grease Pencil modifier and source-byte invariance in the saved file. |
| Output quality (look, feel, sound, craft against the bar) | 3 | seen: the owner inspected the lattice before/after comparisons for the 2D picture and the 3D character and approved them after two tuning rounds (2D sampler replaced after measured mesh combing; chest default reduced +22% → +17% over a taller band). Other generated results still carry *-VISUAL NOT_TESTED checks; no art review beyond the lattice previews. |
| Robustness (errors, edge cases, bad input, other mods/apps) | 4 | run: full suite green incl. the 0.11.0 audit regressions (hostile GLB, .cmd quoting, timeouts, atomic writes); lattice parameters range-checked before any job (amount=999 exits 2 in tests); per-object modifier failures isolated and reported instead of failing the run; source files never modified (hash-checked in test). |
| Code and data health (structure, no dead or copied leftovers) | 4 | cmd:assetforge verify --json @ 619f7e6 exit=0 (failures []); table-sync tests keep recipes/handlers/schema/providers aligned for the two new steps; the measured-and-rejected Pillow mesh sampler is kept only as a documented fallback, with the reason in DECISIONS.md and docs/LATTICE.md. |
| Install, docs and packaging (a stranger can use it) | 4 | run: local `scripts/build_release.py HEAD --out release` clean (AssetForge-0.14.0.zip built from 619f7e6 and rebuilt from the tagged tip); docs updated (README, AGENTS, RECIPES, CAPABILITIES, DECISIONS, new LATTICE guide with stated limits). Hosted CI on the exact tagged commit, published-zip install and attestation verification follow the push/tag and are recorded in STATE.md. |
| Evidence (what was really run or seen, not assumed) | 4 | run: full suite and verify @ 619f7e6 (above); real CLI runs on the owner's character and illustration with measured band changes; Blender 5.3 lattice API proved live via DCC-MCP before coding. NOT_TESTED: engine import (Godot/Roblox), Grease Pencil stroke *art* following the cage (modifier presence proven, no painted-stroke fixture), hair/particle follow-through on the reshaped body, Lab MCP socket 9876 in GUI mode (server not started; DCC-MCP used instead). |

Scores: 1 broken, 2 works in part, 3 works with clear gaps, 4 good with small
gaps, 5 matches the bar. A 4 or 5 needs evidence from running, seeing or
comparing the result, not from reading the code. The verdict can be no better
than the lowest score allows.

## Weakest points
- Lattice bands are standing-figure height fractions: seated/bent poses and close crops need `custom`, and the cage will fold before it warns at extreme amounts — the before/after renders are the guard.
- Grease Pencil support is proven at the modifier level only; no painted-stroke art has been through `mesh-lattice` yet.
- Generated pictures, audio and 3D (outside lattice) are not judged by the tool: a user must open each result, and `comfy-3d` has no live end-to-end proof.

## Not checked
- Live image/audio/3D generation, Roblox/Godot editor import, rendered rig deformation after export, POSIX process-group kill: no idle GPU or target engine in this session; CI covers Linux only through the suite.

## Next to raise the score
- Run a painted Grease Pencil character through `mesh-lattice` and add it as a fixture; build the re-import + pose-a-bone export gate into `validate` for rigged meshes; run `comfy-3d` live on an idle GPU.
