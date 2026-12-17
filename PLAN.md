# Plan

Open work only (pending and active rows). Shipped rows leave at release; `CHANGELOG.md` and git
history are the archive.

Direction: a genuine reference-image to 3D to engine workflow, with every optional provider
optional and independently installed; everything else supports that path.

## Next candidates

| ID | Task | Status | Depends on | Verify | Evidence |
| --- | --- | --- | --- | --- | --- |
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
| T1 | Material Maker interchange for procedural PBR graphs, once a stable contract exists. Upstream 1.8 (2026-10-25, MIT) documents `material_maker --export-material --target <target> -o <dir> <files.ptex>` (targets Blender, Godot, Unity, Unreal); headless run, size flags and map formats undocumented (2026-12-17) | pending | spike: pinned 1.8, one `.ptex` exported with no window | run: one graph round-trip | - |
| T2 | Texture compression and channel validation, only with a verified official backend. Candidate: gltfpack (meshoptimizer v1.3, MIT) `-tc` KTX2 via built-in Basis Universal, after E1; not for engine imports by default (2026-12-17) | pending | backend choice, E1 | run: compressed set validated by that backend | - |
| R1 | Optional remote GPU execution (never a core requirement) | pending | - | run: one GPU recipe on a remote host | - |
| S1 | Split the gate into a no-provider quick suite and the full provider suite (measure first: Blender tests dominate the 12-minute run) | pending | - | cmd: timed quick and full runs | - |
