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
assetforge run sdf-sculpt --input model.json --set voxel=0.004     preview (4 mm voxels)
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

Any node can carry `name`. A bad document fails before Blender starts the
mesh, and the message names the node: `spec: root.union[1].sphere.r: needs a number`.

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
| `PRINT-GENUS` | handles through the solid: intended loops or pin-holes (WARNING) |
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
