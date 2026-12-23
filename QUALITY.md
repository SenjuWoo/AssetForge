# Quality assessment

How good this version really is, from evidence gathered on this version. Nothing is carried over from an older
record: a score expires with its version, and what was not run again is listed as not checked. A score is a finding,
not a target or a ceiling; raise or lower it when you have better evidence.

Version: 0.32.1
Commit: @COMMIT@
Date: 2026-12-23
Assessor: owner session (Opus 5.6), from command runs, measurements and inspected pictures; an independent verifier
Verdict: usable-with-gaps
Bar: what an expert gets by driving the models, Blender and the engines by hand: AssetForge must not make a result worse or a new model wait, and must say truthfully what was checked

| Dimension | Score | Evidence |
|---|---|---|
| Works as asked (every requested feature, end to end) | 4 | run: on an RTX 4080 SUPER, `motion-inbetween` joined, looped, turned and posed clips that `motion-generate` had made, and two results went through `motion-retarget` onto Rigify's human metarig; Godot 4.8 imported one with its clip. `audio-music-edit` ran all seven tasks on real tracks. Over MCP, an installed copy routed two plain requests to these recipes and ran both (7 s and 33 s); that run found the missing project folder fixed in 0.32.1. Gap: one of seven in-between runs ended without a message and the same request then worked twice; the cause is unknown |
| Not limiting newer models | 4 | cmd: `tests/test_judgement.py` holds the lifted limits. file: MotionBricks and ACE-Step are pinned commits with their limits read from the model's own files. Gap: a newer model of either needs a new pin here first, unlike the open routes `comfy-workflow` and `blender-script` |
| Output quality (look, feel, sound, craft against the bar) | 3 | seen: the sheets of a walk joined to a wave, a corner, a posed turn and one retarget strip read as natural movement. Measured: jolt at a seam 1.5 to 9.1 cm where the clips themselves reach 3.6 to 8.7 cm; music joins without a hole or a level step, and the kept part equals the source. Nobody listened to the music. `cover`, `extract`, `lego` and `complete` follow the beat, but CLAP hardly recognises the asked style or instrument (0.01 to 0.21) |
| Robustness (errors, edge cases, bad input) | 4 | cmd: full suite (`scripts/gate.py`): 948 tests in 240 classes pass, Blender, GIMP, Godot, Unreal, FFmpeg and local speech included, run in parts. run: an independent verifier proved 17 defects in the first candidate and 9 in the second, among them music 3 dB off that the check passed, two setups deleting each other's files, and a spine bone driven by the head on some rigs; all with a failing case were fixed and hold a test. That many in finished candidates is why this is not a 5 |
| Code and data health (structure, no dead or copied leftovers) | 4 | cmd: `ruff check src tests scripts --select E9,F` clean; the four step registries agree; both checkouts share one fetch, pin and environment module. Gap: `providers.py` and `cli.py` are about 2,000 lines each |
| Install, docs and packaging (a stranger can use it) | 4 | run: `motion-setup motionbricks`, `audio-setup music-edit` and `tool-setup godot-mcp` installed from the pins; sizes in the guides are measured. CI installs the zip on a clean Windows runner |
| Evidence (what was really run or seen, not assumed) | 4 | run: everything named above. Not covered: see below |

Scores: 1 broken, 2 works in part, 3 works with clear gaps, 4 good with small
gaps, 5 matches the bar. A 4 or 5 needs evidence from running, seeing or
comparing the result, not from reading the code. The verdict can be no better
than the lowest score allows.

## Weakest points
- One of three loops slid its feet at 32 cm/s; the check flags it, a longer or shorter gap is the remedy to try.
- Music results are measured, not heard.
- `lego` and `complete` are hit and miss: make several takes.
- The silent end of one MotionBricks run is unexplained; the error now carries the exit code.
- `plan` matches words, not meaning.
- Terrain has thermal erosion only.

## Not checked
- `comfy-3d`, `character-generate`, image and music generation against comfy-forge 0.20.0.
- UnrealClaude: read, not run (it needs Unreal 5.7). The Godot MCP route built and started, but no agent edited a game with it.
- Retargeting onto a finished Rigify or VRM character with skinned fingers and a face.
- Import in Unity and Roblox Studio; web GLBs in a browser; an MCP SDK client other than the stdio test client.
- Linux and macOS beyond CI.

## Next to raise the score
- Listen to the music tasks and record a `review` for each (PLAN A1).
- Run one asset per generation route on a free GPU, look, review, and record what was wrong with it (PLAN G1, C1).
