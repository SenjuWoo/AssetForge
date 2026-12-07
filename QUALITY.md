# Quality assessment

How good the current version really is, scored from evidence. "Done" means the
tasks are finished; this file says whether the result is good. Re-assess after
every release or any change that touches what is scored here.

Version: 0.16.0
Commit: 51436e82ab4c0202ac81612c907c829475cb9da3
Date: 2026-12-07
Assessor: tinsel-alpha (Hermes code profile), from this release's command runs (2026-12-07 prompt picture editing), not from reading the code
Verdict: usable-with-gaps
Bar: glTF-Transform CLI and the Khronos validator for mesh checks; gh/uv for CLI contract, errors and reproducible verified releases

| Dimension | Score | Evidence |
|---|---|---|
| Works as asked (every requested feature, end to end) | 4 | cmd:.venv python -m unittest discover -s tests @ 51436e8 exit=0 (587 OK, 2 skipped); run: `image-edit` end to end through a temporary SwarmUI on the owner's lattice-warped illustration (1002×1300 kept, Anima @ creativity 0.35, edited picture + comparison recorded); stubbed-backend recipe tests prove source-size preservation, init passthrough and prompt-required exit. Lattice/jiggle evidence carried from 0.14.0/0.15.0. |
| Output quality (look, feel, sound, craft against the bar) | 3 | seen: the owner inspected the image-edit comparison and approved the edited result (preferred the edited face and detail repaint; noted nipple/genital changes as improvements over the source), after approving lattice and jiggle previews in 0.14.0/0.15.0. Other generated results still carry *-VISUAL NOT_TESTED checks; no art review beyond those previews. |
| Robustness (errors, edge cases, bad input, other mods/apps) | 4 | run: full suite green incl. the 0.11.0 audit regressions (hostile GLB, .cmd quoting, timeouts, atomic writes); lattice/jiggle parameters range-checked before any job (amount=999 / stiffness=9999 exit 2 in tests); per-object modifier failures isolated and reported; source files never modified (hash-checked in tests); real-rig headless traps (out-of-view-layer armatures, non-UTF-8 bone names, Rigify DEF constraints) handled and regression-tested where automatable. |
| Code and data health (structure, no dead or copied leftovers) | 4 | cmd:assetforge verify --json @ 51436e8 exit=0 (failures []); table-sync tests keep recipes/handlers/schema/providers aligned for comfykit.edit and the blender-vrm-addon detector; the measured-and-rejected Pillow mesh sampler is kept only as a documented fallback, with the reason in DECISIONS.md and docs/LATTICE.md. |
| Install, docs and packaging (a stranger can use it) | 4 | run: local `scripts/build_release.py HEAD --out release` clean (AssetForge-0.16.0.zip built from 51436e8 and rebuilt from the tagged tip); docs updated (README, AGENTS, RECIPES, CAPABILITIES, DECISIONS, PROVIDERS, LATTICE/IMAGE-FINISHING guides). Hosted CI on the exact tagged commit, published-zip install and attestation verification follow the push/tag and are recorded in STATE.md. |
| Evidence (what was really run or seen, not assumed) | 4 | run: full suite and verify @ 51436e8 (above); real SwarmUI edit run on the owner's illustration (backend auto-started, stopped after job) plus stubbed-backend recipe tests; Blender 5.3 APIs proved live in 0.14.0/0.15.0. NOT_TESTED: true instruction-edit models (Qwen-Image-Edit/FLUX Kontext not installed in the stack; `model=` seam untested against real weights), engine import (Godot/Roblox), Grease Pencil stroke *art* following the cage (modifier presence proven, no painted-stroke fixture), hair/skirt jiggle on a real rig (synthetic + code path only), VRM addon import itself (detector proven with a fake addon; real addon not installed here), Lab MCP socket 9876 in GUI mode (server not started; DCC-MCP used instead). |

Scores: 1 broken, 2 works in part, 3 works with clear gaps, 4 good with small
gaps, 5 matches the bar. A 4 or 5 needs evidence from running, seeing or
comparing the result, not from reading the code. The verdict can be no better
than the lowest score allows.

## Weakest points
- Lattice bands are standing-figure height fractions: seated/bent poses and close crops need `custom`, and the cage will fold before it warns at extreme amounts — the before/after renders are the guard.
- Image edits at creativity ≥~0.3 drift identity (face/expression restyled on the test art); the comparison gate exists because the tool cannot judge the result. True instruction-edit models would narrow this but are not in the stack yet.
- Grease Pencil support is proven at the modifier level only; no painted-stroke art has been through `mesh-lattice` yet.
- Hair/skirt jiggle insertion is proven on synthetic rigs only; no real hair-chain rig has been baked yet.
- Lattice-bigger bodies can still intersect rigid armor at rest (owner-noted on the thicc/chest Juniper); jiggle painting no longer adds relative shear between layers, but rest-pose clearance is the artist's `amount=` call.
- Generated pictures, audio and 3D (outside lattice) are not judged by the tool: a user must open each result, and `comfy-3d` has no live end-to-end proof.

## Not checked
- Live image/audio/3D generation, Roblox/Godot editor import, rendered rig deformation after export, POSIX process-group kill: no idle GPU or target engine in this session; CI covers Linux only through the suite.

## Next to raise the score
- Run a painted Grease Pencil character through `mesh-lattice` and add it as a fixture; build the re-import + pose-a-bone export gate into `validate` for rigged meshes; run `comfy-3d` live on an idle GPU.
