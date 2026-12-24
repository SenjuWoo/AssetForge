# Quality assessment

How good this version really is, from evidence gathered on this version. Nothing is carried over from an older
record: a score expires with its version, and what was not run again is listed as not checked. A score is a finding,
not a target or a ceiling; raise or lower it when you have better evidence.

Version: 0.33.1
Commit: 89286fb
Date: 2026-12-23
Assessor: owner session (Opus 5.6), from command runs and measurements; the full suite on hosted CI
Verdict: usable-with-gaps
Bar: what an expert gets by driving the models, Blender and the engines by hand: AssetForge must not make a result worse or a new model wait, and must say truthfully what was checked

| Dimension | Score | Evidence |
|---|---|---|
| Works as asked (every requested feature, end to end) | 4 | run: `glb-optimize` on the example sword through to `validate`, `review` and an export dry run with the real eyeproof 1.1.0: three suspects named, the step and the report are a `WARNING`, `MESH-VISUAL` stays open until a verdict, the export is not blocked. run: six control models through `validate --reference`: the good one passes; the projected picture, the picture baked into a clean atlas, the flat card and the clipping parts are each named. Gap: `look`'s ten sides and the seven QA views ran with stand-ins, not on real Blender |
| Not limiting newer models | 4 | cmd: `tests/test_judgement.py` holds the lifted limits. file: nothing new refuses work: a suspect is a warning, a missing eyeproof is `NOT_TESTED`, `review` accepts a verdict without a look and says so |
| Output quality (look, feel, sound, craft against the bar) | 3 | No asset was generated for this version. What changed is how a bad one is caught: a side nobody drew, a smeared bake and a card now show up in the result. Measured on the controls only, so how often real generated models are flagged wrongly is unknown |
| Robustness (errors, edge cases, bad input) | 4 | cmd: `tests/test_every_side.py` covers a missing, old, failing, silent and slow eyeproof, relative paths, bad arguments, a changed file, a replaced source, collision hulls and declared cards. CI on 89286fb: 950 tests pass on Windows (127 skipped) and on Linux with Python 3.11 and 3.15 (147 skipped); the skipped ones need Blender, GIMP, Godot, Unreal or another tool a hosted runner lacks. 0.33.0 went out with a fault its own tests could not see, because the stand-in never opened the file it was given; it does now |
| Code and data health (structure, no dead or copied leftovers) | 4 | cmd: `ruff check src tests scripts --select E9,F` clean. AssetForge has no detector of its own; it calls eyeproof. Gap: `providers.py` and `cli.py` are about 2,000 lines each |
| Install, docs and packaging (a stranger can use it) | 4 | CI installs the zip on a clean Windows runner. run: `unity-mcp-cli` 2.2.0 added its package and registry to an empty project. Gap: `MESH-SIDES` needs eyeproof 1.1.0, which comes with another project |
| Evidence (what was really run or seen, not assumed) | 3 | run: everything named above. The full local gate with the real engines was not run for this version; see below |

Scores: 1 broken, 2 works in part, 3 works with clear gaps, 4 good with small
gaps, 5 matches the bar. A 4 or 5 needs evidence from running, seeing or
comparing the result, not from reading the code. The verdict can be no better
than the lowest score allows.

## Weakest points
- The new sheets (`look`'s ten sides, the reference beside its side, the QA gate's seven views and materials) were never rendered by a real Blender.
- `MESH-SIDES` flags intended contact, such as a strap sunk into a hilt, as `parts-cross`; the judge settles it in the note.
- One of seven in-between motion runs of 0.32.1 ended without a message; the cause is unknown and the error now carries the exit code.
- `plan` matches words, not meaning.
- Terrain has thermal erosion only.

## Not checked
- The full local gate with Blender, GIMP, Godot, Unreal and local speech. Last run whole on 0.32.1; the motion and music code is unchanged since.
- `mesh-gameready`, `mesh-convert`, `blender-flatten`, `blender-qa` and `blender-script` with a real Blender on this version.
- The VRM add-on 4.10.7 (read only), and Unity-MCP 2.2.0 inside a Unity editor.
- `comfy-3d`, `character-generate`, image and music generation against comfy-forge 0.20.0.
- UnrealClaude: read, not run (it needs Unreal 5.7). The Godot MCP route built and started, but no agent edited a game with it.
- Retargeting onto a finished Rigify or VRM character with skinned fingers and a face.
- Import in Unity and Roblox Studio; web GLBs in a browser; an MCP SDK client other than the stdio test client.
- Linux and macOS beyond CI.

## Next to raise the score
- Render the new sheets on real Blender and review one generated model with them (PLAN S1).
- Listen to the music tasks and record a `review` for each (PLAN A1).
- Run one asset per generation route on a free GPU, look, review, and record what was wrong with it (PLAN G1, C1).
