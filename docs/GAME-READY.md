# Game-ready meshes

`mesh-gameready` takes a GLB of any density (an image-to-3D sculpt is about 700,000 triangles), collapses it in Blender without tearing UV seams, fits its textures, validates it and writes `{name}-gameready.glb`. A `.spz` is a preview; pass the `.glb`.

```bat
assetforge.cmd run mesh-gameready --input mesh=model.glb
```

From comfy-forge, the same recipe is `powershell -File TOOLS\game-ready.ps1 -Input model.glb`.

## Pick the budget for the engine

| Budget | Triangles | Texture | Whose number |
| --- | ---: | ---: | --- |
| `game` (default) | 20,000 | 2048 | Roblox: [one mesh cannot exceed 20,000 triangles](https://create.roblox.com/docs/art/modeling/specifications). A safe default, not a target for other engines. |
| `accessory` | 4,000 | 1024 | Roblox: [rigid](https://create.roblox.com/docs/avatar/rigid-accessories/specifications) and layered accessories cannot exceed 4,000. Marketplace textures at most 2048. |
| `hero` | 30,000 | 2048 | AssetForge default for a close-up prop. |
| `character` | 100,000 | 4096 | AssetForge default for a full character mesh. |
| `full` | all | all | No collapse and no texture resize: Unreal Nanite, offline renders, or a mesh that is already right. |
| `tris=<n>`, `texture=<n>` | yours | yours | Used as given, over any named budget. `tris` above the budget leaves textures alone unless you set `texture` too. |

```bat
assetforge.cmd run mesh-gameready --input mesh=model.glb --set budget=character
assetforge.cmd run mesh-gameready --input mesh=model.glb --set tris=250000 --set texture=4096
assetforge.cmd run mesh-gameready --input mesh=model.glb --set budget=full
```

Unity, Godot and Unreal publish no triangle limit (checked 2026-12-22), so there the budget is a decision about screen size, instance count and LODs. Roblox takes textures up to [4096 px](https://create.roblox.com/docs/art/modeling/texture-specifications) and streams them down by device; its triangle limit is per mesh, so a model split into several meshes may hold more in total, and `export --target roblox` checks the largest mesh.

For a named budget Blender is asked for 85% of the number so a little overshoot still lands under it; the written file is what gets checked, and one over the budget is deleted and fails the job. An explicit `tris` is asked for as it is. When a default did the collapsing, the step says so and names the way around it. `glb-optimize` does not decimate; this recipe does.

## Look at it from every side

The run ends with `MESH-VISUAL` open. `assetforge look <asset>` draws ten sides and the triangles, `assetforge review` records the verdict. A model generated from one picture has guessed sides, and a collapse can tear or smear what the picture never showed, so the front alone proves little. With [eyeproof](PROVIDERS.md#eyeproof-eyeproof) installed, `MESH-SIDES` measures those sides and names the ones to open.

## Shape keys and animation

Shape keys and animation come through. The Decimate modifier refuses a mesh
with shape keys, so a keyed mesh is collapsed without them and its keys are
rebuilt on the collapsed mesh: each new vertex takes the distance-weighted
offset of its four nearest original vertices, and the action that drives the
keys moves with them. Skeletal clips are kept too (`animations=false` drops
both). A morph mesh without UVs gets a smart-project UV map, because engines
build tangents from UVs (Godot logs an error per blend shape otherwise).

Validation proves what arrived: `GLB-017` checks every morph target (one
VEC3 row per vertex, finite, moves something, names and default weights
match the count, a `weights` animation carries one value per target per
key) and warns when no animation drives them; `GLB-018` warns when an
animation holds one value from first key to last (exported but flat).

## Keep the sculpt

The generator's 700,000-triangle setting is the sculpt, so the texture bake stays sharp. Do not lower it to chase a smaller file: run this command after the GLB exists.

`blender-optimize` and `blender-retopo-uv` need a `.blend`. They are not a second importer for this GLB.

## Rigged characters from game files

`mesh-convert` keeps rigs, weights and animations as Blender imports them, and GLB validation checks that the skin data is consistent. For a character pulled out of a game, the importer's result is often not the in-game shape. What worked on Bethesda characters ported to FBX, glTF, Fallout 4 and Titanfall 2:

- **Place skinned vertices with the game's skinning formula**, not the importer's rest pose: read each shape raw and compute `v = sum(w * bone_global * skin_to_bone) * v_shape` with the skeleton file's global transforms, scale included. Import unbound and without the importer's skin transform so the mesh coordinates equal the file, match welded vertices by position, then move the rig bones onto the scaled joints. Importer placement gave an exploded, then squat character.
- **Rigid armour pieces: skin them 100 % to the attach bone** instead of parenting them to it. Place the piece with the attach bone's global transform (with scale) times its local transform, give it one vertex group at weight 1 and an armature modifier, and keep the bone name as a custom property. Bone-parented objects do not survive FBX into game toolchains; the skinned form went through every target.
- **Decide proportions before retargeting onto a fixed-length game skeleton.** Fallout 4 locks bone lengths and animates pelvis height: a rename-only retarget came out with legs 0.8x and torso 1.27x of the source. Compare the leg-to-torso ratio against the source render first and plan race height plus torso scale, or a custom skeleton. Titanfall 2: keep the donor bone names, order and rest rotations and move the joints; `r2studiomdl` applies no root rotation; RePak needs `compressLevel` 0 and an existing output folder.
- **Gate the export by re-importing it.** In an empty headless Blender, re-import the FBX/GLB and check: one armature; bone, mesh and triangle counts against your manifest; every vertex weighted and every group a real bone; metre scale and upright; textures on disk; glTF joint count. Then rotate one bone (a jiggle bone is ideal) and require that some, but fewer than half, of the vertices move. Export with an explicit object selection so hidden set or LOD collections do not leak in. AssetForge's own rig check proves consistent data only; this gate proves the skin deforms.
- **Transplanted parts carry the donor's hidden per-vertex data.** Hands, feet or a head grafted from another model bring their donor's vertex colours (COL0 drives outline width, AO and masks in the target shader) and any extra UV sets with them, so the grafted region shades differently no matter how well the albedo matches — measured: outline and pen strokes showed only on grafted feet and hands. Set the grafted vertices' hidden channels to the target region's dominant values, run a thin-dark-line (black top-hat) removal over the grafted albedo region minus fine-detail zones (toes, fingers) and blur painted tone patches at the junction, then judge the seam on a flat, albedo-only render, not a lit one: lighting hides exactly the mismatch the shader will show.

## Reviewing a character after shape edits

- Look at it in the pose the game idles in (arms down), not the bind pose: raised arms stretch the chest, armpit and shoulder and hide junction defects. Recompute normals on the copy you render.
- Render a true profile and a 3/4 close-up of each edited region beside the last accepted version. Read the silhouette first, the shading second.
- To blend an added or enlarged form into its base (a horn on a skull, a cheek on a thigh), do not smooth harder: Laplacian smoothing shrinks the form and leaves a bump-dip-bump in silhouette. Per slice across the junction (about 6 mm bins, half-overlapped), take the upper convex hull of the profile between an anchor on the base and the crest of the form, lift points below it onto the hull (fill only, capped), average the bins, diffuse the displacement about 14 iterations and fade it sideways, then smooth briefly where anything moved.
