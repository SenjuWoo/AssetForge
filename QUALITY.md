# Quality assessment

How good the current version really is, scored from evidence. "Done" means the
tasks are finished; this file says whether the result is good. Re-assess after
every release or any change that touches what is scored here.

Version: 0.20.0
Commit: d107de6
Date: 2026-12-11
Assessor: owner session, from this release's command runs and inspected outputs, not from reading the code
Verdict: usable-with-gaps
Bar: glTF-Transform CLI and the Khronos validator for mesh checks; Substance/Blender bake workflows (selected-to-active, cage, map set) for baked maps; PrusaSlicer/Meshmixer-style printability analysis for print checks; Godot 4 import for meshes, morphs and clips; gh/uv for CLI contract, errors and reproducible verified releases

| Dimension | Score | Evidence |
|---|---|---|
| Works as asked (every requested feature, end to end) | 4 | cmd:python -m unittest discover -s tests on the 0.20.0 tree exit=0 (699 OK, 5 skipped, 503s, Blender tests ran, 0 ResourceWarnings); run: morph sphere through `mesh-gameready` 9,024 -> 1,200 tris with both keys and the clip (GLB-017/018 PASS); `blender-flatten bake=1024` on a noise/coat/emission orb, 5 maps in 5.6 s on OptiX, shape key kept; `organic-hero` preview 27,696 -> 4,000 tris, GLB-019 PASS with expect_genus=0; `fidelity` IoU 0.832 on the noised profile sculpt, FAIL exit 5 on a wrong outline (test); Godot 4.7.2 engine-check PASS on all three GLBs; `Install.ps1 -AddToPath` then `assetforge --version` 0.20.0 from PowerShell and Git Bash. |
| Output quality (look, feel, sound, craft against the bar) | 3 | seen: baked organic GLB rendered in Cycles reads as a textured flesh tone with a glossier rim and fine bump, no black patches or seams; silhouette overlay aligned with the reference outline. The 8.5/10 operator verdict that set the organic bar was for a hand-run pipeline this release packages; no asset built with `organic-hero` itself has been scored. Subsurface and sheen have no glTF map. Light clay previews sit near the top of the exposure range. |
| Robustness (errors, edge cases, bad input, other mods/apps) | 4 | run: GLB-017 FAILs on wrong row counts, name/weight mismatches and bad weight-key counts, WARNs on unnamed, empty and undriven morphs (tests); genus welds UV-seam splits (24-vertex cube genus 0) and is capped before reading indices (bounded-scan test kept green); bad masks, duplicate masks, one-row profiles, bad expect_genus and bake sizes refused before Blender; Blender children never see the user extensions folder (site-packages unchanged after every run). |
| Code and data health (structure, no dead or copied leftovers) | 4 | cmd:assetforge verify --quick --json failures []; one shared `afblender` helper for scene reset, EEVEE probe, GPU Cycles, UVs, shape-key transfer and glTF export instead of per-script copies; a grep test keeps `read_factory_settings` and lone EEVEE ids out of every script; line endings per .gitattributes. |
| Install, docs and packaging (a stranger can use it) | 4 | run: `Install.ps1 -WithImages -WithNodeTools -AddToPath` exit 0, PATH launcher 0.20.0, doctor exit 0; `bin/` in the release payload; docs: new ORGANIC-PROPS.md, SCULPT/GAME-READY/RECIPES/PROVIDERS/CAPABILITIES/README updated, public wording neutral. Hosted CI, published zip and attestation are recorded in STATE.md after the release. |
| Evidence (what was really run or seen, not assumed) | 4 | run: full suite, verify, live gameready/bake/organic-hero/fidelity runs, Godot import, Cycles render inspected, PATH install. NOT_TESTED: the reported extension-wheel deletion (not reproduced; fix is preventive), a baked GLB rendered inside an engine, a 4096 bake on a production-size figure, morph playback in an engine. |

Scores: 1 broken, 2 works in part, 3 works with clear gaps, 4 good with small
gaps, 5 matches the bar. A 4 or 5 needs evidence from running, seeing or
comparing the result, not from reading the code. The verdict can be no better
than the lowest score allows.

## Weakest points
- `organic-hero` packages the route that earned 8.5/10, but no asset made with it has been scored yet.
- SDF sculpts still need hand work for fine surface detail; noise and masks raise the floor, not the ceiling.
- Print checks are geometric: they do not slice, so overhangs and support needs are not judged.
- Generated pictures, audio, motion and 3D are not judged by the tool: a person must open each result, and `comfy-3d` has no live end-to-end proof.

## Not checked
- Bakes at 4096 on production-size meshes, morph playback and baked materials rendered in an engine, a real MOSS stall on a busy GPU, Roblox/Unity import.

## Next to raise the score
- Build and score one organic hero end to end with `organic-hero`; render a baked GLB in Godot and compare with Cycles; compare print-qa against a slicer's report.
