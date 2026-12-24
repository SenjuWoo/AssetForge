# Plan

Open work only. Shipped rows leave at release; `CHANGELOG.md` and Git history are the archive.
Rows are ideas with a check, not a queue: a better idea may replace any of them.

Direction: from a reference picture or a few words to an asset an engine loads and a viewer likes, with
every provider optional.

## Next

| ID | Task | Waits for | Proven when |
| --- | --- | --- | --- |
| S1 | `look` with its ten sides, `mesh-gameready` with `MESH-SIDES`, and `blender-qa`'s seven views on real Blender | Blender free | the sheets opened and inspected; the example sword and a generated model reviewed |
| G1 | `comfy-3d` live end to end | idle GPU | a picture becomes a GLB that passes `validate`, `look` and `engine-check` |
| C1 | `character-generate` (CharBaby, WIP) end to end, with clothes | CharBaby, MPFB target packs | validation, engine import and a passed `review` on two people |
| Q1 | One organic hero with `organic-hero`, or better with `blender-script`, compared with Cycles, Godot and Unreal renders | idle GPU | the three renders side by side, reviewed |
| M6 | Retarget onto a finished Rigify character and a VRM character, and from an outside mocap BVH (the bare Rigify metarig works) | VRM and Rigify characters | `engine-check` and a passed `review` on each |
| A1 | Listen to `audio-music-edit`'s `cover`, `extract`, `lego` and `complete`; compare the turbo and larger ACE-Step models | someone to listen | a passed `review` for each task |
| M7 | Foot-lock pass for `motion-retarget` | M6 | a foot-slide number in `RETARGET-001`; planted feet in the strip |
| G2 | Pose test for rigged meshes inside `validate`: eyeproof bends the joints of a file without clips since 1.1.0, so check what `MESH-SIDES` already finds first | - | a rig that is consistent but does not deform fails |
| L1 | `look` inside an engine: render the imported asset in Godot, then Unreal | - | the engine's own picture beside Blender's |
| P1 | Overhang and support check in `print-qa`, compared with a slicer | a slicer | same findings on 3 meshes |
| U1 | `engine-check --engine unity` | an activated Unity licence | a GLB loads in a batchmode project |
| U2 | Roblox Studio import of an exported package | Roblox Studio | the import recorded |
| U3 | Live Unreal MCP handshake | an open Unreal editor | a client lists its tools |
| I1 | img2threejs picture to reviewed ObjectSculptSpec, render beside the reference, then a portable GLB | img2threejs | `validate`, and the losses named |
| E1 | Export profiles for the web and for Skyrim (a project profile covers simple cases today) | - | `export --dry-run` per target |
| T2 | Texture channel validation (packed maps, colour space) | - | a swapped channel is caught |

## Later

| ID | Task | Waits for | Proven when |
| --- | --- | --- | --- |
| TR3 | `terrain-generate --set mesh=true`: a grid GLB of the terrain | - | it passes `validate` and `navmesh-check` |
| TR4 | Terrain3D texture layers from AssetForge material sets | - | `terrain.tscn` loads with 4 textures |
| TR5 | Hydraulic erosion (thermal is in) | - | rivers and fans in the preview; slope statistics before and after |
| NV2 | `navmesh-check` over a Terrain3D terrain | - | a bake over a generated terrain |
| GW2 | Browser load proof for `glb-web` in teardown's Chromium | teardown | a page loads the GLB and reports its triangle count |
| VX1 | Effekseer dependency check and packaging from the `.efkefc` `INFO` chunk | an effect to ship | a missing texture is named |
| R1 | Optional remote GPU | a remote host | one GPU recipe runs there |
