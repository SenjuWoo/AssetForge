# Quality assessment

How good this version really is, from evidence gathered on this version. Nothing is carried over from an older
record: a score expires with its version, and what was not run again is listed as not checked. A score is a finding,
not a target or a ceiling; raise or lower it when you have better evidence.

Version: 0.36.1
Commit: 0b3685db4b74
Date: 2026-12-31
Assessor: 0.36.1 moves tool versions and corrects one guide: blender-skills 2.1.4 passes its 186 upstream tests and 71 AssetForge tests on the real Blender (one of them, about eyeproof's time limit, only when run again alone), DCC-MCP 0.2.35 made a sphere through its gateway, both img2threejs recipes ran, the Unity-MCP install ran on a scratch project without opening Unity; the full gate with every provider was not run. For 0.36.0: owner session (Opus 5.6), from command runs and measurements; a separate checker went over the change four times: 8, 5 and 3 faults, all fixed, then none that stops a release; its last remark on the tempo check was fixed after that and is covered by a test
Verdict: usable-with-gaps
Bar: what an expert gets by driving the models, Blender and the engines by hand: AssetForge must not make a result worse or a new model wait, and must say truthfully what was checked

| Dimension | Score | Evidence |
|---|---|---|
| Game-ready meshes keep the sculpt (0.36.0) | 4 | run: a house of 699,956 triangles cut to 17,000: shading 34.2 degrees off the source without the bake, 4.4 with it (axe 4.1 and 0.4); seen: source, old and new side by side, window bars and beams whole again; cmd: metal keeps its colour in a baked sphere. Not checked: rigged characters, which keep the old path. |
| Works as asked (every requested feature, end to end) | 3 | cmd: `audio-sfx`, `audio-music` and `audio-process` ran through the command line with stand-in models: the take of the asked kind wins over a better prompt match, the take at the asked tempo wins for a loop, and the notch empties `AUDIO-TONES`. run: `audio-sfx` with the real MOSS and CLAP models, nine prompts with two takes each (four in 2 min 42 s): a snapping plank, a creaking door, a struck shield, breaking glass and a wooden knock rank first of 35 kinds; a footstep and rain (no kind of their own) are judged by the prompt match |
| Not limiting newer models | 4 | cmd: a test changes each limit of the new verdicts and sees the verdict change; `kind` takes a description of one's own; `kind=off` and `ASSETFORGE_GPU_MEMORY_WAIT=0` go back to the old way. No tone frequency is built in |
| Output quality (look, feel, sound, craft against the bar) | 3 | run: tempo and tones measured on 25 finished music takes; the tempo agrees with an independent measurement within 0.3 % on 17 of them, and the notch left 0, 0, 2 and 2 of 24, 1, 33 and 21 tones in four. run: the kind rule replayed on 360 finished effects of a game with their stored scores and prompts, against that project's own choice: of 338 takes it kept, 300 pass (253 by the prompt match alone) and 6 fail (18); of 22 it dropped, 3 pass (5). The rule's idea and that choice come from the same project, so this is no independent proof. run: 109 made-up loops: of 46 asked at their own tempo 44 pass and 2 are unknown, and none of 63 asked at another one passes; verdicts on 25 real takes are as before. Nobody listened |
| Robustness (errors, edge cases, bad input) | 4 | cmd: `test_audio_takes` 29 OK: a full card, one that frees up, one that does not answer and one that is too small; noise, a held chord and silence have no tempo; a CLAP failure loses no take. `test_start_retry` 4 OK: a program Windows could not start is started once more, any other failure is not. `test_audio` 56, `test_audit_regressions` 30, `test_fleet_surface` 24 and the music editing tests OK. The whole suite has not run on this version |
| Code and data health (structure, no dead or copied leftovers) | 4 | cmd: `ruff check src tests scripts --select E9,F` clean. Gap: `cli.py`, `providers.py` and `adapters.py` are about 2,000 lines each |
| Install, docs and packaging (a stranger can use it) | 4 | run: CI installs the zip on a clean Windows runner. The published 0.35.0 zip equals a local build from the tag and its attestation verifies; it was installed on the owner's PC and `doctor` shows no failure. 0.34.0 went out with one code-scanning alert open (a file name that held the export up); 0.34.1 fixed it, a test times every name rule and the release waits for the code scan. Gap: `engine-check --engine unity` needs an active Unity licence, which only its owner can switch on |
| Evidence (what was really run or seen, not assumed) | 3 | run: everything named above; the three new command-line tests fail on 0.34.2. The limits for sound kinds and breaks come from another project's notes and were not measured again |

Scores: 1 broken, 2 works in part, 3 works with clear gaps, 4 good with small
gaps, 5 matches the bar. A 4 or 5 needs evidence from running, seeing or
comparing the result, not from reading the code. The verdict can be no better
than the lowest score allows.

## Weakest points
- `audio-sfx` reads the kind of sound from the prompt's words. An unusual wording is judged by the prompt match alone; a misread one can cost a good take its PASS (never more than a WARNING), or pass a wrong one when no take passes the prompt match; when one does, the result is a WARNING that names both takes. The list has no kind for rain, footsteps, fire or thunder: those go by the prompt match.
- The metre of a music take is not measured.
- `engine-check` proves import and load, not how the asset looks in the engine.
- The QA gate's material sheet shows Blender's viewport colours: a procedural material is grey there. `look` after `blender-flatten` shows the real one.
- `MESH-SIDES` flags intended contact, such as a cord sunk into a hilt, as `parts-cross`; the judge settles it in the note.
- One of seven in-between motion runs of 0.32.1 ended without a message; the cause is unknown and the error now carries the exit code.
- `plan` matches words, not meaning.
- Terrain has thermal erosion only.

## Not checked
- A take of the wrong kind from the real models (only right ones came out); the wait for GPU memory on a card that is really full; `audio-music` with a real backend.
- Engine imports, Blender recipes and exports on this version: their code is unchanged since 0.34.2, where they were run.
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
