# Quality assessment

How good this version really is, from evidence gathered on this version. Nothing is carried over from an older
record: a score expires with its version, and what was not run again is listed as not checked. A score is a finding,
not a target or a ceiling; raise or lower it when you have better evidence.

Version: 0.31.0
Commit: ebaccfd
Date: 2026-12-23
Assessor: owner session (Opus 5.6), from command runs and inspected pictures; an independent verifier in two rounds
Verdict: usable-with-gaps
Bar: what an expert gets by driving Blender, ComfyUI and the engines by hand: AssetForge must not make a result worse or a new model wait, and must say truthfully what was checked

| Dimension | Score | Evidence |
|---|---|---|
| Works as asked (every requested feature, end to end) | 4 | run: `look` on GLB, STL, PLY, OBJ, FBX, .blend, WAV, clip and PNG drew each one, pictures opened; `review` pass, lapse after a changed byte, and fail; `blender-script` good, raising and switched off; `comfy-workflow` ran a saved graph live on comfy-forge 0.20.0 and the output was 128 x 64 px in the asked colour; live MCP session made a cone, looked at it, passed it. Gap: no generation model was run through `comfy-workflow`, and `comfy-3d` and `character-generate` have not finished end to end |
| Not limiting newer models | 4 | run: comfy-forge moved from 0.19.0 to 0.20.0 during this work and its new variants (music `flash`, 3D `idol`) were offered without a change here. cmd: `tests/test_judgement.py` holds the lifted limits. Gap: `plan` still ranks by words, so an unusual request depends on the two open routes it always names |
| Output quality (look, feel, sound, craft against the bar) | 3 | seen: look sheets of the example sword and test models show form, material and wireframe without clipped light (measured: 0 % clipped on a mesh without a material, 19 % before). Generated art was not made and judged for this version, and `terrain-generate` still lacks rivers and sediment next to Gaea |
| Robustness (errors, edge cases, bad input) | 4 | cmd: the full suite on the release tree (`scripts/gate.py`; Blender, GIMP, Godot, Unreal, FFmpeg and local speech tests ran, 2 skipped as not applicable), result recorded in STATE.md. run: wrong views, args, `set`, names and switched-off scripts are refused before a job with the fix named; an independent verifier found 11 defects in the candidate (a review that outlived a changed sibling file, a project budget ignored on one base, a hidden picture, an inherited score in a guide, leftover caps); all were reproduced, fixed and retested. Finding that many in a finished candidate is why this is not a 5 |
| Code and data health (structure, no dead or copied leftovers) | 4 | cmd: `ruff check src tests scripts --select E9,F` clean; the four step registries agree; script and workflow assets share one recorder and one GLB check with the recipes. Gap: `providers.py` and `cli.py` are about 2,000 lines each |
| Install, docs and packaging (a stranger can use it) | 4 | cmd: `Install.ps1 -DryRun` names 0.31.0; `build_release.py` built the zip; locked-environment install tested. file: guides rewritten against the running commands. CI installs the zip on a clean Windows runner |
| Evidence (what was really run or seen, not assumed) | 4 | run: everything named above; upstream blender-skills 2.1.2 (148 checks) and img2threejs `d4a6795` (59 tests) suites passed here. Not covered: see below |

Scores: 1 broken, 2 works in part, 3 works with clear gaps, 4 good with small
gaps, 5 matches the bar. A 4 or 5 needs evidence from running, seeing or
comparing the result, not from reading the code. The verdict can be no better
than the lowest score allows.

## Weakest points
- The generation routes were not judged on real output for this version: the GPU was busy with other work.
- `plan` matches words, not meaning.
- Terrain has thermal erosion only.
- A look sheet is a studio view. Whether an asset works in a game's own light, scale and motion is only seen in the game.

## Not checked
- `comfy-3d`, `character-generate`, image and music generation against comfy-forge 0.20.0.
- Import in Unity and Roblox Studio; web GLBs in a browser; an MCP SDK client other than the stdio test client.
- Linux and macOS beyond CI.

## Next to raise the score
- Run one asset per generation route on a free GPU, look, review, and record what was wrong with it (PLAN G1, C1).
- Hydraulic erosion (TR3 to TR5), browser proof for web GLBs (GW2).
