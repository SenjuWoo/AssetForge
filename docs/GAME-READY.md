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

## What `export` changes for each engine

`assetforge export ASSET --target godot|unity|unreal` writes a package that fits the engine; the asset's own files stay as they are. `export.json` records every change and `IMPORT.md` lists the settings that are left to you. Checked on Godot 4.8, Unity 6000.7.0f1 with glTFast 6.22.0, and Unreal 5.9.0.
`validate` reads the pictures inside a GLB as well (`GLB-012`): an engine loads a model with a damaged picture without it, and Unity does not say so.

| | Godot | Unity | Unreal |
| --- | --- | --- | --- |
| Loose normal map | green up (OpenGL) | green up (OpenGL) | green down (DirectX) |
| Occlusion, roughness, metallic | ORM texture | one mask texture: metallic R, occlusion G, smoothness A. URP Lit takes it as Metallic Map and Occlusion Map, HDRP Lit as Mask Map | ORM texture |
| Collision meshes | `<name>-convcolonly` | shown as visible meshes; the package holds an editor script that makes them Mesh Colliders (copy it into the project once) | `UCX_<mesh>` |
| Quantized geometry | refused | read | read |
| Draco | refused | package `com.unity.cloud.draco` | read |
| meshopt (`EXT_`) | refused | package `com.unity.meshopt.decompress` | refused |
| KTX2 textures | read | package `com.unity.cloud.ktx` | refused |
| WebP textures | read | refused | refused |
| Levels of detail | made on import | not made for a GLB: LOD Group, or `MeshLodUtility.GenerateMeshLods` in a script | Nanite is on after the import; without it, an LOD Group |

- `TEXTURE-NORMAL` is a `WARNING` when nothing says which way the green of a loose normal map points, or when two material records say different things. The texture recipes and `blender-flatten bake=` record it; for a file of your own its name counts: `rock_normal_gl.png`, `RockNormalDX.png`. A name alone does not make a picture a normal map: its pixels have to be one, the clear, black or white padding of an atlas aside. A picture that fails this although its name also gives a direction (`button_normal_dx.png`) is copied with a `WARNING`. A turned map whose name says the old direction gets a new name (`rock_normal_dx.png`), and the JSON files beside it that name it follow. When an engine's own file (`.tres`, `.mat`) points at it by the old name, it is copied as it is, with a `WARNING` that names the file to change. An asset that holds the map for both directions keeps both as they are, when its record lists both or neither. In a material record `normal_convention` is one word for all its normal maps, or one for each kind: `{"normal": "directx", "detail_normal": "opengl"}`. Normal maps inside a GLB are left alone: glTF fixes them to green up, and the importers handle that.
- A PNG is turned or repacked without loss, and a 16-bit one stays 16-bit. A JPEG is compressed again, at quality 97. What would lose more is copied as it is, with a `WARNING` that says what to do instead: turning a DDS would unpack it and drop its mipmaps, and a 16-bit greyscale file would lose its depth.
- An ORM texture is known by the material record (`orm`), by its label, or by a file name that ends in `orm` (`crate_ORM.png`, `crate_orm_2k.png`). One whose record lists another channel order stays as it is, with a `WARNING`.
- `GLTF-EXTENSIONS` fails the export when the file requires an extension the engine refuses, and names the way out. An extension nobody tested is a `WARNING`.
- `COLLISION-NAMES` says what becomes of collision meshes. Unreal gives a `UCX_` mesh to the static mesh it names and shows it as a visible mesh when it names none. The names it matches stay as they are (`UCX_Crate`, `UCX_Crate_01`, `UCX_Crate_left`, `UCX_Crate.001`, any case); others get the name of their mesh. A hull that no single static mesh can take is left out of the package, with a `WARNING`: one hull for a whole asset of several meshes (`mesh-collision` with `mode=single`), a hull whose name fits several meshes (one already named `UCX_` stays, and Unreal gives it to the first of them), and a hull of a skinned or animated mesh, because Unreal makes that a skeletal mesh. Give every mesh its own name. Unreal makes every such mesh convex.

A project profile changes any of this, for example for a newer engine: `profiles/my-unreal.json` with `{"extends": "unreal", "gltf": {"refuses": []}}`. The keys are `normal_map` (`opengl`, `directx`), `packed_mask` (`unity`), `collision` (`godot`, `unreal`, `unity`) and `gltf` (`reads`, `refuses`, `packages`).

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
