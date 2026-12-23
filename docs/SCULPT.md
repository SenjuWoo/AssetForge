# Procedural sculpts, print checks, clay sheets and flat GLBs

Four recipes for models built from code rather than by hand:

| Need | Recipe |
|---|---|
| a printable, game-exportable model from a JSON description of shapes | `sdf-sculpt` |
| 3D-print checks on any mesh, at any triangle count | `print-qa` (or `blender-qa --set profile=print`) |
| a form-review sheet: clay renders from several views beside the reference | `blender-clay-sheet` |
| a GLB whose procedural materials survive glTF | `blender-flatten` |

All four need Blender (4.2 or newer; OpenVDB and numpy come with it).

## `sdf-sculpt`

A signed-distance field (SDF) gives every point in space its distance to the
surface: negative inside, positive outside. Shapes combine with min/max, and
smooth versions of those blend them like clay. The recipe reads the field as a
JSON tree, never as code, so a recipe still cannot run a script.

```text
assetforge run sdf-sculpt --input model.json --set tier=preview    iterate: 2x voxel, 400 px / 16-sample previews, no STL
assetforge run sdf-sculpt --input model.json                        final (the document's voxel, default 2 mm)
```

### The document

The sample shows the format only, with placeholder shapes; it is not a design
to start from. Build the tree from your own brief and reference.

```json
{
  "name": "Sample",
  "voxel": 0.002,
  "root": {"intersect": [
    {"union": [
      {"box": {"c": [0, 0, 0.03], "half": [0.05, 0.05, 0.05], "round": 0.01}},
      {"sphere": {"c": [0, 0, 0.08], "r": 0.04}}
    ], "k": 0.015},
    {"box": {"c": [0, 0, 0.1], "half": [0.2, 0.2, 0.1]}}
  ]},
  "hollow": {"wall": 0.006, "open_below": 0.0}
}
```

Units are metres. Here the crop box keeps everything above z = 0 and cuts
2 cm off the bottom of the body, so the hollow opens there (`open_below: 0.0`).
One key names each node:

| Node | Options |
|---|---|
| `sphere` | `c` centre, `r` radius |
| `ellipsoid` | `c`, `r` [x, y, z] radii, `rot` [x, y, z] degrees |
| `capsule` | `a`, `b` ends, `r` |
| `cone` | `a`, `b`, `ra`, `rb`: a capsule whose radius runs from `ra` to `rb` |
| `box` | `c`, `half` half sizes, `rot`, `round` edge radius |
| `torus` | `c`, `R` major, `r` minor, `rot` |
| `wedge` | `a`, `b` the crease's bottom line, `open` the direction out of the surface, `angle` degrees, `depth`: a V cutter for creases |
| `chain` | `points`, `radii` (one per point), `k`: a smooth tube through the points |
| `plane` | `point`, `normal`: unbounded, so only inside `intersect` |
| `union` | list of nodes, `k` blend radius |
| `subtract` | [base, cutter, ...], `k` |
| `intersect` | list of nodes, `k`, `bounds` [[lo], [hi]] (needed when only planes are intersected) |
| `offset` | a node, `t` grows (or shrinks, negative) it |
| `shell` | a node, `out` and `in` offsets: the solid between them |
| `mirror` | a node modelled on the + side, `axis`, `at` |
| `grooves` | a `shell`, `base` (the field the shell was built on), `out`, `cuts` [{point, normal}], `width`, `depth`: panel lines |
| `profile` | `rows` [[height, half width left, half width right], ...], `plane` (`xz` front, `yz` side, `xy` top), `c` origin, `depth` extrusion along the plane normal, `round`, `smooth` (Catmull-Rom samples per row): a measured outline |
| `rings` | `profile` (the options above), `offsets` [distance from the outline, + outside], `width`, `height`, `at` (offset along the normal): ridges that follow the outline |
| `noise` | a node, `amp` metres, `freq` per metre, `octaves` (1 or more), `seed`: fbm displacement of its surface |

Any node can carry `name`, and `mask`: `"skin"` or `{"name": "skin", "falloff": 0.02}`.
After meshing, each mask becomes a 0..1 float vertex attribute (1 inside that
node, fading to 0 at `falloff` outside it), so a material can be layered by
region. `SDF-MASK` reports the share of vertices each mask covers. A bad
document fails before Blender starts the mesh, and the message names the
node: `spec: root.union[1].sphere.r: needs a number`.

**Profiles from a reference photo.** `assetforge measure-profile photo.png
--scale 0.0034 --rows 300:615 --out outline.json` measures half widths per row
(subject pixels by `--mode red|dark|light|alpha` and `--threshold`) into a table
in metres; paste its `rows` into a `profile` node. A profile is precomputed as
a 2D distance grid once, so every feature that follows the outline (rings,
rolls, offsets) costs one lookup. Rings that touch fuse into one ridge, and a
ridge arching over a hollow adds a handle: state the intended genus with
`expect_genus` and the check fails on an unintended tunnel.

**Gate the silhouette, do not eyeball it.** `assetforge fidelity model.glb
--profile outline.json --overlay fid.png` projects the mesh along the plane's
normal and compares it with the table: IoU 0.80 or more passes, 0.70 or more
warns, below fails (exit 5), with mean and p90 edge error and an overlay
(orange: too wide, blue: too thin, red: the reference outline). The photo never
needs to enter the project; only the numbers do.

**Material.** An optional `"material"` block builds one Principled material
in the `.blend`, layered by masks:

```json
"material": {"base": [0.55, 0.18, 0.16], "roughness": 0.45, "subsurface": 0.3, "coat": 0.1,
             "bump": {"scale": 60, "strength": 0.15},
             "layers": [{"mask": "rim", "color": [0.85, 0.35, 0.3], "roughness": 0.15,
                         "coat": 0.8, "emission": [0.3, 0.05, 0.02]}]}
```

Bake it into maps for a game GLB with `blender-flatten --set bake=2048`, or
run both in one go with `organic-hero` (see [ORGANIC-PROPS.md](ORGANIC-PROPS.md)).

### What the recipe does

1. Every node knows a bounding box. The field is evaluated in 48³ voxel
   blocks, and a block evaluates only the primitives whose box reaches it. A
   whole figure at 1.5–2 mm voxels takes seconds.
2. **Cliff scan.** In a true distance field, neighbouring voxels differ by at
   most one voxel. A pair of opposite sign that differs by more than three
   voxels means the field jumps there, and it would mesh as cracks and slivers.
   `SDF-CLIFF` fails and names 30 mm cells.
3. OpenVDB meshes the zero level as quads. Normals are turned outward.
4. Islands under 2% of the main volume are removed: sealed micro-voids and
   specks. A bigger island stays and is reported. A large sealed cavity is a
   modelling error, and deleting it would quietly fill a hollow model.
5. Taubin smoothing (`smooth_iters`, default 4) flattens voxel steps without
   shrinking the volume.
6. Outputs: a full-resolution `.blend` and STL, a GLB decimated to
   `decimate_glb` (default 0.25), clay previews and a contact sheet, plus
   optional field cross-sections (`slices=N`). Inside is dark, the surface is
   an orange line.

### Hollow shells

`"hollow": {"wall": 0.006}` builds the shell in the field:
`solid = max(outer, -(inner + wall))`. That is not a Solidify modifier, so
there are no self-intersections at concave spots.

- **`inner`** is the cavity's source shape. Leave thin relief (hair strands,
  straps, buttons) out of it, or the cavity follows the relief and pokes
  through.
- **An open seat.** Crop the outer shape where the opening should be (an
  `intersect` with a box or bounded plane) and set `open_below` to that height.
  With a root of the form `intersect[body, crop]` and no `inner`, the uncropped
  body is hollowed. The cavity keeps the body's own taper and breaks through
  the cut with an even wall.
- **Wall thickness.** Keep `wall` at 2.4 voxels or more. Thinner walls can get
  pin-holes from the mesher (`SDF-WALL` warns).
- Hollow vertices carry an `inner_wall` attribute (1 = cavity side). The print
  checks use it to find holes through the wall: an edge that joins the cavity
  wall to the outer skin away from the open rim. The rim height and voxel size
  are stored on the object, so a later `print-qa` on the `.blend` needs no
  flags.

### Placing things right

- Bound every cutter. An unbounded cutter is evaluated everywhere and carves
  the whole field; the document is refused.
- A cutter fully inside the body makes a sealed void, which a printer traps.
  `PRINT-VOIDS` fails and gives its centre.
- Put a plane crop in the limb's own field (an `intersect` around that limb),
  not around the whole union, or it cuts every part it crosses.
- For creases (a waistband or a fold), cut with a `wedge`, not a disc: the
  V keeps the edge crisp.
- Grooves and relief belong on the surface: place cut points from the
  surface you computed, not from guessed coordinates.

### What a field does well, and what it leaves

Judge the result against the brief and its reference, not against earlier
models. A field gets large forms, smooth blends, crisp creases and even walls
right. It does not give:

- fine surface detail (strands, pores, fabric weave): add it by hand or with
  displacement on the `.blend`;
- tight hard-surface panelling: dense, deliberate cuts read better than a few
  wide ones;
- restraint by itself: forms tend to come out inflated; compare silhouettes
  with the reference from several views (`blender-clay-sheet`) and slim them;
- glowing parts that read well: keep emission low, it blooms in renders.

Hand refinement starts from the full-resolution `.blend`.

## `print-qa`

```text
assetforge run print-qa --input shell.stl
assetforge run print-qa --input figure.blend --set rim_below=0.0
```

Accepts `.blend`, STL, OBJ, PLY and GLB. Each check names where in 30 mm cells:

| Check | FAIL / WARNING when |
|---|---|
| `PRINT-WATERTIGHT` | boundary, non-manifold or loose edges |
| `PRINT-VOIDS` | a negative-volume island inside another (a sealed cavity) |
| `PRINT-NORMALS` | a negative-volume island that is not inside anything (inward normals) |
| `PRINT-ISLANDS` | more than one solid, or specks under 1% (WARNING) |
| `PRINT-GENUS` | handles through the solid: intended loops or pin-holes (WARNING); with `expect_genus=N` a closed island of another genus FAILs |
| `PRINT-WALL-HOLES` | an `inner_wall` mesh has a hole through its wall; `NOT_TESTED` without the attribute (an STL) |
| `PRINT-DEGENERATE` | zero-area triangles (WARNING) |

There is no triangle cap. `blender-qa --set profile=print` runs the upstream
blender-asset-qa print profile (with no `--max-tris` cap) and then these checks.
When upstream reports a sealed void as "normals pointing inward", both findings
are kept, and the job fails after the print checks have named the real cause.

## `blender-clay-sheet`

```text
assetforge run blender-clay-sheet --input figure.blend --input reference=concept.png
```

Renders matte clay views with Cycles on the GPU (OptiX first) with denoising
and three area lights sized to the model. The reference picture comes first on
the sheet. Views: `front`, `q34`, `side`, `back`, `q34back`, `top`, `closeup`.
The closeup frames the geometry above the `closeup` height fraction (default
0.82: a figure's head). `keep_materials` renders the file's own materials. The
file's own lights are switched off for the sheet. `CLAY-VISUAL` stays
`NOT_TESTED` until the sheet has been looked at.

## `blender-flatten`

```text
assetforge run blender-flatten --input figure.blend
```

Procedural graphs (noise, ramps, mixes) export as white or as a lone texture.
This recipe gives each material flat values for the export only. It reads
custom properties first, then constants in the graph, then the viewport colour:

| Property | Meaning |
|---|---|
| `gl_color` | [r, g, b] or [r, g, b, a] base colour |
| `gl_rough`, `gl_metal` | roughness, metallic |
| `gl_emit`, `gl_emit_strength` | emission colour and strength (capped at `emission_cap`, default 5) |
| `gl_vcol` | name of a colour attribute: exported as COLOR_0 driving base colour |

Graph constants it reads: an unlinked Principled input, an RGB node, a Mix of
two constant colours (blended by its factor). A material that falls back to its
viewport colour is listed in a `FLATTEN-001` WARNING. Meshes over
`decimate_over` vertices (40,000) are decimated by `decimate` (0.3) for the GLB
only. Materials keep their names, and the `.blend` is never saved.
`EXPORT-LOSS` warns per material about what the GLB drops (subsurface,
coat, sheen, transmission, normal detail, a procedural graph).

### Baking instead of flattening

```text
assetforge run blender-flatten --input figure.blend --set bake=2048 --set bake_tris=100000
```

Flat values lose every noise, mask and vein. `bake=1024|2048|4096` keeps them:
per mesh, a copy of the evaluated model (rest pose, basis shape) is decimated
to `bake_tris` (0 keeps its density), unwrapped (smart project at 58°, packed
with rotation) and Cycles bakes the hero onto it on the GPU with
selected-to-active (cage and ray distance scale with the model: 0.6% and 1.6%
of its diagonal). Maps: normal, base colour, roughness, plus metallic, coat and
emission when a material uses them (those three are routed through emission
for the bake and restored). The copy gets a plain Principled material reading
the maps, its shape keys are rebuilt from the hero's and keep their action,
and it exports under the hero's names. Lossless PNGs land in
`NAME-baked-textures/` beside the GLB; the GLB embeds JPEGs
(`bake_jpeg_quality`, default 92; 0 embeds PNG). Subsurface and sheen have no
map and stay listed in `EXPORT-LOSS`. `anim_mode=scene` exports the whole
timeline as one clip across all objects instead of one clip per action.
Without a GPU backend the bake runs on the CPU and `FLATTEN-001` warns.
