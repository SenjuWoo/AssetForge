# Quality assessment

How good the current version really is, scored from evidence. "Done" means the
tasks are finished; this file says whether the result is good. Re-assess after
every release or any change that touches what is scored here.

Version: 0.26.2
Commit: 42380fc6a14e
Date: 2026-12-18
Assessor: owner session, from this version's command runs and inspected outputs, not from reading the code; 0.26.2 changes only the shipped `AGENTS.md` (learning loop), so the 0.26.1 scores stand: on 42380fc `assetforge verify --quick --json` failures [], `test_fleet_surface` (incl. the 6 KB AGENTS.md ceiling), `test_agent_contract`, `test_repo_hygiene` and `test_upgrade_process` OK locally; the full suite runs in CI
Verdict: usable-with-gaps
Bar: Gaea/World Machine-style terrain output (16-bit heightmap, splat masks, erosion) and each engine's own heightmap import rules (Unreal Landscape sizes and scale, Unity TerrainData, Terrain3D regions); gltfpack's own CLI and three.js/Babylon loaders for web GLBs; Godot 4 NavigationServer3D (Recast) baking for navmeshes; Material Maker's own exporter for procedural PBR sets; Godot 4 + Jolt rigid-body behaviour for collision; glTF-Transform CLI and the Khronos validator for mesh checks; Substance/Blender bake workflows (selected-to-active, cage, map set) for baked maps; PrusaSlicer/Meshmixer-style printability analysis for print checks; Godot 4 and Unreal 5.9 import for meshes, morphs and clips; gh/uv for CLI contract, errors and reproducible verified releases

| Dimension | Score | Evidence |
|---|---|---|
| External dependencies current (0.26.1) | 4 | run: upstream blender-skills 2.1.1 `validate_skills.py` OK and 146 of 146 headless tests on Blender 5.3.1; `assetforge blender-skills --json` reports 2.1.1 and every route resolves on the 1.x and 2.x names. run: gimp-mcp-plugin 0.12.0 (29 tests incl. live headless GIMP), img2threejs 2.5.0 (probe and codegen recipes), unity-mcp-cli 2.1.0 (`install-plugin` on a scratch project), moss-tts `6d24d68` (a real `audio-sfx` generation passing the AUDIO checks). cmd: `tests/test_upstreams_manifest.py` fails when a declared version disagrees with a real pin; the update watch reports every entry current, manual or held. Not a 5: torch 2.9.1, the transformers pins, Playwright and dcc-mcp-blender are held, not proven on the newer versions; Unity's editor side was not run (no licence). |
| Works as asked (every requested feature, end to end) | 4 | cmd: `tests/test_terrain.py` 16 OK with live Godot 4.8 and Terrain3D 1.1.0; full suite on the pre-fix 0.26.0 tree 826 ran, only the two bare-machine doctor-size tests failed (fixed, fleet 25 OK); the final-tree gate is recorded in STATE.md. run: `terrain-generate` CLI: unreal 2017 px mountains in 23 s (16-bit PNG opens in Pillow as I;16 at 2017 x 2017), godot 1024 px islands in 7 s with TERRAIN-T3D PASS (16 regions; probe heights within 0.0014 m and control ids equal after import and after a second-process reload), unity 1025 px hills in 3 s (RAW 2 bytes and splat 4 bytes a sample); the same seed gives the same SHA-256 twice; `--input heightmap=` reproduces the hash and now the same size_m/height_m; the godot output folder copied into a fresh Godot project with the addon loads with 0 ERROR lines; the generated Unity importer compiles against Unity 6000.7.0f1's managed assemblies. NOT_TESTED: import inside the Unreal or Unity editor (TERRAIN-ENGINE), a browser load of `glb-web` output. |
| Output quality (look, feel, sound, craft against the bar) | 3 | seen: previews of every preset: ridged mountain ranges with rock on steep faces and scree after thermal erosion, an island with a noise-shaped coast and sand shelf, rolling hills, gentle plains; the splat follows slope and height as designed. Below the bar: no hydraulic erosion (no river valleys or sediment fans that Gaea/World Machine give), splat is four rule-based layers, mountains can read mesa-like (verifier note). TERRAIN-VISUAL stays NOT_TESTED in the tool by design. (0.25 unchanged) navmesh path quality not judged; web GLBs not seen in a browser. |
| Robustness (errors, edge cases, bad input, other mods/apps) | 4 | cmd: verifier probes: illegal sizes per target, unknown target/preset/fractal/noise, custom keys without preset custom, bad names and folders, nan/inf/negative sizes all exit 2 before a job; non-square, wrong-byte RAW and raw_size mismatches exit 6; a flat heightmap exits 5 with TERRAIN-RANGE FAIL; a wrong `TERRAIN3D_ADDON` or `GODOT_EXE` exits 4 naming the setup; source heightmaps unchanged; bounded listings under 8 KB on a bare machine after the doctor detail cut. |
| Code and data health (structure, no dead or copied leftovers) | 4 | cmd: ruff clean; the four step registries agree; terrain maths is one pure module (`terrain.py`) shared by the step and the tests; Godot runs reuse `GodotProject`; the Terrain3D facts (scene property order, benign camera ERROR) are recorded where they are used. |
| Install, docs and packaging (a stranger can use it) | 4 | run: `Install.ps1 -DryRun` on the 0.26.0 tree names AssetForge 0.26.0 and the base Python; the 0.25.0 release zip extracted, `Install.ps1` exit 0, `--version` 0.25.0, doctor exit 0 (same installer). file: RECIPES `terrain-generate` section, PROVIDERS Terrain3D section, CAPABILITIES row, README (51 recipes, Terrain3D row, `TERRAIN3D_ADDON`), IMPORT.md per target with the numbers; the release zip, its install and doctor on this PC are recorded in STATE.md after release. |
| Evidence (what was really run or seen, not assumed) | 4 | run: the live runs above with outputs and previews looked at; an independent verifier pass (FAIL: bare doctor 8,264 bytes and heightmap sizing under recipe defaults; both fixed with tests, plus two low findings) and a re-verify; previous release 0.25.0 published, attested and installed. NOT_TESTED: Unreal/Unity editor import, browser rendering, a real MCP SDK client. |

Scores: 1 broken, 2 works in part, 3 works with clear gaps, 4 good with small
gaps, 5 matches the bar. A 4 or 5 needs evidence from running, seeing or
comparing the result, not from reading the code. The verdict can be no better
than the lowest score allows.

## Weakest points
- `terrain-generate` has thermal erosion only: no hydraulic erosion, rivers or sediment, so terrains read procedural next to Gaea or World Machine output (PLAN TR5's second half).
- Unreal and Unity import are NOT_TESTED: Epic's docs do not say which image corner lands at the Landscape's minimum X/Y; the Unity importer compiles but has not run in an editor (no licence here).
- `glb-web` output is proven by decoding, not by a browser render (GW2 pending); Godot cannot import meshopt GLBs, so web outputs are for the web only.
- `navmesh-check` measures coverage, islands and spawn reachability, not path quality.
- `texture-procedural` opens a Material Maker window for a few seconds and always renders 2048 px; `TEX-VISUAL` stays NOT_TESTED until seen on a surface.
- `physics-check` proves collision sanity in a drop test, not gameplay physics.
- Generated pictures, audio, motion and 3D are not judged by the tool: a person must open each result.

## Not checked
- A terrain imported into Unreal or Unity; Terrain3D textures assigned to the control ids in a lit scene; web GLBs in three.js/Babylon; navmesh agents walking a path; a real MCP SDK client.

## Next to raise the score
- Hydraulic erosion (TR5); a terrain mesh GLB for engine-check (TR3); Terrain3D texture layers from AssetForge material sets (TR4); GW2 browser proof for glb-web; NV2 navmesh over a Terrain3D terrain.
