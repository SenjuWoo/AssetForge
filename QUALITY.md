# Quality assessment

How good this version really is, from evidence gathered on this version. Nothing is carried over from an older
record: a score expires with its version, and what was not run again is listed as not checked. A score is a finding,
not a target or a ceiling; raise or lower it when you have better evidence.

Version: 0.34.2
Commit: becdd50c5ca53334ff6787f3dccbf5beae7f6257
Date: 2026-12-25
Assessor: owner session (Opus 5.6), from command runs and measurements, and a separate check of the whole change
Verdict: usable-with-gaps
Bar: what an expert gets by driving the models, Blender and the engines by hand: AssetForge must not make a result worse or a new model wait, and must say truthfully what was checked

| Dimension | Score | Evidence |
|---|---|---|
| Works as asked (every requested feature, end to end) | 4 | run: `engine-check` with good and broken GLBs on the real Godot 4.8, Unity 6000.7.1f1 and Unreal 5.9.0, each loaded again in a second process, with the right verdict and exit code. run: `blender-flatten` with a 1024 px bake on Blender 5.3.1, then an export for each engine: Unreal's normal map is the exact green inverse of the baked one, Unity's and Godot's are the baked one unchanged. Gap: no lit picture inside an engine |
| Not limiting newer models | 4 | file: a project profile can set the four things the export now decides (`normal_map`, `packed_mask`, `collision`, `gltf`), so a newer engine needs no new release; a GLB is refused only for an extension the engine cannot read, with the way out in the message |
| Output quality (look, feel, sound, craft against the bar) | 3 | seen: the ten sides, the wireframe, the reference beside its side and the seven QA views, rendered by the real Blender for a baked crate and the example sword; the sheets show every side as named. No model, picture or sound was generated for this version, so how often real generated models are flagged wrongly is unknown |
| Robustness (errors, edge cases, bad input) | 4 | run: a scene with a destroyed picture inside passed `validate` and the real Unity until 0.34.2; now it is a `FAIL` and a warning. cmd: `test_upgrade_process` 52, `test_engine_check` 50, `test_exporters` 84, `test_engines` 30, `test_texture` 22 and the other changed files OK here, the engine ones against the real engines; the whole suite runs on hosted CI for the released commit. An engine that does not start, crashes or runs out of time is `NOT_TESTED`, never a fault of the file |
| Code and data health (structure, no dead or copied leftovers) | 4 | cmd: `ruff check src tests scripts --select E9,F` clean. Gap: `cli.py`, `providers.py` and `adapters.py` are about 2,000 lines each |
| Install, docs and packaging (a stranger can use it) | 4 | CI installs the zip on a clean Windows runner. 0.34.0 went out with one code-scanning alert open (a file name that held the export up); 0.34.1 fixed it, a test times every name rule and the release waits for the code scan. Gap: `engine-check --engine unity` needs an active Unity licence, which only its owner can switch on |
| Evidence (what was really run or seen, not assumed) | 3 | run: everything named above. A separate check ran the change against its description, the real engines and its own broken files; it found eight faults (a normal map with atlas padding left unturned, a mask that took another file's name, import notes that ignored a project profile, five sentences or names), and two more found some twenty in how normal maps are recognised and recorded (a blue button taken for a normal map, `RockNormalGL.png` not read as a name, one direction recorded for two maps, a map turned twice when a package became a source again); all fixed, the code ones with a test that fails on the version before. A random test then exported 1,000 sets of maps with known directions through chains of the three engines and compared every claim of a package with its pixels: 0 faults, while it finds some in two earlier drafts within 25 sets. The recognition was also run on 120 normal maps of a real game and of Unity's samples: every one stored as colour vectors is known, except four damaged conversions that lean as a whole; of ten one-colour blue buttons eight are not, and two are, because their blue is almost exactly that of an empty normal map. A blue colour gradient named `_normal_gl` or `_normal_dx` can still pass for one. The full local gate was not run for this version; see below |

Scores: 1 broken, 2 works in part, 3 works with clear gaps, 4 good with small
gaps, 5 matches the bar. A 4 or 5 needs evidence from running, seeing or
comparing the result, not from reading the code. The verdict can be no better
than the lowest score allows.

## Weakest points
- `engine-check` proves import and load, not how the asset looks in the engine.
- The QA gate's material sheet shows Blender's viewport colours: a procedural material is grey there. `look` after `blender-flatten` shows the real one.
- `MESH-SIDES` flags intended contact, such as a cord sunk into a hilt, as `parts-cross`; the judge settles it in the note.
- One of seven in-between motion runs of 0.32.1 ended without a message; the cause is unknown and the error now carries the exit code.
- `plan` matches words, not meaning.
- Terrain has thermal erosion only.

## Not checked
- The full local gate with Blender, GIMP, Godot, Unreal and local speech in one go. Last run whole on 0.32.1; the motion and music code is unchanged since.
- Unity 2022.3 and 2021.3: the glTFast release for them is chosen from the packages' own data.
- Unity's answer to a missing licence, with a real missing licence.
- `mesh-convert` and `blender-script` with a real Blender on this version.
- `comfy-3d`, `character-generate`, image and music generation against comfy-forge 0.20.0.
- An agent that edits a game through the Unreal, Unity or Godot MCP server.
- Retargeting onto a finished Rigify or VRM character with skinned fingers and a face.
- Import in Roblox Studio; web GLBs in a browser; an MCP SDK client other than the stdio test client.
- Linux and macOS beyond CI.

## Next to raise the score
- Render an exported asset inside Godot, then Unreal, beside Blender's picture (PLAN L1).
- Listen to the music tasks and record a `review` for each (PLAN A1).
- Run one asset per generation route on a free GPU, look, review, and record what was wrong with it (PLAN G1, C1).
