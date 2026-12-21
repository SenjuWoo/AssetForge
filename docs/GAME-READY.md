# Game-ready meshes

Engines count **triangles**. A quad is 2 triangles. A generated axe at about 700,000 triangles is a sculpt. It is not a game asset, and it **fails** this gate.

The one command below ships a handheld prop (an axe, a sword, a tool) at **20,000 triangles or fewer**, with textures at **1024**. You do not pick a number. A result over the cap fails. There is no slack past the cap.

## One command

```bat
assetforge.cmd run mesh-gameready --input mesh=model.glb
```

Needs Blender on the machine. The recipe imports the GLB, collapses it, shrinks textures, validates, and writes `{name}-gameready.glb`. A `.spz` is a preview. Pass the `.glb`.

From comfy-forge, the same recipe is:

```powershell
powershell -File TOOLS\game-ready.ps1 -Input model.glb
```

## The four budgets

| Budget | Triangles | Texture | When |
| --- | ---: | ---: | --- |
| `game` (default) | 20,000 | 1024 | Use this. It is the Roblox MeshPart ceiling, and the ceiling this pipeline uses for a handheld prop in Unity, Godot, and Unreal. |
| `hero` | 30,000 | 2048 | Close-up prop only. You have to ask for it. It does **not** pass a Roblox mesh import. |
| `accessory` | 4,000 | 1024 | A Roblox accessory worn on an avatar. Marketplace accessories cannot exceed 4,000 triangles. |
| `character` | 100,000 | 2048 | A full character mesh for Unity, Godot or Unreal. This pipeline's ceiling, not a published engine limit. It does **not** pass a Roblox mesh import. |

```bat
assetforge.cmd run mesh-gameready --input mesh=model.glb --set budget=hero
assetforge.cmd run mesh-gameready --input mesh=model.glb --set budget=accessory
assetforge.cmd run mesh-gameready --input mesh=model.glb --set budget=character
```

Leave `tris` and `texture` at `0`. That means "use the budget". A triangle count above the budget is rejected before Blender starts. `pc` is not a budget; on `game` a request for `50000` is refused, and `700000` is refused on every budget. `glb-optimize` does not decimate; this recipe does.

Blender is asked for 85% of the cap so a little overshoot still lands at or under it. The written file is what gets checked. 20,000 passes. 20,001 fails. A file that is still over the cap is deleted and the job fails.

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

## What you do not change

The generator's 700,000 decimate widget is the sculpt, so the texture bake stays sharp. Do not lower it to chase a smaller file. Run this command after the GLB exists.

`blender-optimize` and `blender-retopo-uv` still need a `.blend`. They are not a second importer for this GLB.

This gate checks one mesh file. For a full character mesh use `budget=character` (100,000 triangles); the other budgets are for props and worn accessories.

## Why these numbers

Checked 2026-11-12:

- Roblox, [general mesh specifications](https://create.roblox.com/docs/art/modeling/specifications) (updated 2026-11-11): an individual mesh cannot exceed **20,000** triangles.
- Roblox, [rigid accessory specifications](https://create.roblox.com/docs/art/accessories/specifications) (updated 2026-06-16): a worn accessory cannot exceed **4,000** triangles. Marketplace accessory textures cannot exceed 2048. This pipeline uses 1024 on that budget.
- Unity's modeling-performance and mesh-LOD docs do not publish one prop triangle count. Fewer polygons run faster, and automatic LOD roughly halves each level.
- Godot's 3D performance docs do not publish a prop triangle cap. Avoid triangles that are smaller than a pixel.
- Unreal LOD groups step down by about half. Nanite is for dense environment meshes. It is not a reason to ship a 700,000-triangle weapon.

20,000 is the default because it is the strict official cap that also fits a handheld weapon everywhere else. 30,000 exists only when you say `hero`. 100,000 exists only when you say `character`, for a full character mesh on Unity, Godot or Unreal: it is this pipeline's ceiling for one character with 2048 px textures, not an engine-published limit, and nothing over it ships here.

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
