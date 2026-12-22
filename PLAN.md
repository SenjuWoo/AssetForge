# Plan

Open work only (pending and active rows). Shipped rows leave at release; `CHANGELOG.md` and git
history are the archive.

Direction: a genuine reference-image to 3D to engine workflow, with every optional provider
optional and independently installed; everything else supports that path.

## Next candidates

| ID | Task | Status | Depends on | Verify | Evidence |
| --- | --- | --- | --- | --- | --- |
| C1 | Complete the WIP CharBaby route: validate `character-generate` end to end, body fitting and a clothed test | pending | isolated CharBaby, Blender, MPFB, `faceunits01`/`visemes01` | run: `character-generate` + validation + engine import + preview; full suite | 0.29.0 (`ebb28d7`) ships the optional route as WIP, not fully tested or visually approved; local full suite 856 OK/2 skipped, CI green, release `v0.29.0` published |
| Q1 | Build and score one organic hero end to end with `organic-hero`; render the baked GLB in Godot and Unreal and compare with Cycles | pending | idle GPU, Blender | run: `assetforge run organic-hero ...`; QUALITY.md output-quality row from the renders | - |
| P1 | Compare `print-qa` with a slicer's own report on the same meshes; add an overhang/support check | pending | a slicer (PrusaSlicer or similar) | run: print-qa vs slicer on 3 meshes | - |
| M6 | Retarget onto a Rigify and a VRM character and from an external mocap BVH; fix what the bone map gets wrong | pending | VRM add-on, rigs | run: motion-retarget on each + engine-check | - |
| M7 | Optional foot-lock IK pass for motion-retarget (ground contact, no sliding) | pending | M6 | run: retarget strip shows planted feet; RETARGET-001 foot-slide metric | - |
| G1 | `comfy-3d` live end to end on an idle GPU | pending | idle GPU | run: `assetforge run comfy-3d --input <picture>` | - |
| G2 | Re-import + pose-a-bone export gate inside `validate` for rigged meshes | pending | - | cmd: `python -m unittest discover -s tests` | - |
| U1 | Unity import check (`engine-check --engine unity`) once a Unity license is activated: batchmode `-createProject` exited 198 without one; would add the glTFast package and load the GLB in a batchmode project | pending | Unity licence | run: `engine-check --engine unity <file.glb>` | - |
| U2 | Roblox Studio import of an exported package (engine import is `NOT_TESTED` for Roblox) | pending | Roblox Studio | run: import the `export --target roblox` package and record it | - |
| U3 | Live Unreal MCP handshake against an open editor; record the client config `engines --print-config` generates | pending | Unreal editor open | run: MCP client against `http://127.0.0.1:8000/mcp` | - |
| I1 | img2threejs image-to-spec: upstream intake, texture and material analysis, then a reviewed ObjectSculptSpec (agent review gates required) | pending | img2threejs | run: probe + spec on 2 reference images | - |
| I2 | Render/visual review of the generated Three.js factory with comparison evidence | pending | I1 | run: compiled render beside the reference | - |
| I3 | Convert the reviewed procedural result to a portable GLB, validate and export; report feature loss, never hide it | pending | I2 | run: `validate` + `export --dry-run` on the converted GLB | - |
| B1 | Controlled processing for imported `.blend` scenes beyond the QA-only recipe | pending | Blender | run: a recipe on a third-party `.blend` | - |
| E1 | Export profiles for the web and for Skyrim | pending | - | cmd: profile tests + `export --dry-run` per target | - |
| T2 | Texture channel validation. The compression half moved to GW1 (`glb-web`, gltfpack decided 2026-12-17; no longer waits for E1) | pending | GW1 | run: channel checks on a compressed and an uncompressed set | - |
| R1 | Optional remote GPU execution (never a core requirement) | pending | - | run: one GPU recipe on a remote host | - |
| S1 | Split the gate into a no-provider quick suite and the full provider suite (measure first: Blender tests dominate the 12-minute run) | pending | - | cmd: timed quick and full runs | - |

## Later (not scheduled)

| ID | Task | Status | Depends on | Verify | Evidence |
| --- | --- | --- | --- | --- | --- |
| TR3 | `terrain-generate --set mesh=true`: a grid GLB of the terrain (capped triangle count) so `engine-check`, `physics-check`, `navmesh-check` and web targets can use it | pending | TR1 | run: the GLB through `validate` and `navmesh-check` | - |
| TR4 | Terrain3D texture layers from AssetForge material sets (`texture-procedural` / `texture-pbr` maps packed to albedo+height and normal+roughness) | pending | TR2 | run: `terrain.tscn` loads with 4 texture assets; looks `NOT_TESTED` | - |
| TR5 | Erosion pass (thermal, then hydraulic if the time allows) before the splat | pending | TR1 | run: slope statistics before and after; preview inspected | - |
| NV2 | `navmesh-check` over a Terrain3D terrain through `generate_nav_mesh_source_geometry` | pending | NV1, TR2 | run: bake over a generated terrain | - |
| GW2 | Browser load proof for `glb-web` in teardown's Chromium (three 0.186.1, MeshoptDecoder, KTX2Loader): turns `WEB-RENDER` into a load check | pending | GW1, teardown | run: page loads the GLB, triangle count read back | - |
| VX1 | Effekseer dependency check and packaging from the `.efkefc` `INFO` chunk (pure Python, no Effekseer binary); only when the owner has an effect to ship | pending | an `.efkefc` from the owner | run: a missing texture is named; package holds every dependency | - |
